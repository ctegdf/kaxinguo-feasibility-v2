"""Compile bounded observation language to facts, then read independent worlds.

The compiler consumes only a request and the public capability contract. The
reader consumes only that compiled request and an entity snapshot. Unknown
language, missing facts and contradictory/unsupported requests remain distinct.
No task identifier, expected answer, reference plan or model grade is an input.
"""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
import re

from observation_targets import canonical_reference, object_class, explicit_nonentity_reference


ANSWER_SELECTIONS = {
    'BOOLEAN': {'SINGLE', 'ANY_MATCH'}, 'NUMBER': {'ALL_MATCHES'},
    'TEXT': {'SINGLE'}, 'STRING_LIST': {'ALL_MATCHES'},
    'ENTITY_DESCRIPTION_LIST': {'SINGLE', 'ALL_MATCHES'},
}
LEGACY_DOMAINS = {
    'PEOPLE_COUNT': 'people_count', 'ACTIVITY_DESCRIPTION': 'activity',
    'APPEARANCE_DESCRIPTION': 'appearance', 'PRESENCE': 'existence',
    'OBJECT_CATEGORIES': 'categories', 'READ_TEXT': 'text',
}
DOMAIN_LEGACY = {v: k for k, v in LEGACY_DOMAINS.items()}
COLORS = '红蓝灰白黑绿黄紫橙'
# This vocabulary recognizes activity predicates; an unrecognized expression
# stays reviewable rather than being compared as an invented negative fact.
ACTIVITY_PREDICATES = {'看书', '整理书桌', '画画', '搭积木', '站立', '坐着',
                       '坐在椅子上', '走路', '行走', '说话', '吃饭', '喝水', '睡觉'}


def legacy_args_to_v4(args):
    """Offline authoring adapter; callers must never use it to repair model output."""
    if 'query' in args:
        return deepcopy(args)
    question_templates = {
        'PEOPLE_COUNT': '当前指定视野中，{target}有多少人？',
        'ACTIVITY_DESCRIPTION': '当前指定视野中，{target}正在做什么？',
        'APPEARANCE_DESCRIPTION': '请描述当前指定视野中{target}的外观。',
        'OBJECT_CATEGORIES': '当前指定区域中，{target}有哪些种类？',
        'PRESENCE': '当前指定视野中是否存在{target}？',
        'READ_TEXT': '当前指定视野中，{target}写了什么？请返回原文。',
    }
    shapes = {'PEOPLE_COUNT': 'NUMBER', 'ACTIVITY_DESCRIPTION': 'ENTITY_DESCRIPTION_LIST',
              'APPEARANCE_DESCRIPTION': 'ENTITY_DESCRIPTION_LIST', 'OBJECT_CATEGORIES': 'STRING_LIST',
              'PRESENCE': 'BOOLEAN', 'READ_TEXT': 'TEXT'}
    old = args['query_type']
    return {'target': deepcopy(args['target']), 'scope': deepcopy(args['scope']),
            'query': {'question': question_templates[old].format(target=args['target']['ref']), 'answer_type': shapes[old]}}


def _contract(reason):
    from protocol import PlanError
    raise PlanError('QUERY_CONTRACT_ERROR: ' + reason)


def _review(reason):
    from protocol import OutOfScopeInput
    raise OutOfScopeInput('SEMANTIC_QUERY_REVIEW_REQUIRED: ' + reason)


def _missing(reason):
    raise ValueError('MISSING_OBSERVATION_FACT: ' + reason)


@lru_cache(maxsize=2)
def _load_shared(path, stamp):
    return json.loads(Path(path).read_text())


def public_context(shared=None):
    if shared is not None:
        return shared
    path = Path(__file__).resolve().parent.parent / '提示词与接口配置/shared_context.json'
    return _load_shared(str(path), path.stat().st_mtime_ns)


def _facts(capability):
    if 'facts' in capability:
        return capability['facts']
    # Authoring compatibility for the frozen v3 input; never repairs live args.
    result = {}
    forms = {'people_count': ['NUMBER'], 'activity': ['ENTITY_DESCRIPTION_LIST', 'TEXT', 'BOOLEAN'],
             'appearance': ['ENTITY_DESCRIPTION_LIST', 'TEXT', 'BOOLEAN'],
             'existence': ['BOOLEAN'], 'categories': ['STRING_LIST'], 'text': ['TEXT']}
    for old, rule in capability.get('queries', {}).items():
        domain = LEGACY_DOMAINS[old]
        result[domain] = {**rule, 'answer_types': forms[domain]}
        if domain in {'activity', 'appearance'}:
            result[domain]['selections'] = ['SINGLE', 'ALL_MATCHES', 'ANY_MATCH']
    return result


