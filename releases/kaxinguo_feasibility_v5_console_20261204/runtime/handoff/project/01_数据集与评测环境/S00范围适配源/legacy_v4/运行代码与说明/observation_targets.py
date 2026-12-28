"""Public lexical binding only; no hidden-world or scoring dependencies."""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
import re

REFERENCE_ALIASES = {
    '人': '视野内所有人', '人物': '视野内所有人', '人群': '视野内所有人',
    '所有人': '视野内所有人', '视野中的所有人': '视野内所有人',
    '这里的人': '视野内所有人', '视野里的人': '视野内所有人',
    '视野内的人': '视野内所有人', '当前视野中的人': '视野内所有人',
    '穿红衣服的人': '红衣人', '穿蓝衣服的人': '蓝衣人',
    '穿红衣服的孩子': '红衣孩子', '穿蓝衣服的孩子': '蓝衣孩子',
    '红衣服的孩子': '红衣孩子', '蓝衣服的孩子': '蓝衣孩子',
    '红衣的孩子': '红衣孩子', '蓝衣的孩子': '蓝衣孩子',
    '所有孩子': '孩子', '视野内所有孩子': '孩子', '视野中的所有孩子': '孩子',
    '通知牌': '通知卡', '安静标识': '请勿打扰标识',
    '各位': '视野内所有人', '大家': '视野内所有人', '人们': '视野内所有人',
    '所有人物': '视野内所有人', '当前视野中的各位': '视野内所有人',
    '当前视野里的各位': '视野内所有人', '当前视野里的人': '视野内所有人',
    '儿童': '孩子', '小朋友': '孩子', '成人': '成年人', '东西': '物品',
}

# These are the already published object regions, not general room aliases.
# A modifier is removed only when it names exactly this view's object region.
OBJECT_REGIONS = {
    'view_study_top_right_overview': ('书桌上',),
    'view_kitchen_work_area': ('厨房操作台上', '操作台上'),
    'view_dining_area_overview': ('餐桌上',),
}
OBJECT_CLASSES = ('请勿打扰标识', '通知卡', '机器人', '杯子', '餐具',
                  '物品', '标识', '书桌', '操作台', '碗', '狗', '猫')
PERSON_HEADS = ('人', '孩子', '老人', '妈妈', '爸爸', '阿姨', '叔叔',
                '爷爷', '奶奶', '用户', '女孩', '男孩', '小朋友',
                '女性', '男性', '女人', '男人', '成年人', '成人')


def _people_surface_phrase(name):
    """Remove only grammatical deixis, never an entity predicate.

    A demonstrative does not itself prove uniqueness: the selection contract
    still evaluates the entire matching entity set. Unknown noun/modifier
    combinations remain intact for explicit interpretation review.
    """
    current = re.fullmatch(r'(?:这里|此处|(?:当前)?视野(?:里|内|中))(?:的)?(?:所有|全部)?(?:人|人物|各位|人们)', name)
    if current:
        return '视野内所有人'
    for prefix in ('那一个', '这一个', '那个', '这个', '那位', '这位', '那名', '这名'):
        if name.startswith(prefix):
            remainder = name[len(prefix):]
            if remainder and remainder.endswith(PERSON_HEADS):
                return remainder
    return name


def explicit_nonentity_reference(ref, shared):
    """Recognize definite public-contract errors, not unknown identities.

    Place-only and question/action-only strings do not supply OBSERVE.target;
    do not silently infer people from query_type or from an empty scene.
    """
    name = ref.strip()
    locations = {value for loc in shared['Semantic_Map']['locations']
                 for value in [loc['location_id'], loc['name'], *loc['aliases']]}
    if name in locations:
        return 'BARE_LOCATION'
    if re.fullmatch(r'(?:正在|在)?做什么(?:[？?])?', name):
        return 'QUESTION_WITHOUT_TARGET'
    return None


@lru_cache(maxsize=1)
def _public_view_location_aliases():
    shared = json.loads((Path(__file__).resolve().parent.parent /
                         '提示词与接口配置/shared_context.json').read_text())
    locations = {loc['location_id']: loc for loc in shared['Semantic_Map']['locations']}
    result = {}
    for view, capability in shared['Observation_Capabilities'].items():
        loc = locations[capability['location_id']]
        result[view] = set([loc['name'], *loc['aliases']])
    return result


@lru_cache(maxsize=1)
def _public_view_people_references():
    result = {}
    for view, names in _public_view_location_aliases().items():
        result[view] = {name + suffix for name in names
                        for suffix in ('的人', '里的人', '内的人', '中的人',
                                       '里的所有人', '内的所有人')}
    return result


