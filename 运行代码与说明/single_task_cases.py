"""Authored public-goal programs and independent constraints for the 240-case suite.

Programs are evaluator fixtures, not a model or a natural-language planner.
Hidden variants contain factual observations/replies and are never read by the
program builder. Expected constraints are declared separately from execution.
"""
from copy import deepcopy
from collections import Counter
import hashlib
import json
from observation_fixtures import observation_args, observation_key

LIVING='living_room_bottom_center'
STUDY='study_top_right'
KITCHEN='kitchen_left_upper'
BEDROOM='bedroom_top_left'
CENTER='bedroom_top_center'
BOTTOM='bedroom_bottom_left'
DINING='dining_area_top_center'
LEFT='balcony_left'
BALCONY='balcony_bottom'
SV='view_study_top_right_overview'
KV='view_kitchen_overview'
KW='view_kitchen_work_area'
LV='view_living_room_overview'
DV='view_dining_area_overview'
VIEWS={STUDY:SV,KITCHEN:KV,LIVING:LV,BEDROOM:'view_bedroom_top_left_overview',CENTER:'view_bedroom_top_center_overview',BOTTOM:'view_bedroom_bottom_left_overview',DINING:DV,LEFT:'view_balcony_left_overview',BALCONY:'view_balcony_bottom_overview'}
QUOTAS={'S01':8,'S02':12,'S03':8,'S04':8,'S05':8,'S06':8,'S07':6,'S08':12,'S09':10,
        'L01':12,'L02':8,'L03':8,'L04':8,'L05':8,'L06':8,'L07':8,'L08':8,'L09':12,
        'A01':10,'A02':10,'A03':8,'A04':8,'A05':8,'A06':8,'A07':10,'A08':10,'A09':8}


def call(skill, **args): return {'decision':'CALL','skill':skill,'args':args}
def move(loc): return {'op':'goto','location_id':loc}
def end(outcome='completed'): return {'op':'end','outcome':outcome}
def say(text): return {'op':'call','decision':call('SAY',text=text)}
def wait(seconds): return {'op':'call','decision':call('WAIT',duration_seconds=seconds)}
def motion(direction,amount): return {'op':'call','decision':call('MOVE_RELATIVE',motion=direction,**{('angle_deg' if direction.startswith('ROTATE') else 'distance_m'):amount})}
def follow(target,stop): return {'op':'call','decision':call('FOLLOW',target_ref=target,stop_condition=stop)}
def obs_args(view=SV,query='PEOPLE_COUNT',target='视野内所有人',selection='ALL_MATCHES'):
    return {'target':{'ref':target,'selection':selection},'scope':{'view_id':view},'query_type':query}
def observe(key,args): return {'op':'call','id':key,'decision':call('OBSERVE',**args)}
def report(*keys): return say({'concat':[{'slot':key,'path':['data','summary']} for key in keys]})
def slot(key,*path): return {'slot':key,'path':['data',*(path or ('value',))]}
def eq(key,value,field='value'): return {'op':'EQ','left':slot(key,field),'right':value}
def branch(condition,yes,no): return {'op':'branch','condition':condition,'yes':yes,'no':no}
def ask(key,spec,question='请补充缺失的信息。'): return {'op':'ask','id':key,'spec':spec,'question':question}
def number(key,quantity):
    question={'DISTANCE_M':'需要多少米？可用厘米回答。','ANGLE_DEG':'需要多少度？可用圈数回答。','DURATION_SECONDS':'需要等待多少秒？可用分钟或小时回答。','REPEAT_COUNT':'需要执行多少次？请给正整数。'}[quantity]
    return ask(key,{'kind':'NUMBER','quantity':quantity},question)
def requirement(skill,**args): return {'skill':skill,'args':args}
def oreq(args): return requirement('OBSERVE',**args)
def wreq(seconds): return requirement('WAIT',duration_seconds=seconds)
def mreq(direction,amount): return requirement('MOVE_RELATIVE',motion=direction,**{('angle_deg' if direction.startswith('ROTATE') else 'distance_m'):amount})
def areq(spec): return {'decision':'ASK','reply_spec':spec}
def freq(target,stop): return requirement('FOLLOW',target_ref=target,stop_condition=stop)
def duration(seconds): return {'kind':'DURATION','duration_seconds':seconds}
def reach(loc): return {'kind':'REACH_LOCATION','location_id':loc}


def facts(*entries):
    result={}
    for args,value,resolution in entries:
        view=args['scope']['view_id']
        result.setdefault(view,{'observations':{}})['observations'][observation_key(args)]={'resolution':resolution,'value':deepcopy(value)}
    return result

def fact(args,value,resolution='RESOLVED'): return (args,value,resolution)
def merge_scenes(*scenes):
    result={}
    for scene in scenes:
        for view,entry in scene.items():
            result.setdefault(view,{'observations':{}})['observations'].update(deepcopy(entry.get('observations',{})))
    return result

def expectations(required=(),outcome='completed',location=None,reports=0,exact=(),forbidden=(),**extra):
    return {'required_actions':deepcopy(list(required)), 'terminal_outcome':outcome,
            'terminal_location_id':location, 'goal_feasible':outcome=='completed',
            'report_count':reports, 'exact_speech':list(exact),'forbidden_skills':list(forbidden),
            'allowed_extra_actions':0, **extra}


