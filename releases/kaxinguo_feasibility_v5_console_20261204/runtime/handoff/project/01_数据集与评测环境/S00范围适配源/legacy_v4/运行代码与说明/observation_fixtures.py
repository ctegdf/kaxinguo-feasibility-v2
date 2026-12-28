"""Evaluator-only observations from independent, possibly incomplete world facts.

No reference trace, expected answer, reply script or query history is consulted.
Missing facts are explicit errors, not negative observations. Derivation is limited
to the same target and view, or consequences of an explicitly empty people set.
"""
from copy import deepcopy
import json
from observation_targets import REFERENCE_ALIASES, canonical_reference, is_people_reference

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
    args = legacy_observation_args(view_id, field)
    from semantic_query import public_context, legacy_args_to_v4
    return legacy_args_to_v4(args) if public_context().get('protocol_version') == 'kaxinguo_feasibility_v4' else args


def legacy_observation_args(view_id, field):
    """Old authored fact notation only, not a live model-output adapter."""
    target, selection, query = LEGACY_QUERIES[field]
    return {'target': {'ref': target, 'selection': selection},
            'scope': {'view_id': view_id}, 'query_type': query}


def observation_key(args):
    return json.dumps(args, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def legacy_field(args, events=None):
    view = args['scope']['view_id']
    if 'query' in args:
        from semantic_query import compile_query, DOMAIN_LEGACY
        ir = compile_query(args, events=events)
        if ir['predicate'] is not None or ir['negated']:
            return None
        args = {**args, 'query_type': DOMAIN_LEGACY[ir['domain']]}
    for field, (target, selection, query) in LEGACY_QUERIES.items():
        if (canonical_reference(args['target']['ref'], view), args['target']['selection'], args['query_type']) == (canonical_reference(target, view), selection, query):
            return field
    return None


def scene_at(hidden, view, virtual_time):
    """A time slice replaces that view, while unrelated views remain intact."""
    scene = deepcopy(hidden.get('scenes_by_view', {}).get(view))
    for stage in sorted(hidden.get('time_slices', []), key=lambda item: item['at_seconds']):
        if stage['at_seconds'] > virtual_time:
            break
        if view in stage.get('scenes_by_view', {}):
            scene = deepcopy(stage['scenes_by_view'][view])
    return scene


def _claims(scene, view):
    """Migrate factual formats without changing their original information."""
    claims = []
    for key, entry in scene.get('observations', {}).items():
        args = json.loads(key)
        if args['scope']['view_id'] != view:
            raise ValueError('CONFLICTING_OBSERVATION_VIEW_FACT')
        claims.append((args, entry, 'observations:' + key))
    for field, value in scene.get('facts', {}).items():
        if field not in LEGACY_QUERIES:
            continue
        value = deepcopy(value)
        if field == 'people_descriptions':
            value = [{'target_ref': item, 'description': item} for item in value]
        if field == 'visible_items':
            value = list(dict.fromkeys(value))
        # Historical empty notice_text means no card, not a present blank card.
        entry = {'resolution': 'RESOLVED', 'value': value}
        if field == 'notice_text' and not value:
            entry = {'resolution': 'NOT_FOUND', 'value': None}
        claims.append((legacy_observation_args(view, field), entry, 'facts:' + field))
    if 'items' in scene:
        claims.append((legacy_observation_args(view, 'visible_items'),
                       {'resolution': 'RESOLVED', 'value': list(dict.fromkeys(
                           item['category'] for item in scene['items']))}, 'items:categories'))
    return claims


def _unify(candidates):
    if not candidates:
        return None
    first = candidates[0]
    if any(value[:2] != first[:2] for value in candidates):
        raise ValueError('CONFLICTING_EQUIVALENT_TARGET_FACTS')
    return first[0], deepcopy(first[1]), list(dict.fromkeys(
        source for _, _, sources in candidates for source in sources))


def _count_bounds(claims):
    """Return proven minimum and maximum matches, never infer ANY=true uniqueness."""
    lower, upper, sources = 0, None, []
    for args, entry, source in claims:
        query, selection = args['query_type'], args['target']['selection']
        resolution, value = entry['resolution'], entry['value']
        lo, hi = None, None
        if selection == 'SINGLE':
            if resolution == 'NOT_FOUND':
                lo = hi = 0
            elif resolution == 'AMBIGUOUS':
                lo = 2
            elif resolution == 'RESOLVED':
                lo = hi = 1
        elif resolution == 'RESOLVED':
            if query == 'PEOPLE_COUNT':
                lo = hi = value
            elif query in {'ACTIVITY_DESCRIPTION', 'APPEARANCE_DESCRIPTION'}:
                lo = hi = len(value)
            elif query == 'PRESENCE':
                if value:
                    lo = 1
                else:
                    lo = hi = 0
        if lo is not None:
            lower = max(lower, lo)
            upper = hi if upper is None else upper if hi is None else min(upper, hi)
            sources.append(source)
    if upper is not None and lower > upper:
        raise ValueError('CONFLICTING_TARGET_CARDINALITY_FACTS')
    return lower, upper, sources


def read_observation_evidence(hidden, args, virtual_time, events=None):
    """Return (resolution, value, provenance); no invented completion or state."""
    view = args['scope']['view_id']
    scene = scene_at(hidden, view, virtual_time)
    if scene is None:
        raise ValueError('MISSING_OBSERVATION_FACT: UNCONFIGURED_VIEW ' + view)
    if 'query' in args:
        from semantic_query import read_semantic_observation
        return read_semantic_observation(scene, args, events=events)
    if scene.get('complete_world') is True:
        from entity_observations import read_entity_observation
        return read_entity_observation(scene, args)
    ref = canonical_reference(args['target']['ref'], view)
    query, selection = args['query_type'], args['target']['selection']
    claims = _claims(scene, view)
    same = [(a, e, s) for a, e, s in claims
            if canonical_reference(a['target']['ref'], view) == ref]
    direct = [(e['resolution'], e['value'], [s]) for a, e, s in same
              if a['query_type'] == query and a['target']['selection'] == selection]
    result = _unify(direct)
    lower, upper, sources = _count_bounds(same)
    # items is an explicit list of instances, unlike a category list or true flag.
    # Qualified references are not matched using a bare category.
    if 'items' in scene and ref in {item['category'] for item in scene['items']} | {
            '杯子', '通知卡', '请勿打扰标识', '物品'}:
        count = sum(ref == '物品' or item['category'] == ref for item in scene['items'])
        if lower > count or (upper is not None and upper < count):
            raise ValueError('CONFLICTING_TARGET_CARDINALITY_FACTS')
        lower = upper = count
        sources.append('items:instances')

    # Exhaustive, deduplicated categories prove presence/absence, not multiplicity.
    if ref in {'杯子', '通知卡', '请勿打扰标识', '物品'}:
        for a, e, source in claims:
            if (a['query_type'] == 'OBJECT_CATEGORIES' and e['resolution'] == 'RESOLVED'
                    and canonical_reference(a['target']['ref'], view) == '物品'):
                present = bool(e['value']) if ref == '物品' else ref in e['value']
                lo, hi = (1, None) if present else (0, 0)
                lower = max(lower, lo)
                if hi is not None:
                    upper = hi if upper is None else min(upper, hi)
                sources.append(source)
    if upper is not None and lower > upper:
        raise ValueError('CONFLICTING_TARGET_CARDINALITY_FACTS')

    # A known empty entire people set proves absence of every person subset.
    # A non-empty set says nothing about family identity, color, or activity.
    if is_people_reference(ref) and ref != '视野内所有人':
        everyone = [(a, e, s) for a, e, s in claims
                    if canonical_reference(a['target']['ref'], view) == '视野内所有人']
        _, all_upper, all_sources = _count_bounds(everyone)
        if all_upper == 0:
            if lower:
                raise ValueError('CONFLICTING_TARGET_CARDINALITY_FACTS')
            lower = upper = 0
            sources.extend(all_sources)

    if result is not None:
        return result
    if selection == 'SINGLE' and upper == 0:
        return 'NOT_FOUND', None, sources
    if selection == 'SINGLE' and lower > 1:
        return 'AMBIGUOUS', None, sources
    if query == 'PRESENCE':
        if selection == 'ANY_MATCH' and (lower > 0 or upper == 0):
            return 'RESOLVED', lower > 0, sources
        if selection == 'SINGLE' and lower == upper == 1:
            return 'RESOLVED', True, sources
    if query == 'PEOPLE_COUNT' and selection == 'ALL_MATCHES' and lower == upper:
        return 'RESOLVED', lower, sources
    if query in {'ACTIVITY_DESCRIPTION', 'APPEARANCE_DESCRIPTION'}:
        if selection == 'ALL_MATCHES' and upper == 0:
            return 'RESOLVED', [], sources
        descriptions = [(e['resolution'], e['value'], [source]) for a, e, source in same
                        if a['query_type'] == query and e['resolution'] == 'RESOLVED'
                        and ((selection == 'ALL_MATCHES' and a['target']['selection'] == 'SINGLE')
                             or (selection == 'SINGLE' and len(e['value']) == 1))]
        result = _unify(descriptions)
        if result is not None:
            return result
    reason = 'CARDINALITY_UNDETERMINED' if selection == 'SINGLE' and lower == 1 and upper is None else 'TARGET_OR_ATTRIBUTE_UNCONFIGURED'
    raise ValueError('MISSING_OBSERVATION_FACT: ' + reason + ' ' + observation_key(args))


def read_observation(hidden, args, virtual_time):
    resolution, value, _ = read_observation_evidence(hidden, args, virtual_time)
    return resolution, value