def canonical_reference(ref, view_id=None):
    """Normalize explicit synonyms without erasing color, identity or location."""
    name = _people_surface_phrase(ref.strip())
    deictic = re.match(r'^(?:这里|此处|(?:当前)?视野(?:里|内|中))(?:的)?(.+)$', name)
    if deictic and deictic.group(1).endswith(PERSON_HEADS):
        name = deictic.group(1)
    name = REFERENCE_ALIASES.get(name, name)
    name = re.sub(r'穿着?([红蓝灰白黑绿黄紫橙])色(?:衣服|上衣)的', r'\1衣', name)
    name = re.sub(r'([红蓝灰白黑绿黄紫橙])色(?:衣服|上衣)的', r'\1衣', name)
    name = name.replace('儿童', '孩子')
    # Keep a qualified reference qualified: 红色通知牌 becomes 红色通知卡.
    for alias in ('通知牌', '安静标识'):
        if name.endswith(alias):
            name = name[:-len(alias)] + REFERENCE_ALIASES[alias]
            break
    if view_id:
        if name in _public_view_people_references().get(view_id, set()):
            return '视野内所有人'
        # Same-view location + a person predicate is compositional. Strip only
        # this view's location; keep every color, identity and subregion term.
        for location in sorted(_public_view_location_aliases().get(view_id, ()), key=len, reverse=True):
            for ending in ('里的', '内的', '中的', '的'):
                prefix = location + ending
                if name.startswith(prefix):
                    remainder = _people_surface_phrase(name[len(prefix):])
                    if remainder.endswith(PERSON_HEADS):
                        name = remainder
                    break
            else:
                continue
            break
        # Same-view location prefixes add no new object scope. Preserve every
        # remaining modifier, and never remove another location's name.
        for location in sorted(_public_view_location_aliases().get(view_id, ()), key=len, reverse=True):
            for prefix in (location + '里的', location + '内的', location + '的', location):
                if name.startswith(prefix) and object_class(name[len(prefix):]):
                    name = name[len(prefix):]
                    break
            else:
                continue
            break
        for region in OBJECT_REGIONS.get(view_id, ()):
            prefix = region + '的'
            if name.startswith(prefix) and object_class(name[len(prefix):]):
                name = name[len(prefix):]
                break
    return REFERENCE_ALIASES.get(name, name)


def object_class(ref):
    """Recognize a bounded object head, not incidental words inside people refs."""
    name = canonical_reference(ref)
    for word in OBJECT_CLASSES:
        if name.endswith(word):
            return word
    return None


def is_people_reference(ref):
    """A positive, bounded person predicate; unknown nouns are never people.

    Elliptical labels and proper names need their own independent bindings.
    Empty-room facts cannot establish what an unparsed reference denotes.
    """
    name = canonical_reference(ref)
    if name in {'视野内所有人', '红衣人', '蓝衣人', '旁人'}:
        return True
    if name.startswith(('请', '帮我', '告诉', '观察', '看看', '寻找', '找到', '跟随', '统计', '数一下', '去找')):
        return False
    if object_class(name) is not None or any(token in name for token in
            ('?', '？', '有没有', '是否', '多少', '什么', '谁', '告诉我', '看看有没有')):
        return False
    heads = ('孩子', '妈妈', '爸爸', '老人', '阿姨', '叔叔', '爷爷', '奶奶', '用户', '那位')
    for head in heads:
        if name.endswith(head):
            modifier = name[:-len(head)]
            return (not modifier or modifier.endswith('的')
                    or modifier in {'红衣', '蓝衣', '小', '大', '小朋友中的'})
    return name.endswith('的人') and len(name) > len('的人')


def outside_declared_object_region(ref, view_id):
    """Reject explicit contradictory scope; unknown qualifiers remain intact."""
    name = canonical_reference(ref)
    if not object_class(name):
        return False
    if any(term in name for term in ('之外', '以外', '外面的', '桌下', '台下')):
        return True
    regions = {region for values in OBJECT_REGIONS.values() for region in values}
    allowed = OBJECT_REGIONS.get(view_id, ())
    for region in sorted(regions, key=len, reverse=True):
        if name.startswith(region + '的'):
            return region not in allowed
    return False


