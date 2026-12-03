"""Independent semantic scoring gate for all 403 authored reference traces."""
import argparse
from collections import Counter
import json
from pathlib import Path
from single_task_evaluation import assess_trace
from verify_release import check_v2_task_semantics
ROOT=Path(__file__).resolve().parents[1]

def run():
    shared=json.loads((ROOT/'提示词与接口配置/shared_context.json').read_text())
    cases=json.loads((ROOT/'数据集及参考计划/validation_data.json').read_text())['cases']
    rows=[];failures=[]
    for case in cases:
        cid=case['test_id'];score=assess_trace(case['reference_trace'],case,shared)
        legacy_extension=cid.startswith('episode_') and int(cid.split('_')[1])>48
        constraints='INDEPENDENT_TASK_CONSTRAINTS'
        if legacy_extension:
            check_v2_task_semantics(case['reference_trace'],case)
            constraints='LEGACY_DETERMINISTIC_CONSTRAINTS_WITH_TEXT_REVIEW'
            passed=score['policy_correct'] is not False
        else:
            passed=score['policy_correct'] is True and score['goal_completed'] is case['expected'].get('goal_feasible_in_scenario',case['expected'].get('goal_feasible'))
        row={'test_id':cid,'passed_deterministic_gate':passed,'constraint_scope':constraints,'evaluation':score}
        rows.append(row)
        if not passed:failures.append(row)
    return {'case_count':len(cases),'passed':not failures and len(cases)==403,'failure_count':len(failures),
        'review_status_counts':dict(Counter(r['evaluation']['review_status'] for r in rows)),
        'model_called':False,'reference_replay_is_not_model_accuracy':True,'rows':rows,'failures':failures}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--report',type=Path,required=True);a=p.parse_args()
    report=run();a.report.parent.mkdir(parents=True,exist_ok=True)
    a.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in {'rows','failures'}},ensure_ascii=False))
    for row in report['failures']:print(row['test_id'],row['evaluation']['violations'],row['evaluation'].get('review_reasons'))
    raise SystemExit(0 if report['passed'] else 1)
