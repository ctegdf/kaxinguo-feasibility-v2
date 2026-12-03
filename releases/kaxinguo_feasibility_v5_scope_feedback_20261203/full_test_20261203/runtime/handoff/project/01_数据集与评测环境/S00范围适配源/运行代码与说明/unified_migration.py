"""Deterministic v4→v5 wire migration and legacy/UO catalog generation.

Reference actions retain their questions; no private answer is used to choose
query wording. The original v4 data remain as a private compatibility source.
"""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import re
import sys
from unified_cases import (ROOT, PROTOCOL, DATASET, PROFILE, build_cases, public_case,
                           write_source, world, observe, move, say, finish, fact,
                           KITCHEN, LIVING, VW, complete_world)

LEGACY_PROFILE='legacy_observation_v3'
TYPE_MAP={'ENTITY_DESCRIPTION_LIST':'LIST','STRING_LIST':'LIST'}


def query_type(query):
    if not isinstance(query,dict) or 'answer_type' not in query:return deepcopy(query)
    return {**deepcopy(query),'answer_type':TYPE_MAP.get(query['answer_type'],query['answer_type'])}


def migrate_args(old):
    if 'target' not in old:return deepcopy(old)
    target=old['target']; q=query_type(old['query'])
    result={'scope':deepcopy(old['scope']),'query':q}
    if set(target)=={'ref'} and isinstance(target['ref'],dict) and 'node_id' in target['ref']:
        expression=deepcopy(target); path=expression['ref']['path']
        expression['ref']['path']=['subjects' if p=='target' else p for p in path]
        result['subjects']=expression
    else:
        result['subjects']=[{'name':'subject','ref':deepcopy(target['ref']),
            'binding':'UNIQUE' if target.get('selection')=='SINGLE' else 'SET'}]
    return result


def reverse_args(args):
    """Explicit internal six-domain adapter; never accepted as v5 wire input."""
    subjects=args.get('subjects',[])
    if not subjects:raise ValueError('LEGACY_BRIDGE_REQUIRES_PARSED_SUBJECT')
    if len(subjects)!=1:raise ValueError('LEGACY_BRIDGE_MULTISUBJECT_UNSUPPORTED')
    q=deepcopy(args['query']); answer=q['answer_type']
    if answer=='LIST':
        q['answer_type']='STRING_LIST' if re.search('种类|类别',q['question']) else 'ENTITY_DESCRIPTION_LIST'
    target=subjects[0]
    selection='SINGLE' if target['binding']=='UNIQUE' else 'ANY_MATCH' if answer=='BOOLEAN' else 'ALL_MATCHES'
    return {'target':{'ref':target['ref'],'selection':selection},'scope':deepcopy(args['scope']),'query':q}


def complete_public_query(value):
    """Bind an ASK query using only its explicitly returned target, never world."""
    query=query_type(value['query']);target=value.get('target',{})
    if not isinstance(query,dict) or 'question' not in query:return query
    q=query['question'];ref=target.get('ref')
    q=re.sub(r'[，,](?:每次|最后|统一|一起).*?(?:告诉我|汇报|播报)[。？?]*$','',q)
    if q.strip('。？?')=='人数':q='有几个人？'
    if isinstance(ref,str):
        if '指定对象' in q:q=q.replace('指定对象',ref)
        if re.match(r'^(?:现在|正在)?(?:在)?(?:做什么|干什么|忙什么|的外观)',q):q=ref+q
    query['question']=q
    return query


def migrate_partial(value):
    result=deepcopy(value)
    if 'target' in result:
        target=result.pop('target')
        result['subjects']=[{'name':'subject','ref':deepcopy(target['ref']),
                            'binding':'UNIQUE' if target.get('selection')=='SINGLE' else 'SET'}]
    if 'query' in result:result['query']=complete_public_query(value)
    return result


def migrate_reply_spec(spec):
    result=deepcopy(spec)
    if spec.get('kind')=='OBSERVE_PARAMS':
        requested=spec['requested_fields']
        result['requested_fields']=['subjects' if f=='target' else f for f in requested if not (f=='target' and 'query' in requested)]
        result['known_values']=migrate_partial(spec['known_values'])
    return result