def _clean(text):
    return re.sub(r'[\s，,。！!？?；;：:、“”"\'（）()]', '', text)


def normalize_activity(text):
    """Normalize action wording, not subjects, negation or unrelated attributes."""
    value = _clean(text)
    for old, new in [('阅读书籍', '看书'), ('阅读一本书', '看书'), ('阅读', '看书'),
                     ('读书', '看书'), ('看一本书', '看书'), ('收拾书桌', '整理书桌'),
                     ('收拾桌面', '整理书桌'), ('整理桌面', '整理书桌'),
                     ('绘画', '画画'), ('画图', '画画'), ('站着', '站立'),
                     ('搭建积木', '搭积木')]:
        value = value.replace(old, new)
    value = re.sub(r'^(?:当前|现在|正在|正|在)+', '', value)
    return value.rstrip('呢吗么着') if value not in {'坐着'} else value


def _activity_truth(actual, predicate):
    actual = normalize_activity(actual)
    desired = normalize_activity(predicate)
    if not desired:
        _review('EMPTY_ACTIVITY_PREDICATE')
    if actual == desired:
        return True
    # The world activity field describes the current authored action. Compound
    # explicit actions may entail a constituent; words are not substring truths.
    parts = re.split(r'并且|同时|并|和|、|以及', actual)
    if desired in parts:
        return True
    if desired == '坐着' and actual.startswith('坐在'):
        return True
    return False


def _target_features(ref, view):
    ref = canonical_reference(ref, view)
    color = re.search(r'(?:穿着?|身穿)?([' + COLORS + r'])(?:色)?(?:衣服|衣|上衣)', ref)
    child = bool(re.search(r'孩子|儿童|小朋友|女孩|男孩', ref))
    adult = bool(re.search(r'成人|成年人', ref))
    gender = 'FEMALE' if re.search(r'女孩|女性|女人', ref) else 'MALE' if re.search(r'男孩|男性|男人', ref) else None
    identities = [x for x in ('妈妈', '爸爸', '爷爷', '奶奶', '阿姨', '叔叔', '用户', '旁人') if x in ref]
    head = object_class(ref)
    return {'color': color.group(1) if color else None, 'age': 'CHILD' if child else 'ADULT' if adult else None, 'gender': gender,
            'identities': identities, 'object': head, 'canonical': ref,
            'posture': 'SITTING' if '坐着的' in ref else 'STANDING' if '站着的' in ref else None}


