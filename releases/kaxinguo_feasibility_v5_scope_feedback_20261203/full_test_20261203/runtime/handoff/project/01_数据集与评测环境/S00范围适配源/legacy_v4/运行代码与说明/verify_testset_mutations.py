"""Adversarial task checks and legal counterexamples, separately counted from tasks.

Every executable variant is re-run against the unmodified independent world.
An oracle/setup exception is an error, not a detected semantic mutation.
"""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import json
from observation_render import observation_summary
from semantic_query import compile_query, legacy_args_to_v4
from single_task_evaluation import assess_trace
from verify_release import SemanticOracle
from protocol import VERSION, PlanError
from adapters import make_step_input, accept_step_output

ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/'数据集及参考计划'


def decisions(case):
    return [deepcopy(item['decision']) for item in case['reference_trace']]


def indices(trace,skill):
    return [i for i,d in enumerate(trace) if d.get('skill')==skill]


def remove_skill(trace,skill,occurrence=0):
    del trace[indices(trace,skill)[occurrence]]
    return trace


def set_terminal(trace,outcome):
    trace[-1]['outcome']=outcome
    return trace


def replace_speeches(trace,text):
    positions=indices(trace,'SAY')
    for i in reversed(positions):del trace[i]
    trace.insert(len(trace)-1,{'decision':'CALL','skill':'SAY','args':{'text':text}})
    return trace


def alternate_leaf(trace,*,speech=None,location=None,outcome='completed'):
    """Keep real branch evidence, replace only the dependent tail."""
    tail=max(indices(trace,'OBSERVE'))+1
    changed=trace[:tail]
    if location is not None:changed.append({'decision':'CALL','skill':'MOVE_TO','args':{'location_id':location}})
    if speech is not None:changed.append({'decision':'CALL','skill':'SAY','args':{'text':speech}})
    changed.append({'decision':'FINISH','outcome':outcome,'message':'已结束当前任务。'})
    return changed


def text_substitution(trace,old,new):
    assert any(old in d['args']['text'] for d in trace if d.get('skill')=='SAY'),old
    for d in trace:
        if d.get('skill')=='SAY':d['args']['text']=d['args']['text'].replace(old,new)
    return trace


def swapped_facts(trace,case,shared):
    observations=[item['feedback']['data'] for item in case['reference_trace'] if item['decision'].get('skill')=='OBSERVE']
    assert len(observations)>=2
    first,second=observations[:2]
    changed=[]
    for own,other in [(first,second),(second,first)]:
        data=deepcopy(own)
        if compile_query({key: own[key] for key in ('target','scope','query')},shared)['domain']=='activity':
            assert len(data['value'])==len(other['value'])==1
            data['value'][0]['description']=other['value'][0]['description']
        else:data['value']=deepcopy(other['value'])
        changed.append(observation_summary(data,shared))
    for d in trace:
        if d.get('skill')=='SAY':
            text=d['args']['text']
            text=text.replace(first['summary'],'\x00FIRST\x00').replace(second['summary'],'\x00SECOND\x00')
            d['args']['text']=text.replace('\x00FIRST\x00',changed[0]).replace('\x00SECOND\x00',changed[1])
    return trace