def migrate_data(data, sampled_at_seconds=0):
    if 'target' not in data or 'resolution' not in data:return migrate_value(data)
    args=migrate_args(data); old_type=data['query']['answer_type']; old_resolution=data['resolution']
    value=deepcopy(data.get('value'))
    status={'RESOLVED':'ANSWERED','NOT_FOUND':'REFERENT_NOT_FOUND','AMBIGUOUS':'AMBIGUOUS_REFERENT'}[old_resolution]
    answer={'type':args['query']['answer_type'],'value':value}
    if answer['type']=='LIST':answer['item_type']='RECORD' if old_type=='ENTITY_DESCRIPTION_LIST' else 'TEXT'
    matches=[]
    historical_binding_known=True
    if isinstance(value,list) and old_type=='ENTITY_DESCRIPTION_LIST':matches=[v['target_ref'] for v in value]
    elif old_type=='NUMBER' and type(value) is int:
        matches=[f'第{i+1}位可见的人' for i in range(value)]
    elif old_type=='STRING_LIST' and value or old_resolution=='AMBIGUOUS':
        historical_binding_known=False
    elif old_type=='BOOLEAN' and value is True and data['target']['selection']!='SINGLE':
        historical_binding_known=False
    # Old count/Boolean results often omit per-object names; never invent them.
    # For a resolved UNIQUE result the original public request itself denotes
    # the resolved subject; for a SET use only actually returned names.
    elif old_resolution=='RESOLVED' and data['target']['selection']=='SINGLE':matches=[data['target']['ref']]
    binding={'name':'subject','ref':data['target']['ref'],
             'binding':'UNIQUE' if data['target']['selection']=='SINGLE' else 'SET',
             'origin':'EXPLICIT','match_status':'AMBIGUOUS' if old_resolution=='AMBIGUOUS' else 'RESOLVED' if matches else 'EMPTY',
             'matches':matches}
    return {'scope':args['scope'],'query':args['query'],'subjects':args['subjects'],
            'answer_status':status,'answer':answer,'bindings':[binding] if historical_binding_known else [],
            'location_id':data['location_id'],'sampled_at_seconds':sampled_at_seconds,
            'summary':data['summary']}


def migrate_value(value):
    if isinstance(value,list):return [migrate_value(x) for x in value]
    if not isinstance(value,dict):
        return PROTOCOL if value=='kaxinguo_feasibility_v4' else DATASET if value=='home_branch_planning_dataset_v7' else value
    if {'target','scope','query'} <= set(value) and 'resolution' not in value:
        base={k:migrate_value(v) for k,v in value.items() if k not in {'target','scope','query'}}
        return {**base,**migrate_args(value)}
    if {'target','resolution','query'} <= set(value):return migrate_data(value,value.get('sampled_at_seconds',0))
    if value.get('kind')=='OBSERVE_PARAMS' and 'requested_fields' in value:return migrate_reply_spec(value)
    result={k:migrate_value(v) for k,v in value.items()}
    if value.get('reply_spec',{}).get('kind')=='OBSERVE_PARAMS' and 'value' in value:
        partial=migrate_partial(value['value'])
        requested=result['reply_spec']['requested_fields']
        result['value']={k:v for k,v in partial.items() if k in requested}
    return result


def migrate_trace(trace):
    rows=[]
    for item in trace:
        item=deepcopy(item); decision=item.get('decision',{})
        row=migrate_value(item)
        if decision.get('skill')=='OBSERVE':
            key='feedback' if 'feedback' in item else 'result'
            time=item.get('timing',{}).get('sampled_at_seconds',0) or 0
            row[key]['data']=migrate_data(item[key]['data'],time)
        rows.append(row)
    return rows