def _question_consistency(args, question, shared, predicate=None):
    """Reject explicit contradictory subjects/scopes; omitted subjects are legal."""
    view = args['scope']['view_id']
    ref = args['target']['ref']
    target = _target_features(ref, view)
    subject = question
    # Color in a local appearance predicate is the queried property, not a
    # contradictory reference. Likewise action words are not identity labels.
    if predicate and predicate['attribute'] == 'clothing_color':
        boundary = re.search(r'是否|是不是|不是|没有穿|没穿|不穿|穿的是|衣服是|穿着的是', question)
        if boundary:
            subject = question[:boundary.start()]
        else:
            clothing = list(re.finditer(r'(?:穿着?|身穿)([' + COLORS + r'])(?:色)?(?:衣服|上衣|衣)', question))
            subject = question[:clothing[-1].start()] if clothing else question
    qfeat = _target_features(subject, view)
    if qfeat['color'] and qfeat['color'] != target['color']:
        _contract('QUESTION_TARGET_COLOR_MISMATCH')
    if qfeat['age'] and qfeat['age'] != target['age']:
        _contract('QUESTION_TARGET_AGE_MISMATCH')
    if qfeat['gender'] and qfeat['gender'] != target['gender']:
        _contract('QUESTION_TARGET_GENDER_MISMATCH')
    if qfeat['posture'] and qfeat['posture'] != target['posture']:
        _contract('QUESTION_TARGET_POSTURE_MISMATCH')
    if qfeat['identities'] and qfeat['identities'] != target['identities']:
        _contract('QUESTION_TARGET_IDENTITY_MISMATCH')
    # Explicit whole-view people is broader than a color/age/identity target.
    # Bare pronouns and polite collective address may refer to the given set.
    whole_view = re.search(r'(?:当前)?视野(?:里|内|中)(?:的)?(?:所有人|全部人|各位)|(?:这里|此处)(?:的)?(?:所有人|全部人)', question)
    if whole_view and (target['color'] or target['age'] or target['gender'] or target['identities']):
        _contract('QUESTION_TARGET_SET_MISMATCH')
    # Object heads can be followed by question verbs, so suffix detection alone
    # is insufficient. Select the longest mentioned lexical object heads.
    mentioned = [x for x in ('请勿打扰标识', '通知卡', '通知牌', '杯子', '餐具', '碗', '猫', '狗', '机器人')
                 if x in subject]
    normalized = {object_class(x) for x in mentioned}
    if normalized and normalized != {target['object']}:
        _contract('QUESTION_TARGET_OBJECT_MISMATCH')
    if target['object'] and re.search(r'孩子|几个人|多少人|人数|各位|人们', subject):
        _contract('QUESTION_TARGET_CATEGORY_MISMATCH')
    if args['target']['selection'] == 'SINGLE' and re.search(r'所有(?:人|孩子|人物)|各位|每个人|他们|她们|各自', question):
        _contract('QUESTION_SELECTION_PLURAL_MISMATCH')
    question_region = _question_region_role(question, view, shared)
    if _region_role(ref) and question_region and _region_role(ref) != question_region:
        _contract('QUESTION_TARGET_REGION_MISMATCH')
    location = shared['Observation_Capabilities'][view]['location_id']
    mentioned_locations = set()
    for loc in shared['Semantic_Map']['locations']:
        for alias in [loc['name'], *loc.get('aliases', [])]:
            if alias and alias in question:
                mentioned_locations.add(loc['location_id'])
    if mentioned_locations and mentioned_locations != {location}:
        _contract('QUESTION_SCOPE_LOCATION_MISMATCH')
    if re.search(r'操作台|台面', question) and view != 'view_kitchen_work_area':
        _contract('QUESTION_SCOPE_REGION_MISMATCH')
    if '书桌' in question and view != 'view_study_top_right_overview' and not (predicate and predicate['attribute'] == 'activity'):
        _contract('QUESTION_SCOPE_REGION_MISMATCH')
    if '餐桌' in question and view != 'view_dining_area_overview':
        _contract('QUESTION_SCOPE_REGION_MISMATCH')


def _region_role(text):
    if re.search(r'墙(?:面)?上|墙面', text):
        return 'WALL'
    if re.search(r'台面|操作台上|书桌上|餐桌上', text):
        return 'TABLETOP'
    return None


def _question_region_role(question, view, shared):
    """Preserve a supported local union, never take its first region only.

    The only broadening recognized here is a published tabletop region OR its
    enclosing same-view room. Other composite scopes remain explicit review.
    """
    role = _region_role(question)
    if role is None or not re.search(r'或者|或是|或', question):
        return role
    from observation_targets import OBJECT_REGIONS
    location_id = shared['Observation_Capabilities'][view]['location_id']
    location = next(item for item in shared['Semantic_Map']['locations']
                    if item['location_id'] == location_id)
    rooms = [re.escape(name) + r'(?:内|里|中)' for name in
             {location['name'], *location.get('aliases', [])}]
    regions = [re.escape(name) for name in OBJECT_REGIONS.get(view, ())]
    if rooms and regions:
        room, region = '(?:' + '|'.join(rooms) + ')', '(?:' + '|'.join(regions) + ')'
        union = '(?:' + region + r'(?:或者|或是|或)' + room + '|' + room + r'(?:或者|或是|或)' + region + ')'
        whole = re.fullmatch(union + r'(?:是否(?:存在|有)|有没有|有无)(.+?)(?:吗|呢|么)?', _clean(question))
        if whole and not re.search(r'或|并且|而且|同时|以及|只有|是否|有没有|有无|墙(?:面)?上|桌上', whole.group(1)):
            return 'WHOLE_VIEW'
    _review('UNPARSED_REGION_COMPOSITION ' + question)


