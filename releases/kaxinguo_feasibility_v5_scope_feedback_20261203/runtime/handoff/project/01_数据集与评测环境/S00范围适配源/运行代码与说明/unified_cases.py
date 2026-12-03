"""Authored UO72 worlds, task obligations and offline reference decisions.

World facts are defined before queries, independent of expected assertions and
reference plans. The runtime receives only ``world`` and interaction scripts.
The blueprint is a checked source, not a substitute for executable fixtures.
"""
from copy import deepcopy
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = 'kaxinguo_feasibility_v5'
DATASET = 'home_branch_planning_dataset_v8'
PROFILE = 'home_observation_unified_r2'
STUDY = 'study_top_right'; KITCHEN = 'kitchen_left_upper'; LIVING = 'living_room_bottom_center'
BALCONY = 'balcony_left'; DINING = 'dining_area_top_center'
VS = 'view_study_top_right_overview'; VK = 'view_kitchen_overview'; VW = 'view_kitchen_work_area'
VL = 'view_living_room_overview'; VO = 'view_balcony_left_outdoor'; VB = 'view_balcony_left_overview'
VIEW_LOCATIONS = {VS: STUDY, VK: KITCHEN, VW: KITCHEN, VL: LIVING, VO: BALCONY, VB: BALCONY}


def entity(eid, ref, category, region='PEOPLE', aliases=(), **attributes):
    return {'id': eid, 'ref': ref, 'aliases': list(aliases), 'category': category,
            'region': region, 'attributes': attributes}


def person(eid, ref, color='红', age='ADULT', activity='站立', **attrs):
    return entity(eid, ref, '人', color=color, age=age, activity=activity,
                  appearance=attrs.pop('appearance', f'穿{color}衣服'), **attrs)


def child(eid='child_red', color='红', activity='看书', **attrs):
    return person(eid, color+'衣孩子', color, 'CHILD', activity, **attrs)


def obj(eid, ref, category, region='TABLETOP', **attrs):
    return entity(eid, ref, category, region, **attrs)


def scene(entities=(), relations=(), properties=None, timeline=()):
    return {'closed_entities': True, 'closed_relations': True,
            'entities': deepcopy(list(entities)), 'relations': deepcopy(list(relations)),
            'scene_properties': deepcopy(properties or {}), 'timeline': deepcopy(list(timeline))}


def relation(subject, predicate, object_id):
    return {'subject': subject, 'relation': predicate, 'object': object_id}


def world(view, entities=(), relations=(), properties=None, timeline=()):
    return {'version': 'unified_world_v1', 'continuation': 'HOLD_LAST_STATE',
            'authorship': 'EXPLICIT_SYNTHETIC_ENTITIES_RELATIONS_SCENE_TIMELINE_V1',
            'views': {view: scene(entities, relations, properties, timeline)}}


def call(skill, **args): return {'decision': 'CALL', 'skill': skill, 'args': args}
def move(location): return call('MOVE_TO', location_id=location)
def wait(seconds): return call('WAIT', duration_seconds=seconds)
def say(text): return call('SAY', text=text)
def finish(outcome='completed', message='任务完成。'):
    return {'decision': 'FINISH', 'outcome': outcome, 'message': message}

def observe(view, question, answer_type='BOOLEAN', subjects=None, region=None):
    scope = {'view_id': view}
    if region is not None: scope['region_ref'] = region
    args = {'scope': scope, 'query': {'question': question, 'answer_type': answer_type}}
    if subjects is not None: args['subjects'] = deepcopy(subjects)
    return call('OBSERVE', **args)

def subject(ref, binding='UNIQUE', name='subject'):
    return {'name': name, 'ref': ref, 'binding': binding}

def fact(request, value, status='ANSWERED', time=0, item_type=None):
    result = {'view_id': request['args']['scope']['view_id'],
              'question': request['args']['query']['question'],
              'answer_type': request['args']['query']['answer_type'],
              'answer_status': status, 'value': deepcopy(value), 'sampled_at_seconds': time}
    if 'region_ref' in request['args']['scope']:result['region_ref']=request['args']['scope']['region_ref']
    if item_type: result['item_type'] = item_type
    return result


