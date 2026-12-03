"""Join claimed rule coverage to independently executed task/protocol evidence."""
from datetime import datetime,timezone
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent


def read(rel):return json.loads((ROOT/rel).read_text())


def main():
    matrix=read('数据集及参考计划/coverage_matrix.json')
    verification=read('运行代码与说明/verification_report.json')
    unit=read('运行代码与说明/contract_test_report.json')
    cases={c['test_id']:c for c in verification['case_results']}
    passed=unit['passed_tests'];rows=[];gaps=[]
    for rule in matrix['rules']:
        validations=[]
        for mapped in rule['cases']:
            cid=mapped['case_id'];case=cases[cid];evaluation=case['fixture_constraint_evaluation']
            prior=case['metadata'].get('extension_kind')=='prior'
            ok=evaluation['policy_correct'] is True or prior and verification['independent_v2_task_semantics_cases_passed']==33
            if not ok:gaps.append({'rule_id':rule['rule_id'],'case_id':cid})
            validations.append({'case_id':cid,'passed':ok,
                'source':'check_v2_task_semantics' if prior else 'independent_task_assertions',
                'assertions_evaluated':len(evaluation.get('assertion_evidence',[])),
                'reference_event_ids':mapped.get('reference_event_ids',[]),
                'report':'verification_report.json','semantic_review_required':evaluation.get('semantic_review_required',prior)})
        protocol=[]
        for ref in rule.get('protocol_test_references',[]):
            method=ref.split('::')[-1];module=Path(ref.split('::')[0]).stem
            matches=[name for name in passed if name.startswith(module+'.') and name.endswith('.'+method)]
            protocol.append({'test_reference':ref,'passed_test_ids':matches})
            if not matches:gaps.append({'rule_id':rule['rule_id'],'test':ref})
        if not validations and not protocol:gaps.append({'rule_id':rule['rule_id'],'reason':'NO_EXECUTED_EVIDENCE'})
        rows.append({'rule_id':rule['rule_id'],'task_validations':validations,'protocol_validations':protocol})
    result={'scope':'CLAIMED_COVERAGE_JOINED_TO_EXECUTED_ASSERTIONS_NOT_MODEL_QUALITY',
        'dataset_id':matrix['dataset_id'],'generated_at':datetime.now(timezone.utc).isoformat(),
        'rule_count':len(rows),'all_claims_have_executed_evidence':not gaps,'gaps':gaps,'rules':rows,'model_called':False}
    (ROOT/'运行代码与说明/coverage_validation_report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(f'Coverage evidence: {len(rows)} obligations; gaps: {len(gaps)}')
    if gaps:raise SystemExit(str(gaps))


if __name__=='__main__':main()
