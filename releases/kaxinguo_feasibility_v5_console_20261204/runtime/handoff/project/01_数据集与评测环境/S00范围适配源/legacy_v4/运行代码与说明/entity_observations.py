"""Queries over explicitly authored, complete entity/region snapshots.

No expected output, reference trace, reply script, or task instruction is read.
The complete-world marker is a data contract, never an empty-world fallback.
"""
from copy import deepcopy
import re

from observation_targets import (canonical_reference, is_people_reference,
                                 object_class, OBJECT_REGIONS,
                                 _public_view_location_aliases)


def _missing(message):
    raise ValueError('MISSING_OBSERVATION_FACT: ' + message)


def _unparsed(message):
    # The public language contract is broader than this finite recognizer.
    # Do not shrink that capability or call an unknown phrase an empty set.
    from protocol import OutOfScopeInput
    raise OutOfScopeInput('SEMANTIC_QUERY_REVIEW_REQUIRED: TARGET_TEXT_REVIEW_REQUIRED ' + message)


def _view_location_qualifier(raw, view):
    """Recognize an explicit location without deleting another view's qualifier."""
    aliases = _public_view_location_aliases()
    for other, names in aliases.items():
        for name in sorted(names, key=len, reverse=True):
            if any(raw.startswith(name + ending) for ending in ('的', '里', '内', '中')):
                return name in aliases.get(view, set())
    return None


def _regional_reference(raw, canonical, view):
    role = None
    for region in OBJECT_REGIONS.get(view, ()):
        if raw.startswith(region + '的'):
            role = 'TABLETOP'
    for prefix in ('墙面上的', '墙上的', '墙面的'):
        if canonical.startswith(prefix):
            role = 'WALL'
            canonical = canonical[len(prefix):]
    return canonical, role


def matching_entities(scene, args):
    """Return a matching set while preserving explicit qualifiers and regions."""
    if scene.get('complete_world') is not True:
        _missing('INCOMPLETE_ENTITY_WORLD')
    if not all(key in scene for key in ('entities', 'regions', 'visible_region_ids', 'category_region_ids')):
        _missing('INCOMPLETE_ENTITY_WORLD')
    view = args['scope']['view_id']
    raw = args['target']['ref'].strip()
    ref = canonical_reference(raw, view)
    outside_view = _view_location_qualifier(raw, view) is False
    if outside_view:
        # A disjoint named room proves no spatial match only after the noun
        # predicate is understood. Unknown modifiers must still be reviewed.
        for other, names in _public_view_location_aliases().items():
            if any(raw.startswith(name + ending) for name in names
                   for ending in ('的', '里', '内', '中')):
                ref = canonical_reference(raw, other)
                break
    ref, required_role = _regional_reference(raw, ref, view)
    region_roles = {r['region_id']: r['role'] for r in scene['regions']}
    visible = set(scene['visible_region_ids'])
    if not visible <= set(region_roles):
        _missing('UNDEFINED_VISIBLE_REGION')
    entities = [e for e in scene['entities'] if e.get('region_id') in visible]
    if any('entity_id' not in e or 'kind' not in e or 'attributes' not in e for e in entities):
        _missing('INCOMPLETE_ENTITY_ATTRIBUTES')
    if outside_view:
        entities = []
    if required_role:
        entities = [e for e in entities if region_roles[e['region_id']] == required_role]

    exact = [e for e in entities if ref in {canonical_reference(a, view) for a in e.get('aliases', [])}]
    # General people/category aliases represent predicates, not a single entity.
    general = {'视野内所有人', '孩子', '女孩', '男孩', '小朋友', '老人', '妈妈', '爸爸', '旁人',
               '人', '物品', '杯子', '餐具', '通知卡', '请勿打扰标识'}
    compositional = bool(re.search(r'[红蓝灰白黑绿黄紫橙](?:色)?(?:衣服|衣)|孩子|老人|成年人|女性|男性', ref))
    if exact and ref not in general and not compositional:
        return exact

    head = object_class(ref)
    if head is not None:
        candidates = [e for e in entities if e['kind'] == 'OBJECT']
        if head == '物品':
            category_regions = set(scene['category_region_ids'])
            candidates = [e for e in candidates if e['region_id'] in category_regions]
        else:
            candidates = [e for e in candidates if e.get('category') == head]
        modifier = ref[:-len(head)]
        if not modifier:
            return candidates
        color = re.fullmatch(r'([红蓝灰白黑绿黄紫橙])(?:色)?(?:的)?', modifier)
        if color:
            if any('color' not in e['attributes'] for e in candidates):
                _missing('TARGET_OR_ATTRIBUTE_UNCONFIGURED color')
            return [e for e in candidates if e['attributes']['color'] == color.group(1)]
        # Explicit ordinal aliases are authored entity relationships. An absent
        # ordinal in a complete set is a normal no-match, never a stripped noun.
        if re.fullmatch(r'第\d+个', modifier):
            ordinal = int(modifier[1:-1])
            return [e for e in candidates if e.get('ordinal') == ordinal]
        _unparsed('UNPARSED_TARGET_QUALIFIER ' + ref)

    people = [e for e in entities if e['kind'] == 'PERSON']
    if ref == '视野内所有人':
        return people
    if re.fullmatch(r'第\d+位的人', ref):
        ordinal = int(re.search(r'\d+', ref).group())
        return [e for e in people if e.get('ordinal') == ordinal]
    posture_prefix = re.match(r'^(坐着|站着)的(?:(?:那|这)(?:一)?(?:位|名|个))?', ref)
    posture = None
    if posture_prefix:
        posture = {'坐着': 'SITTING', '站着': 'STANDING'}[posture_prefix.group(1)]
        ref = ref[posture_prefix.end():] or '人'
        if any('posture' not in e['attributes'] for e in people):
            _missing('TARGET_OR_ATTRIBUTE_UNCONFIGURED posture')
        people = [e for e in people if e['attributes']['posture'] == posture]
    identities = {'妈妈', '爸爸', '旁人', '阿姨', '叔叔', '爷爷', '奶奶', '用户'}
    age = 'CHILD' if ref.endswith(('孩子', '女孩', '男孩', '小朋友')) else 'ELDER' if ref.endswith('老人') else 'ADULT' if ref.endswith(('成年人', '成人')) else None
    gender = 'FEMALE' if ref.endswith(('女孩', '女性', '女人')) else 'MALE' if ref.endswith(('男孩', '男性', '男人')) else None
    identity = next((name for name in identities if ref.endswith(name)), None)
    color_match = re.search(r'(?:穿)?([红蓝灰白黑绿黄紫橙])(?:色)?(?:衣服|衣)(?:的)?', ref)
    tail = ref
    if color_match and color_match.start() == 0:
        tail = ref[color_match.end():]
    recognized_tail = tail in {'人', '的人', '孩子', '老人', '成年人', '成人', '女性', '男性', '女人', '男人', '女孩', '男孩', '小朋友', *identities}
    # Authored clarification replies can retain an elliptical color predicate.
    # The modifier is evaluated against the complete people set, not discarded.
    recognized_tail = recognized_tail or bool(color_match and tail == '')
    if not recognized_tail or not (age or identity or color_match or gender or posture):
        _unparsed('UNPARSED_TARGET_REFERENCE ' + ref)
    if any(not {'age_group', 'identity', 'clothing_color'} <= set(e['attributes']) for e in people):
        _missing('TARGET_OR_ATTRIBUTE_UNCONFIGURED person')
    selected = [e for e in people
            if (age is None or e['attributes']['age_group'] == age)
            and (identity is None or e['attributes']['identity'] == identity)
            and (color_match is None or e['attributes']['clothing_color'] == color_match.group(1))]
    if gender is not None:
        if any(e['attributes'].get('gender') not in {'FEMALE', 'MALE'} for e in selected):
            _missing('TARGET_OR_ATTRIBUTE_UNCONFIGURED gender')
        selected = [e for e in selected if e['attributes']['gender'] == gender]
    return selected