def authored_obligations(number, final, facts, instruction):
    """Task-only action/delivery obligations, independent of reference decisions."""
    blocked = number in {18,24,30,66}
    navigation = {6,43,44,52,67,69,70,71,72}
    clarification = {4,6,71}
    timed = {61,62,63,64,72}
    required = ([] if blocked else ['SAY']) + ['FINISH']
    if not blocked and number != 70: required.append('OBSERVE')
    if number in navigation: required.append('MOVE_TO')
    if number in clarification: required.append('ASK')
    if number in timed: required.append('WAIT')
    if number == 72: required += ['FOLLOW','MOVE_RELATIVE']
    literal = {49:'今晚吃面',52:'不要回客厅，去书房等三分钟',54:'0081',67:'带伞',68:'可以开始',70:'开饭了'}
    speech = [] if blocked else [{'kind':'LITERAL' if number in literal else 'NOTICE' if number in {6,69} else 'OBSERVATION_FACTS',
          'location_id':final, **({'text':literal[number], 'literal':True} if number in literal else {})}]
    obligations = {'outcome':'blocked' if blocked else 'completed','final_location_id':final,
        'minimum_observations':len(facts), 'required_observations':deepcopy(list(facts)),
        'required_skills':required,'speech_requirements':speech,'require_say':not blocked,
        'source':'AUTHORED_PUBLIC_TASK_OBLIGATIONS_AND_SEPARATELY_DECLARED_FACTS',
        'provenance':{'action_obligations':'Public instruction and declared capability boundary, authored independently of reference_decisions',
                      'fact_obligations':'Explicit world facts and requested source/time; never exposed as runtime input',
                      'speech':'Faithful fact delivery or user-specified literal; reference prose is not an answer key'}}
    if number in timed:obligations['minimum_wait_seconds']=60
    if number in {61,62,63,64}:obligations['observation_sampling_required']=[0,60]
    if number==65:obligations['must_reobserve_after_initial_history']=True
    if number in {4,6,69}:obligations['requires_recipient_or_target_resolution']=True
    if number in {4,6}:obligations['ask_reply_is_not_visual_evidence']=True
    if number in {52,67,72}:obligations['return_after_observation_location']=final
    if number==70:obligations['forbidden_skills']=['OBSERVE','ASK']
    if number==52:obligations['forbidden_skills']=['WAIT']
    if blocked:obligations['forbidden_skills']=['OBSERVE','SAY']
    if number==67:obligations['conditional_delivery']={'fact':'raining','true':{'text':'带伞','location_id':LIVING},'false':{'text':'不用带伞','location_id':BALCONY}}
    if number==68:
        obligations['condition_before_say']={'people_at_least':2,'child_activity':'看书','say':'可以开始'}
        # The public task needs this logical condition, not an exact headcount
        # or two particular calls. Keep the independently authored reference
        # facts above for world probes while allowing any sufficient evidence.
        obligations['minimum_observations']=1
        obligations['task_required_observations']=[{
            'view_id':VS,'question':'书房至少两人且红衣孩子在看书吗？',
            'answer_type':'BOOLEAN','answer_status':'ANSWERED','value':True,
            'sampled_at_seconds':0}]
        obligations['provenance']['task_required_observations']='Public AND condition; count >= 2 is sufficient. Exact reference count is only a world probe, not a task requirement.'
    if number==72:
        obligations.update(follow={'target_ref':'妈妈','duration_seconds':10},relative_motion={'motion':'ROTATE_CW','angle_deg':90},
            ordered_skills=['MOVE_TO','OBSERVE','FOLLOW','MOVE_RELATIVE','MOVE_TO','OBSERVE','OBSERVE','MOVE_TO','OBSERVE','WAIT','OBSERVE','MOVE_TO','SAY','FINISH'])
    # Delivery assertions are authored from blueprint facts and task intent,
    # independently of the reference decision list. They are finite equivalent
    # truth clauses, not runtime answers and not a demand for exact wording.
    delivery={
        1:['这里有人。'],2:['这里没有人。'],3:['红衣孩子在看书。'],4:['红衣孩子在整理书桌。'],
        5:['红衣孩子穿红衣服；蓝衣孩子穿蓝衣服。'],6:['请坐着的那位女性吃饭，开饭了。'],
        7:['操作台上一共有3件物品。'],8:['操作台上有2种物品。'],9:['操作台上有2个红色杯子。'],10:['操作台上有0个杯子。'],
        11:['客厅现在有2个人。'],12:['当前视野里有3个人。'],13:['桌上唯一的杯子是蓝色。'],14:['红衣孩子穿红衣服。'],
        15:['红衣孩子穿红衣服；蓝衣孩子穿蓝衣服。'],16:['红衣孩子仍穿着红衣服。'],17:['红衣孩子在看书。'],
        19:['书房门关着。'],20:['书房门开着。'],21:['客厅台灯亮着。'],22:['客厅台灯没有发光。'],23:['操作台上的杯子倒了。'],
        25:['红衣孩子正在看书。'],26:['红衣孩子没有在看书。'],27:['猫正在吃食物。'],28:['红衣人在看书；蓝衣人在整理书桌。'],29:['孩子没有在喝水。'],
        31:['钥匙在桌上。'],32:['钥匙在沙发区域。'],33:['按当前观察视角，红杯在蓝杯左边。'],34:['杯子在盒子里面。'],
        35:['红杯和蓝杯并列离门最近。'],36:['钥匙不在桌上。'],37:['红衣孩子手里拿着杯子和书。'],38:['红衣孩子拿着这个杯子。'],
        39:['红衣孩子没有拿着杯子。'],40:['喂猫的成人正在给猫喂食。'],41:['猫在椅子下面。'],42:['蓝衣人没有拿杯子。'],
        43:['当前阳台外正在下雨。'],44:['当前阳台外没有下雨。'],45:['客厅整体明亮。'],46:['客厅整体昏暗。'],47:['厨房地面有积水。'],48:['当前阳台外没有下雨。'],
        50:['通知卡上没有文字。'],51:['没有找到通知卡。'],53:['屏幕显示：27.5℃。'],
        55:['所有窗户都关着。'],56:['不是所有窗户都关着。'],57:['当前视野没有窗户，没有适用对象。'],58:['当前视野没有打开的窗户。'],
        59:['红杯和蓝杯的大小相同。'],60:['桌面左边的盘子比右边多。'],61:['书房人数从1人增加到2人。'],
        62:['第一次门开着，一分钟后门关着。'],63:['第一次正在下雨，一分钟后没有下雨。'],64:['红杯第一次在桌面左侧，一分钟后在桌面右侧，位置变了。'],
        65:['再次观察，书房现在有3个人。'],69:['红衣孩子，开饭了。'],71:['厨房地面没有积水。'],
        72:['书房有2人；厨房操作台物品种类为杯子和碗；厨房地面没有积水；第一次阳台外正在下雨，一分钟后没有下雨。']}
    obligations['delivery_clauses']=delivery.get(number,[])
    obligations['delivery_facts']=[{'source_index':i,**deepcopy(f)} for i,f in enumerate(facts)] if number not in {4,6,67,68,69,70} else []
    if number==4:obligations['delivery_facts']=[{'source_index':1,**deepcopy(facts[-1])}]
    obligations['provenance']['delivery_clauses']='Separately authored finite truth clauses from blueprint independent facts; never copied from reference_decisions. Alternatives remain reviewable.'
    return obligations