def migrate_plan(plan):
    result=migrate_value(plan)
    if 'behavior_tree' not in plan:return result
    nodes={n['id']:n for n in plan['behavior_tree']['nodes']}
    query_only_nodes={n['id'] for n in nodes.values() if n.get('reply_spec',{}).get('kind')=='OBSERVE_PARAMS' and {'target','query'}<=set(n['reply_spec']['requested_fields'])}
    for node in result['behavior_tree']['nodes']:
        if node.get('skill')=='OBSERVE':
            subs=node['args'].get('subjects')
            if isinstance(subs,dict) and subs.get('ref',{}).get('node_id') in query_only_nodes:
                node['args'].pop('subjects')
    def refs(item):
        if isinstance(item,list):return [refs(v) for v in item]
        if not isinstance(item,dict):return item
        if set(item)=={'ref'} and isinstance(item['ref'],dict) and 'node_id' in item['ref']:
            r=deepcopy(item['ref']); source=nodes[r['node_id']];path=r['path']
            if source.get('skill')=='OBSERVE':
                if path[:2]==['data','value']:r['path']=['data','answer','value',*path[2:]]
                elif path==['data','resolution']:r['path']=['data','answer_status']
            elif source.get('reply_spec',{}).get('kind')=='OBSERVE_PARAMS' and path[:3]==['data','value','target']:
                r['path']=['data','value','subjects']+([0,'ref'] if path[3:]==['ref'] else [])
            return {'ref':r}
        out={k:refs(v) for k,v in item.items()}
        if out.get('op')=='EQ':
            for side in ('left','right'):
                if out.get(side) in ('RESOLVED','NOT_FOUND','AMBIGUOUS') if isinstance(out.get(side),str) else False:
                    out[side]={'RESOLVED':'ANSWERED','NOT_FOUND':'REFERENT_NOT_FOUND','AMBIGUOUS':'AMBIGUOUS_REFERENT'}[out[side]]
        return out
    return refs(result)


def follow_terminal_location_policy(instruction, expected, shared=None):
    """Separate a FOLLOW target's locator from an explicit terminal obligation."""
    legacy_path = str(ROOT / 'legacy_v4/运行代码与说明')
    if legacy_path not in sys.path:
        sys.path.insert(0, legacy_path)
    from task_obligations import follow_terminal_location_policy as derive_policy
    if shared is None:
        shared = json.loads((ROOT / 'legacy_v4/提示词与接口配置/shared_context.json').read_text())
    return derive_policy(instruction, expected, shared)


def expected_for_scoring(instruction, expected, shared=None):
    """Return a scoring copy with only unsupported locator-derived endpoints removed."""
    result = deepcopy(expected)
    policy = follow_terminal_location_policy(instruction, result, shared)
    if not policy['required']:
        result.pop('terminal_location_id', None)
    elif policy['explicit_destination_id']:
        result['terminal_location_id'] = policy['explicit_destination_id']
    return result, policy


def old_world_to_unified(hidden):
    """Copy independent entity facts, preserving explicit closed world claims."""
    views={}
    def convert_scene(scene):
        regions={r['region_id']:r.get('role') for r in scene.get('regions',[])}
        entities=[]
        for old in scene.get('entities',[]):
            attrs=deepcopy(old.get('attributes',{}))
            if 'age_group' in attrs:attrs['age']=attrs.pop('age_group')
            if 'clothing_color' in attrs:attrs['color']=attrs.pop('clothing_color')
            names=old.get('description_refs',{})
            ref=names.get('ACTIVITY_DESCRIPTION') or names.get('APPEARANCE_DESCRIPTION') or (old.get('aliases') or [old['category']])[0]
            entities.append({'id':old['entity_id'],'ref':ref,'aliases':deepcopy(old.get('aliases',[])),
                'category':old['category'],'region':regions.get(old.get('region_id'),'WHOLE_VIEW'),
                'attributes':attrs})
        return {'closed_entities':bool(scene.get('complete_world')),'closed_relations':False,
                'entities':entities,'relations':[],'scene_properties':{},'timeline':[]}
    for view,sc in hidden.get('scenes_by_view',{}).items():views[view]=convert_scene(sc)
    for slice in hidden.get('time_slices',[]):
        time=slice.get('at_seconds',slice.get('time_seconds',0))
        for view,sc in slice.get('scenes_by_view',{}).items():
            if view not in views:views[view]=convert_scene(sc)
            else:
                converted=convert_scene(sc)
                for key in ('timeline','closed_entities','closed_relations'):converted.pop(key,None)
                views[view]['timeline'].append({'at_seconds':time,**converted})
    return {'version':'unified_world_v1','continuation':'HOLD_LAST_STATE','views':views,
            'authorship':'LOSSLESS_COPY_OF_AUDIT2_INDEPENDENT_ENTITIES_NO_EXPECTED_READ'}


legacy_world_to_unified = old_world_to_unified


