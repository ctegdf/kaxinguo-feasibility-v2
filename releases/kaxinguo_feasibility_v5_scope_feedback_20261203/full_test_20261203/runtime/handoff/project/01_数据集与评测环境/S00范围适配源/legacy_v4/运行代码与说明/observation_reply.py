"""Natural user replies for observation slots; consumes only public context.

Technical answer/selection enums are inferred from the user's information need.
Unknown phrases remain incomplete; known fields are never overwritten.
"""
from copy import deepcopy
import re


def _scope(text, shared):
    from protocol import OutOfScopeInput
    views = {view for alias, view in shared['Observation_Scope_Aliases'].items() if alias in text}
    if not views:
        views = {view for view in shared['Observation_Capabilities'] if view in text}
        for location in shared['Semantic_Map']['locations']:
            if any(alias in text for alias in [location['location_id'], location['name'], *location['aliases']]):
                view = shared['Default_Observation_Views'].get(location['location_id'])
                if view:
                    views.add(view)
    if len(views) > 1:
        raise OutOfScopeInput('CONFLICTING_CLARIFICATION')
    return {'view_id': next(iter(views))} if views else None


def _target(text):
    # Capture modifiers as part of the noun phrase, including spatial limits.
    match = re.search(r'(?:穿(?:着)?[^，,;；]+?(?:孩子|女孩|男孩|的人)|'
                      r'[红蓝灰白黑绿黄紫橙](?:色)?(?:衣服|衣|上衣)(?:的)?(?:孩子|女孩|男孩|人)|'
                      r'视野内所有人|当前视野中的所有人|所有(?:人|孩子|小朋友)|每个(?:人|孩子)|'
                      r'第[0-9一二三四五六七八九十]+(?:位|个)(?:的)?人|坐着的那位|站着的那位|妈妈|爸爸|孩子|老人|女孩|男孩|小朋友|人物|人群|'
                      r'通知卡|通知牌|请勿打扰标识|杯子|餐具|物品)', text)
    if not match:
        return text if re.fullmatch(r'(?:穿(?:着)?|身穿)?[红蓝灰白黑绿黄紫橙](?:色)?(?:衣服|衣|上衣)的', text) else None
    prefix = text[:match.start()]
    # Keep an explicit location/region qualifier; discard only request verbs.
    prefix = re.sub(r'^(?:请|我想|想|要|看看|查看|观察|看|了解)+', '', prefix)
    if prefix and re.fullmatch(r'[^，,;；?？]*(?:里|内|上|旁|中|的)', prefix):
        return prefix + match.group(0)
    return match.group(0)


def parse_observation_reply(text, shared, known=None):
    from protocol import OutOfScopeInput, PlanError
    from semantic_query import _semantic_intent
    known = known or {}
    result = {}
    text = re.sub(r'\s+', '', text).strip('。.!！?？')
    labelled = {}
    for part in re.split(r'[;；,，]', text):
        match = re.fullmatch(r'(目标|范围|内容)[:：=](.+)', part)
        if match:
            key, value = match.groups()
            if key in labelled and labelled[key] != value:
                raise OutOfScopeInput('CONFLICTING_CLARIFICATION')
            labelled[key] = value
    target = labelled.get('目标') or _target(labelled.get('内容', text))
    scope = _scope(labelled.get('范围', text), shared)
    if scope:
        result['scope'] = scope
    content = labelled.get('内容', text)
    # This parser recognises information needs using the same public semantic
    # grammar as OBSERVE, without reading a scene, script, or reference answer.
    facts = {}
    for cap in shared['Observation_Capabilities'].values():
        facts.update(cap['facts'])
    try:
        domain, operation, predicate, negated = _semantic_intent(content, facts)
    except (OutOfScopeInput, PlanError):
        domain = operation = None
    if domain:
        shape = {'COUNT': 'NUMBER', 'CATEGORIES': 'STRING_LIST', 'READ_TEXT': 'TEXT',
                 'DESCRIBE': 'ENTITY_DESCRIPTION_LIST', 'EXISTS': 'BOOLEAN', 'PREDICATE': 'BOOLEAN'}[operation]
        fragments = {'people_count': '有多少人？', 'activity': '当前在做什么？',
                     'appearance': '外观是什么样？', 'categories': '有哪些物品类别？',
                     'text': '上面的文字是什么？', 'existence': '是否存在？'}
        # Full questions keep every explicit qualifier. Short domain labels do
        # not invent subjects that could conflict with a later target reply.
        simple = content in {'人数', '数量', '活动', '行动', '外观', '物品种类', '种类', '类别', '文字', '原文', '存在', '在场'}
        question = fragments[domain] if simple else content + '？'
        result['query'] = {'question': question, 'answer_type': shape}
        if target is None and 'target' not in known:
            if domain == 'people_count': target = '视野内所有人'
            elif domain == 'categories': target = '物品'
    query = result.get('query', known.get('query', {}))
    if target:
        if query.get('answer_type') in {'NUMBER', 'STRING_LIST'} or re.search(r'所有|每个|人物|人群', target):
            selection = 'ALL_MATCHES'
        elif query.get('answer_type') == 'BOOLEAN' and not re.search(r'这个|那个|这位|那位|[红蓝]衣|妈妈|爸爸', target):
            selection = 'ANY_MATCH'
        else:
            selection = 'SINGLE'
        if 'target' in known and target == known['target']['ref']:
            selection = known['target']['selection']
        result['target'] = {'ref': target, 'selection': selection}
    return result


def equivalent_observation_value(key, left, right, context, shared):
    if left == right:
        return True
    if key == 'target':
        from observation_targets import canonical_reference
        view = context.get('scope', {}).get('view_id', '')
        return (left['selection'] == right['selection'] and
                canonical_reference(left['ref'], view) == canonical_reference(right['ref'], view))
    if key != 'query' or left.get('answer_type') != right.get('answer_type'):
        return False
    from semantic_query import semantic_key
    from protocol import PlanError, OutOfScopeInput
    target = context.get('target')
    if target is None:
        shape = left['answer_type']
        target = {'ref': '物品' if shape == 'STRING_LIST' else '指定对象',
                  'selection': 'ALL_MATCHES' if shape in {'NUMBER', 'STRING_LIST'} else 'SINGLE'}
    scopes = ([context['scope']] if 'scope' in context else
              [{'view_id': view} for view in shared['Observation_Capabilities']])
    for scope in scopes:
        try:
            base = {'target': deepcopy(target), 'scope': scope}
            if semantic_key({**base, 'query': left}, shared) == semantic_key({**base, 'query': right}, shared):
                return True
        except (PlanError, OutOfScopeInput):
            continue
    return False


def observation_known_values_equal(left, right, shared):
    if set(left) != set(right):
        return False
    context = {**right, **left}
    return all(equivalent_observation_value(key, left[key], right[key], context, shared) for key in left)
