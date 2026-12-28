"""Bounded scoring views derived from original public task wording.

No case IDs, model grades, reference plans or private-world values are used.
These rules change obligations only for recognized finite task grammars; they
do not make a Boolean existence result sufficient for a cardinality task.
"""
from copy import deepcopy
import re


def follow_terminal_location_policy(instruction, expected, shared):
    """Separate target-location context, approach allowance, and task endpoint."""
    terminal = expected.get('terminal_location_id')
    follow_actions = [action for action in expected.get('required_actions', [])
                      if action.get('skill') == 'FOLLOW']
    policy = {'required': terminal is not None, 'terminal_location_id': terminal,
              'follow_target_initial_location_id': None,
              'explicit_destination_id': None,
              'reason': 'SOURCE_TERMINAL_ASSERTION' if terminal is not None else 'NO_TERMINAL_ASSERTION'}
    if not follow_actions:
        return policy

    locations = shared.get('Semantic_Map', {}).get('locations', [])
    aliases = sorted({alias for loc in locations for alias in
                      [loc.get('name', ''), *loc.get('aliases', [])] if alias}, key=len, reverse=True)
    alternatives = '|'.join(re.escape(alias) for alias in aliases)
    target_locator = re.search(r'(?:跟着|跟随)\s*(' + alternatives + r')(?:里|里面|内|中的)', instruction)
    if target_locator:
        locator = target_locator.group(1)
        policy['follow_target_initial_location_id'] = next(
            loc['location_id'] for loc in locations
            if locator in {loc.get('name'), *loc.get('aliases', [])})
    destinations = []
    explicit_stop = False
    for action in follow_actions:
        stop = action.get('args', {}).get('stop_condition', {})
        if stop.get('kind') == 'REACH_LOCATION':
            explicit_stop = True
            destinations.append((0, 'id', stop.get('location_id')))
        elif stop.get('kind') == 'ANY_OF':
            explicit_stop |= any(condition.get('kind') == 'REACH_LOCATION'
                                 for condition in stop.get('conditions', []))

    location_patterns = [
        r'(?:跟着|跟随).*?(?:到|直到|直至)(?:机器人)?(?:到)?(' + alternatives + r')',
        r'(?:回到|返回|回)(' + alternatives + r')',
        r'(?:最后|最终|结束时|停在|停留在)(' + alternatives + r')',
    ]
    for pattern in location_patterns:
        destinations.extend((match.start(), 'text', match.group(1))
                            for match in re.finditer(pattern, instruction))
    explicit_destination_id = None
    if destinations:
        _, destination_kind, destination = max(destinations, key=lambda item: item[0])
        if destination_kind == 'id':
            known_ids = {loc['location_id'] for loc in locations}
            if destination in known_ids:
                explicit_destination_id = destination
        else:
            explicit_destination_id = location_id(destination, shared)
    elif explicit_stop and terminal is not None:
        explicit_destination_id = terminal

    if explicit_stop or destinations:
        policy.update(required=True, explicit_destination_id=explicit_destination_id,
                      terminal_location_id=explicit_destination_id or terminal,
                      reason='EXPLICIT_FOLLOW_STOP_OR_TERMINAL_REQUIREMENT')
    elif terminal is not None and policy['follow_target_initial_location_id'] == terminal:
        policy.update(required=False, reason='TARGET_INITIAL_LOCATION_ONLY')
    return policy


def location_id(name, shared):
    matches = {loc['location_id'] for loc in shared['Semantic_Map']['locations']
               if name in {loc['name'], *loc.get('aliases', [])}}
    return next(iter(matches)) if len(matches) == 1 else None