def migrate_case(oldpublic,oldprivate,oldreference=None):
    task=oldpublic['payload']['Task']; meta=oldpublic['metadata']; traces=oldprivate.get('reference_trace',[])
    reference=[migrate_value(t['decision']) for t in traces]
    legacy_expected, location_policy = expected_for_scoring(task['instruction'], oldprivate['expected'])
    legacy_path = str(ROOT / 'legacy_v4/运行代码与说明')
    if legacy_path not in sys.path: sys.path.insert(0, legacy_path)
    from task_obligations import independent_observation_delivery_policy
    shared=json.loads((ROOT/'提示词与接口配置/shared_context.json').read_text())
    initial=oldpublic['payload']['Robot_State'].get('current_location_id')
    return_to=task.get('resolved_entities',{}).get('return_location_id')
    delivery_policy=independent_observation_delivery_policy(
        task['instruction'], legacy_expected, initial, return_to, shared)
    if delivery_policy.get('applicable'):
        legacy_expected['observation_delivery_policy']=deepcopy(delivery_policy)
        if delivery_policy.get('terminal_location_id'):
            legacy_expected['terminal_location_id']=delivery_policy['terminal_location_id']
            if not delivery_policy.get('silent'):
                legacy_expected['report_location_id']=delivery_policy['delivery_location_id']
            observe_index=next((i for i,item in enumerate(reference)
                                if item.get('skill')=='OBSERVE'),None)
            if observe_index is not None:
                target=(delivery_policy['delivery_location_id'] if not delivery_policy.get('silent')
                        else delivery_policy['return_location_id'])
                following=reference[observe_index+1:]
                already_there=bool(following and following[0].get('skill')=='MOVE_TO'
                                   and following[0].get('args',{}).get('location_id')==target)
                if target and target!=delivery_policy['observation_location_id'] and not already_there:
                    reference.insert(observe_index+1,move(target))
                elif target and target==delivery_policy['observation_location_id'] and already_there:
                    reference.pop(observe_index+1)
    assertions={'legacy_expected':migrate_value(legacy_expected),
                'location_constraint_policy':location_policy,
                'source':'ORIGINAL_TASK_ASSERTIONS_WITH_DERIVED_LOCATION_SEMANTICS'}
    if delivery_policy.get('applicable'):
        assertions['observation_delivery_policy']=delivery_policy
    return {'test_id':oldpublic['test_id'],'task_id':task['task_id'],'instruction':task['instruction'],
        'initial_robot_state':deepcopy(oldpublic['payload']['Robot_State']),
        'resolved_entities':deepcopy(task['resolved_entities']),
        'initial_events':migrate_trace(oldpublic.get('initial_events',[])),
        'profile':LEGACY_PROFILE,'world':old_world_to_unified(oldprivate['hidden_environment']),
        'interaction_scripts':migrate_value(oldprivate['hidden_environment'].get('user_reply_script',[])),
        'action_world':deepcopy(oldprivate['hidden_environment'].get('action_world',{})),
        'assertions':assertions,
        'reference_decisions':reference,'reference_trace_migrated':migrate_trace(traces),
        'family':meta['family_id'],'contrast':meta['contrast_group_id'],'split':meta['split'],
        'main_category':meta['primary_group'],'coverage':{'tags':deepcopy(meta['coverage_tags'])},
        'metadata':deepcopy(meta),'constraints':deepcopy(task['constraints']),
        'completion_description':task['completion_description'],
        'legacy_source':{'public':deepcopy(oldpublic),'private':deepcopy(oldprivate),'reference':deepcopy(oldreference)},
        'migrated_bt_reference':migrate_plan(oldreference) if oldreference else None}


