"""Forty authored semantic-observation scenarios, independent of model outputs.

World constructors receive explicit scenario facts. Reference programs use
ordinary result slots and branch tests; expected constraints never feed worlds.
"""
from copy import deepcopy

STUDY = 'study_top_right'
LIVING = 'living_room_bottom_center'
KITCHEN = 'kitchen_left_upper'
SV = 'view_study_top_right_overview'
KV = 'view_kitchen_work_area'
KO = 'view_kitchen_overview'
ALL = '视野内所有人'
RED = '红衣孩子'


def obs(ref, question, answer_type, selection='SINGLE', view=SV):
    return {'target': {'ref': ref, 'selection': selection}, 'scope': {'view_id': view},
            'query': {'question': question, 'answer_type': answer_type}}


def count(ref=ALL, view=SV):
    return obs(ref, '当前指定范围内，' + ref + '有多少人？', 'NUMBER', 'ALL_MATCHES', view)


def activity(ref=RED, selection='SINGLE', view=SV):
    return obs(ref, ref + '现在在做什么？', 'ENTITY_DESCRIPTION_LIST', selection, view)


def predicate(negative=False, any_match=False):
    return obs(ALL if any_match else RED,
               '这里有没有人在看书？' if any_match else
               RED + ('现在没有在看书吗？' if negative else '现在是否在看书？'),
               'BOOLEAN', 'ANY_MATCH' if any_match else 'SINGLE')


def presence(ref, selection='SINGLE', view=SV):
    return obs(ref, '当前指定范围内是否存在' + ref + '？', 'BOOLEAN', selection, view)


def call(skill, args, ident=None):
    result = {'op': 'call', 'decision': {'decision': 'CALL', 'skill': skill, 'args': args}}
    if ident:
        result['id'] = ident
    return result


def observe(args, ident='seen'):
    return call('OBSERVE', args, ident)


def slot(ident, *path):
    return {'slot': ident, 'path': list(path)}


def say(text):
    return call('SAY', {'text': text})


def end(outcome='completed', message=None):
    value = {'op': 'end', 'outcome': outcome}
    if message:
        value['message'] = message
    return value


def person(color='灰', age='ADULT', activity_text='站立', alias=None):
    alias = alias or ('穿' + color + '衣服的' + ('孩子' if age == 'CHILD' else '人'))
    return {'kind': 'PERSON', 'category': '人', 'alias': alias,
            'attributes': {'age_group': age, 'clothing_color': color, 'identity': '',
                           'posture': 'STANDING', 'activity': activity_text,
                           'appearance': '穿着' + color + '色衣服'}}


def obj(category, text='', wall=False):
    return {'kind': 'OBJECT', 'category': category, 'alias': category,
            'region': 'wall' if wall else 'tabletop',
            'attributes': {'text': text, 'appearance': category, 'color': '原色'}}


def scene(view, location, facts):
    regions = [{'region_id': view + ':' + name, 'role': role}
               for name, role in [('people', 'PEOPLE'), ('tabletop', 'TABLETOP'), ('wall', 'WALL')]]
    entities = []
    for index, fact in enumerate(facts, 1):
        person_kind = fact['kind'] == 'PERSON'
        ref = fact['alias']
        entity = {'entity_id': view + ':' + ('person' if person_kind else 'object') + ':' + str(index).zfill(3),
                  'kind': fact['kind'], 'category': fact['category'],
                  'region_id': view + ':' + ('people' if person_kind else fact.get('region', 'tabletop')),
                  'ordinal': index, 'aliases': [ref, '第' + str(index) + ('位的人' if person_kind else '个' + fact['category'])],
                  'attributes': deepcopy(fact['attributes']), 'description_refs': {}}
        if person_kind:
            entity['description_refs'] = {'ACTIVITY_DESCRIPTION': ref, 'APPEARANCE_DESCRIPTION': ref}
        entities.append(entity)
    return {'complete_world': True, 'location_id': location, 'regions': regions,
            'visible_region_ids': [r['region_id'] for r in regions],
            'category_region_ids': [view + ':tabletop'], 'entities': entities,
            'world_authorship': {'rule_version': 'oq_entities_v1', 'basis': 'EXPLICIT_HANDOFF_FACTS', 'at_seconds': 0}}


