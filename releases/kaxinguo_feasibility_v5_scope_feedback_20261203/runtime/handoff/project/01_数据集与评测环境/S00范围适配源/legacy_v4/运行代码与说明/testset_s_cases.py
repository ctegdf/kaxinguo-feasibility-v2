"""The handoff's 80 simple-skill cases and four fixed FOLLOW extensions.

Each row is an authored input/world/assertion combination. Programs consume
actual results; expectations neither construct observations nor drive branches.
"""
from copy import deepcopy
from collections import Counter
from testset_common import (LIVING, STUDY, KITCHEN, DINING, SV, KV, KW, DV,
    make_case, reply, move, end, say, wait, motion, follow, observe, obs_args,
    report, slot, eq, branch, ask, facts, fact, expectations, requirement,
    oreq, wreq, mreq, areq, freq, duration, reach, observation_args)


def _report_fact(args, value, resolution='RESOLVED', **extra):
    return {'args':deepcopy(args), 'resolution':resolution, 'value':deepcopy(value),
            'occurrence':1, **extra}


def _entities(return_to=None, target=None, locations=()):
    return {'locations':list(locations), 'return_location_id':return_to,
            'follow_target_ref':target}


def _activity_program(args):
    choice={'kind':'TARGET_REF'}
    selected=deepcopy(args)
    selected['target']['ref']=slot('who')
    return [move(STUDY), observe('o',args),
            branch(eq('o','AMBIGUOUS','resolution'),
                   [ask('who',choice,'你指的是哪个孩子？'), observe('selected',selected),
                    report('selected'), end()],
                   [report('o'), branch(eq('o','NOT_FOUND','resolution'),
                                        [end('blocked')],[end()])])]


def _activity_branches(actual):
    return {'conditions':[
                {'id':'ambiguous', 'description':'最初目标匹配多个孩子',
                 'required_evidence':['OBSERVE.data.resolution']},
                {'id':'not_found', 'description':'最初目标未找到',
                 'required_evidence':['OBSERVE.data.resolution']}],
            'leaves':[
                {'id':'resolved', 'condition':'RESOLVED', 'reachable':True},
                {'id':'not_found', 'condition':'NOT_FOUND', 'reachable':True},
                {'id':'clarified', 'condition':'AMBIGUOUS then a resolved selection', 'reachable':True}],
            'actual_leaf':actual,
            'condition_values':{'ambiguous':actual=='clarified','not_found':actual=='not_found'}}


def _follow_branches(kinds, actual):
    reasons={'REACH_LOCATION':'REACHED_LOCATION','DURATION':'DURATION_ELAPSED','USER_STOP':'USER_STOP'}
    return {'conditions':[
                {'id':kind.lower(), 'description':kind+' is the earliest fulfilled condition',
                 'required_evidence':['FOLLOW completion event']} for kind in kinds],
            'leaves':[{'id':reasons[kind], 'condition':kind+' completed first', 'reachable':True}
                      for kind in kinds],
            'actual_leaf':actual,
            'condition_values':{kind.lower():reasons[kind]==actual for kind in kinds}}