def expanded_case(case):
    result=deepcopy(case); result['profile']=PROFILE
    shared=json.loads((ROOT/'提示词与接口配置/shared_context.json').read_text())
    result['world'], result['world_additions'] = complete_world(result['world'],shared)
    if result.get('assertions',{}).get('observation_delivery_policy',{}).get('applicable'):
        from unified_cases import public_case
        from unified_runtime import replay
        run=replay(public_case(result),result,result['reference_decisions'],shared)
        result['reference_trace_migrated']=run['trace']
    instruction=result['instruction']
    # Capability rule keyed by public grammar, never model outcome or test_id.
    if re.fullmatch(r'数一下厨房操作台有几个杯子[。.]?',instruction):
        q=observe(VW,'操作台上有几个杯子？','NUMBER',region='操作台')
        items=result['world']['views'][VW]['entities']
        if not result['world']['views'][VW]['closed_entities']:raise ValueError('INCOMPLETE_COUNT_WORLD')
        count=sum(e['category']=='杯子' and e['region']=='TABLETOP' for e in items)
        result['reference_decisions']=[move(KITCHEN),q,say(f'厨房操作台上有{count}个杯子。'),finish()]
        result['assertions']={'outcome':'completed','final_location_id':KITCHEN,'minimum_observations':1,
            'required_observations':[fact(q,count)],'required_skills':['MOVE_TO','OBSERVE','SAY','FINISH'],
            'speech_requirements':[{'kind':'OBSERVATION_FACTS','location_id':KITCHEN}],
            'forbidden_skills':[],'require_say':True,'source':'PUBLIC_INSTANCE_COUNT_CAPABILITY_AND_COMPLETE_WORLD'}
        result['capability_change']={'old_capability':'categories/presence only; no item instance counts',
            'old_outcome':'blocked','new_capability':'F02 item instance count','new_outcome':'completed',
            'world_changes':[],'independent_fact':'Explicit complete tabletop entity set, cup count='+str(count),
            'reason':'The task requests an instance count now declared by the expanded public profile.'}
        result['native_expanded']=True
    return result