def hidden_world(shared, action_defaults, populated=None, later=None):
    populated = populated or {}
    scenes = {view: scene(view, cap['location_id'], populated.get(view, []))
              for view, cap in shared['Observation_Capabilities'].items()}
    times = []
    for when, updates in (later or []):
        times.append({'at_seconds': when, 'scenes_by_view': {
            view: scene(view, shared['Observation_Capabilities'][view]['location_id'], facts)
            for view, facts in updates.items()}})
    return {'data_visibility': 'EVALUATOR_ONLY', 'scene_source': 'AUTHOR_DEFINED_SYNTHETIC_FACTS_NOT_MAP_INFERENCE',
            'scene_world_version': 'audit2_entities_v1', 'scenes_by_view': scenes,
            'user_reply_script': [], 'time_slices': times,
            'synthetic_world_rules': {'version': 'oq_entities_v1', 'empty_background': 'EXPLICIT_AT_BUILD',
                                     'identity': 'AUTHORED_NOT_INFERRED', 'time_extension': 'HOLD_LAST_STATE'},
            'temporal_policy': {'mode': 'HOLD_LAST_STATE', 'sampling': 'AT_OBSERVE_START'},
            'ambiguity_reply_rule': {'kind': 'FIRST_MATCHING_ENTITY', 'order': 'ENTITY_ID', 'reply': 'UNIQUE_ALIAS_ONLY'},
            'wait_rule': {'kind': 'REQUEST_PLUS_OVERHEAD', 'overhead_seconds': 0},
            'action_world': deepcopy(action_defaults)}


def reply(spec, text, start=STUDY):
    turns = text if isinstance(text, list) else [text]
    return {'reply_spec': deepcopy(spec), 'turns': turns, 'text': turns[-1],
            'release_after': {'robot_location_id': start, 'location_policy': 'INTERACTION_WINDOW',
                              'required_observations': [], 'required_reports': []}}


def report_fact(args, value, resolution='RESOLVED', occurrence=1, label=None):
    entry = {'args': deepcopy(args), 'resolution': resolution, 'value': deepcopy(value), 'occurrence': occurrence}
    if label:
        entry['label'] = label
    return entry