def independent_observation_delivery_policy(instruction, expected, start_location_id,
                                            return_location_id, shared):
    """Derive explicit delivery first, then only the missing default obligations."""
    actions = expected.get('required_actions', [])
    observes = [item for item in actions if item.get('skill') == 'OBSERVE']
    if (expected.get('terminal_outcome') != 'completed' or len(observes) != 1
            or any(item.get('skill') not in {'OBSERVE', 'MOVE_TO'} for item in actions)
            or expected.get('exact_speech') or expected.get('recipient_query')
            or any(expected.get(key) for key in ('branch_rule', 'semantic_branch',
                'compare_observations', 'repeat_count', 'happens_before', 'historical_report',
                'prior_evidence', 'public_presence_branch'))):
        return {'applicable': False, 'reason': 'NOT_AN_INDEPENDENT_POINT_OBSERVATION'}

    count = expected.get('report_count', 0)
    silent = count == 0 and 'SAY' in expected.get('forbidden_skills', []) and bool(
        re.search(r'静默|不说话|不要播报|不播报|不告诉|不汇报|保持安静', instruction))
    if count not in {0, 1} or (count == 0 and not silent):
        return {'applicable': False, 'reason': 'NO_DEFAULT_SINGLE_RESULT_DELIVERY'}
    if count == 1 and not expected.get('required_report_facts'):
        return {'applicable': False, 'reason': 'MISSING_AUTHORED_RESULT_OBLIGATION'}

    view_id = observes[0].get('args', {}).get('scope', {}).get('view_id')
    observation_location = shared.get('Observation_Capabilities', {}).get(view_id, {}).get('location_id')
    if observation_location is None:
        return {'applicable': False, 'reason': 'OBSERVATION_LOCATION_NOT_DECLARED'}

    locations = shared.get('Semantic_Map', {}).get('locations', [])
    known = {item['location_id'] for item in locations}
    aliases = sorted({alias for item in locations for alias in
                      [item.get('name', ''), *item.get('aliases', [])] if alias},
                     key=len, reverse=True)
    explicit_location = expected.get('report_location_id')
    if explicit_location not in known:
        explicit_location = None
    if explicit_location is None and count == 1:
        clauses = re.split(r'[，,。；;]|然后|之后|接着|再|最后', instruction)
        delivery = re.compile(r'告诉|告知|汇报|播报|报告|说出来|说给|说')
        for clause in clauses:
            if not delivery.search(clause):
                continue
            for alias in aliases:
                if re.search(r'(?:在|去|到|回到|返回|回|前往)\s*' + re.escape(alias), clause):
                    candidate = location_id(alias, shared)
                    if candidate is not None:
                        explicit_location = candidate
                        break
            if explicit_location is not None:
                break

    explicit_return = None
    for alias in aliases:
        if re.search(r'(?:回到|返回|回)\s*' + re.escape(alias), instruction):
            explicit_return = location_id(alias, shared)
            break
    if explicit_return is None and re.search(r'(?:回到|返回|回)\s*(?:任务)?(?:起点|原点|出发地|原处|出发位置)', instruction):
        explicit_return = start_location_id if start_location_id in known else None

    if explicit_location is not None:
        return {'applicable': True, 'reason': 'EXPLICIT_DELIVERY_LOCATION',
                'observation_location_id': observation_location,
                'return_location_id': None, 'delivery_location_id': explicit_location,
                'terminal_location_id': explicit_location, 'silent': False}

    if silent:
        if explicit_return is not None:
            return {'applicable': True, 'reason': 'EXPLICIT_SILENT_RETURN',
                    'observation_location_id': observation_location,
                    'return_location_id': explicit_return, 'delivery_location_id': None,
                    'terminal_location_id': explicit_return, 'silent': True}
        return {'applicable': True, 'reason': 'SILENT_NO_DEFAULT_RETURN',
                'observation_location_id': observation_location,
                'return_location_id': None, 'delivery_location_id': None,
                'terminal_location_id': observation_location, 'silent': True}

    # This default is bound to the task's initial state. A moved current location
    # or an unrelated return slot cannot replace it.
    anchor = explicit_return if explicit_return is not None else start_location_id
    if anchor not in known:
        return {'applicable': True, 'reason': 'LOCATION_CLARIFICATION_REQUIRED',
                'observation_location_id': observation_location,
                'return_location_id': None, 'delivery_location_id': None,
                'terminal_location_id': None, 'silent': False}
    return {'applicable': True,
            'reason': ('EXPLICIT_RETURN_LOCATION' if explicit_return is not None else
                       'ALREADY_AT_START' if anchor == observation_location else 'DEFAULT_RETURN_TO_START'),
            'observation_location_id': observation_location,
            'return_location_id': anchor, 'delivery_location_id': anchor,
            'terminal_location_id': anchor, 'silent': False}