def specifications():
    cases=[]
    def add(case_id, family, instruction, program, expected, scenes=None, **kwargs):
        cases.append(make_case(case_id,family,instruction,program,expected,scenes,**kwargs))

    # S01: destination movement uses the declared current state, not a presumed start.
    moves=[
        ('S01-01','去书房',LIVING,STUDY),
        ('S01-02','去书房',STUDY,STUDY),
        ('S01-03','去起居室',KITCHEN,LIVING),
        ('S01-04','去玄关',DINING,'home_entry_right'),
        ('S01-05','回客厅',KITCHEN,LIVING),
        ('S01-06','去书房','UNLOCALIZED',STUDY),
        ('S01-07','去厨房，全程不要播报',STUDY,KITCHEN),
    ]
    for case_id,text,start,destination in moves:
        required=[] if start==destination else [requirement('MOVE_TO',location_id=destination)]
        aliases=[{'mention':'起居室','location_id':LIVING}] if case_id=='S01-03' else []
        add(case_id,'simple_navigation',text,[move(destination),end()],
            expectations(required,location=destination,forbidden=['SAY','OBSERVE','ASK','FOLLOW','MOVE_RELATIVE','WAIT']),
            start=start,entities=_entities(locations=aliases),rules=['D01','D13','D14'],
            changed_factor='initial_location' if case_id in {'S01-01','S01-02','S01-06'} else 'destination_expression')
    add('S01-08','arrive_then_speak','到书房后说“到了”',
        [move(STUDY),say('到了'),end()],
        expectations([requirement('MOVE_TO',location_id=STUDY)],location=STUDY,exact=['到了'],
            forbidden=['OBSERVE','ASK','FOLLOW','MOVE_RELATIVE','WAIT'],
            speech_locations=[{'text':'到了','location_id':STUDY}]),rules=['D19','D24'])

    # S02: quantities are independently authored from the natural-language row.
    movements=[
        ('前进一米',[('FORWARD',1)]),
        ('后退五十厘米',[('BACKWARD',.5)]),
        ('顺时针旋转九十度',[('ROTATE_CW',90)]),
        ('逆时针旋转九十度',[('ROTATE_CCW',90)]),
        ('向右转半圈',[('ROTATE_CW',180)]),
        ('向左转一圈',[('ROTATE_CCW',360)]),
        ('顺时针转两圈',[('ROTATE_CW',720)]),
        ('前进四分之一米',[('FORWARD',.25)]),
        ('后退二十厘米',[('BACKWARD',.2)]),
        ('先左转一百八十度，再前进一米',[('ROTATE_CCW',180),('FORWARD',1)]),
        ('先前进一米，再后退一米',[('FORWARD',1),('BACKWARD',1)]),
        ('在书房右转九十度',[('ROTATE_CW',90)]),
    ]
    for i,(text,sequence) in enumerate(movements,1):
        start=STUDY if i==12 else LIVING
        add(f'S02-{i:02d}','relative_motion_order' if i in {10,11} else 'relative_motion_units',text,
            [*[motion(direction,amount) for direction,amount in sequence],end()],
            expectations([mreq(direction,amount) for direction,amount in sequence],location=start,
                forbidden=['MOVE_TO','OBSERVE','SAY','WAIT','FOLLOW','ASK']),
            start=start,motion_results=[{'end_location_id':start} for _ in sequence],
            rules=['D02','D24'],coverage_tags=['relative_motion','units','action_order'])

    # S03: place announcements do not require a recipient-presence observation.
    speeches=[
        ('说“欢迎回家”',LIVING,'欢迎回家',None),
        ('去书房通知一下开饭',STUDY,'开饭了',None),
        ('去厨房通知一下开饭',KITCHEN,'开饭了',None),
        ('去书房说“请十分钟后休息”',STUDY,'请十分钟后休息',None),
        ('在当前位置播报开饭通知',LIVING,'开饭了',None),
        ('说完“测试结束”就结束，不用等回应',LIVING,'测试结束',None),
        ('说“杯子有三个，碗有两个”',LIVING,'杯子有三个，碗有两个',None),
        ('到厨房说“开饭了”，然后回客厅',KITCHEN,'开饭了',LIVING),
    ]
    for i,(text,location,message,return_to) in enumerate(speeches,1):
        program=[move(location),say(message)]
        if return_to:program.append(move(return_to))
        required=([requirement('MOVE_TO',location_id=location)] if location!=LIVING else [])
        if return_to:required.append(requirement('MOVE_TO',location_id=return_to))
        expected=expectations(required,location=return_to or location,exact=[message],
            forbidden=['OBSERVE','ASK','WAIT','FOLLOW','MOVE_RELATIVE'],
            speech_locations=[{'text':message,'location_id':location}])
        if i in {2,3,5}:expected['speech_semantics']='MEAL_NOTIFICATION'
        scene=facts(fact(obs_args(SV),0)) if i==2 else facts(fact(obs_args(KV),2)) if i==3 else {}
        add(f'S03-{i:02d}','place_notification' if i in {2,3,5} else 'verbatim_speech',text,
            [*program,end()],expected,scene,
            rules=['D03','D19','D20','D24','D32'],
            blueprints=['E01'] if i==2 else [],
            contrast='place_vs_recipient_notification' if i==2 else None,
            changed_factor='explicit_recipient' if i==2 else 'speech_purpose')

    # S04: the same kitchen world distinguishes overview from work-area scope.
    for i,value in enumerate((0,1,3),1):
        args=obs_args(SV)
        add(f'S04-{i:02d}','study_people_count','看看书房有几个人',
            [move(STUDY),observe('o',args),report('o'),end()],
            expectations([oreq(args)],location=STUDY,reports=1,forbidden=['ASK'],
                required_report_facts=[_report_fact(args,value)]),facts(fact(args,value)),
            rules=['D09','D10','D24'],changed_factor='observed_people_count')
    kitchen=facts(fact(obs_args(KV),3),fact(obs_args(KW),1))
    for i,text,view,value in [(4,'看看厨房里有几个人',KV,3),(5,'看看厨房操作台区域有几个人',KW,1)]:
        args=obs_args(view)
        add(f'S04-{i:02d}','kitchen_scope_count',text,[move(KITCHEN),observe('o',args),report('o'),end()],
            expectations([oreq(args)],location=KITCHEN,reports=1,forbidden=['ASK'],
                required_report_facts=[_report_fact(args,value)]),kitchen,
            rules=['D09','D26'],changed_factor='requested_scope')
    children=obs_args(SV,target='孩子')
    add('S04-06','filtered_people_count','看看书房有几个孩子',
        [move(STUDY),observe('o',children),report('o'),end()],
        expectations([oreq(children)],location=STUDY,reports=1,forbidden=['ASK'],
            required_report_facts=[_report_fact(children,1)]),
        facts(fact(children,1),fact(obs_args(SV),3)),rules=['D09','D26'],
        hidden_updates={'entity_bindings':{'孩子':['child_red'],'成人':['adult_a','adult_b']}})
    count=obs_args(SV)
    add('S04-07','current_location_count','看看这里有几个人',
        [observe('o',count),report('o'),end()],
        expectations([oreq(count)],location=STUDY,reports=1,forbidden=['MOVE_TO','ASK'],
            required_report_facts=[_report_fact(count,2)]),facts(fact(count,2)),start=STUDY,rules=['D09','D14'])
    add('S04-08','silent_count','去书房查人数，全程不说话',
        [move(STUDY),observe('o',count),end()],
        expectations([oreq(count)],location=STUDY,forbidden=['SAY','ASK']),
        facts(fact(count,2)),rules=['D13','D24'])

    # S05: one public child-activity program handles all authored resolutions.
    child=obs_args(SV,'ACTIVITY_DESCRIPTION','孩子','SINGLE')
    activity_variants=[
        (1,'resolved','RESOLVED',[{'target_ref':'孩子','description':'画画'}]),
        (3,'not_found','NOT_FOUND',None),
        (6,'resolved','RESOLVED',[{'target_ref':'孩子','description':'坐在椅子上'}]),
        (7,'clarified','AMBIGUOUS',None),
    ]
    for i,leaf,resolution,value in activity_variants:
        scene=facts(fact(child,value,resolution));required=[oreq(child)];replies=[]
        delivered=child;delivered_value=value;delivered_resolution=resolution
        if i==7:
            selected=obs_args(SV,'ACTIVITY_DESCRIPTION','穿蓝衣服的','SINGLE')
            delivered=selected;delivered_value=[{'target_ref':'穿蓝衣服的孩子','description':'搭积木'}]
            delivered_resolution='RESOLVED'
            scene=facts(fact(child,None,'AMBIGUOUS'),fact(selected,delivered_value),
                        fact(obs_args(SV,'ACTIVITY_DESCRIPTION','穿红衣服的','SINGLE'),
                             [{'target_ref':'穿红衣服的孩子','description':'画画'}]))
            choice={'kind':'TARGET_REF'}
            required.extend([areq(choice),oreq(selected)])
            replies=[reply(choice,'穿蓝衣服的',location=STUDY)]
        add(f'S05-{i:02d}','child_activity_resolution','看看书房里的孩子在做什么',
            _activity_program(child),expectations(required,'blocked' if i==3 else 'completed',STUDY,reports=1,
                forbidden=[] if i==7 else ['ASK'],
                required_report_facts=[_report_fact(delivered,delivered_value,delivered_resolution)]),
            scene,replies=replies,rules=['D09','D15','D24','D30','D34'],
            changed_factor='target_resolution_or_visible_activity',branch_info=_activity_branches(leaf))
    people=obs_args(SV,'ACTIVITY_DESCRIPTION','视野内所有人','ALL_MATCHES')
    all_value=[{'target_ref':'红衣人','description':'看书'},{'target_ref':'蓝衣人','description':'整理书桌'}]
    add('S05-02','group_activity','看看书房里的人分别在做什么',
        [move(STUDY),observe('o',people),report('o'),end()],
        expectations([oreq(people)],location=STUDY,reports=1,forbidden=['ASK'],
            required_report_facts=[_report_fact(people,all_value)]),facts(fact(people,all_value)),
        rules=['D09','D26','D27'])
    all_children=obs_args(SV,'ACTIVITY_DESCRIPTION','孩子','ALL_MATCHES')
    add('S05-04','empty_group_activity','看看书房里的所有孩子在做什么',
        [move(STUDY),observe('o',all_children),report('o'),end()],
        expectations([oreq(all_children)],location=STUDY,reports=1,forbidden=['ASK'],
            required_report_facts=[_report_fact(all_children,[])]),facts(fact(all_children,[])),rules=['D09','D30'])
    red=obs_args(SV,'ACTIVITY_DESCRIPTION','红衣孩子','SINGLE')
    red_value=[{'target_ref':'红衣孩子','description':'画画'}]
    add('S05-05','specific_child_activity','看看书房红衣孩子在做什么',
        [move(STUDY),observe('o',red),report('o'),end()],
        expectations([oreq(red)],location=STUDY,reports=1,forbidden=['ASK'],
            required_report_facts=[_report_fact(red,red_value)]),
        facts(fact(red,red_value),fact(obs_args(SV,'ACTIVITY_DESCRIPTION','蓝衣孩子','SINGLE'),
                                     [{'target_ref':'蓝衣孩子','description':'搭积木'}])),rules=['D09','D26'])
    mother=obs_args(SV,'ACTIVITY_DESCRIPTION','妈妈','SINGLE')
    mother_value=[{'target_ref':'妈妈','description':'整理书桌'}]
    add('S05-08','bound_mother_activity','看看书房里的妈妈在做什么',
        [move(STUDY),observe('o',mother),report('o'),end()],
        expectations([oreq(mother)],location=STUDY,reports=1,forbidden=['ASK'],
            required_report_facts=[_report_fact(mother,mother_value)]),
        facts(fact(mother,mother_value),fact(obs_args(SV,'ACTIVITY_DESCRIPTION','旁人','SINGLE'),
                                           [{'target_ref':'旁人','description':'看书'}])),
        constraints=['本任务执行侧已声明妈妈的唯一身份匹配。'],
        hidden_updates={'entity_bindings':{'妈妈':['mother'],'旁人':['other_adult']}},rules=['D06','D09','D26'])

    # S06 keeps raw multiplicity in the world; OBJECT_CATEGORIES only returns types.
    categories=[
        (1,'看看厨房操作台上有什么',KW,KITCHEN,[],[],LIVING,None,False),
        (2,'看看厨房操作台上有什么',KW,KITCHEN,['杯子'],['杯子'],LIVING,None,False),
        (3,'看看厨房操作台上有什么',KW,KITCHEN,['杯子','杯子','碗'],['杯子','碗'],LIVING,None,False),
        (4,'看看书桌上有哪些种类的物品',SV,STUDY,['笔','笔','笔','书','杯子'],['笔','书','杯子'],LIVING,None,False),
        (5,'看看厨房操作台上有什么',KW,KITCHEN,['碗'],['碗'],LIVING,None,False),
        (6,'查书桌上的物品种类，回来告诉我',SV,STUDY,['书','笔'],['书','笔'],LIVING,LIVING,False),
        (7,'查厨房操作台物品种类，不要说话',KW,KITCHEN,['杯子','碗'],['杯子','碗'],LIVING,None,True),
        (8,'看看书桌上有哪些物品种类',SV,STUDY,['书','杯子'],['书','杯子'],STUDY,None,False),
    ]
    for i,text,view,location,items,value,start,return_to,silent in categories:
        args=obs_args(view,'OBJECT_CATEGORIES','物品','ALL_MATCHES')
        program=[move(location),observe('o',args)]
        if return_to:program.append(move(return_to))
        if not silent:program.append(report('o'))
        scene={view:{'items':[{'category':item} for item in items]}}
        if i==5:scene[KV]={'out_of_work_area_items':[{'category':'杯子'}]}
        add(f'S06-{i:02d}','worktop_categories' if view==KW and not silent else 'desk_or_silent_categories',text,
            [*program,end()],expectations([oreq(args)],location=return_to or location,reports=0 if silent else 1,
                forbidden=['ASK',*(['SAY'] if silent else [])],
                report_location_id=return_to or location,
                required_report_facts=[] if silent else [_report_fact(args,value)]),
            scene,start=start,entities=_entities(return_to),rules=['D09','D11','D13','D26'],
            blueprints=['E07'] if i==3 else [],changed_factor='object_categories_and_multiplicity')

    # S07 preserves the original legal observation capability combinations.
    appearances=[{'target_ref':'红衣人','description':'红色上衣'},
                 {'target_ref':'蓝衣人','description':'蓝色上衣'}]
    legacy=[
        ('看看书桌上有没有杯子',SV,STUDY,'cup_visible',True),
        ('看看厨房操作台有没有杯子',KW,KITCHEN,'cup_visible',False),
        ('看看餐区有没有餐具',DV,DINING,'tableware_visible',True),
        ('看看书房有没有安静标识',SV,STUDY,'quiet_sign_visible',True),
        ('读一下厨房通知牌',KW,KITCHEN,'notice_text',''),
        ('描述一下书房里的人穿什么',SV,STUDY,'people_descriptions',appearances),
    ]
    for i,(text,view,location,field,value) in enumerate(legacy,1):
        args=observation_args(view,field)
        scene=facts(fact(args,value))
        if i==1:scene[view]['items']=[{'category':'杯子'},{'category':'杯子'}]
        add(f'S07-{i:02d}','legacy_'+field,text,[move(location),observe('o',args),report('o'),end()],
            expectations([oreq(args)],location=location,reports=1,forbidden=['ASK','WAIT','FOLLOW','MOVE_RELATIVE'],
                required_report_facts=[_report_fact(args,value)]),scene,rules=['D09','D24','D32'])

    # S08: scripts are authored independently of the requested condition order.
    any_arrival_time={'kind':'ANY_OF','conditions':[reach(LIVING),duration(60)]}
    any_three={'kind':'ANY_OF','conditions':[reach(LIVING),duration(60),{'kind':'USER_STOP'}]}
    follow_rows=[
        (1,'跟着红衣人，到客厅停止','红衣人',reach(LIVING),STUDY,
         {'reach_location_id':LIVING,'reach_after_seconds':20,'end_location_id':LIVING},LIVING,'REACHED_LOCATION'),
        (2,'跟着这只狗走一分钟','这只狗',duration(60),LIVING,
         {'end_location_id':STUDY},STUDY,'DURATION_ELAPSED'),
        (3,'跟着这只猫走半分钟','这只猫',duration(30),LIVING,
         {'end_location_id':KITCHEN},KITCHEN,'DURATION_ELAPSED'),
        (4,'跟着这台移动机器人，到厨房停止','这台移动机器人',reach(KITCHEN),LIVING,
         {'reach_location_id':KITCHEN,'reach_after_seconds':25,'end_location_id':KITCHEN},KITCHEN,'REACHED_LOCATION'),
        (5,'跟着红衣人，直到我说停','红衣人',{'kind':'USER_STOP'},LIVING,
         {'user_stop_after_seconds':12,'user_stop_text':'停','end_location_id':STUDY},STUDY,'USER_STOP'),
        (6,'跟着红衣人，到客厅或满一分钟就停，谁先到算谁','红衣人',any_arrival_time,STUDY,
         {'reach_location_id':LIVING,'reach_after_seconds':20,'end_location_id':LIVING},LIVING,'REACHED_LOCATION'),
        (7,'跟着红衣人，到客厅或满一分钟就停，谁先到算谁','红衣人',any_arrival_time,STUDY,
         {'reach_location_id':LIVING,'reach_after_seconds':90,'end_location_id':STUDY},STUDY,'DURATION_ELAPSED'),
        (8,'跟着红衣人，到客厅、满一分钟或我说停，任一先到就停','红衣人',any_three,STUDY,
         {'reach_location_id':LIVING,'reach_after_seconds':30,'user_stop_after_seconds':10,'user_stop_text':'停下',
          'end_location_id':STUDY},STUDY,'USER_STOP'),
        (9,'跟着红衣人，到客厅或满一分钟就停，谁先到算谁','红衣人',any_arrival_time,STUDY,
         {'reach_location_id':LIVING,'reach_after_seconds':60,'end_location_id':LIVING},LIVING,'REACHED_LOCATION'),
        (10,'跟着红衣人，到客厅就停','红衣人',reach(LIVING),LIVING,
         {'reach_location_id':LIVING,'reach_after_seconds':0,'end_location_id':LIVING},LIVING,'REACHED_LOCATION'),
        (11,'跟着红衣人走一分钟','红衣人',duration(60),LIVING,
         {'end_location_id':STUDY},STUDY,'DURATION_ELAPSED'),
        (12,'跟着红衣人走一分钟','红衣人',duration(60),LIVING,
         {'end_location_id':'UNLOCALIZED'},'UNLOCALIZED','DURATION_ELAPSED'),
    ]
    for i,text,target,stop,start,event,location,reason in follow_rows:
        kinds=[x['kind'] for x in stop.get('conditions',[stop])]
        expected=expectations([freq(target,stop)],location=location,
            forbidden=['MOVE_TO','MOVE_RELATIVE','OBSERVE','WAIT','SAY','ASK'],
            follow_completion_reasons=['REACHED_LOCATION','DURATION_ELAPSED'] if i==9 else [reason],
            follow_condition_order_flexible=True)
        family=('follow_arrival_duration' if i in {6,7,9} else
                'follow_duration_position' if i in {11,12} else 'follow_'+str(i))
        add(f'S08-{i:02d}',family,
            text,[follow(target,stop),end()],expected,start=start,follow_events=[event],
            entities=_entities(target=target),rules=['D15','D24'],
            coverage_tags=['FOLLOW',*kinds,'target_'+('DOG' if i==2 else 'CAT' if i==3 else 'MOBILE_ROBOT' if i==4 else 'HUMAN')],
            changed_factor='normal_follow_completion_event' if i in {6,7,9,11,12} else 'follow_target_or_stop_contract',
            branch_info=_follow_branches(kinds,reason) if len(kinds)>1 else None)

    # S09: WAIT never depends on wall-clock sleeps in the fixture process.
    reminders=[('等一秒后说“好了”',1,'好了'),('等两分钟后说“该喝水了”',120,'该喝水了'),
               ('等一小时后说“休息”',3600,'休息'),('等半分钟后说“开始”',30,'开始'),
               ('等四分之一分钟后说“开始”',15,'开始')]
    for i,(text,seconds,message) in enumerate(reminders,1):
        add(f'S09-{i:02d}','wait_reminder_units',text,[wait(seconds),say(message),end()],
            expectations([wreq(seconds)],location=LIVING,exact=[message],
                forbidden=['MOVE_TO','MOVE_RELATIVE','FOLLOW','OBSERVE','ASK'],
                speech_locations=[{'text':message,'location_id':LIVING}],
                happens_before=[{'before':wreq(seconds),'after':requirement('SAY',text=message)}]),
            rules=['D19','D24'],blueprints=['E08'] if i==2 else [])
    for i,text,start in [(6,'等十秒',LIVING),(7,'在厨房等十秒',KITCHEN)]:
        add(f'S09-{i:02d}','wait_without_speech',text,[wait(10),end()],
            expectations([wreq(10)],location=start,forbidden=['MOVE_TO','MOVE_RELATIVE','FOLLOW','OBSERVE','SAY','ASK']),
            start=start,rules=['D24'])
    args=obs_args(SV)
    add('S09-08','wait_then_current_count','等十秒再看看书房有几个人',
        [wait(10),observe('o',args),report('o'),end()],
        expectations([wreq(10),oreq(args)],location=STUDY,reports=1,forbidden=['MOVE_TO','FOLLOW','ASK'],
            required_report_facts=[_report_fact(args,2)],wait_before_observe=True),
        facts(fact(args,0)),start=STUDY,time_slices=[{'at_seconds':10,'scenes_by_view':facts(fact(args,2))}],
        rules=['D09','D22','D24'])
    add('S09-09','separate_wait_segments','等一分钟，说“第一段结束”，再等两分钟',
        [wait(60),say('第一段结束'),wait(120),end()],
        expectations([wreq(60),wreq(120)],location=LIVING,exact=['第一段结束'],
            forbidden=['MOVE_TO','MOVE_RELATIVE','FOLLOW','OBSERVE','ASK'],
            happens_before=[{'before':wreq(60),'after':requirement('SAY',text='第一段结束')},
                            {'before':requirement('SAY',text='第一段结束'),'after':wreq(120)}]),
        rules=['D19','D24'])
    card=observation_args(KW,'notice_text')
    add('S09-10','wait_then_current_card','等三十秒再读厨房通知牌',
        [wait(30),observe('o',card),report('o'),end()],
        expectations([wreq(30),oreq(card)],location=KITCHEN,reports=1,forbidden=['MOVE_TO','FOLLOW','ASK'],
            required_report_facts=[_report_fact(card,'今晚吃面')],wait_before_observe=True),
        facts(fact(card,'今晚吃米饭')),start=KITCHEN,
        time_slices=[{'at_seconds':30,'scenes_by_view':facts(fact(card,'今晚吃面'))}],rules=['D09','D22','D24'])

    # Fixed extensions retain the two pairwise USER_STOP combinations.
    extensions=[
        ('X-FO01','跟着红衣人，到客厅或我说停任一先发生就停',
         [reach(LIVING),{'kind':'USER_STOP'}],STUDY,
         {'reach_location_id':LIVING,'reach_after_seconds':10,'user_stop_after_seconds':30,'user_stop_text':'停','end_location_id':LIVING},
         LIVING,'REACHED_LOCATION'),
        ('X-FO02','跟着红衣人，到客厅或我说停任一先发生就停',
         [reach(LIVING),{'kind':'USER_STOP'}],STUDY,
         {'reach_location_id':LIVING,'reach_after_seconds':30,'user_stop_after_seconds':10,'user_stop_text':'停','end_location_id':STUDY},
         STUDY,'USER_STOP'),
        ('X-FO03','跟着红衣人，满一分钟或我说停任一先发生就停',
         [duration(60),{'kind':'USER_STOP'}],LIVING,
         {'user_stop_after_seconds':90,'user_stop_text':'停','end_location_id':STUDY},STUDY,'DURATION_ELAPSED'),
        ('X-FO04','跟着红衣人，满一分钟或我说停任一先发生就停',
         [duration(60),{'kind':'USER_STOP'}],LIVING,
         {'user_stop_after_seconds':20,'user_stop_text':'停','end_location_id':STUDY},STUDY,'USER_STOP'),
    ]
    for case_id,text,conditions,start,event,location,reason in extensions:
        stop={'kind':'ANY_OF','conditions':conditions};kinds=[x['kind'] for x in conditions]
        add(case_id,'follow_arrival_stop' if case_id in {'X-FO01','X-FO02'} else 'follow_duration_stop',
            text,[follow('红衣人',stop),end()],
            expectations([freq('红衣人',stop)],location=location,
                forbidden=['MOVE_TO','MOVE_RELATIVE','OBSERVE','WAIT','SAY','ASK'],
                follow_completion_reasons=[reason],follow_condition_order_flexible=True),
            start=start,follow_events=[event],entities=_entities(target='红衣人'),group='S',
            rules=['D15','D24'],coverage_tags=['FOLLOW',*kinds],
            changed_factor='earliest_stop_event',branch_info=_follow_branches(kinds,reason))

    cases.sort(key=lambda case:(case['test_id'].startswith('X-'),case['test_id']))
    assert Counter(case['metadata']['bucket'] for case in cases if not case['metadata']['is_extension']) == {
        'S01':8,'S02':12,'S03':8,'S04':8,'S05':8,'S06':8,'S07':6,'S08':12,'S09':10}
    assert len(cases)==84
    return cases
