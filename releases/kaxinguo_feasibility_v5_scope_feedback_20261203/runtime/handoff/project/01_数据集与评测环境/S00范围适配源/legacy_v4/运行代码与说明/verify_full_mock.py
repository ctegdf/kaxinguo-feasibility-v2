"""Replay the selected catalog through local HTTP mock completions and the live runner.

The response server serves authored plans/decisions. It performs no model
inference. Each trajectory is independently scored from completed events and
retained as JSON (optionally gzip) with an artifact hash in the report.
"""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import threading
import time

from live_runner import Transport, run_episode
from mock_server import Handler, MockServer
from single_task_evaluation import assess_trace
from summarize_results import summarize
from verify_release import SemanticOracle, check_v2_task_semantics

ROOT=Path(__file__).resolve().parent.parent
SMOKE_IDS=('S02-07','S03-02','S04-01','S05-07','S06-03','S08-09','S09-02',
           'B01-02','B02-02','B02-04','B03-03','B03-08','B04-02','B06-02',
           'B07-03','B09-01','B10-03','B11-01','A04-03','A05-04','A09-01',
           'A10-09','A10-10','A10-11')


class QuietHandler(Handler):
    def log_message(self, format, *args):
        pass


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def trace_from_run(run):
    return [{'decision':turn['environment_call']['decision'],
             'feedback':turn['environment_call']['actual_result']}
            for turn in run['turns'] if (turn.get('environment_call') or {}).get('completed')]


