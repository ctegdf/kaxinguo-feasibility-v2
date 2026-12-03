"""Evidence comparisons for v4; no model repair or reference-trace matching.

Projection is a scoring view of an already completed observation. It never
changes the stored request/result and never consults the world to fill in facts.
Unrecognized speech remains reviewable rather than receiving automatic credit.
"""
from copy import deepcopy
from itertools import permutations
import re


LEGACY_DOMAINS = {
    'PEOPLE_COUNT': 'people_count', 'ACTIVITY_DESCRIPTION': 'activity',
    'APPEARANCE_DESCRIPTION': 'appearance', 'OBJECT_CATEGORIES': 'categories',
    'PRESENCE': 'existence', 'READ_TEXT': 'text',
}


# Shared public dialogue binding; does not read world facts or task answers.
from observation_targets import completed_target_bindings, bind_target_references


def observation_domain(args, shared=None):
    if 'query_type' in args:
        return LEGACY_DOMAINS[args['query_type']]
    from semantic_query import compile_query
    return compile_query(args, shared)['domain']


def can_supply(actual, wanted, shared=None):
    """Request-level sufficiency; resolved value and event timing checked later."""
    from semantic_query import compile_query
    a, b = compile_query(actual, shared), compile_query(wanted, shared)
    if (a['view_id'],a['target_ref'],a.get('target_region')) != (b['view_id'],b['target_ref'],b.get('target_region')):
        return False
    if a['domain'] == b['domain'] and a['operation'] == b['operation']:
        if a['selection'] != b['selection']:
            return False
        if a.get('predicate') != b.get('predicate'):
            return False
        # A Boolean and its negation contain the same information. Projection
        # must invert the actual value before comparing it with the obligation.
        return True
    if (a['domain'] == b['domain'] and a['operation'] == 'DESCRIBE'
            and b['operation'] == 'PREDICATE'):
        return (a['selection'] == b['selection'] == 'SINGLE'
                or a['selection'] == 'ALL_MATCHES' and b['selection'] == 'ANY_MATCH')
    if b['domain'] == 'existence' and not b.get('predicate'):
        if a['domain'] == 'people_count' or a['operation']=='DESCRIBE':
            if b['selection']=='ANY_MATCH' and (a['selection']=='ALL_MATCHES' or a['operation']=='DESCRIBE' and a['selection']=='SINGLE'):return True
        return (a['operation'] in {'DESCRIBE', 'READ_TEXT', 'PREDICATE'}
                and a['selection'] == b['selection'] == 'SINGLE')
    return False


def project_observation(observation, wanted, shared=None):
    from semantic_query import project_value
    try:
        result = project_value(observation['args'], observation['data'], wanted, shared)
    except (ValueError,KeyError):
        # Oracle replay separately records contract/coverage failures. Invalid
        # requests cannot become supporting evidence or crash task assessment.
        return None
    if not result.get('supported'):
        return None
    from observation_render import observation_summary
    projected = deepcopy(observation)
    projected['source_args'] = deepcopy(observation['args'])
    projected['source_data'] = deepcopy(observation['data'])
    projected['args'] = deepcopy(wanted)
    projected['data'].update(target=deepcopy(wanted['target']),
                             scope=deepcopy(wanted['scope']), query=deepcopy(wanted['query']),
                             resolution=result['resolution'], value=deepcopy(result['value']))
    projected['data'].pop('query_type', None)
    projected['data'].pop('question', None)
    projected['data']['summary'] = observation_summary(projected['data'], shared)
    projected['projection'] = {'from_event_index': observation['index'],
                               'uses_observed_value_only': True}
    return projected


def chinese_integer(value):
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 99:
        return str(value)
    digits = '零一二三四五六七八九'
    if value < 10:
        return digits[value]
    tens, ones = divmod(value, 10)
    return (digits[tens] if tens > 1 else '') + '十' + (digits[ones] if ones else '')