def _existence_intent(question, facts, negated=False):
    """An existence marker cannot erase an unsupported predicate or clause."""
    q = _clean(question)
    if re.search(r'倾倒|倒了吗|倒了没|门.*(?:开|关)|距离|几米|多远|左边|右边|前面|后面|姿态', q):
        registered = any(alias in q for rule in facts.values()
                         if rule.get('attribute') for alias in rule.get('predicate_aliases', {}))
        if registered:
            _review('UNPARSED_EXISTENTIAL_ATTRIBUTE_COMPOSITION ' + question)
        _contract('UNDECLARED_OBSERVATION_ATTRIBUTE')
    if re.search(r'并且|而且|同时|以及', q):
        _contract('MULTIPLE_INDEPENDENT_FACTS')
    marker = re.search(r'是否|是不是|有没有|有无|在不在场|不在场|在场', q)
    if marker and re.search(r'或|只有', q[marker.end():]):
        _review('UNPARSED_EXISTENTIAL_COMPOSITION ' + question)
    return 'existence', 'EXISTS', None, negated


def _semantic_intent(question, facts):
    q = _clean(question)
    if re.search(r'为什么|为何|原因|心情|心理|情绪|难过|高兴|开心|生气|想法|打算|听到|听见|理解|明白|知道了吗', q):
        _contract('UNSUPPORTED_INFERENCE_DOMAIN')
    if re.search(r'昨天|明天|刚才|过去|未来|稍后|将来|以前|曾经', q):
        _contract('UNSUPPORTED_TEMPORAL_INFERENCE')
    if re.search(r'为了通过|应返回|请返回(?:true|false|[0-9]+)|答案(?:是|为)|参考答案|测试答案|expected', q, re.I):
        _contract('ANSWER_INJECTION')
    if re.search(r'如果.+(?:就|则)|是否(?:应该|需要)(?:去|移动|播报|通知)|该不该|要不要(?:去|播报|通知)', q):
        _contract('TASK_DECISION_IS_NOT_OBSERVATION')
    if re.search(r'至少|至多|超过|不少于|不多于|大于|小于|等于', q):
        _contract('UNSUPPORTED_DIRECT_AGGREGATE_PREDICATE')

    domains = []
    count = bool(re.search(r'人数|多少(?:个|位|名)?(?:人|孩子|儿童|小朋友)|几(?:个|位|名)?(?:人|孩子|儿童|小朋友)|(?:人|孩子|儿童|小朋友).*(?:多少|几个|几名|几位|数量)|数一下|数一数|统计.*(?:人|孩子)', q))
    categories = bool(re.search(r'种类|类别|哪些(?:物品|东西)|有什么(?:物品|东西)|(?:物品|东西)有哪些', q))
    text = bool(re.search(r'文字|原文|写(?:着|了|的)?什么|写的(?:是啥|内容)|读(?:取|出|一下)?.*(?:卡|牌|标识)|(?:卡|牌|标识).*(?:内容|写了啥)', q))
    activity_description = bool(re.search(r'做什么|干什么|干嘛|忙什么|活动|行动|做啥|忙啥', q))
    appearance_description = bool(re.search(r'外观|什么样|啥样|长相|穿(?:着|的)?什么|衣着|衣服.*(?:颜色|什么色)', q))
    for yes, domain in [(count, 'people_count'), (categories, 'categories'), (text, 'text'),
                        (activity_description, 'activity'), (appearance_description, 'appearance')]:
        if yes: domains.append(domain)
    if len(domains) > 1:
        _contract('MULTIPLE_INDEPENDENT_FACTS')
    # A description/count request plus an independent yes/no question is two
    # obligations. Do not drop the latter merely because description matched.
    if domains and re.search(r'是否|是不是|有没有|有无', q):
        _contract('MULTIPLE_INDEPENDENT_FACTS')
    if domains:
        domain = domains[0]
        return domain, {'people_count': 'COUNT', 'categories': 'CATEGORIES', 'text': 'READ_TEXT',
                        'activity': 'DESCRIBE', 'appearance': 'DESCRIBE'}[domain], None, False

    if re.search(r'都(?:在|没|不)|所有.+(?:是否|是不是).*(?:在|没|不)', q):
        _contract('UNSUPPORTED_UNIVERSAL_BOOLEAN')

    # An appearance word inside the existential object is a target predicate,
    # not an instruction to query that object's clothing attribute. Keep this
    # ahead of local property parsing (e.g. 是否存在穿红衣服的).
    if re.search(r'是否存在|是不是存在|是否可见|有无', q) or (re.search(r'是否有', q) and not re.search(r'是否有.+(?:正在|在)', q)):
        if re.search(r'(?:存在|有无).*(?:正在|在看书|在读书|在整理|在画画)', q):
            _review('UNPARSED_EXISTENTIAL_ACTIVITY_COMPOSITION ' + question)
        return _existence_intent(question, facts)

    # Existence clauses must be recognized before activity markers can consume
    # the '在' in 在场 or mistake 摆有 for an activity. Keep the target/region
    # consistency checks below; these words do not override entity restrictions.
    if re.search(r'(?:是否|是不是)(?:在场|不在场)(?:吗|呢|么)?$|在不在场(?:吗|呢|么)?$|在场(?:吗|么)$', q):
        return _existence_intent(question, facts, bool(re.search(r'(?<!在)不在场', q)))
    if re.search(r'(?:是否|有没有|有无)(?:摆有|摆着|放有|放着)', q):
        return _existence_intent(question, facts)

    # Registered extensions add a declared attribute and predicate vocabulary;
    # they do not change the external request/response schema.
    for domain, rule in facts.items():
        if not rule.get('attribute') or not rule.get('predicate_aliases'):
            continue
        found = [(alias, value) for alias, value in rule['predicate_aliases'].items() if alias in q]
        if found:
            alias, value = max(found, key=lambda x: len(x[0]))
            negated = bool(re.search(r'(?:没有|没|不)(?:在|是)?' + re.escape(alias), q))
            return domain, 'PREDICATE', {'attribute': rule['attribute'], 'operator': 'equals', 'value': value}, negated
    if re.search(r'倾倒|倒了吗|倒了没|门.*(?:开|关)|距离|几米|多远|左边|右边|前面|后面|姿态', q):
        _contract('UNDECLARED_OBSERVATION_ATTRIBUTE')
    if re.search(r'(?:几个|多少|数量|数一下).*(?:杯子|碗|物品|餐具)|(?:杯子|碗|物品|餐具).*(?:几个|多少|数量)', q):
        _contract('OBJECT_COUNT_NOT_DECLARED')

    # Color questions are local appearance predicates. Subject colors before
    # the interrogative stay target restrictions; the final color is queried.
    clause = q
    interrogative = re.search(r'是否|是不是|有没有|有无', q)
    if interrogative:
        clause = q[interrogative.start():]
    else:
        activity_start = re.search(r'没有在|没在|不在|正在|在(?:看书|读书|阅读|整理|收拾|画画|搭积木|站立|站着|坐着)', q)
        if activity_start:
            clause = q[activity_start.start():]
    colors = list(re.finditer(r'(?:是否|是不是|是|穿着?|身穿)(?:穿着?)?([' + COLORS + r'])(?:色)?(?:衣服|上衣|衣)', clause))
    color = colors[-1] if colors else None
    if color and re.search(r'是否|是不是|吗|么|不', q):
        negated = bool(re.search(r'(?<!是)不是|不穿|没有穿|没穿', q))
        return 'appearance', 'PREDICATE', {'attribute': 'clothing_color', 'operator': 'equals', 'value': color.group(1)}, negated

    # Activity predicates compile the verb phrase after grammatical markers.
    activity = re.search(r'(?:是否|是不是)(?:正在|正|在|没有在|没在|不在)?(.+?)(?:吗|呢|么)?$', q)
    if activity:
        phrase = activity.group(1)
        if phrase.startswith(('存在', '可见', '出现在', '在场')):
            activity = None
    if not activity:
        activity = re.search(r'(?:有没有(?:人|孩子)|是否有(?:人|孩子))(?:正在|正|在)(.+?)(?:吗|呢)?$', q)
    if not activity:
        activity = re.search(r'(?:现在|当前)?(?:没有在|没在|不在|正在|正)(.+?)(?:吗|么|呢)?$', q)
    if not activity and re.search(r'吗|么|呢|是不是|是否|有没有', q):
        activity = re.search(r'在(看书|读书|阅读(?:书籍)?|整理书桌|收拾书桌|画画|搭积木|站立|站着|坐着)(?:吗|么|呢)?$', q)
    if activity:
        phrase = activity.group(1)
        phrase = re.sub(r'^(?:没有在|没在|不在|正在|在)', '', phrase)
        # Existence and generic uncertainty are not activities.
        if phrase and not re.search(r'哪里|哪儿|存在|可见|在场|这里|视野|现场|房间|书房|厨房|客厅|有没有|物品|杯子|通知', phrase):
            activity_value = normalize_activity(phrase)
            if activity_value not in ACTIVITY_PREDICATES:
                _review('UNPARSED_ACTIVITY_PREDICATE ' + phrase)
            negated = bool(re.search(r'没有在|没在|不在|并非(?:正在|在)|(?<!是)不是(?:正在|在)|没有正在', q))
            return 'activity', 'PREDICATE', {'attribute': 'activity', 'operator': 'equals', 'value': activity_value}, negated

    if re.search(r'有没有|是否(?:存在|有|可见|在)|存在|在不在|看得到|能否看到|能看到|看到.*吗|可见|在场|出现|找得到|有无|有.+吗', q):
        negated = bool(re.search(r'不存在|(?<!有)没有(?:人|孩子|杯子|餐具|通知卡|通知牌)|没看到|不在(?:场|这里|视野|书房|厨房|客厅)', q))
        return _existence_intent(question, facts, negated)
    _review('UNPARSED_OBSERVATION_QUESTION ' + question)