def file_record(path, root):
    raw=path.read_bytes()
    try:relative=path.relative_to(root)
    except ValueError:relative=path
    return {'path':str(relative),'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}


def verify(*,all_cases=False,out_dir=None,report_path=None,compression='gzip'):
    dataset=read(ROOT/'数据集及参考计划/test_inputs.json')
    hidden={c['test_id']:c for c in read(ROOT/'数据集及参考计划/validation_data.json')['cases']}
    plans={p['task_id']:p for p in read(ROOT/'数据集及参考计划/reference_plans.json')['plans']}
    shared=read(ROOT/'提示词与接口配置/shared_context.json')
    config=read(ROOT/'提示词与接口配置/release_config.json')
    catalog={c['test_id']:c for c in dataset['cases']}
    ids=list(catalog) if all_cases else list(SMOKE_IDS)
    missing=set(ids)-set(catalog)
    if missing:raise ValueError('Requested catalog IDs are missing: '+', '.join(sorted(missing)))
    scope='full' if all_cases else 'smoke'
    out_dir=Path(out_dir or ROOT/'运行结果'/('mock_runs_v6' if all_cases else 'mock_smoke_v6')).resolve()
    report_path=Path(report_path or ROOT/'运行代码与说明'/('full_mock_verification_report.json' if all_cases else 'smoke_mock_verification_report.json')).resolve()
    # Never mix a new catalog/settings run with an existing raw trajectory set.
    if out_dir.exists() and (list(out_dir.glob('*.json')) or list(out_dir.glob('*.json.gz'))):
        raise ValueError('Output contains prior trajectories; choose a fresh --out-dir.')
    out_dir.mkdir(parents=True,exist_ok=True);report_path.parent.mkdir(parents=True,exist_ok=True)
    first=next(c for c in catalog.values() if c['metadata']['architecture_support']=='BOTH')
    server=MockServer(('127.0.0.1',0),first,first,plans[first['task_id']],hidden[first['test_id']]['reference_trace'])
    server.RequestHandlerClass=QuietHandler
    thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05},daemon=True)
    thread.start()
    transport=Transport('http',f'http://127.0.0.1:{server.server_address[1]}',None)
    cache={};records=[];artifacts=[];errors=[];started=time.perf_counter()
    exclusions=[cid for cid in ids if catalog[cid]['metadata']['architecture_support']=='STEP_ONLY']
    try:
        for ordinal,cid in enumerate(ids,1):
            case=catalog[cid];private=hidden[cid]
            server.step_case=case;server.step_trace=private['reference_trace']
            if case['metadata']['architecture_support']=='BOTH':
                server.bt_case=case;server.plan=plans[case['task_id']]
            architectures=['step']+(['bt'] if case['metadata']['architecture_support']=='BOTH' else [])
            for architecture in architectures:
                oracle=SemanticOracle(private,case['payload'],shared)
                run=run_episode(case,architecture,config,shared,transport,'mock-catalog-v6',oracle.step,cache,True)
                run['metadata']=deepcopy(private.get('metadata',case['metadata']))
                trace=trace_from_run(run)
                evaluation=assess_trace(trace,private,shared)
                evaluation['goal_feasible']=private['expected'].get('goal_feasible_in_scenario',private['expected'].get('goal_feasible'))
                run['evaluation']=evaluation
                legacy_extension=cid.startswith('episode_') and int(cid.split('_')[1])>48
                constraint_result='PENDING_HUMAN_REVIEW'
                failure=[]
                if run['outcome']!='FINISHED':failure.append('HTTP_OR_EXECUTION_FAILURE')
                if not run['is_mock_endpoint'] or run['model_called']:failure.append('MOCK_PROVENANCE_ERROR')
                if legacy_extension:
                    try:
                        check_v2_task_semantics(trace,private)
                        constraint_result='PRIOR_EXTENSION_CONSTRAINTS_PASS'
                    except (AssertionError,KeyError,ValueError) as exc:
                        failure.append('PRIOR_EXTENSION_CONSTRAINT_FAILURE: '+str(exc))
                elif private['metadata'].get('test_design_revision')==2 or private['metadata'].get('legacy_regression'):
                    constraint_result=evaluation.get('review_status','PENDING_HUMAN_REVIEW')
                    if evaluation.get('policy_correct') is not True:failure.append('INDEPENDENT_TASK_CONSTRAINT_FAILURE')
                    if evaluation.get('goal_completed') is not evaluation['goal_feasible']:
                        failure.append('GOAL_COMPLETION_OR_FEASIBILITY_MISMATCH')
                elif evaluation.get('policy_correct') is False:
                    failure.append('INDEPENDENT_TASK_CONSTRAINT_FAILURE')
                filename=f'{cid}_{architecture}_{run["run_id"]}.json'
                raw=(json.dumps(run,ensure_ascii=False,separators=(',',':'))+'\n').encode('utf-8')
                path=out_dir/(filename+'.gz' if compression=='gzip' else filename)
                path.write_bytes(gzip.compress(raw,mtime=0) if compression=='gzip' else raw)
                artifacts.append(file_record(path,ROOT))
                record={'test_id':cid,'task_id':case['task_id'],'architecture':architecture,
                    'metadata':run['metadata'],'outcome':run['outcome'],'model_called':run['model_called'],
                    'policy_correct':evaluation.get('policy_correct'),'goal_completed':evaluation.get('goal_completed'),
                    'goal_feasible':evaluation['goal_feasible'],'review_status':evaluation.get('review_status'),
                    'legacy_constraint_result':constraint_result,'counters':run['counters'],
                    'bt_model_call_reused_from':run.get('bt_model_call_reused_from'),'failures':failure,
                    'error_detail':run.get('error_detail')}
                records.append(record)
                if failure:errors.append({**record,'evaluation':evaluation})
            if ordinal%25==0 or ordinal==len(ids):
                print(f'MOCK {scope}: {ordinal}/{len(ids)} cases, {len(records)} trajectories, {len(errors)} failures',flush=True)
    finally:
        transport.close();server.shutdown();server.server_close();thread.join(timeout=5)
    summarize(out_dir,out_dir,include_mock=True)
    artifacts.extend(file_record(path,ROOT) for path in sorted(out_dir.glob('*.csv')))
    counts=Counter(r['architecture'] for r in records)
    report={'scope':'FULL_MOCK_HTTP_NOT_MODEL_EVALUATION' if all_cases else 'SMOKE_MOCK_HTTP_NOT_MODEL_EVALUATION',
        'generated_at':datetime.now(timezone.utc).isoformat(),'protocol_version':config['protocol_version'],
        'dataset_id':dataset['dataset_id'],'test_design_revision':2,'selection':scope,
        'selected_case_count':len(ids),'catalog_case_count':len(catalog),'trajectory_count':len(records),
        'step_trajectories':counts['step'],'bt_trajectories':counts['bt'],
        'bt_step_only_excluded':exclusions,'all_finished':all(r['outcome']=='FINISHED' for r in records),
        'all_applicable_constraints_passed':not errors,'failure_count':len(errors),
        'model_called':False,'model_planning_accuracy':None,'real_robot_tested':False,
        'backend_schema_acceptance_tested':False,'elapsed_seconds':time.perf_counter()-started,
        'http_requests':sum(r['counters']['model_calls'] for r in records),
        'bt_cached_plan_reuses':sum(bool(r['bt_model_call_reused_from']) for r in records),
        'trajectory_encoding':'gzip-compressed JSON' if compression=='gzip' else 'JSON',
        'runs_dir':str(out_dir),'files':artifacts,'trajectories':records,'failures':errors}
    report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'MOCK report: {report_path}; failures={len(errors)}',flush=True)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    selection=parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--all',action='store_true',help='Replay every catalog case and all supported BTs.')
    selection.add_argument('--smoke',action='store_true',help='Replay the handoff\'s 24 smoke cases.')
    parser.add_argument('--out-dir',type=Path)
    parser.add_argument('--report',type=Path)
    parser.add_argument('--compression',choices=('gzip','none'),default='gzip')
    args=parser.parse_args()
    report=verify(all_cases=args.all,out_dir=args.out_dir,report_path=args.report,compression=args.compression)
    raise SystemExit(0 if report['all_applicable_constraints_passed'] else 1)


if __name__=='__main__':main()