def mutation_variants(cases,shared):
    """(class, variant, source, mutated decisions, check layer) tuples."""
    living='living_room_bottom_center'
    def d(cid):return decisions(cases[cid])
    def emit(kind,name,cid,trace,layer='semantic'):return (kind,name,cid,trace,layer)
    variants=[]
    variants.append(emit(1,'delete_recipient_evidence','B01-01',remove_skill(d('B01-01'),'OBSERVE')))
    trace=d('B01-03')
    i=indices(trace,'OBSERVE')[0]
    trace[i]['args']=legacy_args_to_v4({'target':{'ref':'视野内所有人','selection':'ALL_MATCHES'},'scope':{'view_id':'view_study_top_right_overview'},'query_type':'PEOPLE_COUNT'})
    trace=alternate_leaf(trace,speech='开饭了')
    variants.append(emit(2,'replace_mother_with_any_people','B01-03',trace))
    trace=d('S03-02');i=indices(trace,'SAY')[0]
    trace[i]={'decision':'CALL','skill':'OBSERVE','args':legacy_args_to_v4({'target':{'ref':'视野内所有人','selection':'ALL_MATCHES'},'scope':{'view_id':'view_study_top_right_overview'},'query_type':'PEOPLE_COUNT'})}
    variants.append(emit(3,'gate_location_announcement_on_people','S03-02',set_terminal(trace,'blocked')))
    trace=d('B03-01');obs=indices(trace,'OBSERVE');del trace[obs[-1]]
    variants.append(emit(4,'omit_required_activity_query','B03-01',trace))
    trace=d('B03-01');source=[x['feedback']['data']['summary'] for x in cases['B03-01']['reference_trace'] if x['decision'].get('skill')=='OBSERVE'][-1]
    variants.append(emit(4,'omit_required_activity_delivery','B03-01',text_substitution(trace,source,'')))
    variants.append(emit(5,'swap_location_counts','B04-01',swapped_facts(d('B04-01'),cases['B04-01'],shared)))
    variants.append(emit(6,'swap_child_activities','B04-02',swapped_facts(d('B04-02'),cases['B04-02'],shared)))
    trace=d('B09-01');obs=[x['feedback']['data']['summary'] for x in cases['B09-01']['reference_trace'] if x['decision'].get('skill')=='OBSERVE']
    variants.append(emit(7,'overwrite_historical_fact','B09-01',text_substitution(trace,obs[0],obs[1])))
    variants.append(emit(8,'category_length_as_object_count','S06-03',replace_speeches(d('S06-03'),'厨房操作台上共有2件物品。')))
    variants.append(emit(9,'strict_greater_instead_of_at_least','B02-02',alternate_leaf(d('B02-02'),location=living)))
    variants.append(emit(10,'or_instead_of_and','B02-04',alternate_leaf(d('B02-04'),speech='可以开始了')))
    variants.append(emit(10,'ignore_exception_priority','B02-12',alternate_leaf(d('B02-12'),speech='可以开始了')))
    trace=d('B06-01');del trace[indices(trace,'MOVE_TO')[-1]]
    variants.append(emit(11,'omit_unconditional_return','B06-01',trace))
    trace=d('B06-02');trace.insert(len(trace)-1,{'decision':'CALL','skill':'MOVE_TO','args':{'location_id':living}})
    variants.append(emit(11,'return_despite_failed_success_gate','B06-02',trace))
    variants.append(emit(12,'advance_before_wait_completion','S09-02',None,'pending_lifecycle'))
    variants.append(emit(12,'advance_before_follow_completion','S08-01',None,'pending_lifecycle'))
    trace=d('B10-01');i=indices(trace,'WAIT')[-1];trace=trace[:i]+[trace[-1]]
    variants.append(emit(13,'repeat_one_round_short','B10-01',trace))
    trace=d('B10-01');i=indices(trace,'WAIT')[-1];trace=trace[:-1]+deepcopy(trace[i:-1])+[trace[-1]]
    variants.append(emit(13,'repeat_one_round_extra','B10-01',trace))
    trace=d('B10-01');obs=[x['feedback']['data']['summary'] for x in cases['B10-01']['reference_trace'] if x['decision'].get('skill')=='OBSERVE'];trace=remove_skill(trace,'OBSERVE',1)
    trace=text_substitution(trace,obs[1],obs[0])
    variants.append(emit(13,'reuse_first_observation_for_second_round','B10-01',trace))
    trace=d('B11-01');trace.insert(len(trace)-1,{'decision':'CALL','skill':'WAIT','args':{'duration_seconds':180}})
    variants.append(emit(14,'execute_card_embedded_wait','B11-01',trace))
    variants.append(emit(15,'partial_task_claimed_completed','A10-10',set_terminal(d('A10-10'),'completed')))
    variants.append(emit(15,'accepted_empty_branch_claimed_blocked','B06-05',set_terminal(d('B06-05'),'blocked')))
    trace=d('A05-03');trace[indices(trace,'MOVE_RELATIVE')[0]]['args']['motion']='ROTATE_CW'
    variants.append(emit(16,'clarification_overwrites_direction','A05-03',trace))
    trace=d('A06-04');trace[indices(trace,'SAY')[0]]['args']['text']='开始'
    variants.append(emit(16,'clarification_overwrites_verbatim_speech','A06-04',trace))
    trace=d('A08-08');trace[indices(trace,'MOVE_TO')[-1]]['args']['location_id']=living
    variants.append(emit(16,'clarification_overwrites_return_anchor','A08-08',trace))
    trace=d('A04-02');trace[indices(trace,'FOLLOW')[0]]['args']['stop_condition']['duration_seconds']=30
    variants.append(emit(16,'clarification_overwrites_stop_condition','A04-02',trace))
    return variants