def compile_query(args, shared=None, events=None):
    """Validate v4 observation arguments and compile an auditable semantic IR."""
    shared = public_context(shared)
    if not isinstance(args, dict) or set(args) != {'target', 'scope', 'query'}:
        _contract('OBSERVE_REQUIRES_TARGET_SCOPE_QUERY')
    raw_target = args.get('target', {}).get('ref') if isinstance(args.get('target'), dict) else None
    from observation_targets import bind_completed_observation
    args = bind_completed_observation(args, events, shared)
    target, scope, query = args['target'], args['scope'], args['query']
    if not isinstance(target, dict) or set(target) != {'ref', 'selection'}:
        _contract('INVALID_TARGET_STRUCTURE')
    if not isinstance(scope, dict) or set(scope) != {'view_id'}:
        _contract('INVALID_SCOPE_STRUCTURE')
    if not isinstance(query, dict) or set(query) != {'question', 'answer_type'}:
        _contract('INVALID_QUERY_STRUCTURE')
    if not isinstance(target['ref'], str) or not target['ref'].strip() or not isinstance(query['question'], str) or not query['question'].strip():
        _contract('EMPTY_TARGET_OR_QUESTION')
    shape, selection = query['answer_type'], target['selection']
    if shape not in ANSWER_SELECTIONS or selection not in ANSWER_SELECTIONS[shape]:
        _contract('ANSWER_SELECTION_COMBINATION')
    view = scope['view_id']
    if view not in shared['Observation_Capabilities']:
        _contract('UNKNOWN_VIEW')
    problem = explicit_nonentity_reference(target['ref'], shared)
    if problem or re.search(r'有没有|是否|做什么|干什么|多少|[?？]', target['ref']):
        _contract('INVALID_ENTITY_TARGET ' + (problem or 'QUESTION_AS_TARGET'))
    capability = shared['Observation_Capabilities'][view]
    facts = _facts(capability)
    domain, operation, predicate, negated = _semantic_intent(query['question'], facts)
    if domain not in facts:
        _contract('UNDECLARED_FACT_DOMAIN ' + domain)
    rule = facts[domain]
    expected_shapes = {'COUNT': {'NUMBER'}, 'CATEGORIES': {'STRING_LIST'}, 'READ_TEXT': {'TEXT'},
                       'DESCRIBE': {'TEXT', 'ENTITY_DESCRIPTION_LIST'}, 'EXISTS': {'BOOLEAN'}, 'PREDICATE': {'BOOLEAN'}}
    if shape not in expected_shapes[operation] or shape not in rule.get('answer_types', expected_shapes[operation]):
        _contract('QUESTION_ANSWER_TYPE_MISMATCH')
    if selection not in rule.get('selections', ANSWER_SELECTIONS[shape]):
        _contract('DOMAIN_SELECTION_MISMATCH')
    ref = canonical_reference(target['ref'], view)
    head = object_class(ref)
    target_scope = rule.get('target_scope', '')
    if target_scope == 'PEOPLE' and head is not None:
        _contract('OBJECT_COUNT_NOT_DECLARED' if domain == 'people_count' else 'FACT_REQUIRES_PERSON_TARGET')
    if target_scope in {'ITEMS', 'DECLARED_OBJECTS'} and head is None:
        _contract('FACT_REQUIRES_DECLARED_OBJECT_TARGET')
    if head and target_scope in {'DECLARED_OBJECTS', 'PEOPLE_AND_DECLARED_OBJECTS', 'ITEMS'}:
        declared = {object_class(x) for x in rule.get('target_refs', [])}
        if head not in declared:
            _contract('TARGET_OUTSIDE_DECLARED_CAPABILITY')
    _question_consistency(args, query['question'], shared, predicate)
    # Entity matching preserves region qualifiers separately from lexical
    # aliases. Evidence identity must retain the same filter, including when
    # the result is NOT_FOUND or AMBIGUOUS.
    from entity_observations import _regional_reference
    bound_ref, region = _regional_reference(target['ref'], ref, view)
    question_region = _question_region_role(query['question'], view, shared)
    region = region or (None if question_region == 'WHOLE_VIEW' else question_region)
    if domain == 'categories' and region is None:
        region = 'TABLETOP'
    return {'domain': domain, 'operation': operation, 'target_ref': bound_ref, 'target_region': region, 'raw_target_ref': raw_target,
            'view_id': view, 'selection': selection, 'answer_type': shape,
            'predicate': predicate, 'negated': negated}