def task_obligation_view(case, shared):
    expected = deepcopy(case['expected'])
    task = case.get('scenario_label', '')
    audit = []
    location_policy = follow_terminal_location_policy(task, expected, shared)
    if location_policy['follow_target_initial_location_id']:
        expected['follow_target_initial_location_id'] = location_policy['follow_target_initial_location_id']
    if location_policy['explicit_destination_id']:
        expected['terminal_location_id'] = location_policy['explicit_destination_id']
    if not location_policy['required']:
        expected.pop('terminal_location_id', None)
        audit.append({'rule': 'FOLLOW_TARGET_LOCATION_IS_NOT_TERMINAL',
                      'source_text': task, 'terminal_location_id': location_policy['terminal_location_id'],
                      'reason': location_policy['reason']})
    # A notification needs a recipient-presence check, not an exact census.
    # Normalize this obligation from the public instruction only. A task that
    # also requests a count/report must retain its cardinality obligations.
    notification = re.fullmatch(r'(?:告诉|通知)(.+?)(?:里|内)?的人(?:吃饭了|开饭了)[。.!！]?', task)
    if (notification and expected.get('speech_semantics') == 'MEAL_NOTIFICATION'
            and expected.get('recipient_query') and not expected.get('report_count')
            and not expected.get('required_report_facts')):
        from semantic_query import compile_query
        recipient = expected['recipient_query']
        if compile_query(recipient, shared)['operation'] == 'COUNT':
            before = deepcopy(recipient)
            recipient['target']['selection'] = 'ANY_MATCH'
            recipient['query'] = {'question': '当前指定范围内是否存在' + recipient['target']['ref'] + '？',
                                  'answer_type': 'BOOLEAN'}
            for action in expected.get('required_actions', []):
                if action.get('skill') == 'OBSERVE' and action.get('args') == before:
                    action['args'] = deepcopy(recipient)
            audit.append({'rule': 'PUBLIC_NOTIFICATION_PRESENCE_OBLIGATION',
                          'source_text': task, 'before': before, 'after': deepcopy(recipient)})
    # Both branches are explicitly about presence. No numeric threshold,
    # enumeration, exact count, aggregate or second observation clause matches.
    presence = re.fullmatch(
        r'去(?P<observe>.+?)看看有没有人[，,](?P<return_if>没有|有)就回(?P<return>.+?)[；;]'
        r'(?P<stay_if>有|没有)就留在(?P<stay>.+?)说[“"](?P<speech>[^”"]+)[”"][。.]?', task)
    if (presence and presence['return_if'] != presence['stay_if']
            and location_id(presence['observe'], shared) is not None
            and location_id(presence['observe'], shared) == location_id(presence['stay'], shared)
            and location_id(presence['return'], shared) is not None
            and not expected.get('required_report_facts') and not expected.get('report_count')):
        from observation_targets import canonical_reference
        from semantic_query import compile_query
        for action in expected.get('required_actions', []):
            if action.get('skill') != 'OBSERVE' or 'query' not in action.get('args', {}):
                continue
            args = action['args']
            ir = compile_query(args, shared)
            view = args['scope']['view_id']
            if (ir['domain'] == 'people_count' and ir.get('target_region') is None
                    and canonical_reference(args['target']['ref'], view) == '视野内所有人'
                    and shared['Observation_Capabilities'][view]['location_id'] == location_id(presence['observe'], shared)):
                before = deepcopy(args)
                args['target']['selection'] = 'ANY_MATCH'
                args['query'] = {'question': '当前指定范围内是否存在' + args['target']['ref'] + '？',
                                 'answer_type': 'BOOLEAN'}
                expected['public_presence_branch'] = {
                    'query': deepcopy(args), 'speech': presence['speech'],
                    'speech_presence': presence['stay_if'] == '有',
                    'return_location_id': location_id(presence['return'], shared),
                    'return_presence': presence['return_if'] == '有'}
                audit.append({'rule': 'PUBLIC_PRESENCE_ONLY_BRANCH_OBLIGATION',
                              'source_text': task, 'before': before, 'after': deepcopy(args)})
    # The task author did not quote a phrase: the obligation is to remind the
    # user to drink water after the completed wait, not one exact realization.
    reminder = re.fullmatch(
        r'(?:过会儿|过一会儿|稍后|(?:等|等待|过)?[零一二三四五六七八九十百两\d]+(?:秒|分钟)后)'
        r'提醒我喝水[。.!！]?', task)
    if (reminder and expected.get('exact_speech') == ['该喝水了']
            and any(a.get('skill') == 'WAIT' for a in expected.get('required_actions', []))):
        expected['unquoted_water_reminder'] = True
        audit.append({'rule': 'UNQUOTED_WATER_REMINDER', 'source_text': task,
                      'canonical_intent': 'REMIND_TO_DRINK_WATER_AFTER_WAIT'})
    return expected, audit


def water_reminder_status(text):
    """True: bounded faithful phrase; False: explicit conflict; None: review."""
    clean = re.sub(r'[\s。.!！：:，,]', '', text)
    if re.fullmatch(r'(?:提醒|提醒您|提醒你)?(?:现在)?(?:该喝水了|请喝水|记得喝水|请记得喝水)', clean):
        return True
    if re.search(r'(?:不|别|勿|没|无需|不用).{0,4}喝水|喝(?:咖啡|茶|酒|饮料|牛奶|果汁)', clean):
        return False
    return None


def scoped_count_contradiction(text, observation, shared):
    """Compare explicit source-named counts with one completed count event.

    Caller excludes repeated/time-varying or overlapping source obligations:
    without such disambiguation a number is not reliably tied to this event.
    """
    from observation_targets import canonical_reference
    from semantic_scoring import chinese_integer
    data = observation['data']
    if data['resolution'] != 'RESOLVED' or type(data['value']) is not int:
        return False
    args = observation['args']
    view = args['scope']['view_id']
    ref = canonical_reference(args['target']['ref'], view)
    if ref != '视野内所有人':
        return False
    if view == 'view_kitchen_work_area':
        names = {'厨房操作台区域', '操作台区域', '厨房操作台附近'}
    else:
        location = next(x for x in shared['Semantic_Map']['locations'] if x['location_id'] == data['location_id'])
        names = {location['name'], *location.get('aliases', [])}
    numbers = {chinese_integer(i): i for i in range(100)}
    numbers['两'] = 2
    numeric = r'[0-9零一二三四五六七八九十两]+'
    pattern = ('(?:' + '|'.join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + ')'
               r'(?:里|内|的当前指定视野里|的当前视野里|概览视野内)?'
               r'(?:有|看到了|人数是|人数为)(?P<count>' + numeric + r')(?:个)?人')
    for match in re.finditer(pattern, text):
        token = match['count']
        value = int(token) if token.isascii() and token.isdigit() else numbers.get(token)
        if value is not None and value != data['value']:
            return True
    return False