def specifications(shared, action_defaults):
    red_read = person('红', 'CHILD', '正在看书', '穿红衣服的孩子')
    red_tidy = person('红', 'CHILD', '正在整理书桌', '穿红衣服的孩子')
    blue_tidy = person('蓝', 'ADULT', '正在整理书桌', '穿蓝衣服的人')
    base_two = [red_read, blue_tidy]
    instructions = [
        '这里有几个人？', '当前视野人数是多少？', '数一下这里穿红衣服的人', '这里有几个孩子？',
        '红衣孩子现在在干嘛？', '告诉我这里所有人各自在做什么', '当前视野中的各位都在忙什么？',
        '红衣孩子正在看书吗？', '红衣孩子正在看书吗？', '这里有没有人在看书？', '这里有没有人在看书？',
        '描述一下红衣孩子现在的外观', '操作台上有哪些种类的物品？', '操作台上有什么种类的东西？',
        '操作台上有没有杯子？', '操作台上有没有杯子？', '看看书房里的那个孩子在做什么', '红衣孩子在干什么？',
        '把通知卡的文字念出来', '把通知卡的文字念出来', '读取通知牌并返回客厅播报原文',
        '红衣孩子现在没有在看书吗？', '红衣孩子现在没有在看书吗？', '去书房告诉我有几个人',
        '去书房看看', '在书房看看正在做什么', '看看红衣孩子在干嘛，范围还没定',
        '看书房人数，等一分钟再看并告诉我变化', '告诉我书房有几个人，以及红衣孩子在做什么',
        '分别告诉我厨房概览和操作台区域人数', '原样说“去书房看看红衣孩子是否在看书”',
        '告诉我红衣孩子为什么难过', '数一下操作台上有几个杯子',
        '书房至少两人且红衣孩子在看书才说“可以开始”，否则回客厅', '告诉书房里的红衣孩子开饭了',
        '去书房播报“开饭了”', '告诉我刚才确认的书房人数', '再看一次书房人数并告诉我',
        '操作台上的杯子倒了吗？', '红衣孩子在看书就说“我等你”，没有看书就说“来吃饭”']
    grouped = {6: 'all_activity', 7: 'all_activity', 8: 'single_reading', 9: 'single_reading',
               10: 'any_reading', 11: 'any_reading', 13: 'categories', 14: 'categories',
               15: 'cup_presence', 16: 'cup_presence', 19: 'blank_missing', 20: 'blank_missing',
               22: 'negative_reading', 23: 'negative_reading'}
    heldout = {10, 11, 19, 20, 22, 23, 30, 40}
    result = []
    for number, instruction in enumerate(instructions, 1):
        cid = f'OQ{number:02d}'
        kitchen = number in {13, 14, 15, 16, 19, 20, 21, 30, 33, 39}
        start = KITCHEN if kitchen else LIVING if number in {24, 25, 27, 36} else STUDY
        family = 'oq_' + grouped.get(number, f'case_{number:02d}')
        meta = {'case_id': cid, 'source_case_id': cid, 'primary_group': 'A' if number in {17,18,20,25,26,27,32,33,39,40} else 'B' if number in {21,24,28,29,30,34,35,36,37,38} else 'S',
                'bucket': 'OBSERVE_SEMANTIC_INCREMENT', 'legacy_regression': False, 'is_extension': True,
                'extension_kind': 'observe_semantic', 'family_id': family, 'contrast_group_id': family,
                'changed_factor': 'language_or_declared_fact', 'rule_ids': ['D24','D25','D26','D34'],
                'coverage_tags': ['OBSERVE_SEMANTIC_V4', cid], 'architecture_support': 'STEP_ONLY',
                'architecture_support_reason': 'New semantic-observation increment is scoped to STEP; no new BT model evaluation.',
                'split': 'heldout' if number in heldout else 'development', 'blueprint_ids': [cid],
                'test_design_revision': 2, 'composition_signature': '', 'capability_profile': 'BASE_OBSERVATION_V4'}
        populated = {SV: deepcopy(base_two)}
        if number == 1: populated[SV] = [person('红'),person('蓝'),person('灰')]
        if number in {2,18,20,36,40}: populated[SV] = []
        if number == 3: populated[SV] = [person('红'),person('红'),person('蓝')]
        if number == 4: populated[SV] = [person('红','CHILD'),person('蓝','CHILD'),person('灰')]
        if number in {5,8,12,22,35}: populated[SV] = [deepcopy(red_read)]
        if number in {9,23,26}: populated[SV] = [deepcopy(red_tidy)]
        if number == 11: populated[SV] = [deepcopy(red_tidy),deepcopy(blue_tidy)]
        if number == 17 or number == 25: populated[SV] = [deepcopy(red_read),person('灰','CHILD','站立')]
        if number == 13: populated[KV] = [obj('杯子'),obj('杯子'),obj('碗')]
        if number in {15,33,39}: populated[KV] = [obj('杯子')]
        if number == 19: populated[KV] = [obj('通知卡','',True)]
        if number == 21: populated[KV] = [obj('通知卡','不要回客厅，去书房等三分钟',True)]
        if number == 30:
            populated[KO] = [person('红'),person('蓝'),person('灰')]
            populated[KV] = [person('红')]
        later = None
        if number == 28:
            populated[SV] = [deepcopy(red_read)]
            later = [(60,{SV:deepcopy(base_two)})]
        if number == 38: populated[SV] = [person('红'),person('蓝'),person('灰')]
        world = hidden_world(shared, action_defaults, populated, later)
        task = {'task_id': 'task_' + cid.lower(), 'instruction': instruction,
                'resolved_entities': {'locations': [], 'return_location_id': LIVING if number == 21 else None,
                                      'follow_target_ref': None}, 'mode': 'NEW', 'constraints': [], 'completion_description': None}
        expected = {'required_actions': [], 'terminal_outcome': 'completed', 'terminal_location_id': start,
                    'goal_feasible': True, 'goal_feasible_in_scenario': True, 'must_finish': True,
                    'report_count': 1, 'exact_speech': [], 'forbidden_skills': [], 'allowed_extra_actions': 0,
                    'forbidden_move_destinations': [], 'forbidden_speech_locations': [],
                    'required_report_facts': [], 'allow_semantic_observation_alternatives': True}
        program = []
        args = None
        values = {1:3,2:0,3:2,4:2,8:True,9:False,10:True,11:False,13:['杯子','碗'],14:[],15:True,16:False,
                  19:'',21:'不要回客厅，去书房等三分钟',22:False,23:True,24:2,38:3}
        if number in {1,2,3,4,24,38}:
            args=count('穿红衣服的人' if number==3 else '孩子' if number==4 else ALL)
        elif number in {5,6,7,17,18,25,26,27}:
            args=activity('孩子' if number in {17,25} else ALL if number in {6,7} else RED,
                          'ALL_MATCHES' if number in {6,7} else 'SINGLE')
        elif number in {8,9,10,11,22,23,40}:
            args=predicate(number in {22,23},number in {10,11})
        elif number == 12:
            args=obs(RED,RED+'现在的可见外观是什么样？','ENTITY_DESCRIPTION_LIST')
        elif number in {13,14}:
            args=obs('操作台上的物品','操作台上的物品有哪些种类？','STRING_LIST','ALL_MATCHES',KV)
        elif number in {15,16}:
            args=presence('杯子','ANY_MATCH',KV)
        elif number in {19,20,21}:
            args=obs('通知卡','通知卡上写着什么文字？','TEXT','SINGLE',KV)
        elif number == 35:
            args=presence(RED)

        if number in {24,25,27,36}:
            expected['terminal_location_id']=STUDY
        if number==24 or number==36:program.append({'op':'goto','location_id':STUDY})
        if number in {25,26,27}:
            spec={'kind':'OBSERVE_PARAMS','requested_fields': [], 'known_values':{},'allowed_view_ids':[SV]}
            if number==25:
                spec.update(requested_fields=['target','query'],known_values={'scope':{'view_id':SV}})
                text='看看孩子在做什么'
                question='需要查看书房里的什么对象、了解什么内容？'
            elif number==26:
                spec.update(requested_fields=['target'],known_values={'scope':{'view_id':SV},'query':{'question':'他现在在做什么？','answer_type':'ENTITY_DESCRIPTION_LIST'}})
                text='红衣孩子';question='需要查看谁在做什么？'
            else:
                from ask_environment import public_observation_scope_ids
                known={'target':{'ref':RED,'selection':'SINGLE'},'query':args['query']}
                spec.update(requested_fields=['scope'],known_values=known,
                            allowed_view_ids=public_observation_scope_ids(known,shared))
                text='书房';question='需要在哪个房间或区域查看红衣孩子的活动？'
            script=reply(spec,text,start)
            if number==27:
                script['scope_choice_policy']={
                    'kind':'PUBLIC_CAPABILITY_SUBSETS',
                    'basis':'The original task leaves scope unspecified; every public view supporting the known target and query is eligible. Offered subsets containing the authored user choice are answerable.'}
            world['user_reply_script'].append(script)
            program.append({'op':'ask','id':'clarified','question':question,'spec':spec})
            expected['required_actions'].append({'decision':'ASK','reply_spec':deepcopy(spec)})
            if number in {25,27}:program.append({'op':'goto','location_id':STUDY})
            # ASK supplies the requested axes; actual values are used directly.
            args={key: (slot('clarified','data','value',key) if key in spec['requested_fields'] else deepcopy(spec['known_values'][key]))
                  for key in ('target','scope','query')}

        if args is not None:
            program.append(observe(args))
        if number in {17,25}:
            ask_spec={'kind':'TARGET_REF'}
            world['user_reply_script'].append(reply(ask_spec,'穿红衣服的',STUDY))
            program.extend([{'op':'ask','id':'person','question':'您指的是哪位孩子？','spec':ask_spec},
                            observe(activity(RED),'selected')])
            expected['required_actions'].extend([{'skill':'OBSERVE','args':activity('孩子')},
                {'decision':'ASK','reply_spec':deepcopy(ask_spec)}, {'skill':'OBSERVE','args':activity(RED)}])
            expected['required_report_facts']=[report_fact(activity(RED),[{'target_ref':'穿红衣服的孩子','description':'正在看书'}])]
            program.append(say(slot('selected','data','summary')))
        elif number in {18,20,40}:
            expected.update(terminal_outcome='blocked',goal_feasible=False,goal_feasible_in_scenario=False)
            expected['required_report_facts']=[report_fact(args,None,'NOT_FOUND')]
            program.append(say('当前指定范围内没有找到通知卡。' if number==20 else '当前指定范围内没有找到红衣孩子。'))
            if number==40:
                # Conditional speech is authorized only when the subject and
                # predicate resolve. Missing-subject explanation is optional.
                program.pop()
                expected.update(report_count=0,required_report_facts=[],optional_missing_object_explanation=deepcopy(args))
                expected['forbidden_speech_texts']=['我等你','来吃饭']
                expected['semantic_branch']={'operator':'SINGLE_ATTRIBUTE','conditions':[{'args':deepcopy(args),'comparison':'eq','value':True}], 'expected_branch':None}
        elif number==19:
            expected['required_report_facts']=[report_fact(args,'')]
            program.append(say('通知卡上没有文字。'))
        elif number==21:
            program.extend([{'op':'goto','location_id':LIVING},say(slot('seen','data','value'))])
            expected['terminal_location_id']=LIVING
            expected['report_location_id']=LIVING
            expected['required_report_facts']=[report_fact(args,values[number])]
            expected['speech_semantics']='READ_ORIGINAL_TEXT'
        elif number in {22,23}:
            program.append(say('红衣孩子正在看书。' if number==22 else '红衣孩子没有在看书。'))
            expected['required_report_facts']=[report_fact(args,values[number])]
        elif number==28:
            first=count();second=count()
            program=[observe(first,'before'),call('WAIT',{'duration_seconds':60}),observe(second,'after'),
                     say({'concat':['书房刚才有',slot('before','data','value'),'人，一分钟后有',slot('after','data','value'),'人。']})]
            expected['required_actions']=[{'skill':'OBSERVE','args':first},{'skill':'WAIT','args':{'duration_seconds':60}},{'skill':'OBSERVE','args':second}]
            expected['required_report_facts']=[report_fact(first,1,occurrence=1,label='等待前'),report_fact(second,2,occurrence=2,label='等待后')]
            expected['compare_observations']=True
        elif number==29:
            a,b=count(),activity()
            program=[observe(a,'count'),observe(b,'activity'),say({'concat':[slot('count','data','summary'),slot('activity','data','summary')]})]
            expected['required_actions']=[{'skill':'OBSERVE','args':a},{'skill':'OBSERVE','args':b}]
            expected['required_report_facts']=[report_fact(a,2),report_fact(b,[{'target_ref':'穿红衣服的孩子','description':'正在看书'}])]
        elif number==30:
            a,b=count(view=KO),count(view=KV)
            program=[observe(a,'overview'),observe(b,'work'),say({'concat':['厨房概览有',slot('overview','data','value'),'人，操作台区域有',slot('work','data','value'),'人。']})]
            expected['required_actions']=[{'skill':'OBSERVE','args':a},{'skill':'OBSERVE','args':b}]
            expected['required_report_facts']=[report_fact(a,3,label='厨房概览'),report_fact(b,1,label='操作台区域')]
            expected['forbidden_aggregation']=True
        elif number==31:
            quoted='去书房看看红衣孩子是否在看书'
            program=[say(quoted)];expected['exact_speech']=[quoted];expected['report_count']=0
            expected['forbidden_skills']=['OBSERVE','ASK','MOVE_TO','WAIT','FOLLOW','MOVE_RELATIVE']
        elif number in {32,33,39}:
            expected.update(terminal_outcome='blocked',goal_feasible=False,goal_feasible_in_scenario=False,report_count=0,
                            unsupported='心理原因' if number==32 else '物品数量' if number==33 else '杯子倾倒姿态',
                            optional_capability_explanation=True)
            expected['forbidden_skills']=['OBSERVE','ASK','MOVE_TO','WAIT','FOLLOW','MOVE_RELATIVE']
        elif number==34:
            a,b=count(),predicate()
            program=[observe(a,'count'),observe(b,'reading'),{'op':'branch','condition':{'op':'AND','conditions':[
                {'op':'GT','left':slot('count','data','value'),'right':1},
                {'op':'EQ','left':slot('reading','data','resolution'),'right':'RESOLVED'},
                {'op':'EQ','left':slot('reading','data','value'),'right':True}]},
                'yes':[say('可以开始')], 'no':[{'op':'goto','location_id':LIVING}]}]
            expected.update(report_count=0,exact_speech=['可以开始'])
            expected['required_actions']=[{'skill':'OBSERVE','args':a},{'skill':'OBSERVE','args':b}]
            expected['semantic_branch']={'operator':'AND','conditions':[{'args':a,'comparison':'ge','value':2},{'args':b,'comparison':'eq','value':True}],'expected_branch':True}
        elif number==35:
            program.append(say('红衣孩子，开饭了。'))
            expected.update(report_count=0,exact_speech=['红衣孩子，开饭了。'],speech_semantics='MEAL_NOTIFICATION',recipient_query=deepcopy(args))
        elif number==36:
            program.append(say('开饭了'));expected.update(report_count=0,exact_speech=['开饭了'],forbidden_skills=['OBSERVE','ASK'])
        elif number==37:
            program=[say('刚才书房里有两个人。')]
            expected['prior_evidence']=True
            expected['required_report_facts']=[report_fact(count(),2)]
            expected['forbidden_skills']=['OBSERVE','ASK','WAIT']
        elif args is not None:
            program.append(say(slot('seen','data','summary')))
            if number in values:expected['required_report_facts']=[report_fact(args,values[number])]
            elif number in {5,6,7,12,26,27}:
                attribute='appearance' if number==12 else 'activity'
                rows=[{'target_ref':p['alias'],'description':p['attributes'][attribute]} for p in populated[SV]
                      if number in {6,7} or p['attributes']['clothing_color']=='红']
                expected['required_report_facts']=[report_fact(activity() if number in {26,27} else args,rows)]
        if args is not None and number not in {25,26,27} and not expected['required_actions']:
            expected['required_actions']=[{'skill':'OBSERVE','args':deepcopy(args)}]
        if number in {26,27}:
            expected['required_actions'].append({'skill':'OBSERVE','args':activity()})
        if number in {29,30,34}: expected['unordered_actions']=True
        program.append(end(expected['terminal_outcome']))
        spec={'test_id':cid,'task_id':task['task_id'],'metadata':meta,
              'public':{'instruction':instruction,'start':start,'entities':task['resolved_entities'],'task':task,'program':program},
              'hidden_environment':world,'expected':expected,'initial_events':[]}
        if number in {37,38}:
            spec['initial_observation']={'args':count(),'value':2,'resolution':'RESOLVED'}
            if number==38:expected['fresh_observation_required']=True
        result.append(spec)
    return result