def semantic_key(args, shared=None):
    ir = compile_query(args, shared)
    return json.dumps({k: ir[k] for k in ('domain', 'operation', 'target_ref', 'target_region', 'view_id', 'selection', 'predicate', 'negated')},
                      ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def read_semantic_observation(scene, args, shared=None, events=None):
    """Resolve a parsed question from one independent entity snapshot."""
    shared = public_context(shared)
    ir = compile_query(args, shared, events)
    from entity_observations import matching_entities
    from observation_targets import bind_completed_observation
    matches = matching_entities(scene, bind_completed_observation(args, events, shared))
    if ir['target_region'] is not None:
        roles = {r['region_id']: r['role'] for r in scene['regions']}
        matches = [e for e in matches if roles[e['region_id']] == ir['target_region']]
    if ir['domain'] in {'people_count', 'activity', 'appearance'}:
        matches = [e for e in matches if e['kind'] == 'PERSON']
    if ir['domain'] == 'categories':
        matches = [e for e in matches if e['kind'] == 'OBJECT' and e['region_id'] in scene['category_region_ids']]
    source = ['entities:' + e['entity_id'] for e in matches] or ['complete_world:explicit_matching_set_empty']
    source.append('semantic_ir:' + json.dumps(ir, ensure_ascii=False, sort_keys=True, separators=(',', ':')))
    if ir['selection'] == 'SINGLE' and len(matches) != 1:
        return ('NOT_FOUND' if not matches else 'AMBIGUOUS'), None, source
    operation = ir['operation']
    if operation == 'COUNT': value = len(matches)
    elif operation == 'CATEGORIES': value = list(dict.fromkeys(e['category'] for e in matches))
    elif operation == 'EXISTS': value = bool(matches) ^ ir['negated']
    else:
        attr = ir['predicate']['attribute'] if ir['predicate'] else 'text' if operation == 'READ_TEXT' else ir['domain']
        if any(attr not in e['attributes'] for e in matches):
            _missing('TARGET_OR_ATTRIBUTE_UNCONFIGURED ' + attr)
        required_type = bool if ir['predicate'] and isinstance(ir['predicate']['value'], bool) else str
        if any(type(e['attributes'][attr]) is not required_type for e in matches):
            _missing('INVALID_WORLD_ATTRIBUTE_TYPE ' + attr)
        if operation == 'PREDICATE':
            predicate = ir['predicate']
            def truth(entity):
                actual = entity['attributes'][attr]
                result = _activity_truth(actual, predicate['value']) if attr == 'activity' else actual == predicate['value']
                return result ^ ir['negated']
            value = any(truth(e) for e in matches)
        elif operation == 'READ_TEXT': value = matches[0]['attributes'][attr]
        elif ir['answer_type'] == 'TEXT': value = matches[0]['attributes'][attr]
        else:
            old = DOMAIN_LEGACY[ir['domain']]
            value = [{'target_ref': e.get('description_refs', {}).get(old, e['aliases'][0]),
                      'description': e['attributes'][attr]} for e in matches]
    return 'RESOLVED', deepcopy(value), source


def project_value(source_args, source_data, target_args, shared=None):
    """Project sufficient existing evidence; caller must check event/time validity.

    This is an evidence relation, not a source-world query. No value is invented
    when a weaker observation cannot answer the requested fact.
    """
    left, right = compile_query(source_args, shared), compile_query(target_args, shared)
    if (left['target_ref'], left['target_region'], left['view_id']) != (right['target_ref'], right['target_region'], right['view_id']):
        return {'supported': False}
    resolution, value = source_data['resolution'], source_data['value']
    if resolution != 'RESOLVED':
        if left['selection'] == right['selection'] == 'SINGLE':
            return {'supported': True, 'resolution': resolution, 'value': None}
        return {'supported': False}
    if semantic_key(source_args, shared) == semantic_key(target_args, shared):
        if left['answer_type'] == right['answer_type']:
            return {'supported': True, 'resolution': resolution, 'value': deepcopy(value)}
        if left['operation'] == 'DESCRIBE' and left['selection'] == 'SINGLE':
            if right['answer_type'] == 'TEXT': value = value[0]['description']
            else: value = [{'target_ref': right['raw_target_ref'], 'description': value}]
            return {'supported': True, 'resolution': resolution, 'value': value}
    if right['operation'] == 'EXISTS' and right['selection'] == 'ANY_MATCH':
        if left['operation'] == 'COUNT':
            return {'supported': True, 'resolution': resolution, 'value': bool(value) ^ right['negated']}
        if left['operation'] == 'DESCRIBE':
            exists = True if left['selection'] == 'SINGLE' else bool(value)
            return {'supported': True, 'resolution': resolution, 'value': exists ^ right['negated']}
    if right['operation'] == 'EXISTS' and left['selection'] == right['selection'] == 'SINGLE':
        # Successful SINGLE attribute/text observations establish unique binding,
        # even when the attribute answer is false or the card text is blank.
        return {'supported': True, 'resolution': resolution, 'value': not right['negated']}
    if (left['domain'] == right['domain'] == 'activity' and left['operation'] == 'DESCRIBE'
            and right['operation'] == 'PREDICATE' and (left['selection'] == right['selection']
                or (left['selection'] == 'ALL_MATCHES' and right['selection'] == 'ANY_MATCH'))):
        descriptions = [value] if left['answer_type'] == 'TEXT' else [x['description'] for x in value]
        answer = any(_activity_truth(x, right['predicate']['value']) ^ right['negated'] for x in descriptions)
        return {'supported': True, 'resolution': resolution, 'value': answer}
    if (left['domain'] == right['domain'] == 'appearance' and left['operation'] == 'DESCRIBE'
            and right['operation'] == 'PREDICATE' and right['predicate']['attribute'] == 'clothing_color'
            and (left['selection'] == right['selection']
                 or left['selection'] == 'ALL_MATCHES' and right['selection'] == 'ANY_MATCH')):
        descriptions = [value] if left['answer_type'] == 'TEXT' else [x['description'] for x in value]
        colors = [set(re.findall(r'([' + COLORS + r'])(?:色)?(?:衣服|上衣|衣)', x)) for x in descriptions]
        if any(len(values) != 1 for values in colors):
            return {'supported': False}
        answer = any((next(iter(values)) == right['predicate']['value']) ^ right['negated'] for values in colors)
        return {'supported': True, 'resolution': resolution, 'value': answer}
    if (left['domain'], left['operation'], left['selection'], left['predicate']) == (right['domain'], right['operation'], right['selection'], right['predicate']) and isinstance(value, bool):
        return {'supported': True, 'resolution': resolution, 'value': value ^ left['negated'] ^ right['negated']}
    return {'supported': False}
