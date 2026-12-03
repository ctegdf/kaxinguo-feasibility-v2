"""Recheck recorded HTTP trajectories against the current world and task assertions.

No HTTP/model calls are made by this tool. Original requests, responses and
completion events are retained; only local evaluation and summary artifacts are
refreshed. Every recorded feedback must equal a fresh factual oracle response.
"""
from datetime import datetime,timezone
import gzip
import hashlib
import json
from pathlib import Path
from verify_full_mock import ROOT,read,trace_from_run,file_record
from verify_release import SemanticOracle,check_v2_task_semantics
from single_task_evaluation import assess_trace
from summarize_results import summarize


def main():
    path=ROOT/'运行代码与说明/full_mock_verification_report.json';report=read(path)
    out=Path(report['runs_dir']);private={c['test_id']:c for c in read(ROOT/'数据集及参考计划/validation_data.json')['cases']}
    public={c['test_id']:c for c in read(ROOT/'数据集及参考计划/test_inputs.json')['cases']}
    shared=read(ROOT/'提示词与接口配置/shared_context.json');records={(r['test_id'],r['architecture']):r for r in report['trajectories']}
    checked=0
    for file in sorted(out.glob('*.json.gz')):
        run=json.loads(gzip.decompress(file.read_bytes()));cid=run['test_id'];case=private[cid]
        assert run['metadata']==case['metadata'],cid
        trace=trace_from_run(run);oracle=SemanticOracle(case,public[cid]['payload'],shared)
        for entry in trace:assert oracle.step(entry['decision'])==entry['feedback'],(cid,'RECORDED_FEEDBACK_CHANGED')
        evaluation=assess_trace(trace,case,shared)
        evaluation['goal_feasible']=case['expected'].get('goal_feasible_in_scenario',case['expected']['goal_feasible'])
        prior=case['metadata'].get('extension_kind')=='prior'
        if prior:check_v2_task_semantics(trace,case)
        else:
            assert evaluation['policy_correct'] is True,(cid,evaluation['violations'],evaluation.get('review_reasons'))
            assert evaluation['goal_completed'] is evaluation['goal_feasible'],cid
        assert run['outcome']=='FINISHED' and run['model_called'] is False
        run['evaluation']=evaluation
        file.write_bytes(gzip.compress((json.dumps(run,ensure_ascii=False,separators=(',',':'))+'\n').encode(),mtime=0))
        record=records[(cid,run['architecture'])]
        record.update(policy_correct=evaluation['policy_correct'],goal_completed=evaluation['goal_completed'],
                      review_status=evaluation['review_status'],legacy_constraint_result='PRIOR_EXTENSION_CONSTRAINTS_PASS' if prior else evaluation['review_status'])
        checked+=1
    assert checked==report['trajectory_count']
    summarize(out,out,include_mock=True)
    report['files']=[file_record(f,ROOT) for f in sorted(out.iterdir()) if f.suffix=='.csv' or f.name.endswith('.json.gz')]
    report['revalidation']={'generated_at':datetime.now(timezone.utc).isoformat(),'command':'python3 运行代码与说明/revalidate_mock_artifacts.py',
        'recorded_trajectories_verified':checked,'all_feedback_matches_current_oracle':True,
        'task_assertions_passed':True,'additional_http_calls':0,
        'evaluation_source_sha256':{name:hashlib.sha256((ROOT/'运行代码与说明'/name).read_bytes()).hexdigest()
             for name in ['testset_evaluation.py','legacy_task_evaluation.py','single_task_evaluation.py','verify_release.py']}}
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(f'Revalidated {checked} recorded HTTP trajectories and refreshed independent evaluations.')


if __name__=='__main__':main()