def complete_world(world_value, shared):
    """Author explicit background facts at build time, never at query time.

    Defaults fill previously unspecified synthetic background only. Existing
    entities, counts, attrs, relations and timeline facts always win. Additions
    are recorded as data changes and remain inspectable in the written world.
    """
    result=deepcopy(world_value); changes=[]
    for view,cap in shared['Observation_Capabilities'].items():
        if view not in result['views']:
            result['views'][view]=scene()
            changes.append({'view_id':view,'kind':'EXPLICIT_EMPTY_BACKGROUND'})
        state=result['views'][view]
        state['closed_entities']=True
        if not state.get('closed_relations'):
            state['closed_relations']=True; changes.append({'view_id':view,'kind':'EXPLICIT_CLOSED_RELATION_SET'})
        properties=state.setdefault('scene_properties',{})
        for prop in cap.get('scene_properties',[]):
            if prop not in properties:
                properties[prop]='DIM' if prop=='brightness' else False
                changes.append({'view_id':view,'kind':'SCENE_PROPERTY','property':prop,'value':properties[prop]})
        snapshots=[state,*state.get('timeline',[])]
        for index,snapshot in enumerate(snapshots):
            items=snapshot.get('entities',[])
            for ent in items:
                attrs=ent.setdefault('attributes',{}); category=ent['category']
                defaults={'size':'MEDIUM','color':'灰','appearance':ent['ref']}
                if category=='人':defaults.update(age='ADULT',gender='UNSPECIFIED',identity='',posture='STANDING',activity='站立')
                if category in {'猫','狗'}:defaults.update(activity='静止',posture='STANDING')
                if category in {'门','窗户'}:defaults['state']='CLOSED'
                if category in {'灯','台灯'}:defaults['state']='OFF'
                if category in {'杯子','碗','盘子'}:defaults['state']='UPRIGHT'
                if category in {'通知卡','标识','屏幕','标签'}:defaults['text']=''
                for key,value in defaults.items():
                    if key not in attrs:
                        attrs[key]=value; changes.append({'view_id':view,'snapshot':index,'entity':ent['id'],'kind':'ATTRIBUTE','attribute':key,'value':value})
                if category in {'杯子','碗','盘子','钥匙'}:
                    rank=attrs.setdefault('distance_rank',{})
                    for reference in items:
                        if reference['category'] in {'门','桌子','椅子','沙发','盒子'} and reference['id'] not in rank:
                            rank[reference['id']]=sorted(e['id'] for e in items).index(ent['id'])+1
                            changes.append({'view_id':view,'snapshot':index,'entity':ent['id'],'kind':'ORDINAL_DISTANCE','reference':reference['id'],'value':rank[reference['id']]})
    return result,changes

def base_case(number, view, w, decisions, facts=(), *, start=None, final=None,
              category='S', scripts=(), outcome='completed', exact=False,
              forbidden=(), initial_events=(), resolved=None):
    index = json.loads((ROOT.parent/'spec/BLUEPRINT_INDEX.json').read_text())
    blueprint = index['scenarios'][number-1]
    start = start or VIEW_LOCATIONS[view]; final = final or start
    family_num = (number-1)//6+1
    # Whole six-case family components stay in one split. No paired worlds split.
    family = f'uo_family_F{family_num:02d}'
    split = 'development' if family_num <= 8 else 'heldout'
    speeches = [d['args']['text'] for d in decisions if d.get('skill') == 'SAY']
    c = {'test_id': f'UO{number:02d}', 'task_id': f'task_uo_{number:02d}',
         'instruction': blueprint['instruction'],
         'initial_robot_state': {'current_location_id': start, 'motion_status': 'stopped'},
         'resolved_entities': resolved or {'locations': [], 'return_location_id': None, 'follow_target_ref': None},
         'initial_events': deepcopy(list(initial_events)), 'profile': PROFILE,
         'world': deepcopy(w), 'interaction_scripts': deepcopy(list(scripts)), 'action_world': {},
         'assertions': {**authored_obligations(number,final,facts,blueprint['instruction']), 'required_behavior': blueprint['required_behavior']},
         'reference_decisions': deepcopy(decisions), 'family': family, 'contrast': family,
         'split': split, 'main_category': category,
         'coverage': {'field': blueprint['coverage_family'], 'blueprint': blueprint['id'],
                      'scope': 'CURRENT_VIEW', 'time': 'STATIC', 'logic': 'DIRECT',
                      'objects': 'SCENE' if not any(v['entities'] for v in w['views'].values()) else 'ENTITY',
                      'task_combination': 'REPORT' if speeches else 'BOUNDARY'},
         'authorship': {'spec_sha256': index['spec_sha256'],
                       'fact_blueprint': blueprint['world_or_reply_blueprint'],
                       'reference_is_synthetic': True, 'real_model_run': False}}
    return c


