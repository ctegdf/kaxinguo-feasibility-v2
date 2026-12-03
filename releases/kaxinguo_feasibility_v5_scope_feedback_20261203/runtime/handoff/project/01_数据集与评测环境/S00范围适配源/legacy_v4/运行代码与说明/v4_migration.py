"""Explicit offline v3 -> v4 fixture migration; never repairs planner output.

Question construction depends only on the old public request. It never accepts
an expected answer or consults the synthetic world to choose question wording.
"""
from copy import deepcopy
import hashlib
import json

VERSION = 'kaxinguo_feasibility_v4'
DATASET = 'home_branch_planning_dataset_v7'
MAPPING = {
    'PEOPLE_COUNT': ('NUMBER', '当前指定范围内，{target}有多少人？'),
    'ACTIVITY_DESCRIPTION': ('ENTITY_DESCRIPTION_LIST', '{target}现在在做什么？'),
    'APPEARANCE_DESCRIPTION': ('ENTITY_DESCRIPTION_LIST', '{target}现在的可见外观是什么样？'),
    'OBJECT_CATEGORIES': ('STRING_LIST', '当前指定范围内，{target}有哪些种类？'),
    'PRESENCE': ('BOOLEAN', '当前指定范围内是否存在{target}？'),
    'READ_TEXT': ('TEXT', '{target}上写着什么文字？'),
}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()


def query_from_legacy(query_type, target=None):
    """Map one explicit old intent; target may be a BT expression/absent slot."""
    if isinstance(query_type, dict):
        return migrate(query_type)
    answer_type, template = MAPPING[query_type]
    ref = target.get('ref') if isinstance(target, dict) else None
    if not isinstance(ref, str):
        ref = '指定对象'
    return {'question': template.format(target=ref), 'answer_type': answer_type}


def migrate(value):
    """Recursively migrate interface-bearing fixture data, not entity facts.

    Authored scene observations retain their original serialized claim keys as
    provenance. Complete entity worlds, not those keys, answer live requests.
    """
    if isinstance(value, list):
        return [migrate(x) for x in value]
    if not isinstance(value, dict):
        return deepcopy(value)
    result = {}
    for key, item in value.items():
        if key == 'scenes_by_view':
            result[key] = deepcopy(item)
        elif key == 'query_type':
            result['query'] = query_from_legacy(item, value.get('target'))
        elif key == 'requested_fields':
            result[key] = ['query' if x == 'query_type' else x for x in item]
        elif key == 'path' and isinstance(item, list):
            result[key] = ['query' if x == 'query_type' else x for x in item]
        else:
            result[key] = migrate(item)
    if 'protocol_version' in result:
        result['protocol_version'] = VERSION
    if 'dataset_id' in result:
        result['dataset_id'] = DATASET
    if 'query' in result and 'resolution' in result:
        result.pop('question', None)
    return result


def refresh_observation_results(value, shared):
    """Re-render an already recorded factual result without querying the world."""
    from observation_render import observation_summary
    if isinstance(value, list):
        return [refresh_observation_results(x, shared) for x in value]
    if not isinstance(value, dict):
        return deepcopy(value)
    result = {k: (deepcopy(v) if k == 'hidden_environment' else
                  refresh_observation_results(v, shared)) for k, v in value.items()}
    if {'query', 'target', 'scope', 'resolution', 'value', 'location_id'} <= set(result):
        result.pop('question', None)
        result['summary'] = observation_summary(result, shared)
    return result