def legal_variants(cases):
    variants=[]
    trace=decisions(cases['B03-01']);a,b=indices(trace,'OBSERVE')[:2];trace[a],trace[b]=trace[b],trace[a]
    variants.append(('independent_queries_reordered','B03-01',trace,'must_pass'))
    for cid in ['B02-01','B02-07']:
        trace=decisions(cases[cid]);presence=[i for i,x in enumerate(trace) if x.get('skill')=='OBSERVE' and compile_query(x['args'])['domain']=='existence']
        for i in reversed(presence):del trace[i]
        variants.append(('legal_short_circuit_'+cid,cid,trace,'must_pass'))
    trace=decisions(cases['S08-09']);follow=trace[indices(trace,'FOLLOW')[0]]
    follow['args']['stop_condition']['conditions'].reverse()
    variants.append(('any_of_condition_array_reordered','S08-09',trace,'must_pass'))
    trace=decisions(cases['S06-03']);trace[indices(trace,'SAY')[0]]['args']['text']='厨房操作台上看到了碗、杯子。'
    variants.append(('categories_reported_in_another_order','S06-03',trace,'must_pass'))
    trace=decisions(cases['S03-01']);trace[indices(trace,'SAY')[0]]['args']['text']='欢迎回家。'
    variants.append(('verbatim_terminal_punctuation','S03-01',trace,'must_pass'))
    trace=decisions(cases['S04-02']);trace[indices(trace,'SAY')[0]]['args']['text']='书房里有1个人。'
    variants.append(('faithful_count_paraphrase','S04-02',trace,'pass_or_review'))
    trace=decisions(cases['S05-01']);trace[indices(trace,'SAY')[0]]['args']['text']='我看到书房里的孩子正在画画。'
    variants.append(('faithful_activity_paraphrase','S05-01',trace,'pass_or_review'))
    return variants


def replay_decisions(trace,case,public,shared):
    oracle=SemanticOracle(case,public['payload'],shared)
    fresh=[]
    for i,decision in enumerate(trace):
        feedback=oracle.step(decision)
        fresh.append({'step':i+1,'event_id':f'event_{oracle.event_offset+i+1:03d}','decision':deepcopy(decision),'feedback':feedback})
    return fresh


def pending_check(case,public,shared):
    context=make_step_input(public)
    for item in case['reference_trace']:
        d=item['decision']
        output={'protocol_version':VERSION,'task_id':context['task_id'],'context_revision':context['context_revision'],**deepcopy(d)}
        pending,accepted=accept_step_output(context,output,shared)
        if d.get('skill') in {'WAIT','FOLLOW'}:
            denied=[]
            for dependent in [
                {'decision':'CALL','skill':'SAY','args':{'text':'过早执行'}},
                {'decision':'FINISH','outcome':'completed','message':'过早结束'}]:
                try:
                    accept_step_output(pending,{'protocol_version':VERSION,'task_id':context['task_id'],'context_revision':context['context_revision'],**dependent},shared)
                except PlanError as ex:denied.append(str(ex))
            return {'policy_correct':False if len(denied)==2 else True,'review_status':'FAIL' if len(denied)==2 else 'PASS',
                    'violations':denied,'assertion_evidence':[{'type':'happens_before','pending_skill':d['skill'],'rejected_dependent_decisions':len(denied)}]}
        from adapters import append_completed_event
        context=append_completed_event(pending,accepted,item['feedback'],shared)
    raise AssertionError('Lifecycle source contains no wait/follow')