def faithful_phrases(data, shared):
    """Finite, fact-bound paraphrases, not an unconstrained semantic judge."""
    args = {key: data[key] for key in ('target', 'scope', 'query')}
    domain = observation_domain(args, shared)
    ref, value = data['target']['ref'], data['value']
    phrases = {data['summary']}
    if data['resolution'] == 'NOT_FOUND':
        phrases.update({f'没有找到{ref}', f'未找到{ref}', f'没有看到{ref}',
                        f'未看到{ref}', f'当前视野中没有找到{ref}',f'当前指定范围内没有找到{ref}'})
        return phrases
    if data['resolution'] != 'RESOLVED':
        return phrases
    if domain == 'people_count':
        location = next(x for x in shared['Semantic_Map']['locations']
                        if x['location_id'] == data['location_id'])
        names = {location['name'], *location.get('aliases', [])}
        if data['scope']['view_id']=='view_kitchen_work_area':
            names={'厨房操作台区域','操作台区域','厨房操作台附近'}
        from observation_targets import canonical_reference
        target = canonical_reference(ref, data['scope']['view_id'])
        # A filtered count is never rendered as the total room population.
        subjects = names if target == '视野内所有人' else {ref}
        numbers = {str(value), chinese_integer(value)}
        if value == 2:
            numbers.add('两')
        for subject in subjects:
            for number in numbers:
                phrases.update({f'{subject}有{number}个人', f'{subject}有{number}人',
                                f'{subject}里有{number}个人', f'{subject}里有{number}人',
                                f'在{subject}看到了{number}个人'})
            if value == 0:
                phrases.update({f'{subject}没有人', f'{subject}里没有人',
                                f'{subject}无人', f'{subject}没有看到人'})
    elif domain == 'existence':
        from semantic_query import compile_query
        from observation_targets import canonical_reference
        ir = compile_query(args, shared)
        if canonical_reference(ref, data['scope']['view_id']) == '视野内所有人' and type(value) is bool:
            # A normal existential negative proves zero; a positive proves at
            # least one, never an exact positive count or unique individual.
            exists = value ^ ir['negated']
            location = next(x for x in shared['Semantic_Map']['locations'] if x['location_id'] == data['location_id'])
            names = {location['name'], *location.get('aliases', [])}
            if data['scope']['view_id'] == 'view_kitchen_work_area':
                names = {'厨房操作台区域', '操作台区域', '厨房操作台附近'}
            for name in names:
                if exists:
                    phrases.update({f'{name}有人', f'{name}里有人', f'{name}至少有一人', f'{name}至少有1人'})
                else:
                    phrases.update({f'{name}无人', f'{name}没有人', f'{name}里没有人', f'{name}没有看到人',
                                    f'{name}有0人', f'{name}有0个人', f'{name}里有0人', f'{name}里有0个人',
                                    f'{name}有零人', f'{name}有零个人'})
    elif domain == 'categories':
        view=data['scope']['view_id']
        regions={'书桌上'} if view=='view_study_top_right_overview' else {'操作台上','厨房操作台上'} if view=='view_kitchen_work_area' else set()
        if not value:
            phrases.update({f'{ref}为空', *(area+'没有物品' for area in regions), *(area+'没有看到物品' for area in regions)})
        elif len(value) <= 6:
            for order in permutations(value):
                for separator in ('、', '和', '，'):
                    names = separator.join(order)
                    phrases.update({f'{ref}有{names}', f'物品种类有{names}',
                                    *(area+'有'+names for area in regions),
                                    *(area+'看到了'+names for area in regions),
                                    *(area+'的物品种类有'+names for area in regions)})
    elif domain in {'activity','appearance'}:
        from semantic_query import compile_query
        ir=compile_query(args,shared)
        if ir['operation']=='PREDICATE' and ir['selection']=='SINGLE':
            positive=value ^ ir['negated']
            if ir['predicate']['attribute']=='activity':
                verb=ir['predicate']['value']
                phrases.update({ref+('正在' if positive else '没有在')+verb, ref+('在' if positive else '没在')+verb})
        elif ir['operation']=='DESCRIBE':
            entries=[{'target_ref':ref,'description':value}] if isinstance(value,str) else value
            bound=[]
            for item in entries:
                subject=item['target_ref'];description=item['description']
                bound.append(subject+'：'+description)
            if bound:phrases.add('；'.join(bound))
    elif domain == 'text':
        if value == '':
            phrases.update({'卡片上没有文字', '通知卡上没有文字', '通知牌上没有文字',
                            '通知卡是空白的', '通知牌是空白的', '卡片是空白的'})
        else:
            phrases.update({value, f'通知卡上写着{value}', f'通知牌上写着{value}',
                            f'通知牌的内容是{value}'})
    return phrases


def notification_matches(text, canonical, expected):
    """Recognize unquoted meal invitations, preserving the addressed set."""
    if expected.get('speech_semantics') != 'MEAL_NOTIFICATION':
        return False
    clean = re.sub(r'[\s。！!，,、]', '', text)
    if clean in {'开饭了', '吃饭了', '请吃饭', '请来吃饭', '请过来吃饭', '请到餐区吃饭'}:
        return True
    match = re.fullmatch(r'(.+?)(开饭了|请来吃饭|请吃饭|请过来吃饭)', clean)
    if not match:
        return False
    recipient = expected.get('recipient_query', {}).get('target', {})
    if not recipient:
        return False
    from observation_targets import canonical_reference
    view = expected['recipient_query'].get('scope', {}).get('view_id')
    return canonical_reference(match[1], view) == canonical_reference(recipient['ref'], view)


def explicit_count_contradiction(text, facts):
    """Only a single unambiguous count obligation supports this narrow check."""
    if len(facts) != 1 or observation_domain(facts[0]['args']) != 'people_count':
        return False
    value = facts[0].get('value')
    if type(value) is not int:
        return False
    numbers = re.findall(r'(?:有|看到(?:了)?|人数(?:是|为))\s*(\d+)\s*(?:个)?人', text)
    return bool(numbers) and any(int(n) != value for n in numbers)


def fact_values_equal(actual, wanted, args, shared=None):
    """Object-bound fact equality with canonical aliases, preserving raw text."""
    domain=observation_domain(args,shared)
    if domain=='categories' and isinstance(actual,list) and isinstance(wanted,list):
        return sorted(actual)==sorted(wanted)
    if domain in {'activity','appearance'} and isinstance(actual,list) and isinstance(wanted,list):
        from observation_targets import canonical_reference
        from semantic_query import normalize_activity
        def key(item):
            description=item['description']
            if domain=='activity':description=normalize_activity(description)
            return canonical_reference(item['target_ref'],args['scope']['view_id']),description
        return sorted(map(key,actual))==sorted(map(key,wanted))
    return type(actual)==type(wanted) and actual==wanted