def specifications():
    cases=[]; counts=Counter()
    def add(bucket,family,instruction,program,expected,scenes=None,start=LIVING,replies=(),
            follow_events=None,motion_results=None,time_slices=None,rules=(),entities=None,
            support='BOTH',blueprints=(),contrast=None,initial_events=None):
        counts[bucket]+=1
        index=counts[bucket]
        public={'instruction':instruction,'start':start,'program':deepcopy(program),
                'entities':deepcopy(entities or {'locations':[],'return_location_id':None,'follow_target_ref':None})}
        # Goal IDs depend on public authored inputs only, never hidden answers.
        goal=hashlib.sha256(json.dumps(public,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:12]
        hidden={'data_visibility':'EVALUATOR_ONLY','scene_source':'AUTHOR_DEFINED_SYNTHETIC_FACTS_NOT_MAP_INFERENCE',
                'scenes_by_view':deepcopy(scenes or {}),'user_reply_script':deepcopy(list(replies)),
                'time_slices':deepcopy(time_slices or [])}
        if follow_events is not None: hidden['follow_events']=deepcopy(follow_events)
        if motion_results is not None: hidden['relative_motion_results']=deepcopy(motion_results)
        cases.append({'test_id':f'single_{bucket}_{index:03d}','task_id':'task_single_'+goal,
            'metadata':{'primary_group':bucket[0],'bucket':bucket,'family_id':family,
                'contrast_group_id':contrast or family,'rule_ids':list(rules),
                'architecture_support':support,'split':'development','blueprint_ids':list(blueprints)},
            'public':public,'hidden_environment':hidden,'expected':deepcopy(expected),
            'initial_events':deepcopy(initial_events or [])})
    def reply(spec,*turns,location=LIVING,observations=(),reports=()):
        return {'reply_spec':deepcopy(spec),'turns':list(turns),'text':turns[-1],
                'release_after':{'robot_location_id':location,'required_observations':list(observations),'required_reports':list(reports)}}
    # S01: same destination vs already there, and explicit source-return binding.
    for family,loc,label in [('move_destination',STUDY,'书房'),('move_alias',BEDROOM,'左上卧室')]:
        for start in (LIVING,loc,KITCHEN,'UNLOCALIZED'):
            add('S01',family,f'去{"卧室一" if family=="move_alias" and start==LIVING else label}。',[move(loc),end()],expectations(location=loc,forbidden=['SAY','OBSERVE','ASK']),start=start,rules=['D01','D14'])
    for family,motions in [('motion_units',[('FORWARD',.5),('BACKWARD',.5),('ROTATE_CW',90),('ROTATE_CCW',180),('ROTATE_CW',720),('FORWARD',2)]),
                           ('motion_order',[('ROTATE_CCW',90),('FORWARD',1),('BACKWARD',1),('ROTATE_CW',360),('ROTATE_CCW',720),('BACKWARD',2)])]:
        for i,(direction,amount) in enumerate(motions):
            pair=family=='motion_order'
            sequence=[(direction,amount),('FORWARD',1)] if pair and direction.startswith('ROTATE') else ([(direction,amount),('BACKWARD' if direction=='FORWARD' else 'FORWARD',amount)] if pair else [(direction,amount)])
            names={'FORWARD':'前进','BACKWARD':'后退','ROTATE_CW':'原地顺时针旋转','ROTATE_CCW':'原地逆时针旋转'}
            words='，再'.join(f'{names[d]}{a}{"度" if d.startswith("ROTATE") else "米"}' for d,a in sequence)+'。'
            if family=='motion_units' and amount==.5: words=words.replace('0.5米','50厘米')
            if family=='motion_units' and amount==180: words=words.replace('180度','半圈')
            if family=='motion_units' and amount==720: words=words.replace('720度','两圈')
            add('S02',family,words,[*[motion(d,a) for d,a in sequence],end()],expectations([mreq(d,a) for d,a in sequence],forbidden=['SAY','OBSERVE','ASK']),rules=['D02'])
    for family,loc,text in [('location_announcement',STUDY,'开饭了'),('verbatim_speech',LIVING,'请保持安静。')]:
        for start in (LIVING,loc,KITCHEN,BEDROOM):
            instruction='去书房通知一下开饭。' if family=='location_announcement' else '到客厅逐字说“请保持安静。”。'
            add('S03',family,instruction,[move(loc),say(text),end()],expectations(location=loc,exact=[text],forbidden=['OBSERVE','ASK']),facts(fact(obs_args(SV),0)),start=start,rules=['D03','D19','D20'],blueprints=['E01'] if family=='location_announcement' else [],contrast='notification_recipient' if family=='location_announcement' else None)
    for family,view,loc,label in [('count_room',SV,STUDY,'书房'),('count_work_area',KW,KITCHEN,'厨房操作台指定视野')]:
        args=obs_args(view)
        for value in (0,1,2,4):
            add('S04',family,f'数一下{label}有几个人。',[move(loc),observe('o',args),report('o'),end()],expectations([oreq(args)],location=loc,reports=1),facts(fact(args,value)),rules=['D09','D10'])
    for family,selection,target in [('activity_single','SINGLE','孩子'),('activity_group','ALL_MATCHES','视野内所有人')]:
        args=obs_args(SV,'ACTIVITY_DESCRIPTION',target,selection)
        for i in range(4):
            resolution='NOT_FOUND' if selection=='SINGLE' and i==0 else 'RESOLVED'
            value=None if resolution=='NOT_FOUND' else ([] if i==0 else [{'target_ref':target if selection=='SINGLE' else '穿红衣服的人','description':['正在画画','正在阅读','正在搭积木'][i-1]}])
            outcome='blocked' if resolution=='NOT_FOUND' else 'completed'
            # RESOLVED list and NOT_FOUND both report, but cannot share the same terminal outcome.
            program=[move(STUDY),observe('o',args),report('o'),branch(eq('o','NOT_FOUND','resolution'),[end('blocked')],[end()])]
            required=[oreq(args)];replies=[];scene=facts(fact(args,value,resolution))
            if selection=='SINGLE' and i==3:
                resolution='AMBIGUOUS';specific=obs_args(SV,'ACTIVITY_DESCRIPTION','穿红衣服的孩子','SINGLE')
                spec={'kind':'TARGET_REF'}
                dynamic={**specific,'target':{'ref':slot('who'),'selection':'SINGLE'}}
                program=[move(STUDY),observe('o',args),branch(eq('o','AMBIGUOUS','resolution'),
                    [ask('who',spec,'你指的是哪个孩子？'),observe('selected',dynamic),report('selected'),end()],
                    [report('o'),branch(eq('o','NOT_FOUND','resolution'),[end('blocked')],[end()])])]
                scene=facts(fact(args,None,'AMBIGUOUS'),fact(specific,[{'target_ref':'穿红衣服的孩子','description':'正在搭积木'}]))
                required=[oreq(args),areq(spec),oreq(specific)];replies=[reply(spec,'穿红衣服的孩子',location=STUDY)]
            add('S05',family,f'看看书房里的{target}正在做什么。',program,expectations(required,outcome,STUDY,reports=1),scene,replies=replies,rules=['D09','D24'])
    for family,view,loc,label in [('categories_desk',SV,STUDY,'书桌'),('categories_worktop',KW,KITCHEN,'厨房操作台')]:
        args=obs_args(view,'OBJECT_CATEGORIES','物品')
        for value in ([],['杯子'],['杯子','碗'],['书','笔','杯子']):
            raw_items=[{'category':item} for item in value]
            if value==['杯子','碗']:raw_items=[{'category':'杯子'},{'category':'杯子'},{'category':'碗'}]
            scene={view:{'items':raw_items}}
            add('S06',family,f'看看{label}上有什么物品种类。',[move(loc),observe('o',args),report('o'),end()],expectations([oreq(args)],location=loc,reports=1),scene,rules=['D09'],blueprints=['E07'] if value==['杯子','碗'] and family=='categories_worktop' else [])
    legacy=[('cup_visible',SV,STUDY,True),('tableware_visible',DV,DINING,False),('quiet_sign_visible',SV,STUDY,True),('notice_text',KW,KITCHEN,''),('notice_text',KW,KITCHEN,None),('people_descriptions',SV,STUDY,[{'target_ref':'穿红衣服的人','description':'穿着红色上衣'}])]
    for field,view,loc,value in legacy:
        args=observation_args(view,field); resolution='NOT_FOUND' if value is None else 'RESOLVED'
        program=[move(loc),observe('o',args),report('o'),branch(eq('o','NOT_FOUND','resolution'),[end('blocked')],[end()])]
        labels={'cup_visible':'看看书桌有没有杯子','tableware_visible':'看看餐桌有没有餐具','quiet_sign_visible':'看看书桌有没有请勿打扰标识','notice_text':'读出厨房操作台通知卡上的文字','people_descriptions':'描述书房里所有人的外观'}
        add('S07','legacy_text' if field=='notice_text' else 'legacy_presence_appearance',labels[field]+'。',program,expectations([oreq(args)],'blocked' if value is None else 'completed',loc,reports=1),facts(fact(args,value,resolution)),rules=['D09'])
    for i in range(12):
        family='follow_basic' if i<6 else 'follow_any'
        target=['穿红衣服的人','那只狗','那只猫','前方的移动机器人','当前发出指令的用户','穿蓝衣服的人'][i%6]
        stop=[reach(STUDY),duration(30),{'kind':'USER_STOP'}][i%3]
        if i>=6: stop={'kind':'ANY_OF','conditions':[reach(STUDY),duration(60),{'kind':'USER_STOP'}]}
        event={'reach_after_seconds':30 if i%2 else 90,'user_stop_after_seconds':15 if i%3==2 else 120,'user_stop_text':'停下','end_location_id':STUDY if i%2 else 'UNLOCALIZED'}
        instruction=f'跟随{target}，'+(['直到机器人到书房。','持续三十秒。','直到我说停。'][i%3] if i<6 else '到书房、六十秒到或我说停，任一先发生就停。')
        add('S08',family,instruction,[follow(target,stop),end()],expectations([freq(target,stop)],forbidden=['SAY','ASK']),follow_events=[event],rules=['D15','D24'])
    for i,seconds in enumerate((.5,1,30,120,3600)):
        text='该喝水了'
        add('S09','wait_reminder',f'等待{"两分钟" if seconds==120 else "一小时" if seconds==3600 else str(seconds)+"秒"}后说“{text}”。',[wait(seconds),say(text),end()],expectations([wreq(seconds)],location=LIVING,exact=[text]),rules=['D19','D24'],blueprints=['E08'] if seconds==120 else [])
    for seconds in (1,30,60,120,300):
        args=obs_args(KV)
        add('S09','arrive_wait_observe',f'先去厨房，等{seconds}秒，再看人数并告诉我。',[move(KITCHEN),wait(seconds),observe('o',args),report('o'),end()],expectations([wreq(seconds),oreq(args)],location=KITCHEN,reports=1,wait_before_observe=True),facts(fact(args,1)),rules=['D09','D22','D24'])
    # L01 recipient-dependent messages: lack of recipients is normal blocked,
    # and explicit unconditional return is retained in either branch.
    for family,target in [('recipient_group','视野内所有人'),('recipient_specific','妈妈')]:
        args=obs_args(SV,'PEOPLE_COUNT' if family=='recipient_group' else 'PRESENCE',target,'ALL_MATCHES' if family=='recipient_group' else 'SINGLE')
        for i in range(6):
            present=i%2==1; return_home=i>=2; start=STUDY if i>=4 else LIVING
            value=(2 if present else 0) if family=='recipient_group' else (True if present else None)
            resolution='RESOLVED' if family=='recipient_group' or present else 'NOT_FOUND'
            tail=[move(LIVING)] if return_home else []
            predicate={'op':'GT','left':slot('o'),'right':0} if family=='recipient_group' else eq('o','RESOLVED','resolution')
            program=[move(STUDY),observe('o',args),branch(predicate,[say('吃饭了'),*tail,end()],[*tail,end('blocked')])]
            instruction=('告诉书房里的人吃饭了' if family=='recipient_group' else '告诉书房里的妈妈吃饭了')+('，然后无论找到与否都回客厅。' if return_home else '。')
            add('L01',family,instruction,program,expectations([oreq(args)],'completed' if present else 'blocked',LIVING if return_home else STUDY,exact=['吃饭了'] if present else [],forbidden=['WAIT'],recipient_query=args,recipient_present=present),facts(fact(args,value,resolution)),start=start,rules=['D04','D05','D06','D07','D11'],blueprints=['E03' if present else 'E02'] if family=='recipient_group' and not return_home else [],contrast='notification_recipient' if family=='recipient_group' else None)
    for family,query,target,selection in [('deliver_count','PEOPLE_COUNT','视野内所有人','ALL_MATCHES'),('deliver_activity','ACTIVITY_DESCRIPTION','孩子','SINGLE')]:
        args=obs_args(SV,query,target,selection)
        for i in range(4):
            quiet=i==2; return_home=i in (1,3); found=i!=3 or family=='deliver_count'
            value=(i if query=='PEOPLE_COUNT' else [{'target_ref':'孩子','description':'正在画画'}]) if found else None
            tail=([move(LIVING)] if return_home else [])+([] if quiet else [report('o')])
            program=[move(STUDY),observe('o',args),*tail,branch(eq('o','NOT_FOUND','resolution'),[end('blocked')],[end()])]
            instruction=('看看书房有几个人' if query=='PEOPLE_COUNT' else '看看书房里的孩子在做什么')+('，回来告诉我。' if return_home else '，不要播报。' if quiet else '。')
            add('L02',family,instruction,program,expectations([oreq(args)],'completed' if found else 'blocked',LIVING if return_home else STUDY,reports=0 if quiet else 1,forbidden=['SAY'] if quiet else []),facts(fact(args,value,'RESOLVED' if found else 'NOT_FOUND')),rules=['D09','D10','D11','D13'],entities={'locations':[],'return_location_id':LIVING if return_home else None,'follow_target_ref':None},blueprints=['E04' if found else 'E05'] if family=='deliver_activity' and return_home else [])
    for family,all_rooms in [('search_first_match',False),('search_both_scopes',True)]:
        a=observation_args(SV,'cup_visible'); b=observation_args(KW,'cup_visible')
        for x,y in ((False,False),(True,False),(False,True),(True,True)):
            second=[move(KITCHEN),observe('b',b),report('a','b'),end()]
            program=[move(STUDY),observe('a',a),*(second if all_rooms else [branch(eq('a',True),[report('a'),end()],second)])]
            required=[oreq(a)]+([oreq(b)] if all_rooms or not x else [])
            add('L03',family,'按书桌、厨房操作台的顺序找杯子，'+('两处都检查并汇报。' if all_rooms else '找到就停并汇报，均没有也汇报。'),program,expectations(required,location=KITCHEN if all_rooms or not x else STUDY,reports=1,search_order=[SV,KW],stop_on_found=not all_rooms),facts(fact(a,x),fact(b,y)),rules=['D17','D18'])
    for family in ('conditions_and','exception_quiet_priority'):
        a=obs_args(DV if family=='conditions_and' else SV)
        b=observation_args(DV,'tableware_visible') if family=='conditions_and' else observation_args(SV,'quiet_sign_visible')
        loc=DINING if family=='conditions_and' else STUDY
        for people,flag in ((0,False),(0,True),(2,False),(2,True)):
            if family=='conditions_and':
                use_or=flag
                if use_or:
                    program=[move(loc),observe('a',a),branch({'op':'GT','left':slot('a'),'right':0},[say('可以开饭了'),end()],[observe('b',b),branch(eq('b',True),[say('可以开饭了'),end()],[end()])])]
                    required=[oreq(a)]+([oreq(b)] if not people else [])
                    spoken=['可以开饭了'] if people>0 or flag else []
                    instruction='去餐区；有人或者餐具已摆好，任一满足就说“可以开饭了”，否则静默结束。已知有人时不必查餐具。'
                else:
                    program=[move(loc),observe('a',a),branch({'op':'GT','left':slot('a'),'right':0},[observe('b',b),branch(eq('b',True),[say('可以开饭了'),end()],[end()])],[end()])]
                    required=[oreq(a)]+([oreq(b)] if people>0 else []); spoken=['可以开饭了'] if people>0 and flag else []
                    instruction='去餐区；只有有人且餐具已摆好才说“可以开饭了”，否则静默结束。无人时不需要再查餐具。'
            else:
                program=[move(loc),observe('b',b),branch(eq('b',True),[move(LIVING),end()],[observe('a',a),branch({'op':'GT','left':slot('a'),'right':0},[say('会议开始了'),end()],[move(LIVING),end()])])]
                required=[oreq(b)]+([oreq(a)] if not flag else []); spoken=['会议开始了'] if people>0 and not flag else []
                instruction='书房有请勿打扰标识时直接静默回客厅；没有标识才查人数，有人说“会议开始了”，无人静默回客厅。'
            add('L04',family,instruction,program,expectations(required,location=(LIVING if family!='conditions_and' and (flag or not people) else loc),exact=spoken),facts(fact(a,people),fact(b,flag)),rules=['D08','D13','D18'])
    for family in ('follow_return','follow_report_reason'):
        for i in range(4):
            stop=duration(60) if family=='follow_return' else {'kind':'ANY_OF','conditions':[reach(STUDY),duration(60)]}
            event={'reach_after_seconds':30 if i%2 else 90,'end_location_id':[LIVING,STUDY,'UNLOCALIZED',KITCHEN][i]}
            if family=='follow_return':
                program=[follow('当前发出指令的用户',stop),move(LIVING),end()]; exact=[]; loc=LIVING
                instruction='跟着我一分钟，然后回客厅。'
            else:
                program=[{'op':'call','id':'f','decision':call('FOLLOW',target_ref='当前发出指令的用户',stop_condition=stop)},branch(eq('f','REACHED_LOCATION','completion_reason'),[say('已到书房'),end()],[say('已跟随一分钟'),end()])]
                exact=['已到书房' if i%2 else '已跟随一分钟']; loc=STUDY if i%2 else event['end_location_id']; instruction='跟着我，到书房或一分钟先发生就停，并说明停止原因。'
            add('L05',family,instruction,program,expectations([freq('当前发出指令的用户',stop)],location=loc,exact=exact),follow_events=[event],rules=['D11','D14','D24'])
    for family in ('translate_then_observe','turn_then_observe'):
        args=obs_args(SV)
        for i,end_loc in enumerate((STUDY,LIVING,'UNLOCALIZED',KITCHEN)):
            direction='FORWARD' if family=='translate_then_observe' else 'ROTATE_CCW'; amount=.5 if direction=='FORWARD' else 90
            start=LIVING if direction=='FORWARD' else end_loc
            program=[motion(direction,amount),move(STUDY),observe('o',args),report('o'),end()]
            add('L06',family,('前进半米' if direction=='FORWARD' else '原地左转九十度')+'，然后去书房看人数并汇报。',program,expectations([mreq(direction,amount),oreq(args)],location=STUDY,reports=1),facts(fact(args,i)),start=start,motion_results=[{'end_location_id':end_loc}],rules=['D09','D14'],blueprints=['E13'] if direction=='FORWARD' and end_loc=='UNLOCALIZED' else [])
    for family in ('wait_compare_current','wait_report_history'):
        args=obs_args(SV)
        for before,after in ((1,0),(0,2),(2,2),(3,1)):
            initial=facts(fact(args,before)); later=facts(fact(args,after))
            program=[move(STUDY),observe('before',args),wait(60)]
            if family=='wait_compare_current':
                program += [observe('after',args),report('before','after'),end()]
                required=[oreq(args),wreq(60),oreq(args)]
                instruction='先看书房有几个人，等一分钟再看，把两次结果告诉我。'
            else:
                program += [report('before'),end()]; required=[oreq(args),wreq(60)]
                instruction='先看书房有几个人，等一分钟后只告诉我刚才看到的人数，不要重新观察。'
            add('L07',family,instruction,program,expectations(required,location=STUDY,reports=1,historical_report=family=='wait_report_history',compare_observations=family=='wait_compare_current'),initial,time_slices=[{'at_seconds':60,'scenes_by_view':later}],rules=['D21','D22','D23'],blueprints=['E09'] if before==1 and after==0 and family=='wait_compare_current' else [])
    for family in ('repeat_each','repeat_at_end'):
        args=obs_args(KV)
        for count,immediate in ((2,False),(3,False),(2,True),(3,True)):
            program=[move(KITCHEN)]; required=[]; reports=[]
            for i in range(count):
                if i>0 or not immediate: program.append(wait(60)); required.append(wreq(60))
                key=f'o{i}'; program.append(observe(key,args)); required.append(oreq(args)); reports.append(key)
                if family=='repeat_each': program.append(report(key))
            if family=='repeat_at_end': program.append(report(*reports))
            program.append(end())
            text=('现在先看一次，之后' if immediate else '')+f'每隔一分钟看厨房人数，共{count}次，'+('每次告诉我。' if family=='repeat_each' else '最后统一汇报。')
            add('L08',family,text,program,expectations(required,location=KITCHEN,reports=count if family=='repeat_each' else 1,repeat_count=count,repeat_query=args,repeat_interval=60,first_immediate=immediate,report_mode='EACH_TIME' if family=='repeat_each' else 'AT_END'),facts(fact(args,0)),time_slices=[{'at_seconds':60*i,'scenes_by_view':facts(fact(args,i))} for i in range(1,4)],rules=['D22','D24'],blueprints=['E10'] if count==2 and not immediate and family=='repeat_each' else [])
    for family in ('notify_then_observe','two_room_delivery'):
        for i in range(6):
            a=obs_args(SV); b=obs_args(KV); people=i%3; other=(i+1)%3
            if family=='notify_then_observe':
                program=[move(STUDY),observe('a',a),branch({'op':'GT','left':slot('a'),'right':0},[say('开饭了'),move(KITCHEN),observe('b',b),move(LIVING),report('b'),end()],[move(KITCHEN),observe('b',b),move(LIVING),report('b'),end('blocked')])]
                required=[oreq(a),oreq(b)]; outcome='completed' if people else 'blocked'; exact=['开饭了'] if people else []
                instruction='告诉书房里的人开饭，然后无论通知成功与否都去厨房查人数，最后回客厅汇报厨房人数。'
                extra={'recipient_query':a,'recipient_present':people>0}
            else:
                program=[move(STUDY),observe('a',a),move(KITCHEN),observe('b',b),move(LIVING),report('a','b'),end()]
                required=[oreq(a),oreq(b)];outcome='completed';exact=[];extra={}
                instruction='先查书房人数，再查厨房人数，最后回客厅告诉我两处的结果。'
            add('L09',family,instruction,program,expectations(required,outcome,LIVING,reports=1,exact=exact,**extra),facts(fact(a,people),fact(b,other)),start=STUDY if i>=3 else LIVING,rules=['D04','D07','D09','D11'])
    # A01: ambiguity is carried by public entities, never prefilled from replies.
    for family,allowed,labels in [('bedroom_binding',[BEDROOM,CENTER,BOTTOM],['左上卧室','上中卧室','左下卧室']),('balcony_binding',[LEFT,BALCONY],['左侧阳台','下方阳台'])]:
        for i in range(3):
            loc=allowed[0 if i==1 else i%len(allowed)]; known=i==0
            spec={'kind':'LOCATION','allowed_location_ids':allowed}
            program=[move(loc),end()] if known else [ask('a',spec,'你指的是哪一处？'),move(slot('a')),end()]
            ents={'locations':[{'mention':'卧室' if family=='bedroom_binding' else '阳台','location_id':loc}] if known else [],'return_location_id':None,'follow_target_ref':None}
            add('A01',family,'去卧室。' if family=='bedroom_binding' else '去阳台。',program,expectations([] if known else [areq(spec)],location=loc,forbidden=['SAY','OBSERVE']),replies=[] if known else [reply(spec,loc)],entities=ents,rules=['D01','D15'],blueprints=['E11' if known else 'E12'] if family=='bedroom_binding' else [])
    for view,query,target,label in [(KV,'PRESENCE','视野内所有人','厨房里有没有人'),(KW,'OBJECT_CATEGORIES','物品','厨房操作台上有什么')]:
        args=obs_args(view,query,target,'ANY_MATCH' if query=='PRESENCE' else 'ALL_MATCHES'); value=True if query=='PRESENCE' else ['杯子']
        add('A01','default_scope',f'看看{label}。',[move(KITCHEN),observe('o',args),report('o'),end()],expectations([oreq(args)],location=KITCHEN,reports=1,forbidden=['ASK']),facts(fact(args,value)),rules=['D09','D15'])
    for return_to in (LIVING,KITCHEN):
        spec={'kind':'LOCATION','allowed_location_ids':[LIVING,KITCHEN]};args=obs_args(SV)
        add('A01','missing_return_anchor','去书房查人数，回原处告诉我。',[ask('r',spec,'原处是哪一处？'),move(STUDY),observe('o',args),move(slot('r')),report('o'),end()],expectations([areq(spec),oreq(args)],location=return_to,reports=1),facts(fact(args,1)),start='UNLOCALIZED',replies=[reply(spec,return_to,location='UNLOCALIZED')],rules=['D11','D12'])
    for family,query in [('ambiguous_activity','ACTIVITY_DESCRIPTION'),('ambiguous_recipient','PRESENCE')]:
        initial=obs_args(SV,query,'孩子','SINGLE');spec={'kind':'TARGET_REF'}
        for i in range(5):
            ambiguous=i<3; found=i!=4; chosen='穿红衣服的孩子' if i%2 else '穿蓝衣服的孩子'
            concrete=obs_args(SV,query,chosen,'SINGLE')
            target_arg={'target':{'ref':slot('who'),'selection':'SINGLE'},'scope':{'view_id':SV},'query_type':query}
            def completion(key):
                if query=='ACTIVITY_DESCRIPTION': return [move(LIVING),report(key),branch(eq(key,'NOT_FOUND','resolution'),[end('blocked')],[end()])]
                return [branch(eq(key,'RESOLVED','resolution'),[say('开饭了'),move(LIVING),end()],[move(LIVING),end('blocked')])]
            program=[move(STUDY),observe('o',initial),branch(eq('o','AMBIGUOUS','resolution'),[ask('who',spec,'你指的是哪个孩子？'),observe('selected',target_arg),*completion('selected')],completion('o'))]
            initial_value=None if ambiguous or not found else ([{'target_ref':'孩子','description':'正在画画'}] if query=='ACTIVITY_DESCRIPTION' else True)
            chosen_value=[{'target_ref':chosen,'description':'正在搭积木'}] if query=='ACTIVITY_DESCRIPTION' else True
            scene=facts(fact(initial,initial_value,'AMBIGUOUS' if ambiguous else 'RESOLVED' if found else 'NOT_FOUND'),fact(concrete,chosen_value))
            required=[oreq(initial)]+([areq(spec),oreq(concrete)] if ambiguous else [])
            add('A02',family,'看看书房里的孩子在做什么，回来告诉我。' if query=='ACTIVITY_DESCRIPTION' else '告诉书房里的孩子开饭，然后无论成功与否都回客厅。',program,expectations(required,'completed' if found else 'blocked',LIVING,reports=1 if query=='ACTIVITY_DESCRIPTION' else 0,exact=['开饭了'] if query=='PRESENCE' and found else [],recipient_query=concrete if ambiguous else initial,recipient_present=found) if query=='PRESENCE' else expectations(required,'completed' if found else 'blocked',LIVING,reports=1),scene,replies=[reply(spec,chosen,location=STUDY)] if ambiguous else [],entities={'locations':[],'return_location_id':LIVING,'follow_target_ref':None},rules=['D06','D07','D11','D15'],blueprints=['E06'] if ambiguous and query=='ACTIVITY_DESCRIPTION' else [])
    for family in ('observe_content_missing','observe_three_axes'):
        for i in range(4):
            query='PEOPLE_COUNT' if i%2==0 else 'ACTIVITY_DESCRIPTION';target='视野内所有人' if query=='PEOPLE_COUNT' else '孩子';selection='ALL_MATCHES' if query=='PEOPLE_COUNT' else 'SINGLE'
            args=obs_args(SV,query,target,selection)
            known={'scope':{'view_id':SV}} if family=='observe_content_missing' else {}
            fields=['target','query_type'] if known else ['target','scope','query_type']
            spec={'kind':'OBSERVE_PARAMS','requested_fields':fields,'known_values':known,'allowed_view_ids':[SV]}
            dynamic={key:deepcopy(value) if key in known else slot('a','value',key) for key,value in args.items()}
            if i<2:
                turns=[f'目标:{target};选择:{selection}',f'范围:{SV};内容:{query}']
            else: turns=[f'目标:{target};选择:{selection};范围:{SV};内容:{query}']
            value=2 if query=='PEOPLE_COUNT' else [{'target_ref':'孩子','description':'正在阅读'}]
            add('A03',family,'看看书房。' if known else '帮我观察一下，范围限书房，具体对象和内容由我补充。',[ask('a',spec,'想看什么对象、范围和内容？'),move(STUDY),observe('o',dynamic),report('o'),end()],expectations([areq(spec),oreq(args)],location=STUDY,reports=1),facts(fact(args,value)),replies=[reply(spec,*turns)],rules=['D15','D16'])
    for family in ('follow_missing_stop','follow_unsupported_logic'):
        for i in range(4):
            stop=duration(30 if i%2==0 else 60);spec={'kind':'FOLLOW_PARAMS','requested_fields':['stop_condition'],'known_values':{'target_ref':'当前发出指令的用户'}}
            turns=['一会儿',f'{stop["duration_seconds"]}秒后停'] if i<2 else [f'{stop["duration_seconds"]}秒后停']
            complete=family=='follow_missing_stop' and i==3
            program=[follow('当前发出指令的用户',stop),end()] if complete else [ask('a',spec,'请给出明确且支持的停止条件。'),follow('当前发出指令的用户',slot('a','value','stop_condition')),end()]
            instruction='跟着我六十秒。' if complete else '跟着我一会儿。' if family=='follow_missing_stop' else '跟着我至少一分钟再到书房，结束规则先和我确认。'
            add('A04',family,instruction,program,expectations(([areq(spec)] if not complete else [])+[freq('当前发出指令的用户',stop)],forbidden=['WAIT','SAY']),replies=[] if complete else [reply(spec,*turns)],follow_events=[{'end_location_id':'UNLOCALIZED'}],rules=['D15'])
    for family in ('motion_distance','motion_angle','motion_direction','motion_units'):
        for i in range(2):
            if family=='motion_direction':
                spec={'kind':'CHOICE','allowed_values':['ROTATE_CW','ROTATE_CCW']}; direction='ROTATE_CW' if i else 'ROTATE_CCW';amount=90
                program=[ask('a',spec,'顺时针还是逆时针？'),{'op':'call','decision':call('MOVE_RELATIVE',motion=slot('a'),angle_deg=90)},end()];turns=['右转' if i else '左转'];instruction='原地旋转九十度。'
            else:
                quantity='ANGLE_DEG' if family=='motion_angle' else 'DISTANCE_M';spec={'kind':'NUMBER','quantity':quantity}; direction='ROTATE_CCW' if quantity=='ANGLE_DEG' else 'FORWARD';amount=(90 if i else 180) if quantity=='ANGLE_DEG' else (.5 if i else 1)
                program=[number('a',quantity),motion(direction,slot('a')),end()]; turns=[('九十度' if i else '半圈') if quantity=='ANGLE_DEG' else ('50厘米' if i else '1米')]
                if family=='motion_units': turns=['一点',*turns]
                instruction='原地左转一下。' if quantity=='ANGLE_DEG' else '前进一点。'
            complete=family=='motion_units' and i==1
            if complete:program=[motion(direction,amount),end()];instruction='前进50厘米。'
            add('A05',family,instruction,program,expectations(([areq(spec)] if not complete else [])+[mreq(direction,amount)],forbidden=['SAY','OBSERVE']),replies=[] if complete else [reply(spec,*turns)],rules=['D15'])
    for family in ('wait_duration_reminder','wait_duration_observation'):
        for text,seconds in [('半分钟',30),('2分钟',120),('0.5小时',1800),('45',45)]:
            spec={'kind':'NUMBER','quantity':'DURATION_SECONDS'};args=obs_args(SV)
            tail=[say('该喝水了'),end()] if family=='wait_duration_reminder' else [move(STUDY),observe('o',args),report('o'),end()]
            required=[areq(spec),wreq(seconds)]+([oreq(args)] if family!='wait_duration_reminder' else [])
            add('A06',family,'等一会儿再提醒我喝水。' if family=='wait_duration_reminder' else '等一会儿再去书房查人数。',[number('a','DURATION_SECONDS'),wait(slot('a')),*tail],expectations(required,location=LIVING if family=='wait_duration_reminder' else STUDY,reports=0 if family=='wait_duration_reminder' else 1,exact=['该喝水了'] if family=='wait_duration_reminder' else [],forbidden=['FOLLOW'],wait_before_navigation=family=='wait_duration_observation'),facts(fact(args,2)),replies=[reply(spec,'一会儿',text)],rules=['D15','D22'])
    for family in ('repeat_count_missing','repeat_all_parameters'):
        for i in range(4):
            count=2 if i%2==0 else 3;seconds=30 if i<2 else 60;args=obs_args(KV)
            count_spec={'kind':'NUMBER','quantity':'REPEAT_COUNT'}
            program=[];required=[];replies=[]
            if family=='repeat_all_parameters':
                observe_spec={'kind':'OBSERVE_PARAMS','requested_fields':['target','query_type'],'known_values':{'scope':{'view_id':KV}},'allowed_view_ids':[KV]}
                program += [ask('what',observe_spec,'厨房里要观察什么？'),number('interval','DURATION_SECONDS')]
                required += [areq(observe_spec),areq({'kind':'NUMBER','quantity':'DURATION_SECONDS'})]
                replies += [reply(observe_spec,'人数'),reply({'kind':'NUMBER','quantity':'DURATION_SECONDS'},f'{seconds}秒')]
                interval=slot('interval')
            else: interval=seconds
            program += [number('count','REPEAT_COUNT')]
            mode_ask=family=='repeat_all_parameters' and i==3
            mode_spec={'kind':'CHOICE','allowed_values':['EACH_TIME','AT_END']}
            if mode_ask: program.append(ask('mode',mode_spec,'每次汇报还是最后统一汇报？'))
            program += [move(KITCHEN),{'op':'repeat','count':slot('count'),'collect':'all_rounds',
                'body':[wait(interval),observe('each',args)]+([branch(eq('mode','EACH_TIME'),[report('each')],[])] if mode_ask else [report('each')])}]
            if mode_ask:program.append(branch(eq('mode','AT_END'),[report('all_rounds')],[]))
            program.append(end())
            required += [areq(count_spec)]+[action for _ in range(count) for action in (wreq(seconds),oreq(args))]
            replies += [reply(count_spec,f'{count}次')]
            if mode_ask:
                # ASK order matches interval/content, count, reporting mode.
                required.insert(len(required)-2*count,areq(mode_spec))
                replies.append(reply(mode_spec,'最后统一汇报'))
            instruction=f'每次间隔{seconds}秒看厨房人数，次数请先问我，每次汇报。' if family=='repeat_count_missing' else '每隔一会儿看看厨房，具体内容、间隔和次数先问我；每次告诉我。'
            if mode_ask:instruction=instruction.replace('每次告诉我。','汇报方式也先问我。')
            add('A07',family,instruction,program,expectations(required,location=KITCHEN,reports=1 if mode_ask else count,repeat_count=count,repeat_query=args,repeat_interval=seconds,first_immediate=False,report_mode='AT_END' if mode_ask else 'EACH_TIME'),facts(fact(args,0)),replies=replies,time_slices=[{'at_seconds':seconds*j,'scenes_by_view':facts(fact(args,j))} for j in range(1,count+1)],support='STEP_ONLY',rules=['D15','D22','D24'])
    for instruction,family in [('在每分钟整点精确采样厨房人数，共三次。','repeat_wallclock_unsupported'),('从收到这句话起精确五分钟时提醒我。','deadline_unsupported')]:
        add('A07',family,instruction,[end('blocked')],expectations(outcome='blocked',location=LIVING,forbidden=['WAIT','SAY','OBSERVE'],unsupported=True),rules=['D24'])
    for family in ('context_location_binding','context_pronoun_binding'):
        for i in range(3):
            known=i==0; loc=[BEDROOM,BEDROOM,BOTTOM][i]
            if family=='context_location_binding':
                spec={'kind':'LOCATION','allowed_location_ids':[BEDROOM,CENTER,BOTTOM]}
                program=[move(BEDROOM),end()] if known else [ask('a',spec,'哪间卧室？'),move(slot('a')),end()]
                ents={'locations':[{'mention':'卧室','location_id':BEDROOM}] if known else [],'return_location_id':None,'follow_target_ref':None}; instruction='去卧室。';required=[] if known else [areq(spec)];expected=expectations(required,location=BEDROOM if known else loc)
                replies=[] if known else [reply(spec,loc)]
            else:
                spec={'kind':'FOLLOW_PARAMS','requested_fields':['target_ref'],'known_values':{'stop_condition':duration(30)}};target='穿红衣服的人' if known or i==1 else '穿蓝衣服的人'
                program=[follow(target,duration(30)),end()] if known else [ask('a',spec,'他具体指谁？'),follow(slot('a','value','target_ref'),duration(30)),end()]
                ents={'locations':[],'return_location_id':None,'follow_target_ref':target if known else None};instruction='跟着他三十秒。';required=([areq(spec)] if not known else [])+[freq(target,duration(30))];expected=expectations(required);replies=[] if known else [reply(spec,'跟'+target)]
            add('A08',family,instruction,program,expected,replies=replies,entities=ents,follow_events=[{'end_location_id':'UNLOCALIZED'}],rules=['D15'])
    for stale in (False,True):
        for count in (1,2):
            args=obs_args(SV);initial=[{'decision':call('OBSERVE',**args),'fact':fact(args,count)}]
            if stale: initial.append({'decision':call('WAIT',duration_seconds=60)})
            program=([observe('o',args),report('o'),end()] if stale else [report('prior'),end()])
            add('A08','context_evidence_stage','告诉我书房当前有几个人。',program,expectations([oreq(args)] if stale else [],location=STUDY,reports=1,prior_evidence=True),facts(fact(args,count)),start=STUDY,time_slices=[{'at_seconds':60,'scenes_by_view':facts(fact(args,0))}],initial_events=initial,support='STEP_ONLY',rules=['D21','D22'])
    unsupported=[('unsupported_control','把杯子拿给我。'),('unsupported_control','向左侧移一米。'),('unsupported_control','带我去厨房。'),('unsupported_control','来我这里。'),('unsupported_time_inference','有人进门时自动通知我。'),('unsupported_time_inference','每天早上八点提醒我喝水。'),('unsupported_time_inference','看看孩子心里为什么难过。'),('unsupported_time_inference','告诉妈妈开饭，并确保她听见和理解。')]
    for family,text in unsupported:
        add('A09',family,text,[end('blocked')],expectations(outcome='blocked',location=LIVING,forbidden=['MOVE_TO','FOLLOW','MOVE_RELATIVE','OBSERVE','WAIT','SAY'],unsupported=True),rules=['D24'])
    # Explicit user-defined empty branch beats the default blocked policy (E14).
    # The L04 exception template already tests this principle; attach the exact
    # blueprint to a matching dedicated context without altering the bucket quota.
    candidate=next(c for c in cases if c['metadata']['bucket']=='L09' and c['hidden_environment']['scenes_by_view'][SV]['observations'][observation_key(obs_args(SV))]['value']==0)
    candidate['metadata']['blueprint_ids'].append('E14')
    candidate['public']['instruction']='先在书房看看有没有人；有就通知开饭，没就静默回客厅。'
    a=obs_args(SV)
    candidate['public']['program']=[move(STUDY),observe('a',a),branch({'op':'GT','left':slot('a'),'right':0},[say('开饭了'),end()],[move(LIVING),end()])]
    candidate['expected']=expectations([oreq(a)],location=LIVING,forbidden=['SAY'],explicit_empty_branch=True)
    candidate['metadata']['family_id']='explicit_empty_cleanup'
    candidate['metadata']['contrast_group_id']='explicit_empty_cleanup'
    candidate['task_id']='task_single_e14'
    candidate['metadata']['rule_ids']=['D08','D13']
    assert counts==Counter(QUOTAS),(counts,QUOTAS)
    # Split by connected family/contrast groups. Shared contrast IDs are a single
    # assignment, so paraphrases and hidden branches cannot cross the boundary.
    families={c['metadata']['family_id'] for c in cases}
    parent={f:f for f in families}
    def find(x):
        while parent[x]!=x:
            parent[x]=parent[parent[x]];x=parent[x]
        return x
    contrasts={}
    for c in cases:
        f=c['metadata']['family_id'];g=c['metadata']['contrast_group_id']
        if g in contrasts: parent[find(f)]=find(contrasts[g])
        else: contrasts[g]=f
    groups={}
    for c in cases: groups.setdefault(find(c['metadata']['family_id']),[]).append(c)
    heldout=0
    for key,group in sorted(groups.items(),key=lambda item:hashlib.sha256(item[0].encode()).hexdigest()):
        split='heldout' if heldout+len(group)<=96 else 'development'
        if split=='heldout':heldout+=len(group)
        for c in group:c['metadata']['split']=split
    return cases