def completed_target_bindings(trace, shared):
    """Bind a bounded clothing ellipsis using completed public dialogue only.

    A previous ambiguous SINGLE observation supplies the unchanged person head;
    a successful TARGET_REF reply supplies only the clothing modifier. Neither
    clarification nor these bindings establish visual presence or uniqueness.
    Unknown grammar is left unchanged. No task ID, world or expected answer is
    consulted, and a needless ASK after RESOLVED cannot establish a binding.
    """
    from observation_targets import canonical_reference
    from semantic_query import compile_query
    pending = None
    records = []
    heads = '孩子|女孩|男孩|成年人|老人|女性|男性|女人|男人|妈妈|爸爸|爷爷|奶奶|阿姨|叔叔'
    colors = '红蓝灰白黑绿黄紫橙'
    for index, entry in enumerate(trace):
        decision = entry['decision']
        feedback = entry.get('feedback') or entry.get('result') or {}
        if decision.get('skill') == 'WAIT':
            pending = None
        if decision.get('skill') == 'OBSERVE':
            pending = None
            args = decision['args']
            if (feedback.get('status') == 'SUCCESS'
                    and args['target']['selection'] == 'SINGLE'
                    and feedback.get('data', {}).get('resolution') == 'AMBIGUOUS'):
                try:
                    ir = compile_query(args, shared)
                except (ValueError, KeyError):
                    continue
                match = re.fullmatch(r'(?:([' + colors + r'])衣)?(' + heads + r')', ir['target_ref'])
                if match:
                    pending = {'observation_index': index, 'view_id': ir['view_id'],
                               'target_region': ir.get('target_region'), 'base_ref': ir['target_ref'],
                               'base_color': match.group(1), 'person_head': match.group(2)}
        if decision.get('decision') != 'ASK':
            continue
        if (not pending or decision.get('reply_spec', {}).get('kind') != 'TARGET_REF'
                or feedback.get('status') != 'SUCCESS'):
            continue
        data = feedback.get('data', {})
        if (data.get('reply_spec') != decision['reply_spec']
                or data.get('question') != decision.get('question')
                or not isinstance(data.get('value'), str)):
            continue
        reply = data['value'].strip()
        color = re.fullmatch(r'(?:穿着?|身穿)?([' + colors + r'])(?:色)?(?:衣服|上衣|衣)(?:的)?', reply)
        if not color or pending['base_color'] not in {None, color.group(1)}:
            continue
        records.append({**pending, 'ask_index': index, 'reply_ref': reply,
                        'reply_canonical': canonical_reference(reply, pending['view_id']),
                        'resolved_ref': canonical_reference('穿' + color.group(1) + '衣服的' + pending['person_head'], pending['view_id']),
                        'source': 'COMPLETED_AMBIGUOUS_OBSERVATION_AND_TARGET_REF_REPLY'})
        pending = None
    return records


def bind_target_references(value, bindings, event_index=None):
    """Return an interpretation copy with eligible elliptical OBSERVE refs bound.

    event_index is the index of an actual event; a binding only applies after
    its ASK. None is for authored obligations, never for prior actual events.
    Conflicting heads for the same reply/scope remain unbound conservatively.
    The stored model arguments and feedback must not be replaced by this view.
    """
    from observation_targets import canonical_reference
    if isinstance(value, list):
        return [bind_target_references(item, bindings, event_index) for item in value]
    if not isinstance(value, dict):
        return deepcopy(value)
    result = {key: bind_target_references(item, bindings, event_index) for key, item in value.items()}
    if not (isinstance(result.get('target'), dict) and isinstance(result.get('scope'), dict)
            and isinstance(result.get('query'), dict)):
        return result
    target, view = result['target'], result['scope'].get('view_id')
    if target.get('selection') != 'SINGLE' or not isinstance(target.get('ref'), str):
        return result
    raw = target['ref']
    canonical = canonical_reference(raw, view)
    eligible = [b for b in bindings if b['view_id'] == view and b['target_region'] is None
                and canonical == b['reply_canonical']
                and (event_index is None or event_index > b['ask_index'])]
    # An explicit place/region/color/person head is never deleted to force a
    # match. Only the exact bounded modifier form may inherit the missing head.
    if not re.fullmatch(r'(?:穿着?|身穿)?[红蓝灰白黑绿黄紫橙](?:色)?(?:衣服|上衣|衣)(?:的)?', raw):
        return result
    resolved = {b['resolved_ref'] for b in eligible}
    if len(resolved) == 1:
        result['target']['ref'] = resolved.pop()
    return result


def bind_completed_observation(args, events, shared):
    """Interpret only completed public clarification history; preserve raw input."""
    if not events:
        return args
    return bind_target_references(args, completed_target_bindings(events, shared), len(events))