def read_entity_observation(scene, args):
    if 'query' in args:
        from semantic_query import read_semantic_observation
        return read_semantic_observation(scene, args)
    matches = matching_entities(scene, args)
    query, selection = args['query_type'], args['target']['selection']
    source = ['entities:' + e['entity_id'] for e in matches]
    if not source:
        source = ['complete_world:explicit_matching_set_empty']
    if selection == 'SINGLE':
        if not matches:
            return 'NOT_FOUND', None, source
        if len(matches) > 1:
            return 'AMBIGUOUS', None, source
    if query == 'PEOPLE_COUNT':
        return 'RESOLVED', len(matches), source
    if query == 'PRESENCE':
        return 'RESOLVED', bool(matches), source
    if query == 'OBJECT_CATEGORIES':
        return 'RESOLVED', list(dict.fromkeys(e['category'] for e in matches)), source
    if query == 'READ_TEXT':
        if 'text' not in matches[0]['attributes']:
            _missing('TARGET_OR_ATTRIBUTE_UNCONFIGURED text')
        return 'RESOLVED', matches[0]['attributes']['text'], source
    if query in {'ACTIVITY_DESCRIPTION', 'APPEARANCE_DESCRIPTION'}:
        attribute = 'activity' if query == 'ACTIVITY_DESCRIPTION' else 'appearance'
        if any(attribute not in e['attributes'] for e in matches):
            _missing('TARGET_OR_ATTRIBUTE_UNCONFIGURED ' + attribute)
        value = [{'target_ref': e.get('description_refs', {}).get(query, e['aliases'][0]),
                  'description': e['attributes'][attribute]} for e in matches]
        return 'RESOLVED', deepcopy(value), source
    _missing('UNKNOWN_ENTITY_QUERY ' + query)


def ambiguity_reply(hidden, scene, args):
    rule = hidden.get('ambiguity_reply_rule')
    if not rule or rule.get('kind') != 'FIRST_MATCHING_ENTITY' or rule.get('order') != 'ENTITY_ID':
        _missing('UNCONFIGURED_AMBIGUOUS_TARGET_REPLY')
    matches = sorted(matching_entities(scene, args), key=lambda e: e['entity_id'])
    if len(matches) < 2:
        _missing('NO_CURRENT_AMBIGUITY')
    for alias in reversed(matches[0].get('aliases', [])):
        request = deepcopy(args)
        request['target']['ref'] = alias
        if matching_entities(scene, request) == [matches[0]]:
            return alias
    _missing('NO_UNIQUE_LANGUAGE_ALIAS')
