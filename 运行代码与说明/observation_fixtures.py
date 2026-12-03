"""Evaluator-only factual observation tables and the explicit legacy field mapping."""
from copy import deepcopy
import json

# Published lexical equivalences describe the same target class/reference;
# they never infer a relative's identity or resolve an ambiguous pronoun.
REFERENCE_ALIASES = {
    '所有人':'视野内所有人', '视野中的所有人':'视野内所有人',
    '穿红衣服的人':'红衣人', '穿蓝衣服的人':'蓝衣人',
    '穿红衣服的孩子':'红衣孩子', '穿蓝衣服的孩子':'蓝衣孩子',
}


def canonical_reference(ref):
    return REFERENCE_ALIASES.get(ref,ref)

LEGACY_QUERIES = {
    'people_count': ('视野内所有人', 'ALL_MATCHES', 'PEOPLE_COUNT'),
    'people_descriptions': ('视野内所有人', 'ALL_MATCHES', 'APPEARANCE_DESCRIPTION'),
    'cup_visible': ('杯子', 'ANY_MATCH', 'PRESENCE'),
    'tableware_visible': ('餐具', 'ANY_MATCH', 'PRESENCE'),
    'quiet_sign_visible': ('请勿打扰标识', 'ANY_MATCH', 'PRESENCE'),
    'notice_text': ('通知卡', 'SINGLE', 'READ_TEXT'),
    'visible_items': ('物品', 'ALL_MATCHES', 'OBJECT_CATEGORIES'),
}


def observation_args(view_id, field):
    target, selection, query = LEGACY_QUERIES[field]
    return {'target': {'ref': target, 'selection': selection},
            'scope': {'view_id': view_id}, 'query_type': query}


def observation_key(args):
    return json.dumps(args, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def legacy_field(args):
    for field, (target, selection, query) in LEGACY_QUERIES.items():
        if (canonical_reference(args['target']['ref']), args['target']['selection'], args['query_type']) == (canonical_reference(target), selection, query):
            return field
    return None


def read_observation(hidden, args, virtual_time):
    """Read only facts effective now; missing fact is an invalid fixture, never zero."""
    view = args['scope']['view_id']
    scene = deepcopy(hidden.get('scenes_by_view', {}).get(view, {}))
    for stage in sorted(hidden.get('time_slices', []), key=lambda item: item['at_seconds']):
        if stage['at_seconds'] > virtual_time:
            break
        if view in stage.get('scenes_by_view', {}):
            scene = deepcopy(stage['scenes_by_view'][view])
    if args['query_type']=='OBJECT_CATEGORIES' and 'items' in scene:
        return 'RESOLVED', list(dict.fromkeys(item['category'] for item in scene['items']))
    key = observation_key(args)
    if key in scene.get('observations', {}):
        entry = scene['observations'][key]
        return entry['resolution'], deepcopy(entry['value'])
    equivalent=[]
    for candidate,entry in scene.get('observations',{}).items():
        actual=json.loads(candidate)
        if (actual['scope']==args['scope'] and actual['query_type']==args['query_type']
                and actual['target']['selection']==args['target']['selection']
                and canonical_reference(actual['target']['ref'])==canonical_reference(args['target']['ref'])):
            equivalent.append(entry)
    if equivalent:
        if any(entry!=equivalent[0] for entry in equivalent):
            raise ValueError('CONFLICTING_EQUIVALENT_TARGET_FACTS')
        return equivalent[0]['resolution'],deepcopy(equivalent[0]['value'])
    field = legacy_field(args)
    facts = scene.get('facts', {})
    if field not in facts:
        raise ValueError('MISSING_OBSERVATION_FACT: ' + key)
    value = deepcopy(facts[field])
    if field == 'people_descriptions':
        value = [{'target_ref': item, 'description': item} for item in value]
    if field == 'visible_items':
        value = list(dict.fromkeys(value))
    if field == 'notice_text' and not value:
        # v1/v2 empty text represented no card. An explicitly present blank card
        # uses the new observation table with RESOLVED and value="".
        return 'NOT_FOUND', None
    return 'RESOLVED', value