def build_catalog(root=ROOT):
    legacy=root/'legacy_v4/数据集及参考计划'
    read=lambda name:json.loads((legacy/name).read_text())
    pub=read('test_inputs.json');private={c['test_id']:c for c in read('validation_data.json')['cases']}
    plans={p['task_id']:p for p in read('reference_plans.json')['plans']}
    old=[c for c in pub['cases'] if not c['test_id'].startswith('OQ')]
    migrated=[migrate_case(c,private[c['test_id']],plans.get(c['task_id'])) for c in old]
    additions=write_source(root)
    all_cases=migrated+additions
    data=root/'数据集及参考计划';data.mkdir(exist_ok=True)
    dump=lambda name,value:(data/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    envelope={'protocol_version':PROTOCOL,'dataset_id':DATASET,'repair_id':'20261102-step-observe-unified-v5-r1'}
    dump('test_inputs.json',{**envelope,'cases':[public_case(c) for c in all_cases]})
    dump('validation_data.json',{**envelope,'visibility':'EVALUATOR_ONLY','cases':all_cases})
    dump('reference_plans.json',{**envelope,'visibility':'EVALUATOR_ONLY','cases':[{'test_id':c['test_id'],'task_id':c['task_id'],'decisions':c['reference_decisions'],'bt':c.get('migrated_bt_reference')} for c in all_cases]})
    dump('expanded_legacy_cases.json',{**envelope,'visibility':'EVALUATOR_ONLY','cases':[expanded_case(c) for c in migrated]})
    original_ids=[c['test_id'] for c in migrated]; uo_ids=[c['test_id'] for c in additions]
    catalog=read('catalog_manifest.json');fixed=catalog['core_case_ids']+catalog['fixed_extension_case_ids']
    oq=read('oq_manifest.json')['cases'];oq_ids=[c['test_id'] for c in oq]
    assert len(original_ids)==363 and len(uo_ids)==72 and len(set(original_ids+uo_ids))==435
    dump('catalog_manifest.json',{**envelope,'total_scenarios':435,'original363_ids':original_ids,'uo72_ids':uo_ids,'fixed302_ids':fixed,'additional_old61_ids':sorted(set(original_ids)-set(fixed)),'historical_oq40_ids':oq_ids,'oq_in_435':False,'group_counts':dict(Counter(c['main_category'] for c in all_cases)),'uo_group_counts':dict(Counter(c['main_category'] for c in additions)),'uo_split_counts':dict(Counter(c['split'] for c in additions))})
    dump('migration_manifest.json',{'historical_binding_policy':'Old count events use local ordinal visible-person labels derived only from the public count, not private identities; unresolved-cardinality positive SET existence preserves bindings=[] and cannot prove uniqueness.', 'source_protocol':'kaxinguo_feasibility_v4','target_protocol':PROTOCOL,
        'records':[{'test_id':c['test_id'],'task_id_preserved':True,'instruction_preserved':True,'family_contrast_split_preserved':True,'initial_events_migrated':len(c['initial_events']),'reference_decisions':len(c['reference_decisions']),'bt_support':c['metadata']['architecture_support'],
                   'historical_binding_incomplete':[{'path':f'reference_trace_migrated/{i}/feedback/data',
                        'answer_status':t['feedback']['data']['answer_status'],
                        'reason':'Original v4 result did not record matched entity names; no private identity or exact multiplicity is invented.'}
                        for i,t in enumerate(c['reference_trace_migrated']) if t['decision'].get('skill')=='OBSERVE' and not t['feedback']['data'].get('bindings')],
                   'initial_history_binding_policy':'Count uses local anonymous ordinal labels; no new identity fact.'} for c in migrated]})
    extended=[expanded_case(c) for c in migrated]
    dump('capability_change_manifest.json',{'profile':PROFILE,'reviewed_original_cases':363,
        'changed':[{'test_id':c['test_id'],**c['capability_change']} for c in extended if 'capability_change' in c],
        'unchanged':[c['test_id'] for c in extended if 'capability_change' not in c],
        'basis':'Public task grammar and declared capabilities; no candidate model output available.'})
    # OQ is retained as its own historical source, not relabeled as UO data.
    mapping={
        1:[11,12],2:[12],3:[9,17],4:[5,11],5:[3],6:[28],7:[28],8:[25],9:[26],10:[25,68],
        11:[26,68],12:[14],13:[8,72],14:[8,72],15:[10],16:[10],17:[4],18:[3,51],19:[49],20:[51],
        21:[52],22:[16,25],23:[16,26],24:[61],25:[71],26:[4,71],27:[4,71],28:[61],29:[68,72],30:[72],
        31:[70],32:[18],33:[7,10],34:[68],35:[69],36:[70],37:[65],38:[65],39:[23],40:[25,26,68]}
    oq_rows=[]
    for c in oq:
        n=int(c['test_id'][2:]);uo=[f'UO{i:02d}' for i in mapping[n]]
        oq_rows.append({'oq_id':c['test_id'],'original_instruction':c['instruction'],'related_uo_coverage':uo,
            'relationship':'RELATED_COVERAGE_NOT_AUTOMATIC_CASE_ID_REUSE','executable_fixture_reused':False,
            'historical_source':'legacy_v4/数据集及参考计划/oq_manifest.json','counted_in_435':False})
    dump('oq_uo_coverage_map.json',{'note':'Coverage links only; UO worlds newly authored from normative blueprint, OQ40 preserved separately.', 'records':oq_rows})
    architecture=read('architecture_manifest.json')
    arch=[x for x in architecture['cases'] if x['case_id'] in original_ids]+[{'case_id':c['test_id'],'task_id':c['task_id'],'architecture_support':'STEP_ONLY','reason':'UO72 unified expansion is scoped to STEP; no unverified BT expansion.'} for c in additions]
    dump('world_completion_manifest.json',{'policy':'EXPLICIT_BUILD_TIME_BACKGROUND_AND_CATEGORY_DEFAULTS_EXISTING_FACTS_WIN',
        'uo':[{'test_id':c['test_id'],'additions':c.get('world_additions',[])} for c in additions],
        'expanded_legacy':[{'test_id':c['test_id'],'additions':c.get('world_additions',[])} for c in extended],
        'compatibility_world_changed':False,'runtime_defaulting':False})
    dump('architecture_manifest.json',{**envelope,'counts':dict(Counter(x['architecture_support'] for x in arch)),'cases':arch,'legacy_bt_compatibility_count':355})
    dump('split_manifest.json',{'dataset_id':DATASET,'old363_unchanged':True,'uo_family_assignments':{c['family']:c['split'] for c in additions},'uo_counts':dict(Counter(c['split'] for c in additions)),'family_conflicts':[], 'external_blind_test':False,'note':'Implementers read blueprint; heldout is internal development holdout only.'})
    dump('coverage_matrix.json',{'dataset_id':DATASET,'axes':['field','cardinality','binding','logic','scope','time','task_combination'],
        'rows':[{'test_id':c['test_id'],'field':c['coverage']['field'],'main_category':c['main_category'],
            'split':c['split'],'reference_length':len(c['reference_decisions']),
            'length_bucket':'short' if len(c['reference_decisions'])<=4 else 'medium' if len(c['reference_decisions'])<=9 else 'long',
            'coverage':c['coverage'],'verification_status':'AUTHORED_PENDING_OFFLINE_RUN'} for c in additions],
        'no_unexecuted_pass_claim':True})
    return all_cases

if __name__=='__main__':print('Catalog written',len(build_catalog()))
