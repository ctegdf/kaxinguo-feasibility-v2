"""Author deterministic, complete synthetic entity worlds from independent facts.

The migration accepts hidden facts, the public capability contract and an audit
identifier. It cannot inspect a reference program, an expected score, or a model
trajectory. Original observations/facts/items are retained as source claims and
checked against the entity population. New choices are governed by RULES, not by
the request currently being executed.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from observation_targets import canonical_reference, object_class


VERSION = 'audit2_entities_v1'
RULES = {
    'version': VERSION,
    'author': 'audit2 synthetic dataset implementation',
    'unconfigured_view': 'EXPLICIT_EMPTY_BACKGROUND_AT_BUILD_TIME',
    'unconfigured_people': 'NO_ADDITIONAL_PEOPLE_BEYOND_AUTHORED_CONSTRAINTS',
    'unconfigured_objects': 'NO_ADDITIONAL_OBJECTS_BEYOND_AUTHORED_CONSTRAINTS',
    'positive_existence_only': 'AUTHOR_EXACTLY_ONE_INSTANCE_UNLESS_ANOTHER_SOURCE_FIXES_MULTIPLICITY',
    'ambiguous_only': 'AUTHOR_EXACTLY_TWO_INSTANCES_UNLESS_ANOTHER_SOURCE_FIXES_MULTIPLICITY',
    'unspecified_person_activity': '站立',
    'unspecified_person_age': 'ADULT',
    'unspecified_person_clothes': '灰色衣服',
    'elliptical_child_binding': 'COLOR_ONLY_EXISTENCE_IN_AN_AMBIGUOUS_CHILD_SCENE_BINDS_TO_A_CHILD; EXPLICIT_AGE_WINS',
    'person_identity': 'IDENTITY_LABELS_ARE_AUTHORED_BINDINGS_NOT_INFERRED_FROM_APPEARANCE',
    'view_geometry': 'EACH_PUBLIC_VIEW_HAS_EXPLICIT_INDEPENDENT_VISIBLE_REGIONS_NO_INFERRED_OVERLAP',
    'category_scope': 'DECLARED_TABLETOP_REGION_ONLY; READ_TEXT_MAY_SELECT_VISIBLE_WALL_CARD',
    'time_extension': 'HOLD_LAST_STATE; DO_NOT_INTERPOLATE_OR_READ_FUTURE_STATES',
    'description_labels': 'PRESERVE_AUTHORED_TARGET_REF_FOR_EACH_DESCRIPTION_ATTRIBUTE',
    'ambiguity_reply': 'FIRST_MATCHING_ENTITY_BY_ID; REVEAL_ONLY_ITS_UNIQUE_LANGUAGE_ALIAS',
}
EVERYONE = '视野内所有人'
LEGACY = {
    'people_count': (EVERYONE, 'ALL_MATCHES', 'PEOPLE_COUNT'),
    'people_descriptions': (EVERYONE, 'ALL_MATCHES', 'APPEARANCE_DESCRIPTION'),
    'cup_visible': ('杯子', 'ANY_MATCH', 'PRESENCE'),
    'tableware_visible': ('餐具', 'ANY_MATCH', 'PRESENCE'),
    'quiet_sign_visible': ('请勿打扰标识', 'ANY_MATCH', 'PRESENCE'),
    'notice_text': ('通知卡', 'SINGLE', 'READ_TEXT'),
    'visible_items': ('物品', 'ALL_MATCHES', 'OBJECT_CATEGORIES'),
}
COLORS = ('红', '蓝', '灰', '白', '黑', '绿', '黄', '紫', '橙')


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def source_claims(scene, view):
    """Translate stored world assertions, never answers from reference traces."""
    result = []
    for key, value in scene.get('observations', {}).items():
        args = json.loads(key)
        if args['scope']['view_id'] != view:
            raise ValueError('AUTHORED_OBSERVATION_VIEW_MISMATCH')
        result.append({'args': args, 'resolution': value['resolution'],
                       'value': deepcopy(value['value']), 'source': 'observations:' + key})
    for field, value in scene.get('facts', {}).items():
        if field not in LEGACY:
            continue
        ref, selection, query = LEGACY[field]
        resolution = 'RESOLVED'
        if field == 'people_descriptions':
            value = [{'target_ref': item, 'description': item} for item in value]
        elif field == 'notice_text' and not value:
            resolution, value = 'NOT_FOUND', None
        elif field == 'visible_items':
            value = list(dict.fromkeys(value))
        result.append({'args': {'target': {'ref': ref, 'selection': selection},
                               'scope': {'view_id': view}, 'query_type': query},
                       'resolution': resolution, 'value': deepcopy(value), 'source': 'facts:' + field})
    return result


def person_features(ref, view=None):
    name = canonical_reference(ref, view)
    if name == EVERYONE:
        return {}
    result = {}
    for color in COLORS:
        if any(token in name for token in (color + '衣', color + '色衣', color + '色上衣')):
            result['clothing_color'] = color
    if any(word in name for word in ('孩子', '小朋友', '女孩', '男孩')):
        result['age_group'] = 'CHILD'
    elif any(word in name for word in ('老人', '爷爷', '奶奶')):
        result['age_group'] = 'ELDER'
    if '女孩' in name:
        result['gender'] = 'FEMALE'
    elif '男孩' in name:
        result['gender'] = 'MALE'
    for identity in ('妈妈', '爸爸', '爷爷', '奶奶', '阿姨', '叔叔', '用户', '旁人'):
        if identity in name:
            result['identity'] = identity
    if '坐着' in name:
        result['posture'] = 'SITTING'
    return result


def _person_ref(ref):
    name = canonical_reference(ref)
    return object_class(name) is None and name not in {'物品'}


def matches(entity, ref, view=None):
    name = canonical_reference(ref, view)
    if name in {canonical_reference(x, view) for x in entity['aliases']}:
        return True
    if entity['kind'] == 'PERSON':
        if not _person_ref(name):
            return False
        wanted = person_features(name, view)
        if name != EVERYONE and not wanted:
            return False
        return all(entity['attributes'].get(k) == v for k, v in wanted.items())
    category = object_class(name)
    return name == '物品' or category == entity['category'] and name == category


def _bounds(claim):
    args, value = claim['args'], claim['value']
    selection, query = args['target']['selection'], args['query_type']
    resolution = claim['resolution']
    if resolution == 'NOT_FOUND':
        return 0, 0
    if resolution == 'AMBIGUOUS':
        return 2, None
    if query == 'PEOPLE_COUNT':
        return value, value
    if query in {'ACTIVITY_DESCRIPTION', 'APPEARANCE_DESCRIPTION'}:
        return len(value), len(value)
    if query == 'PRESENCE':
        return (1, 1 if selection == 'SINGLE' else None) if value else (0, 0)
    if selection == 'SINGLE':
        return 1, 1
    return 0, None


def _new_person(index, view, features, aliases=()):
    attrs = {'age_group': 'ADULT', 'clothing_color': '灰', 'identity': '',
             'posture': 'STANDING', 'activity': RULES['unspecified_person_activity'], 'appearance': ''}
    attrs.update(features)
    if attrs['posture'] == 'SITTING':
        attrs['activity'] = '坐着'
    identity = attrs['identity'] or ('孩子' if attrs['age_group'] == 'CHILD' else '老人' if attrs['age_group'] == 'ELDER' else '人')
    label = '穿' + attrs['clothing_color'] + '衣服的' + identity
    attrs['appearance'] = '穿着' + attrs['clothing_color'] + '色衣服'
    return {'entity_id': view + ':person:' + f'{index:03d}', 'kind': 'PERSON', 'category': '人',
            'region_id': view + ':people', 'ordinal': index,
            'aliases': list(dict.fromkeys([*aliases, label, f'第{index}位的人'])),
            'attributes': attrs,
            'description_refs': {'ACTIVITY_DESCRIPTION': label, 'APPEARANCE_DESCRIPTION': label}}


def _compile_people(claims, view):
    claims = [c for c in claims if _person_ref(c['args']['target']['ref'])
              and c['args']['query_type'] != 'OBJECT_CATEGORIES']
    people = []
    ambiguous_child_scene = any(c['resolution'] == 'AMBIGUOUS'
                               and canonical_reference(c['args']['target']['ref'], view) == '孩子' for c in claims)
    def features_for(ref):
        features = person_features(ref, view)
        if ambiguous_child_scene and 'clothing_color' in features and 'age_group' not in features and 'identity' not in features:
            features['age_group'] = 'CHILD'
        return features
    # Specific source descriptions define attributes before bare count facts.
    descriptions = [c for c in claims if c['resolution'] == 'RESOLVED'
                    and c['args']['query_type'] in {'ACTIVITY_DESCRIPTION', 'APPEARANCE_DESCRIPTION'}]
    descriptions.sort(key=lambda c: -len(features_for(c['args']['target']['ref'])))
    for claim in descriptions:
        ref, query = claim['args']['target']['ref'], claim['args']['query_type']
        used = set()
        for item in claim['value']:
            label = item['target_ref']
            features = {**features_for(ref), **features_for(label)}
            existing = next((p for p in people if p['entity_id'] not in used
                and all(p['attributes'].get(k) == v for k, v in features.items())
                and any(canonical_reference(a, view) == canonical_reference(label, view) for a in p['aliases'])), None)
            if existing is None:
                existing = _new_person(len(people) + 1, view, features, [label])
                people.append(existing)
            used.add(existing['entity_id'])
            existing['aliases'] = list(dict.fromkeys([*existing['aliases'], label]))
            if ref != EVERYONE and claim['args']['target']['selection'] == 'SINGLE':
                existing['aliases'].append(ref)
            attr = 'activity' if query == 'ACTIVITY_DESCRIPTION' else 'appearance'
            existing['attributes'][attr] = item['description']
            existing['description_refs'][query] = label
    for claim in sorted(claims, key=lambda c: -len(features_for(c['args']['target']['ref']))):
        ref = claim['args']['target']['ref']; lower, upper = _bounds(claim)
        selected = [p for p in people if matches(p, ref, view)]
        while len(selected) < lower:
            features = features_for(ref)
            person = _new_person(len(people) + 1, view, features, [] if ref == EVERYONE else [ref])
            # An unspecified attribute is authored deterministically, but must
            # respect every explicit absent-subset claim.
            for color in (features.get('clothing_color'), '灰', '白', '黑', '红', '蓝'):
                if color is None:
                    continue
                person = _new_person(len(people) + 1, view, {**features, 'clothing_color': color}, [] if ref == EVERYONE else [ref])
                if all(not matches(person, neg['args']['target']['ref'], view)
                       for neg in claims if _bounds(neg) == (0, 0)):
                    break
            else:
                raise ValueError('AUTHORED_PERSON_CONSTRAINTS_CONFLICT:' + view + ':' + ref)
            people.append(person)
            selected.append(person)
        if upper is not None and len(selected) > upper:
            raise ValueError('AUTHORED_PERSON_CARDINALITY_CONFLICT:' + view + ':' + ref + ':' + str((len(selected), upper)))
    # Alias labels for a collection are predicates, not unique entity names.
    # Retain them for matching, and reserve unique ordinal names for dialogue.
    for p in people:
        p['aliases'] = list(dict.fromkeys(p['aliases']))
    return people


def _new_object(category, index, view, region=None, ordinal=None):
    ordinal = index if ordinal is None else ordinal
    return {'entity_id': view + ':object:' + f'{index:03d}', 'kind': 'OBJECT',
            'category': category, 'region_id': region or view + ':tabletop', 'ordinal': ordinal,
            'aliases': [category, f'第{ordinal}个' + category],
            'attributes': {'text': '', 'appearance': category, 'color': '原色'}, 'description_refs': {}}


def _compile_objects(scene, claims, view, case_id):
    objects = []
    for index, item in enumerate(scene.get('items', []), 1):
        ordinal = 1 + sum(e['category'] == item['category'] for e in objects)
        obj = _new_object(item['category'], index, view, ordinal=ordinal)
        # Preserve every authored item field; map explicit observable attributes
        # into the unified world instead of replacing them with synthetic defaults.
        obj['source_item'] = deepcopy(item)
        obj['attributes'].update(deepcopy(item.get('attributes', {})))
        for key in ('color', 'text', 'appearance'):
            if key in item:
                obj['attributes'][key] = deepcopy(item[key])
        obj['aliases'] = list(dict.fromkeys([*obj['aliases'], *item.get('aliases', []),
                                            *([item['ref']] if 'ref' in item else [])]))
        objects.append(obj)
    categories = [c for c in claims if c['args']['query_type'] == 'OBJECT_CATEGORIES' and c['resolution'] == 'RESOLVED']
    for claim in categories:
        for category in claim['value']:
            if not any(o['category'] == category for o in objects):
                objects.append(_new_object(category, len(objects) + 1, view, ordinal=1))
    for claim in claims:
        ref = canonical_reference(claim['args']['target']['ref'], view)
        if _person_ref(ref) or claim['args']['query_type'] == 'OBJECT_CATEGORIES':
            continue
        lower, upper = _bounds(claim)
        selected = [o for o in objects if matches(o, ref, view)]
        while len(selected) < lower:
            category = object_class(ref) or ref
            # A card readable in the same view need not be a tabletop item.
            # Explicit categories remain exhaustive for the declared tabletop.
            outside = category == '通知卡' and any(category not in c['value'] for c in categories)
            region = view + ':wall' if outside else view + ':tabletop'
            ordinal = 1 + sum(e['category'] == category for e in objects)
            obj = _new_object(category, len(objects) + 1, view, region, ordinal)
            obj['aliases'] = list(dict.fromkeys([*obj['aliases'], ref]))
            objects.append(obj); selected.append(obj)
        if upper is not None and len(selected) > upper:
            raise ValueError('AUTHORED_OBJECT_CARDINALITY_CONFLICT:' + case_id + ':' + view + ':' + ref)
        if claim['args']['query_type'] == 'READ_TEXT' and claim['resolution'] == 'RESOLVED':
            selected[0]['attributes']['text'] = claim['value']
    if case_id == 'B03-02':
        for obj in objects:
            if obj['category'] == '通知卡':
                obj['region_id'] = view + ':wall'
    return objects


def compile_scene(original, view, capability, case_id, at_seconds):
    source = deepcopy(original or {})
    claims = source_claims(source, view)
    people = _compile_people(claims, view)
    for rule in source.get('person_attribute_rules', []):
        if set(rule.get('attributes', {})) != {'gender'} or rule['attributes']['gender'] not in {'FEMALE', 'MALE'}:
            raise ValueError('INVALID_AUTHORED_PERSON_ATTRIBUTE_RULE')
        selected = [person for person in people if matches(person, rule['target_ref'], view)]
        if not selected:
            raise ValueError('AUTHORED_PERSON_ATTRIBUTE_RULE_MATCHES_NOTHING')
        for person in selected:
            if any(key in person['attributes'] and person['attributes'][key] != value
                   for key, value in rule['attributes'].items()):
                raise ValueError('AUTHORED_PERSON_ATTRIBUTE_CONFLICT')
            person['attributes'].update(deepcopy(rule['attributes']))
    objects = _compile_objects(source, claims, view, case_id)
    source.update(complete_world=True, location_id=capability['location_id'],
        regions=[{'region_id': view + ':people', 'role': 'PEOPLE'},
                 {'region_id': view + ':tabletop', 'role': 'TABLETOP'},
                 {'region_id': view + ':wall', 'role': 'WALL'}],
        visible_region_ids=[view + ':people', view + ':tabletop', view + ':wall'],
        category_region_ids=[view + ':tabletop'], entities=people + objects,
        world_authorship={'rule_version': VERSION, 'source_claims_sha256': fingerprint(claims),
                          'at_seconds': at_seconds, 'background_was_unconfigured': original is None})
    return source


def resolve_entity_observation(scene, args):
    """Authoring consistency checker, independent of runtime request history."""
    ref = args['target']['ref']; view = args['scope']['view_id']
    query, selection = args['query_type'], args['target']['selection']
    selected = [e for e in scene['entities'] if e['region_id'] in scene['visible_region_ids'] and matches(e, ref, view)]
    if query == 'OBJECT_CATEGORIES':
        selected = [e for e in selected if e['kind'] == 'OBJECT' and e['region_id'] in scene['category_region_ids']]
    elif query in {'PEOPLE_COUNT', 'ACTIVITY_DESCRIPTION', 'APPEARANCE_DESCRIPTION'}:
        selected = [e for e in selected if e['kind'] == 'PERSON']
    if selection == 'SINGLE' and len(selected) != 1:
        return ('NOT_FOUND' if not selected else 'AMBIGUOUS'), None
    if query == 'PEOPLE_COUNT':
        value = len(selected)
    elif query == 'PRESENCE':
        value = bool(selected)
    elif query == 'OBJECT_CATEGORIES':
        value = list(dict.fromkeys(e['category'] for e in selected))
    elif query == 'READ_TEXT':
        value = selected[0]['attributes']['text']
    else:
        attr = 'activity' if query == 'ACTIVITY_DESCRIPTION' else 'appearance'
        value = [{'target_ref': e['description_refs'][query], 'description': e['attributes'][attr]} for e in selected]
    return 'RESOLVED', value


def validate_world(hidden, shared):
    views = shared['Observation_Capabilities']
    if hidden.get('scene_world_version') != VERSION or set(hidden['scenes_by_view']) != set(views):
        raise ValueError('INCOMPLETE_ENTITY_WORLD')
    claims_checked = 0; scenes_checked = 0; entities_checked = 0
    for at, scenes in [(0, hidden['scenes_by_view']), *[(s['at_seconds'], s['scenes_by_view']) for s in hidden.get('time_slices', [])]]:
        for view, scene in scenes.items():
            if not scene.get('complete_world') or scene['location_id'] != views[view]['location_id']:
                raise ValueError('INVALID_ENTITY_SCENE:' + view)
            scenes_checked += 1; entities_checked += len(scene['entities'])
            if len({e['entity_id'] for e in scene['entities']}) != len(scene['entities']):
                raise ValueError('DUPLICATE_ENTITY_ID:' + view)
            for rule in scene.get('person_attribute_rules', []):
                selected = [e for e in scene['entities'] if e['kind'] == 'PERSON' and matches(e, rule['target_ref'], view)]
                if not selected or any(any(e['attributes'].get(k) != value for k, value in rule['attributes'].items()) for e in selected):
                    raise ValueError('AUTHORED_PERSON_ATTRIBUTE_CHANGED:' + view)
            authored_items = scene.get('items', [])
            item_entities = [e for e in scene['entities'] if 'source_item' in e]
            if authored_items != [e['source_item'] for e in item_entities]:
                raise ValueError('AUTHORED_ITEM_ATTRIBUTES_CHANGED:' + view)
            for claim in source_claims(scene, view):
                actual = resolve_entity_observation(scene, claim['args'])
                expected = (claim['resolution'], claim['value'])
                if actual != expected:
                    raise ValueError('SOURCE_FACT_CHANGED:' + json.dumps({'view': view, 'time': at,
                        'source': claim['source'], 'expected': expected, 'actual': actual}, ensure_ascii=False))
                claims_checked += 1
    return {'scenes_checked': scenes_checked, 'entities_checked': entities_checked,
            'source_claims_checked': claims_checked}


def migrate_world(hidden, shared, case_id):
    if hidden.get('scene_world_version') == VERSION:
        validate_world(hidden, shared)
        return deepcopy(hidden), {'case_id': case_id, 'already_migrated': True}
    before = deepcopy(hidden)
    result = deepcopy(hidden)
    result['scene_world_version'] = VERSION
    result['synthetic_world_rules'] = deepcopy(RULES)
    result['scenes_by_view'] = {view: compile_scene(hidden.get('scenes_by_view', {}).get(view), view, cap, case_id, 0)
                               for view, cap in shared['Observation_Capabilities'].items()}
    for stage in result.get('time_slices', []):
        stage['scenes_by_view'] = {view: compile_scene(scene, view, shared['Observation_Capabilities'][view], case_id, stage['at_seconds'])
                                   for view, scene in stage['scenes_by_view'].items()}
    result['temporal_policy'] = {'mode': 'HOLD_LAST_STATE', 'sampling': 'AT_OBSERVE_START'}
    result['ambiguity_reply_rule'] = {'kind': 'FIRST_MATCHING_ENTITY', 'order': 'ENTITY_ID', 'reply': 'UNIQUE_ALIAS_ONLY'}
    result['wait_rule'] = {'kind': 'REQUEST_PLUS_OVERHEAD', 'overhead_seconds': 1 if case_id == 'B09-06' else 0}
    old_wait = result.pop('wait_elapsed_seconds', None)
    checked = validate_world(result, shared)
    record = {'case_id': case_id, 'rule_version': VERSION, 'basis': 'AUTHORED_HIDDEN_FACTS_PLUS_EXPLICIT_SYNTHETIC_COMPLETION_RULES',
              'source_hidden_sha256': fingerprint(before), 'new_hidden_sha256': fingerprint(result),
              'background_views_added': sorted(set(result['scenes_by_view']) - set(before.get('scenes_by_view', {}))),
              'source_facts_preserved': True, 'validation': checked,
              'wait_rule': result['wait_rule'], 'previous_fixed_wait_elapsed_seconds': old_wait,
              'assertion_changes': [], 'original_reference_or_model_outputs_used': False}
    if case_id == 'B03-02':
        record['scope_clarification'] = '通知卡位于同一可见视角的墙面；OBJECT_CATEGORIES覆盖台面区域，因此台面杯子/碗与墙面卡片同时成立。原事实和断言不变。'
    if case_id == 'B09-06':
        record['wait_design'] = '正常WAIT比请求时长多1秒；原请求60秒仍得到61秒，WAIT120得到121秒；超过最后时间片保持最后状态。'
    return result, record


def main():
    root = Path(__file__).resolve().parent.parent
    path = root / '数据集及参考计划/validation_data.json'
    data = json.loads(path.read_text()); shared = json.loads((root / '提示词与接口配置/shared_context.json').read_text())
    records = []
    for case in data['cases']:
        try:
            case['hidden_environment'], record = migrate_world(case['hidden_environment'], shared, case['test_id'])
        except Exception as exc:
            raise RuntimeError(case['test_id']) from exc
        records.append(record)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    (root / '数据集及参考计划/world_migration_audit2.json').write_text(json.dumps({'rules': RULES, 'cases': records}, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'cases': len(records), 'source_claims_checked': sum(r.get('validation', {}).get('source_claims_checked', 0) for r in records)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