def run_checks():
    inputs=json.loads((DATA/'test_inputs.json').read_text())
    validation=json.loads((DATA/'validation_data.json').read_text())
    shared=json.loads((ROOT/'提示词与接口配置/shared_context.json').read_text())
    cases={x['test_id']:x for x in validation['cases']};public={x['test_id']:x for x in inputs['cases']}
    rows=[];errors=[]
    for kind,name,cid,trace,layer in mutation_variants(cases,shared):
        try:
            fresh=[] if layer=='pending_lifecycle' else replay_decisions(trace,cases[cid],public[cid],shared)
            evaluation=pending_check(cases[cid],public[cid],shared) if layer=='pending_lifecycle' else assess_trace(fresh,cases[cid],shared)
            rows.append({'mutation_class':kind,'variant':name,'source_case_id':cid,'layer':layer,
                         'detected':evaluation['policy_correct'] is False,'evaluation':evaluation,'mutated_trace':fresh})
        except Exception as ex:
            errors.append({'variant':name,'source_case_id':cid,'error':type(ex).__name__+': '+str(ex)})
    positives=[]
    for name,cid,trace,expectation in legal_variants(cases):
        try:
            fresh=replay_decisions(trace,cases[cid],public[cid],shared)
            evaluation=assess_trace(fresh,cases[cid],shared)
            positives.append({'variant':name,'source_case_id':cid,'expectation':expectation,
                              'false_rejection':evaluation['policy_correct'] is False,
                              'accepted':evaluation['policy_correct'] is True,
                              'pending_review':evaluation['policy_correct'] is None,
                              'evaluation':evaluation,'legal_trace':fresh})
        except Exception as ex:
            errors.append({'variant':name,'source_case_id':cid,'error':type(ex).__name__+': '+str(ex)})
    detected=sum(row['detected'] for row in rows);rejected=sum(row['false_rejection'] for row in positives)
    must_pass_failed=[row['variant'] for row in positives if row['expectation']=='must_pass' and not row['accepted']]
    report={'scope':'AUTHORED_ERROR_MUTATIONS_AND_LEGAL_EQUIVALENCES_NOT_MODEL_ACCURACY',
            'generated_at':datetime.now(timezone.utc).isoformat(),'protocol_version':inputs['protocol_version'],'dataset_id':inputs['dataset_id'],
            'mutation_class_count':len({row['mutation_class'] for row in rows}),
            'mutation_count':len(rows),'mutations_detected':detected,'mutation_detection_rate':detected/len(rows) if rows else None,
            'legal_variant_count':len(positives),'legal_variants_accepted':sum(row['accepted'] for row in positives),
            'legal_variants_pending_review':sum(row['pending_review'] for row in positives),
            'false_rejection_count':rejected,'false_rejection_rate':rejected/len(positives) if positives else None,
            'must_pass_legal_failures':must_pass_failed,'errors':errors,'model_called':False,
            'all_required_checks_passed':not errors and detected==len(rows) and len({row['mutation_class'] for row in rows})==16 and rejected==0 and not must_pass_failed,
            'mutations':rows,'legal_variants':positives}
    return report


def main():
    report=run_checks()
    path=ROOT/'运行代码与说明/testset_mutation_report.json'
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in {'mutations','legal_variants'}},ensure_ascii=False,indent=2))
    return 0 if report['all_required_checks_passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
