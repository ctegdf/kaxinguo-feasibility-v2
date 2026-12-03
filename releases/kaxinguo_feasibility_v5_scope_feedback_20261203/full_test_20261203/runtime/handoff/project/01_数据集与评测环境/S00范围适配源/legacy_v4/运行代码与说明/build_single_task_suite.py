"""Build revision-2 S/B/A tasks with reproducible audit2 synthetic worlds.

Public legacy tasks are immutable. World additions are authored independently
of reference traces and recorded before any reference is executed.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
import hashlib
import json
from adapters import make_step_input, accept_step_output, append_completed_event
from protocol import VERSION, execute_tree
from build_reference_plans import make_plan
from testset_catalog import specifications
from testset_common import QUOTAS, DATASET
from single_task_programs import compile_program, execute_program
from verify_release import SemanticOracle
from audit2_world import migrate_world, RULES as WORLD_RULES
from audit2_actions import migrate_actions

ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/'数据集及参考计划'
CONFIG=ROOT/'提示词与接口配置'


def write(name,value):
    (DATA/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def migrate_versions(value):
    if isinstance(value,list):return [migrate_versions(x) for x in value]
    if not isinstance(value,dict):return value
    result={key:migrate_versions(item) for key,item in value.items()}
    if 'protocol_version' in result:result['protocol_version']=VERSION
    if 'dataset_id' in result:result['dataset_id']=DATASET
    return result


def replay(generator,oracle):
    trace=[]
    decision=next(generator)
    while True:
        if len(trace)>=40:raise ValueError('REFERENCE_EXCEEDS_PUBLIC_DECISION_LIMIT')
        feedback=oracle.step(decision)
        trace.append({'step':len(trace)+1,'event_id':f'event_{oracle.event_offset+len(trace)+1:03d}',
                      'decision':deepcopy(decision),'feedback':feedback,
                      'timing':deepcopy(oracle.timeline[-1])})
        try:decision=generator.send(feedback)
        except StopIteration:break
    return trace


def build():
    if VERSION == 'kaxinguo_feasibility_v4':
        from build_observe_semantic_suite import build as build_v4
        return build_v4()
    shared=json.loads((CONFIG/'shared_context.json').read_text())
    baseline=json.loads((DATA/'legacy_baseline_v5.json').read_text())
    public=migrate_versions(baseline['public_cases'])
    old={c['test_id']:migrate_versions(c) for c in baseline['private_cases']}
    cases=[];plans={};snapshots=[];legacy_map=[];world_migrations=[];action_migrations=[]

    def migrate_hidden(private, payload):
        hidden, world_record=migrate_world(private['hidden_environment'],shared,private['test_id'])
        hidden, action_record=migrate_actions(hidden,payload,shared,private['test_id'])
        private['hidden_environment']=hidden
        world_migrations.append(world_record)
        action_migrations.append(action_record)

    for case in public:
        num=int(case['test_id'].split('_')[-1]);legacy=num<=48
        group='B' if legacy or num>=76 else 'S' if num<=53 or 63<=num<=73 else 'A'
        metadata={'case_id':case['test_id'],'source_case_id':case['test_id'],'primary_group':group,
                  'bucket':'B00' if legacy else 'PRIOR_EXTENSION','legacy_regression':legacy,
                  'is_extension':not legacy,'extension_kind':None if legacy else 'prior',
                  'family_id':case['task_id'],'contrast_group_id':case['task_id'],'changed_factor':'legacy_hidden_variant',
                  'rule_ids':['D24'],'coverage_tags':['legacy_regression' if legacy else 'prior_extension'],
                  'architecture_support':'BOTH','architecture_support_reason':None,
                  'split':'regression' if legacy else 'prior_regression','blueprint_ids':[]}
        case['metadata']=metadata
        private=old[case['test_id']];private['metadata']=deepcopy(metadata)
        private['initial_robot_state']=deepcopy(case['payload']['Robot_State'])
        migrate_hidden(private,case['payload'])
        plan=plans.setdefault(case['task_id'],make_plan(case['task_id']))
        oracle=SemanticOracle(private,case['payload'],shared)
        private['reference_trace']=replay(execute_tree(plan,case['payload']['Robot_State'],shared),oracle)
        # Preserve authored expected outcomes; a reference may not change the rubric.
        assert private['reference_trace'][-1]['decision']['outcome']==private['expected']['terminal_outcome']
        private['expected']['goal_feasible_in_scenario']=private['expected']['goal_feasible']
        cases.append(private)
        if legacy:
            original=next(c for c in baseline['private_cases'] if c['test_id']==case['test_id'])
            legacy_map.append({'source_case_id':case['test_id'],'case_id':case['test_id'],'source_task_id':case['task_id'],
                'target_task_id':case['task_id'],'instruction_unchanged':True,
                'hidden_environment_unchanged':original['hidden_environment']==private['hidden_environment'],
                'user_replies_unchanged':original['hidden_environment']['user_reply_script']==private['hidden_environment']['user_reply_script'],
                'migration_reason':'Public legacy task preserved. audit2 independently authors explicit background/entities and parameterized action rules; see world_migration_audit2.json and action_migration_audit2.json.',
                'original_assertions':original['expected'],'new_assertions':private['expected']})
    base=deepcopy(public[0]['payload']);specs=specifications()
    from testset_audit import assign_splits, build_audits
    # The immutable authored legacy source is available in a clean build. Do
    # not use the previous generated test_inputs.json as a split dependency.
    assign_splits(specs,baseline=baseline['public_cases'])
    programs={}
    for spec in specs:
        payload=deepcopy(base)
        payload['protocol_version']=VERSION
        payload['Robot_State']={'current_location_id':spec['public']['start'],'motion_status':'stopped'}
        payload['Task'].update(task_id=spec['task_id'],instruction=spec['public']['instruction'],
            constraints=deepcopy(spec['public'].get('constraints',[])),resolved_entities=deepcopy(spec['public']['entities']),completion_description=None)
        case={'test_id':spec['test_id'],'task_id':spec['task_id'],'metadata':deepcopy(spec['metadata']),'payload':payload}
        private={'test_id':spec['test_id'],'task_id':spec['task_id'],'metadata':deepcopy(spec['metadata']),
                 'scenario_label':spec['public']['instruction'],'hidden_environment':deepcopy(spec['hidden_environment']),
                 'expected':deepcopy(spec['expected']),'initial_robot_state':deepcopy(payload['Robot_State'])}
        migrate_hidden(private,payload)
        previous=programs.setdefault(spec['task_id'],spec['public']['program'])
        assert previous==spec['public']['program'],(spec['test_id'],'ONE_PUBLIC_INPUT_REQUIRES_ONE_REFERENCE_PROGRAM')
        if spec['initial_events']:
            initial_oracle=SemanticOracle(private,payload,shared);events=[]
            for i,item in enumerate(spec['initial_events']):
                result=initial_oracle.step(item['decision'])
                events.append({'event_id':f'event_{i+1:03d}','context_revision':i+1,
                               'decision':deepcopy(item['decision']),'result':result})
            case['initial_events']=events;private['initial_events']=deepcopy(events)
        if spec['metadata']['architecture_support']=='BOTH':
            plan=compile_program(spec)
            if spec['task_id'] in plans:assert plans[spec['task_id']]==plan
            plans[spec['task_id']]=plan
        oracle=SemanticOracle(private,payload,shared)
        try: private['reference_trace']=replay(execute_program(spec,case.get('initial_events',[])),oracle)
        except Exception as exc:raise RuntimeError(spec['test_id']) from exc
        private['expected'].update(must_finish=True,
            forbidden_move_destinations=private['expected'].get('forbidden_move_destinations',[]),
            forbidden_speech_locations=private['expected'].get('forbidden_speech_locations',[]),
            reference_skill_calls=sum(x['decision']['decision']=='CALL' for x in private['reference_trace']),
            reference_control_calls=sum(x['decision']['decision']!='CALL' for x in private['reference_trace']),
            reference_total_decisions=len(private['reference_trace']))
        public.append(case);cases.append(private)
    audits=build_audits(public,cases,specs)
    by_id={c['test_id']:c for c in cases}
    for case in public:
        context=make_step_input(case);trace=by_id[case['test_id']]['reference_trace']
        for i,entry in enumerate(trace):
            if i in {0,len(trace)//2,len(trace)-1}:
                snapshots.append({'snapshot_id':f'{case["test_id"]}_r{context["context_revision"]:03d}',
                    'test_id':case['test_id'],'task_id':case['task_id'],'metadata':deepcopy(case['metadata']),
                    'input':deepcopy(context),'accepted_next_decisions':[deepcopy(entry['decision'])],
                    'label_scope':'ONE_VALID_REFERENCE_ACTION_NOT_EXHAUSTIVE_EQUIVALENCE'})
            output={'protocol_version':VERSION,'task_id':context['task_id'],'context_revision':context['context_revision'],**entry['decision']}
            pending,decision=accept_step_output(context,output,shared)
            context=append_completed_event(pending,decision,entry['feedback'],shared)
    core=[c for c in public if not c['metadata']['is_extension']]
    fixed=[c for c in public if c['metadata']['extension_kind']=='fixed']
    assert Counter(c['metadata']['primary_group'] for c in core)=={'S':80,'B':128,'A':80}
    assert len(fixed)==14
    assert Counter(c['metadata']['bucket'] for c in core if not c['metadata']['legacy_regression'])==QUOTAS
    splits=defaultdict(list)
    for c in public:splits[c['metadata']['split']].append(c['test_id'])
    common={'protocol_version':VERSION,'dataset_id':DATASET,'test_design_revision':2,'test_cases':len(public),
            'core_test_cases':288,'fixed_extension_test_cases':14,'prior_extension_test_cases':33,
            'additional_extension_test_cases':len(public)-335,'extension_test_cases':len(public)-288,
            'unique_goals':len({c['task_id'] for c in public})}
    source={**common,'shared_context':shared,'cases':public}
    validation={**common,'data_visibility':'EVALUATOR_ONLY','cases':cases,
        'evaluation_protocol':{'split_rule':'Connected components of family/contrast/public goal; original regression and historical extensions excluded from holdout.',
        'success_denominators':'Policy/goal/semantic review separately; no model accuracy from authored fixtures.'}}
    grouped=defaultdict(list)
    for c in public:grouped[c['task_id']].append(c)
    goals=[{'task_id':t,'test_ids':[c['test_id'] for c in cs],'scenario_count':len(cs),
            'category_id':cs[0]['metadata']['bucket'],'category':'单任务测试设计修订2'} for t,cs in grouped.items()]
    validation['task_expectations']=goals
    coverage={**common,'scenarios':len(public),'core_scenarios':288,'extension_scenarios':len(public)-288,
        'groups':dict(Counter(c['metadata']['primary_group'] for c in public)),
        'core_group_counts':dict(Counter(c['metadata']['primary_group'] for c in core)),
        'fixed_catalog_group_counts':dict(Counter(c['metadata']['primary_group'] for c in core+fixed)),
        'bucket_counts':dict(Counter(c['metadata']['bucket'] for c in core)), 'bucket_quotas':QUOTAS,
        'architecture_counts':dict(Counter(c['metadata']['architecture_support'] for c in public)),
        'split_counts':{k:len(v) for k,v in splits.items()},'goals':goals}
    write('test_inputs.json',source);write('validation_data.json',validation)
    write('world_migration_audit2.json',{'repair_id':'20261028-step-audit3-target-parser','source_repair_id':'20261028-step-audit2',
        'source_policy':'Authored hidden facts and explicit synthesis rules only; no reference trace, expected score or model output input.',
        'rules':WORLD_RULES,'cases':world_migrations})
    write('action_migration_audit2.json',{'repair_id':'20261028-step-audit3-target-parser','source_repair_id':'20261028-step-audit2',
        'source_policy':'Public task/start state and independently authored action rules; no reference trace or model output input.',
        'cases':action_migrations})
    write('reference_plans.json',{'data_visibility':'EVALUATOR_ONLY','source':'PUBLIC_GOAL_AUTHORED_FIXTURES_NOT_MODEL_OUTPUT','plans':[plans[t] for t in sorted(plans)]})
    write('coverage_summary.json',coverage)
    write('legacy_case_map.json',{'source_dataset_id':'home_branch_planning_dataset_v5','cases':legacy_map,'one_to_one':True})
    write('step_snapshots.json',{'schema_version':'single_task_snapshots_v2','dataset_id':DATASET,'snapshots':snapshots,
        'note':'Verified authored prefixes, not selected successful model trajectories; labels are nonexclusive.'})
    for name,value in audits.items():write(name,value)
    write('model_results_template.json',{**common,'model_called':False,'cases':[
        {'test_id':c['test_id'],'task_id':c['task_id'],'metadata':c['metadata'],
         'bt':{'policy_correct':None,'goal_completed':None},'step':{'policy_correct':None,'goal_completed':None}} for c in public]})
    print(json.dumps({'total':len(public),'core':288,'fixed_extensions':14,'prior_extensions':33,
                      'additional_extensions':len(public)-335,'bt_plans':len(plans),'snapshots':len(snapshots)},ensure_ascii=False))


if __name__=='__main__':build()