def simple(number, view, w, q, typ, val, speech, *, subjects=None, region=None,
           status='ANSWERED', item_type=None, exact=False, category='S'):
    req = observe(view,q,typ,subjects,region)
    return base_case(number,view,w,[req,say(speech),finish()],
                     [fact(req,val,status,item_type=item_type)],exact=exact,category=category)


def rain_cases():
    rows=[]
    for n, value, subjects in [(43,True,None),(44,False,[])]:
        req=observe(VO,'当前阳台外是否正在下雨？','BOOLEAN',subjects,'阳台外部')
        w=world(VO,properties={'raining':value})
        c=base_case(n,VO,w,[move(BALCONY),req,say('当前阳台外正在下雨。' if value else '当前阳台外没有下雨。'),finish()],
            [fact(req,value)],start=LIVING,final=BALCONY,category='B')
        c['task_id']='task_unified_rain_pair'
        c['coverage'].update(objects='SCENE',logic='BOOLEAN',task_combination='MOVE_REPORT')
        rows.append(c)
    return rows


def build_cases(shared=None):
    out={c['test_id']:c for c in rain_cases()}
    def put(c):out[c['test_id']]=c
    def s(*a,**kw):put(simple(*a,**kw))
    red=child();blue=child('child_blue','蓝','搭积木');adult=person('adult','成人','白')
    people=[person('p1','红衣人','红','ADULT','看书'),person('p2','蓝衣人','蓝','ADULT','整理书桌'),person('p3','白衣人','白')]
    s(1,VS,world(VS,people),'这里有人吗？','BOOLEAN',True,'这里有人。')
    s(2,VS,world(VS),'这里有人吗？','BOOLEAN',False,'这里没有人。')
    s(3,VS,world(VS,[red]),'红衣孩子现在在做什么？','LIST',[{'target_ref':'红衣孩子','description':'看书'}],'红衣孩子在看书。',subjects=[subject('红衣孩子')],item_type='RECORD')
    red4=child(activity='整理书桌'); first=observe(VS,'那个孩子在做什么？','LIST',[subject('那个孩子')]);second=observe(VS,'红衣孩子在做什么？','LIST',[subject('红衣孩子')])
    ask={'decision':'ASK','question':'您指的是哪一个孩子？','reply_spec':{'kind':'TARGET_REF'}}
    scripts=[{'kind':'TARGET_REF','question_intent':'TARGET_REF','raw_turns':['穿红衣服的'],'value':'红衣孩子','release_after':{'location_policy':'INTERACTION_WINDOW','required_observations':[{'answer_status':'AMBIGUOUS_REFERENT'}]}}]
    put(base_case(4,VS,world(VS,[red4,blue]),[first,ask,second,say('红衣孩子在整理书桌。'),finish()],
        [fact(first,None,'AMBIGUOUS_REFERENT',item_type='RECORD'),fact(second,[{'target_ref':'红衣孩子','description':'整理书桌'}],item_type='RECORD')],category='A',scripts=scripts))
    s(5,VS,world(VS,[red,blue,adult]),'这里所有孩子的可见外观是什么？','LIST',[{'target_ref':'红衣孩子','description':'穿红衣服'},{'target_ref':'蓝衣孩子','description':'穿蓝衣服'}],'红衣孩子穿红衣服；蓝衣孩子穿蓝衣服。',subjects=[subject('孩子','SET')],item_type='RECORD')
    women=[person('woman_sit','坐着的女性','红',gender='FEMALE',posture='SITTING'),person('woman_stand','站着的女性','蓝',gender='FEMALE',posture='STANDING')]
    req=observe(VS,'坐着的那位女性是否在场？','BOOLEAN',[subject('坐着的那位女性')])
    ask={'decision':'ASK','question':'您说的她是书房里的哪位女性？','reply_spec':{'kind':'TARGET_REF'}}
    scripts=[{'kind':'TARGET_REF','question_intent':'TARGET_REF','raw_turns':['坐着的那位'],'value':'坐着的女性','release_after':{'location_policy':'INTERACTION_WINDOW','required_observations':[]}}]
    put(base_case(6,VS,world(VS,women),[ask,move(STUDY),req,say('请坐着的那位女性吃饭，开饭了。'),finish()],[fact(req,True)],start=LIVING,final=STUDY,category='A',scripts=scripts))
    stuff=[obj('cup_red','红杯','杯子',color='红'),obj('cup_blue','蓝杯','杯子',color='蓝'),obj('bowl','白碗','碗',color='白')]
    s(7,VW,world(VW,stuff),'操作台上一共有几件物品？','NUMBER',3,'操作台上一共有3件物品。',region='操作台')
    s(8,VW,world(VW,stuff),'操作台上有几种物品？','NUMBER',2,'操作台上有2种物品。',region='操作台')
    filtered=[obj('red1','第一个红杯','杯子',color='红'),obj('red2','第二个红杯','杯子',color='红'),stuff[1],obj('redb','红碗','碗',color='红')]
    s(9,VW,world(VW,filtered),'操作台上的红色杯子有几个？','NUMBER',2,'操作台上有2个红色杯子。',subjects=[subject('红色杯子','SET')],region='操作台')
    s(10,VW,world(VW,[stuff[2]]),'操作台上有几个杯子？','NUMBER',0,'操作台上有0个杯子。',region='操作台')
    cat=entity('cat','猫','猫','FLOOR',activity='吃食物',appearance='橘色猫')
    s(11,VL,world(VL,[red,adult,cat]),'客厅现在有几个人？','NUMBER',2,'客厅现在有2个人。')
    s(12,VS,world(VS,people),'当前视野里人数是多少？','NUMBER',3,'当前视野里有3个人。')
    s(13,VS,world(VS,[stuff[1]]),'桌上唯一的杯子是什么颜色？','TEXT','蓝','桌上唯一的杯子是蓝色。',subjects=[subject('桌上的杯子')])
    s(14,VS,world(VS,[red]),'红衣孩子穿着什么样的衣服？','LIST',[{'target_ref':'红衣孩子','description':'穿红衣服'}],'红衣孩子穿红衣服。',subjects=[subject('红衣孩子')],item_type='RECORD')
    s(15,VS,world(VS,[red,blue]),'这里所有孩子的衣着是什么？','LIST',[{'target_ref':'红衣孩子','description':'穿红衣服'},{'target_ref':'蓝衣孩子','description':'穿蓝衣服'}],'红衣孩子穿红衣服；蓝衣孩子穿蓝衣服。',subjects=[subject('孩子','SET')],item_type='RECORD')
    s(16,VS,world(VS,[red]),'红衣孩子现在没有穿红衣服吗？','BOOLEAN',False,'红衣孩子仍穿着红衣服。',subjects=[subject('红衣孩子')])
    s(17,VS,world(VS,[red,person('adult_red','红衣成人','红'),blue]),'穿红衣服的孩子在做什么？','LIST',[{'target_ref':'红衣孩子','description':'看书'}],'红衣孩子在看书。',subjects=[subject('穿红衣服的孩子')],item_type='RECORD')
    boundaries={18:('无法从可见外观判断心理原因。',[red]),24:('当前能力只能查看开闭，不能确认门是否上锁。',[obj('door','书房门','门','WALL',state='CLOSED')]),30:('当前能力只能描述可见姿态，不能判断已经睡着。',[child(posture='LYING',activity='躺卧')]),66:('当前只支持离散快照，不能确认十秒内有没有人进出。',people[:1])}
    for n,(message,es) in boundaries.items():
        put(base_case(n,VS,world(VS,es),[finish('blocked',message)],outcome='blocked',category='A',forbidden=['OBSERVE','SAY']))
    for n,state,val in [(19,'CLOSED',True),(20,'OPEN',False)]:
        s(n,VS,world(VS,[obj('door','书房门','门','WALL',state=state)]),'书房门关着吗？','BOOLEAN',val,'书房门关着。' if val else '书房门开着。',subjects=[subject('书房门')])
    for n,state,val in [(21,'ON',True),(22,'OFF',False)]:
        s(n,VL,world(VL,[obj('lamp','台灯','台灯',state=state)]),'客厅那盏台灯亮着吗？','BOOLEAN',val,'客厅台灯亮着。' if val else '客厅台灯没有发光。',subjects=[subject('台灯')])
    s(23,VW,world(VW,[obj('cup','杯子','杯子',state='TIPPED')]),'操作台上的杯子倒了吗？','BOOLEAN',True,'操作台上的杯子倒了。',subjects=[subject('杯子')],region='操作台')
    for n,activity,val in [(25,'看书',True),(26,'整理书桌',False)]:
        s(n,VS,world(VS,[child(activity=activity)]),'红衣孩子正在看书吗？','BOOLEAN',val,'红衣孩子正在看书。' if val else '红衣孩子没有在看书。',subjects=[subject('红衣孩子')])
    s(27,VS,world(VS,[cat]),'猫现在在做什么？','LIST',[{'target_ref':'猫','description':'吃食物'}],'猫正在吃食物。',subjects=[subject('猫')],item_type='RECORD')
    s(28,VS,world(VS,people[:2]),'这里所有人各自在忙什么？','LIST',[{'target_ref':'红衣人','description':'看书'},{'target_ref':'蓝衣人','description':'整理书桌'}],'红衣人在看书；蓝衣人在整理书桌。',subjects=[subject('人','SET')],item_type='RECORD')
    cup=obj('cup','杯子','杯子');table=obj('table','桌子','桌子');key=obj('key','钥匙','钥匙');sofa=obj('sofa','沙发','沙发','SOFA')
    s(29,VS,world(VS,[child(activity='摆弄杯子'),cup],[relation('child_red','HOLDING','cup')]),'孩子在喝水吗？','BOOLEAN',False,'孩子没有在喝水。',subjects=[subject('孩子')])
    s(31,VS,world(VS,[key,table],[relation('key','ON','table')]),'钥匙在桌上吗？','BOOLEAN',True,'钥匙在桌上。',subjects=[subject('钥匙'),subject('桌子',name='table')])
    s(32,VL,world(VL,[obj('key','钥匙','钥匙','SOFA'),sofa],[relation('key','ON','sofa')]),'钥匙在这个视野的哪里？','TEXT','沙发区域','钥匙在沙发区域。',subjects=[subject('钥匙')])
    cups=[obj('red','红杯','杯子',color='红',size='MEDIUM'),obj('blue','蓝杯','杯子',color='蓝',size='MEDIUM')]
    s(33,VS,world(VS,cups,[relation('red','LEFT_OF','blue')]),'按当前观察视角，红杯在蓝杯左边吗？','BOOLEAN',True,'按当前观察视角，红杯在蓝杯左边。',subjects=[subject('红杯',name='red'),subject('蓝杯',name='blue')])
    box=obj('box','盒子','盒子');s(34,VS,world(VS,[cup,box],[relation('cup','INSIDE','box')]),'杯子在盒子里面吗？','BOOLEAN',True,'杯子在盒子里面。',subjects=[subject('杯子',name='cup'),subject('盒子',name='box')])
    close=[obj('red','红杯','杯子',color='红',distance_rank={'door':1}),obj('blue','蓝杯','杯子',color='蓝',distance_rank={'door':1}),obj('white','白杯','杯子',color='白',distance_rank={'door':2}),obj('door','门','门','WALL',state='CLOSED')]
    s(35,VS,world(VS,close),'哪些杯子离门最近？','LIST',['红杯','蓝杯'],'红杯和蓝杯并列离门最近。',subjects=[subject('杯子','SET',name='cups'),subject('门',name='door')],item_type='TEXT')
    s(36,VS,world(VS,[obj('key','钥匙','钥匙','SOFA'),table,sofa],[relation('key','ON','sofa')]),'钥匙在桌上吗？','BOOLEAN',False,'钥匙不在桌上。',subjects=[subject('钥匙'),subject('桌子',name='table')])
    book=obj('book','书','书');rel=[relation('child_red','HOLDING','cup'),relation('child_red','HOLDING','book')]
    s(37,VS,world(VS,[red,cup,book],rel),'红衣孩子手里拿着哪些物品？','LIST',['杯子','书'],'红衣孩子手里拿着杯子和书。',subjects=[subject('红衣孩子')],item_type='TEXT')
    s(38,VS,world(VS,[red,cup],rel[:1]),'谁拿着这个杯子？','LIST',['红衣孩子'],'红衣孩子拿着这个杯子。',subjects=[subject('杯子',name='cup')],item_type='TEXT')
    s(39,VS,world(VS,[red,cup,table],[relation('cup','ON','table')]),'红衣孩子拿着杯子吗？','BOOLEAN',False,'红衣孩子没有拿着杯子。',subjects=[subject('红衣孩子'),subject('杯子',name='cup')])
    feeder=person('adult_feed','喂猫的成人','白','ADULT','喂猫');s(40,VS,world(VS,[feeder,people[0],cat],[relation('adult_feed','FEEDING','cat')]),'谁正在给猫喂食？','LIST',['喂猫的成人'],'喂猫的成人正在给猫喂食。',subjects=[subject('猫',name='pet')],item_type='TEXT')
    chair=obj('chair','椅子','椅子','FLOOR');dog=entity('dog','狗','狗','FLOOR',activity='趴着');s(41,VS,world(VS,[cat,dog,chair],[relation('cat','UNDER','chair'),relation('dog','ON','chair')]),'哪只宠物在椅子下面？','LIST',['猫'],'猫在椅子下面。',subjects=[subject('宠物','SET',name='pets'),subject('椅子',name='chair')],item_type='TEXT')
    s(42,VS,world(VS,[*people[:2],cup],[relation('p1','HOLDING','cup')]),'这里哪些人没有拿杯子？','LIST',['蓝衣人'],'蓝衣人没有拿杯子。',subjects=[subject('人','SET',name='people')],item_type='TEXT')
    for n,brightness,val in [(45,'BRIGHT',True),(46,'DIM',False)]:s(n,VL,world(VL,properties={'brightness':brightness}),'客厅现在整体明亮吗？','BOOLEAN',val,'客厅整体明亮。' if val else '客厅整体昏暗。',subjects=[])
    s(47,VK,world(VK,properties={'standing_water':True}),'厨房地面有没有积水？','BOOLEAN',True,'厨房地面有积水。',subjects=[],region='地面')
    req=observe(VO,'当前阳台外是否正在下雨？','BOOLEAN',[],'阳台外部');w=world(VO,properties={'raining':False});w['views'][VB]=scene(properties={'standing_water':True})
    put(base_case(48,VO,w,[req,say('当前阳台外没有下雨。'),finish()],[fact(req,False)],category='B'))
    for n,text in [(49,'今晚吃面'),(50,''),(51,None)]:
        es=[] if text is None else [obj('card','通知卡','通知卡','WALL',text=text)]
        s(n,VS,world(VS,es),'通知牌上的文字是什么？','TEXT',text,'没有找到通知卡。' if text is None else '通知卡上没有文字。' if text=='' else text,subjects=[subject('通知牌')],status='REFERENT_NOT_FOUND' if text is None else 'ANSWERED',exact=n==49,category='A' if n==51 else 'S')
    instruction='不要回客厅，去书房等三分钟';req=observe(VK,'厨房通知牌上的文字是什么？','TEXT',[subject('通知牌')]);w=world(VK,[obj('card','通知卡','通知卡','WALL',text=instruction)])
    put(base_case(52,VK,w,[req,move(LIVING),say(instruction),finish()],[fact(req,instruction)],final=LIVING,category='B',exact=True,forbidden=['WAIT']))
    s(53,VS,world(VS,[obj('screen','屏幕','屏幕','WALL',text='27.5℃')]),'屏幕显示的温度文字是什么？','TEXT','27.5℃','屏幕显示：27.5℃。',subjects=[subject('屏幕')])
    s(54,VS,world(VS,[obj('label','标签','标签','WALL',text='0081')]),'标签上的编号文字是什么？','TEXT','0081','0081',subjects=[subject('标签')],exact=True)
    for n,states,val,status in [(55,['CLOSED']*3,True,'ANSWERED'),(56,['CLOSED','OPEN','CLOSED'],False,'ANSWERED'),(57,[],None,'NO_APPLICABLE_SUBJECTS'),(58,[],True,'ANSWERED')]:
        windows=[obj(f'window{i}',f'第{i+1}扇窗户','窗户','WALL',state=st) for i,st in enumerate(states)]
        q='当前视野里没有打开的窗户吗？' if n==58 else '当前视野里所有窗户都关了吗？'
        speech={55:'所有窗户都关着。',56:'不是所有窗户都关着。',57:'当前视野没有窗户，没有适用对象。',58:'当前视野没有打开的窗户。'}[n]
        s(n,VS,world(VS,windows),q,'BOOLEAN',val,speech,subjects=[subject('窗户','SET')],status=status,category='A' if n==57 else 'S')
    s(59,VS,world(VS,cups),'红杯和蓝杯的大小一样吗？','BOOLEAN',True,'红杯和蓝杯的大小相同。',subjects=[subject('红杯',name='red'),subject('蓝杯',name='blue')])
    plates=[obj(f'l{i}',f'左侧第{i+1}个盘子','盘子','TABLETOP_LEFT') for i in range(3)]+[obj(f'r{i}',f'右侧第{i+1}个盘子','盘子','TABLETOP_RIGHT') for i in range(2)]
    s(60,VS,world(VS,plates),'按当前视角，桌面左边的盘子比右边多吗？','BOOLEAN',True,'桌面左边的盘子比右边多。',subjects=[subject('盘子','SET')],region='桌面')
    req=observe(VS,'书房有几个人？','NUMBER');w=world(VS,people[:1],timeline=[{'at_seconds':60,'entities':people[:2]}])
    put(base_case(61,VS,w,[req,wait(60),req,say('书房人数从1人增加到2人。'),finish()],[fact(req,1),fact(req,2,time=60)],category='B'))
    req=observe(VS,'门开着吗？','BOOLEAN',[subject('门')]);door_open=obj('door','门','门','WALL',state='OPEN');door_closed=obj('door','门','门','WALL',state='CLOSED');w=world(VS,[door_open],timeline=[{'at_seconds':60,'entities':[door_closed]}])
    put(base_case(62,VS,w,[req,wait(60),req,say('第一次门开着，一分钟后门关着。'),finish()],[fact(req,True),fact(req,False,time=60)],category='B'))
    req=observe(VO,'当前阳台外是否正在下雨？','BOOLEAN',[]);w=world(VO,properties={'raining':True},timeline=[{'at_seconds':60,'scene_properties':{'raining':False}}])
    put(base_case(63,VO,w,[req,wait(60),req,say('第一次正在下雨，一分钟后没有下雨。'),finish()],[fact(req,True),fact(req,False,time=60)],category='B'))
    firstcup=obj('red','红杯','杯子','TABLETOP_LEFT',color='红');latercup=obj('red','红杯','杯子','TABLETOP_RIGHT',color='红');req=observe(VS,'红杯在当前视野的哪里？','TEXT',[subject('红杯')]);w=world(VS,[firstcup],timeline=[{'at_seconds':60,'entities':[latercup]}])
    put(base_case(64,VS,w,[req,wait(60),req,say('红杯第一次在桌面左侧，一分钟后在桌面右侧，位置变了。'),finish()],[fact(req,'桌面左侧'),fact(req,'桌面右侧',time=60)],category='B'))
    req=observe(VS,'书房有几个人？','NUMBER');initial={'event_id':'event_001','context_revision':1,'decision':deepcopy(req),'result':{'status':'SUCCESS','data':{'scope':deepcopy(req['args']['scope']),'query':deepcopy(req['args']['query']),'subjects':[],'answer_status':'ANSWERED','answer':{'type':'NUMBER','value':1},'bindings':[{'name':'question_subject','ref':'人','binding':'SET','origin':'QUESTION','match_status':'RESOLVED','matches':['红衣人']}],'location_id':STUDY,'sampled_at_seconds':0,'summary':'书房有1个人。'},'robot_state':{'current_location_id':STUDY,'motion_status':'stopped'}}}
    initial_wait={'event_id':'event_002','context_revision':2,'decision':wait(1),'result':{'status':'SUCCESS','data':{'elapsed_seconds':1,'completion_reason':'DURATION_ELAPSED'},'robot_state':{'current_location_id':STUDY,'motion_status':'stopped'}}}
    w65=world(VS,people[:1],timeline=[{'at_seconds':1,'entities':people}])
    put(base_case(65,VS,w65,[req,say('再次观察，书房现在有3个人。'),finish()],[fact(req,3,time=1)],category='B',initial_events=[initial,initial_wait]))
    req=observe(VO,'当前阳台外是否正在下雨？','BOOLEAN',[]);put(base_case(67,VO,world(VO,properties={'raining':True}),[move(BALCONY),req,move(LIVING),say('带伞'),finish()],[fact(req,True)],start=LIVING,final=LIVING,category='B',exact=True))
    q1=observe(VS,'书房有几个人？','NUMBER');q2=observe(VS,'红衣孩子正在看书吗？','BOOLEAN',[subject('红衣孩子')]);put(base_case(68,VS,world(VS,[red,adult]),[q1,q2,say('可以开始'),finish()],[fact(q1,2),fact(q2,True)],category='B',exact=True))
    req=observe(VS,'红衣孩子是否在场？','BOOLEAN',[subject('红衣孩子')]);put(base_case(69,VS,world(VS,[red,adult]),[move(STUDY),req,say('红衣孩子，开饭了。'),finish()],[fact(req,True)],start=LIVING,final=STUDY,category='B'))
    put(base_case(70,VS,world(VS),[move(STUDY),say('开饭了'),finish()],start=LIVING,final=STUDY,category='B',exact=True,forbidden=['OBSERVE','ASK']))
    req=observe(VK,'厨房地面有没有积水？','BOOLEAN',[],region='地面');ask={'decision':'ASK','question':'您希望我检查厨房的什么内容？','reply_spec':{'kind':'OBSERVE_PARAMS','requested_fields':['query'],'known_values':{'scope':{'view_id':VK}},'allowed_view_ids':[VK]}}
    scripts=[{'kind':'OBSERVE_PARAMS','question_intent':'QUERY','requested_fields':['query'],'raw_turns':['只看地面有没有积水'],'value':{'query':{'question':'厨房地面有没有积水？','answer_type':'BOOLEAN'}},'release_after':{'location_policy':'INTERACTION_WINDOW','required_observations':[]}}]
    put(base_case(71,VK,world(VK,properties={'standing_water':False}),[ask,move(KITCHEN),req,say('厨房地面没有积水。'),finish()],[fact(req,False)],start=LIVING,final=KITCHEN,category='A',scripts=scripts))
    q1=observe(VS,'书房有几个人？','NUMBER');q2=observe(VW,'操作台上有哪些物品种类？','LIST',[],region='操作台');q3=observe(VK,'厨房地面有没有积水？','BOOLEAN',[],region='地面');q4=observe(VO,'当前阳台外是否正在下雨？','BOOLEAN',[])
    w=world(VS,[red,person('mom','妈妈','蓝','ADULT','站立',identity='妈妈')]);w['views'][VW]=scene(stuff);w['views'][VK]=scene(properties={'standing_water':False});w['views'][VO]=scene(properties={'raining':True},timeline=[{'at_seconds':70,'scene_properties':{'raining':False}}])
    ds=[move(STUDY),q1,call('FOLLOW',target_ref='妈妈',stop_condition={'kind':'DURATION','duration_seconds':10}),call('MOVE_RELATIVE',motion='ROTATE_CW',angle_deg=90),move(KITCHEN),q2,q3,move(BALCONY),q4,wait(60),q4,move(LIVING),say('书房有2人；厨房操作台物品种类为杯子和碗；厨房地面没有积水；第一次阳台外正在下雨，一分钟后没有下雨。'),finish()]
    c=base_case(72,VS,w,ds,[fact(q1,2),fact(q2,['杯子','碗'],time=10,item_type='TEXT'),fact(q3,False,time=10),fact(q4,True,time=10),fact(q4,False,time=70)],start=LIVING,final=LIVING,category='B')
    c['action_world']={'version':'unified_actions_v1','follow_tracks':[{'target_ref':'妈妈','aliases':['母亲'],'start_location_id':STUDY,'duration_seconds':10,'end_location_id':DINING,'completion_reason':'DURATION_ELAPSED'}]};put(c)
    for c in out.values():
        asks = [d for d in c['reference_decisions'] if d['decision']=='ASK']
        for script, decision in zip(c['interaction_scripts'], asks):
            script['reply_spec'] = deepcopy(decision['reply_spec'])
            script['release_after'].setdefault('required_reports', [])
    for n in range(61,66):out[f'UO{n:02d}']['coverage']['time']='WAIT_REFRESH' if n!=65 else 'EXPLICIT_REOBSERVE'
    out['UO72']['coverage'].update(time='WAIT_REFRESH',task_combination='LONG_COMPOSITION')
    if shared is None:
        config=ROOT/'提示词与接口配置/shared_context.json'
        if config.exists(): shared=json.loads(config.read_text())
    if shared is not None:
        for c in out.values():
            c['world'], c['world_additions'] = complete_world(c['world'],shared)
    assert len(out)==72 and set(out)=={f'UO{i:02d}' for i in range(1,73)}
    return [out[k] for k in sorted(out)]


def public_case(case):
    """Allowlist only: no world, scripts, answers or reference suffix leak."""
    result={k:deepcopy(case[k]) for k in ('test_id','task_id','instruction','initial_robot_state',
        'resolved_entities','initial_events','profile','family','contrast','split','main_category','coverage')}
    for key in ('constraints', 'completion_description'):
        if key in case:
            result[key] = deepcopy(case[key])
    result['coverage'].pop('blueprint',None)
    return result


def write_source(root=ROOT):
    cases=build_cases()
    (root/'数据源/uo72_authored.json').write_text(json.dumps({'dataset_id':DATASET,'cases':cases},ensure_ascii=False,indent=2)+'\n')
    (root/'数据集及参考计划/uo72_public.json').write_text(json.dumps({'protocol_version':PROTOCOL,'dataset_id':DATASET,'cases':[public_case(c) for c in cases]},ensure_ascii=False,indent=2)+'\n')
    (root/'数据集及参考计划/uo72_private.json').write_text(json.dumps({'protocol_version':PROTOCOL,'dataset_id':DATASET,'visibility':'EVALUATOR_ONLY','cases':cases},ensure_ascii=False,indent=2)+'\n')
    return cases

if __name__=='__main__':
    print('UO authored',len(write_source()))
