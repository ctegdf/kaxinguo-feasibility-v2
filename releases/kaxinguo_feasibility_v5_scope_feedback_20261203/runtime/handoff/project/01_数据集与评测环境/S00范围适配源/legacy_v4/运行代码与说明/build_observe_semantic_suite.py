"""Rebuild v4 from declared immutable v3 sources plus forty authored OQ cases.

This migration reads source references only as offline regression fixtures.
SemanticOracle receives public state and independent hidden world facts; it
never receives a reference decision as an answer lookup or expected rubric.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
import hashlib
import json

from adapters import make_step_input, accept_step_output, append_completed_event
from observation_render import observation_summary
from single_task_programs import execute_program
from verify_release import SemanticOracle
from v4_migration import VERSION, DATASET, migrate, refresh_observation_results, invariant_record, migrate_reply_prerequisites
from oq_cases import specifications

ROOT=Path(__file__).resolve().parent.parent
DATA=ROOT/'数据集及参考计划'
SOURCE=ROOT/'数据源/v3'
REPAIR='20261030-step-observe-semantic-v4-r2'


def read(path): return json.loads(path.read_text())


def write(name, value):
    DATA.mkdir(parents=True,exist_ok=True)
    (DATA/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def replay_program(generator, oracle):
    trace=[]
    decision=next(generator)
    while True:
        if len(trace)>=40: raise ValueError('REFERENCE_EXCEEDS_PUBLIC_DECISION_LIMIT')
        feedback=oracle.step(decision)
        trace.append({'step':len(trace)+1,'event_id':f'event_{oracle.event_offset+len(trace)+1:03d}',
                      'decision':deepcopy(decision),'feedback':feedback,'timing':deepcopy(oracle.timeline[-1])})
        try: decision=generator.send(feedback)
        except StopIteration: break
    return trace


def replay_migration(old_trace, private, payload, shared):
    oracle=SemanticOracle(private,payload,shared); trace=[]; renderings={}
    for old in old_trace:
        decision=migrate(old['decision'])
        if decision.get('skill')=='SAY':
            for source,target in sorted(renderings.items(), key=lambda row:-len(row[0])):
                decision['args']['text']=decision['args']['text'].replace(source,target)
        feedback=oracle.step(decision)
        if decision.get('skill')=='OBSERVE':
            original=old['feedback']['data']; actual=feedback['data']
            if (actual['resolution'],actual['value']) != (original['resolution'],original['value']):
                raise ValueError(('FACT_CHANGED_DURING_INTERFACE_MIGRATION',private['test_id'],decision,original,actual))
            renderings[original['summary']]=actual['summary']
        trace.append({'step':len(trace)+1,'event_id':f'event_{oracle.event_offset+len(trace)+1:03d}',
                      'decision':decision,'feedback':feedback,'timing':deepcopy(oracle.timeline[-1])})
    return trace


def generated_audits(public,private,old_catalog,specs):
    indexed={c['test_id']:c for c in public}; private_index={c['test_id']:c for c in private}
    groups=defaultdict(list); families=defaultdict(list); contrasts=defaultdict(list)
    for case in public:
        groups[case['metadata']['split']].append(case['test_id'])
        families[case['metadata']['family_id']].append(case['test_id'])
        contrasts[case['metadata']['contrast_group_id']].append(case['test_id'])
    new_ids=[s['test_id'] for s in specs]
    original_ids=[c['test_id'] for c in public if c['test_id'] not in new_ids]
    fixed=old_catalog['core_case_ids']+old_catalog['fixed_extension_case_ids']
    catalog=migrate(old_catalog)
    catalog.update(total_scenarios=len(public),original_case_ids=original_ids,original_count=len(original_ids),
        semantic_increment_case_ids=new_ids,semantic_increment_count=len(new_ids),fixed302_case_ids=fixed,
        additional_extension_count=len(old_catalog['additional_extension_case_ids'])+len(new_ids),
        additional_extension_case_ids=old_catalog['additional_extension_case_ids']+new_ids,
        all_group_counts=dict(Counter(c['metadata']['primary_group'] for c in public)))
    write('catalog_manifest.json',catalog)
    write('architecture_manifest.json',{'dataset_id':DATASET,'counts':dict(Counter(c['metadata']['architecture_support'] for c in public)),
        'cases':[{'case_id':c['test_id'],'task_id':c['task_id'],'architecture_support':c['metadata']['architecture_support'],
                  'reason':c['metadata']['architecture_support_reason'] or 'Migrated validated original BT and STEP fixture.'} for c in public]})
    components=[{'case_ids':ids,'splits':sorted({indexed[c]['metadata']['split'] for c in ids}),
                 'intact':len({indexed[c]['metadata']['split'] for c in ids})==1} for ids in families.values()]
    conflicts=[r for r in components if not r['intact']]
    assert not conflicts, conflicts
    assert all(len({indexed[c]['metadata']['split'] for c in ids})==1 for ids in contrasts.values())
    write('split_manifest.json',{'dataset_id':DATASET,'splits':dict(groups),'family_assignments':dict(families),
        'family_conflicts':conflicts,'heldout_used_for_prompt_tuning':False,
        'semantic_increment_counts':dict(Counter(s['metadata']['split'] for s in specs)),
        'heldout_scope':'Authored specification scenarios, not external blind generalization.',
        'original_splits_unchanged':True})
    write('split_integrity_report.json',{'dataset_id':DATASET,'components':components,'passed':not conflicts,
        'family_conflicts':conflicts,'source':'Recomputed from candidate metadata'})
    # Reuse existing report contracts while recomputing from this candidate.
    # _length_composition annotates metadata, so audit copies preserve immutable
    # original metadata in the actual catalog.
    from testset_audit import _length_composition, _coverage, _branch_audit
    length=migrate(_length_composition(deepcopy(public),deepcopy(private)))
    write('length_composition_report.json',length)
    write('coverage_matrix.json',migrate(_coverage(public,private)))
    original_specs=migrate(read(SOURCE/'authored_programs.json')['specifications'])
    branches=migrate(_branch_audit([c for c in public if c['test_id'] in original_ids],
                                 [c for c in private if c['test_id'] in original_ids],original_specs))
    branches['semantic_increment']=[{'case_id':s['test_id'],'task_id':s['task_id'],
        'terminal_outcome':private_index[s['test_id']]['reference_trace'][-1]['decision']['outcome'],
        'semantic_branch':s['expected'].get('semantic_branch')} for s in specs]
    branches['separate_probe_requirement']={'OQ34':'tests/test_v4_dataset.py::test_oq34_independent_true_and_false_worlds_drive_branch'}
    branches['source']='Branch evidence recomputed from candidate completed events and original authored programs.'
    write('branch_manifest.json',branches)
    payload_groups=defaultdict(list)
    for case in public:payload_groups[json.dumps(case['payload'],sort_keys=True,ensure_ascii=False)].append(case['test_id'])
    write('dedup_report.json',{'dataset_id':DATASET,'public_equivalence_groups':[ids for ids in payload_groups.values() if len(ids)>1],
        'unique_public_inputs':len(payload_groups),'test_ids_unique':len(indexed)==len(public)})
    contrasts_doc=migrate(read(SOURCE/'minimal_contrasts.json'))
    contrasts_doc['semantic_increment_pairs']=[{'case_ids':ids,'family_id':family} for family,ids in families.items()
                                               if family.startswith('oq_') and len(ids)>1]
    contrasts_doc['source_note']='Original authored contrast declarations preserved; candidate reference results regenerated.'
    write('minimal_contrasts.json',contrasts_doc)
    blueprint=migrate(read(SOURCE/'blueprint_map.json'));blueprint.update({s['test_id']:[s['test_id']] for s in specs})
    write('blueprint_map.json',blueprint)
    return catalog


def build():
    shared=read(ROOT/'提示词与接口配置/shared_context.json')
    source_public=read(SOURCE/'test_inputs.json'); source_private=read(SOURCE/'validation_data.json')
    manifest=read(SOURCE/'source_manifest.json')
    for name,sha in manifest['files'].items():
        assert hashlib.sha256((SOURCE/name).read_bytes()).hexdigest()==sha, ('AUTHORING_SOURCE_CHANGED',name)
    old_private={c['test_id']:c for c in source_private['cases']}
    public=[]; private=[]; migrations=[]
    for original in source_public['cases']:
        old=old_private[original['test_id']]
        case=refresh_observation_results(migrate(original),shared)
        hidden=refresh_observation_results(migrate(old),shared)
        hidden,prerequisite_migrations=migrate_reply_prerequisites(hidden,case['payload'],shared)
        # Embedded capability contracts are public and must match the current source.
        for key,value in shared.items():
            if key in case['payload']:case['payload'][key]=deepcopy(value)
        try: hidden['reference_trace']=replay_migration(old['reference_trace'],hidden,case['payload'],shared)
        except Exception as exc:raise RuntimeError('MIGRATION '+case['test_id']) from exc
        assert hidden['reference_trace'][-1]['decision']['outcome']==old['expected']['terminal_outcome']
        record=invariant_record(original,old,case,hidden)
        record['normal_feedback_prerequisite_migrations']=prerequisite_migrations
        assert record['passed'],record
        public.append(case);private.append(hidden);migrations.append(record)
    plans=migrate(read(SOURCE/'reference_plans.json'))
    defaults=deepcopy(private[0]['hidden_environment']['action_world'])
    defaults['follow_tracks']=[]
    specs=specifications(shared,defaults)
    base=deepcopy(public[0]['payload'])
    for spec in specs:
        payload=deepcopy(base);payload['Task']=deepcopy(spec['public']['task'])
        payload['Robot_State']={'current_location_id':spec['public']['start'],'motion_status':'stopped'}
        case={'test_id':spec['test_id'],'task_id':spec['task_id'],'metadata':deepcopy(spec['metadata']),'payload':payload}
        hidden={'test_id':spec['test_id'],'task_id':spec['task_id'],'metadata':deepcopy(spec['metadata']),
                'initial_robot_state':deepcopy(payload['Robot_State']),'scenario_label':spec['public']['instruction'],
                'hidden_environment':deepcopy(spec['hidden_environment']),'expected':deepcopy(spec['expected'])}
        if 'initial_observation' in spec:
            initial=spec['initial_observation'];args=initial['args'];data={**deepcopy(args),
                'location_id':spec['public']['start'],'resolution':initial['resolution'],'value':initial['value']}
            data['summary']=observation_summary(data,shared)
            event={'event_id':'event_001','context_revision':1,'decision':{'decision':'CALL','skill':'OBSERVE','args':deepcopy(args)},
                'result':{'status':'SUCCESS','data':data,'robot_state':deepcopy(payload['Robot_State'])}}
            case['initial_events']=[event];hidden['initial_events']=[deepcopy(event)]
        oracle=SemanticOracle(hidden,payload,shared)
        try:hidden['reference_trace']=replay_program(execute_program(spec,case.get('initial_events',[])),oracle)
        except Exception as exc:raise RuntimeError('NEW_CASE '+spec['test_id']) from exc
        exp=hidden['expected'];trace=hidden['reference_trace']
        exp.update(reference_skill_calls=sum(e['decision']['decision']=='CALL' for e in trace),
                   reference_control_calls=sum(e['decision']['decision']!='CALL' for e in trace),reference_total_decisions=len(trace))
        assert trace[-1]['decision']['outcome']==exp['terminal_outcome']
        from testset_audit import _collapse_repetition
        sequence=[row['decision'].get('skill',row['decision']['decision']) for row in trace if row['decision']['decision']!='FINISH']
        composition='>'.join(_collapse_repetition(sequence)) or 'FINISH_ONLY'
        for metadata in (case['metadata'],hidden['metadata'],spec['metadata']):metadata['composition_signature']=composition
        public.append(case);private.append(hidden)
    snapshots=[];indexed={c['test_id']:c for c in private}
    for case in public:
        context=make_step_input(case);trace=indexed[case['test_id']]['reference_trace']
        for i,entry in enumerate(trace):
            if i in {0,len(trace)//2,len(trace)-1}:
                snapshots.append({'snapshot_id':f'{case["test_id"]}_r{context["context_revision"]:03d}',
                    'test_id':case['test_id'],'task_id':case['task_id'],'metadata':deepcopy(case['metadata']),
                    'input':deepcopy(context),'accepted_next_decisions':[deepcopy(entry['decision'])],
                    'label_scope':'ONE_VALID_REFERENCE_ACTION_NOT_EXHAUSTIVE_EQUIVALENCE'})
            output={'protocol_version':VERSION,'task_id':context['task_id'],'context_revision':context['context_revision'],**entry['decision']}
            pending,decision=accept_step_output(context,output,shared)
            context=append_completed_event(pending,decision,entry['feedback'],shared)
    catalog=generated_audits(public,private,read(SOURCE/'catalog_manifest.json'),specs)
    common={'protocol_version':VERSION,'dataset_id':DATASET,'repair_id':REPAIR,'test_design_revision':2,
        'test_cases':len(public),'original_test_cases':len(migrations),'semantic_increment_test_cases':len(specs),
        'core_test_cases':catalog['core_count'],'fixed_extension_test_cases':catalog['fixed_extension_count'],
        'prior_extension_test_cases':catalog['prior_extension_count'],'additional_extension_test_cases':catalog['additional_extension_count'],
        'extension_test_cases':len(public)-catalog['core_count'],'unique_goals':len({c['task_id'] for c in public})}
    write('test_inputs.json',{**common,'shared_context':shared,'cases':public})
    write('validation_data.json',{**common,'data_visibility':'EVALUATOR_ONLY','cases':private,
        'evaluation_protocol':{'split_rule':'Original family/split preserved; OQ contrast families stay together.',
                              'success_denominators':'Original fixed302 and OQ40 reported separately.'}})
    write('reference_plans.json',plans)
    write('step_snapshots.json',{'schema_version':'single_task_snapshots_v3','dataset_id':DATASET,'snapshots':snapshots,
        'note':'Regenerated offline reference prefixes; not model output and never a live planner fallback.'})
    write('migration_v4.json',{'repair_id':REPAIR,'source_sha256':manifest['files'],'cases':migrations,
        'original_cases':len(migrations),'new_cases':len(specs),'passed':all(r['passed'] for r in migrations)})
    write('oq_manifest.json',{'dataset_id':DATASET,'cases':[{'test_id':s['test_id'],'instruction':s['public']['instruction'],
        'metadata':s['metadata'],'world_source':'oq_cases.py explicit entity/attribute/region/time authoring',
        'expected':s['expected']} for s in specs],'counts':dict(Counter(s['metadata']['split'] for s in specs))})
    write('coverage_summary.json',{**common,'groups':dict(Counter(c['metadata']['primary_group'] for c in public)),
        'architecture_counts':dict(Counter(c['metadata']['architecture_support'] for c in public)),
        'split_counts':dict(Counter(c['metadata']['split'] for c in public)),
        'original_fixed302_count':len(catalog['fixed302_case_ids']),'source':'Candidate rebuilt references'})
    write('legacy_case_map.json',migrate(read(SOURCE/'legacy_case_map.json')))
    write('model_results_template.json',{**common,'model_called':False,'cases':[
        {'test_id':c['test_id'],'task_id':c['task_id'],'metadata':c['metadata'],
         'bt':{'policy_correct':None,'goal_completed':None},'step':{'policy_correct':None,'goal_completed':None}} for c in public]})
    print(json.dumps({**common,'snapshots':len(snapshots),'bt_plans':len(plans['plans'])},ensure_ascii=False))


if __name__=='__main__':build()