def migrate_reply_prerequisites(private, payload, shared):
    """Correct the fixed task-006 script's authored information obligation.

    Its public task asks whether people exist in each place before choosing a
    notification location. Neither a reference output nor a model score is an
    input to this migration; world entities and user replies remain unchanged.
    """
    result=deepcopy(private);records=[]
    task=payload['Task']
    if task['task_id']!='task_006':return result,records
    instruction=task['instruction']
    if not ('分别看看当前视野里有没有人' in instruction and '两处都有人' in instruction):
        raise ValueError('PUBLIC_EXISTENCE_PREREQUISITE_MIGRATION_TASK_MISMATCH')
    for script_index,script in enumerate(result['hidden_environment']['user_reply_script']):
        if script['reply_spec']!={'kind':'LOCATION','allowed_location_ids':['kitchen_left_upper','study_top_right']}:
            continue
        requirements=script['release_after']['required_observations']
        for index,req in enumerate(requirements):
            if req.get('field')!='people_count':continue
            location=req['location_id'];view=shared['Default_Observation_Views'][location]
            semantic={'target':{'ref':'视野内所有人','selection':'ANY_MATCH'},
                      'scope':{'view_id':view},
                      'query':{'question':'当前指定视野内有没有人？','answer_type':'BOOLEAN'}}
            replacement={'location_id':location,'semantic_args':semantic}
            requirements[index]=replacement
            records.append({'script_index':script_index,'requirement_index':index,
                'before':deepcopy(req),'after':deepcopy(replacement),
                'basis':'Public task asks existence in both places before location choice; no numerical count requirement.',
                'public_instruction':instruction,'world_facts_changed':False,'model_output_used':False})
    return result,records


def changed_fields(before, after, path=''):
    """Reviewable leaf differences; deletion and missing are distinct from null."""
    if isinstance(before, dict) and isinstance(after, dict):
        rows=[]
        for key in sorted(set(before) | set(after)):
            child=path+'/'+key
            if key not in before: rows.append({'path':child,'change':'ADDED','after':deepcopy(after[key])})
            elif key not in after: rows.append({'path':child,'change':'REMOVED','before':deepcopy(before[key])})
            else: rows.extend(changed_fields(before[key],after[key],child))
        return rows
    if isinstance(before, list) and isinstance(after, list) and len(before)==len(after):
        return [row for i,(old,new) in enumerate(zip(before,after)) for row in changed_fields(old,new,path+'/'+str(i))]
    return [] if before==after else [{'path':path,'change':'CHANGED','before':deepcopy(before),'after':deepcopy(after)}]


def invariant_record(old_public, old_private, public, private):
    fields = ('test_id', 'task_id', 'metadata')
    invariant = {k + '_unchanged': old_public[k] == public[k] for k in fields}
    invariant.update(
        instruction_unchanged=old_public['payload']['Task'] == public['payload']['Task'],
        initial_state_unchanged=old_public['payload']['Robot_State'] == public['payload']['Robot_State'],
        feasibility_unchanged=old_private['expected']['goal_feasible_in_scenario'] == private['expected']['goal_feasible_in_scenario'],
        explicit_world_facts_unchanged=all(
            old_private['hidden_environment'].get(k) == private['hidden_environment'].get(k)
            for k in ('scenes_by_view', 'time_slices', 'action_world', 'follow_events',
                      'relative_motion_results', 'wait_rule', 'temporal_policy')))
    return {'test_id': public['test_id'], 'source_public_sha256': digest(old_public),
            'source_private_sha256': digest(old_private), 'public_sha256': digest(public),
            'private_sha256': digest(private), 'invariants': invariant,
            'interface_change': 'OBSERVE query_type -> question/answer_type; OBSERVE_PARAMS query slot; v4 version',
            'added_world_attributes': [], 'world_fact_differences': [], 'reference_path_changed': False,
            'assertion_differences': changed_fields(old_private['expected'],private['expected'],'/expected'),
            'reply_script_differences': changed_fields(old_private['hidden_environment']['user_reply_script'],
                private['hidden_environment']['user_reply_script'],'/hidden_environment/user_reply_script'),
            'initial_history_differences': changed_fields(old_public.get('initial_events',[]),public.get('initial_events',[]),'/initial_events'),
            'scoring_representation': 'Observation requirements carry semantic query; original obligations retained',
            'passed': all(invariant.values())}
