"""Generate the v5 public contract from r3 non-observation definitions.

The retained v4 tree is an immutable internal compatibility library. None of its
old OBSERVE fields are accepted by the v5 wire schemas generated here.
"""
from copy import deepcopy
from pathlib import Path
import importlib.util
import json
import math
import re
import sys
from functools import lru_cache
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'kaxinguo_feasibility_v5'
SCOPE_VERSION = 'kaxinguo_feasibility_v5_scope_exec_r1'
FEEDBACK_VERSION = 'kaxinguo_feasibility_v5_feedback_r1'
DATASET = 'home_branch_planning_dataset_v8'
PROFILES = ['legacy_observation_v3', 'home_observation_unified_r2']
ANSWERS = ['BOOLEAN', 'NUMBER', 'TEXT', 'LIST', 'RECORD']


def obj(properties, required=None, **extra):
    return {'type':'object', 'properties':properties,
            'required':list(properties) if required is None else required,
            'additionalProperties':False, **extra}


def arr(items, **extra): return {'type':'array', 'items':items, **extra}
def ref(name): return {'$ref':'#/$defs/'+name}
def union(*items): return {'anyOf':list(items)}
def const(value): return {'const':value}
TEXT = {'type':'string','minLength':1,'pattern':r'\S'}
SCALAR = union({'type':'boolean'}, {'type':'number'}, {'type':'string'})
RECORD = {'type':'object','minProperties':1,'additionalProperties':SCALAR}


@lru_cache(maxsize=1)
def _legacy_definitions():
    path=ROOT/'legacy_v4/运行代码与说明'
    spec=importlib.util.spec_from_file_location('_unified_baseline_schema', path/'generate_schemas.py')
    module=importlib.util.module_from_spec(spec)
    previous=list(sys.path)
    try:
        sys.path.insert(0,str(path));spec.loader.exec_module(module)
        baseline=json.loads((ROOT/'legacy_v4/提示词与接口配置/shared_context.json').read_text())
        return module.definitions(baseline)
    finally: sys.path[:]=previous


def execution_scope(shared):
    return shared.get('protocol_version') in {SCOPE_VERSION, FEEDBACK_VERSION}


def executor_feedback(shared):
    return shared.get('protocol_version') == FEEDBACK_VERSION


def scope_context(shared):
    public = deepcopy(shared)
    public['protocol_version'] = SCOPE_VERSION
    protocol = public['Shared_Protocol']
    protocol['protocol_version'] = SCOPE_VERSION
    protocol['observation_rule'] = 'OBSERVE提交自然语言事实问题和答案类型；执行器依据当前位置和实际能力选择采样范围。'
    protocol['unknown_observation_policy'] = '覆盖不足使用INSUFFICIENT_COVERAGE及null，不能用作否定、零或空列表。'
    skill = public['Skill_Definitions']['OBSERVE']
    skill['description'] = '在当前位置按自然语言问题采样事实。'
    skill['args'].pop('scope', None)
    skill['result'].pop('scope', None)
    skill['result']['coverage'] = '执行器报告的实际范围、视角及覆盖状态。'
    skill['result']['answer_status'] += ' / INSUFFICIENT_COVERAGE'
    public['Reply_Parser_Support']['OBSERVE_PARAMS']['fields'] = ['query', 'subjects']
    kitchen = public['Observation_Capabilities'].get('view_kitchen_overview')
    if kitchen and 'cup' not in kitchen['entity_categories']:
        kitchen['entity_categories'].append('cup')
    public['Observation_Default_Coverage'] = {
        'kitchen_left_upper': [
            {'operation': 'project', 'property': 'text', 'category': '通知卡', 'region': 'WORK_AREA'},
        ],
    }
    return public


def feedback_context(shared):
    public = scope_context(shared) if not execution_scope(shared) else deepcopy(shared)
    public['protocol_version'] = FEEDBACK_VERSION
    protocol = public['Shared_Protocol']
    protocol['protocol_version'] = FEEDBACK_VERSION
    protocol['skill_execution_assumption'] = 'CALL可成功、确认失败或产生已确认的部分效果。结果未确认时运行时保留原调用，不启动新决策。'
    protocol['robot_message_rule'] = '只有SUCCESS完成对应动作；FAILED/PARTIAL记录失败原因、可信位置和已确认的部分效果。'
    return public


def definitions(shared):
    delegated = execution_scope(shared)
    version = shared['protocol_version'] if delegated else VERSION
    defs=deepcopy(_legacy_definitions())
    views={'type':'string','enum':list(shared['Observation_Capabilities'])}
    scope=obj({'view_id':views,'region_ref':TEXT}, ['view_id'])
    query=obj({'question':TEXT,'answer_type':{'enum':ANSWERS}})
    subject=obj({'name':TEXT,'ref':TEXT,'binding':{'enum':['UNIQUE','SET']}})
    subjects=arr(subject)
    props={'scope':scope,'query':query,'subjects':subjects}
    required=['scope','query']
    if delegated:
        props.pop('scope')
        required=['query']
    partial=obj(props,[])
    observe=obj(props,required)
    spec_props={'kind':const('OBSERVE_PARAMS'),
        'requested_fields':arr({'enum':list(props)},minItems=1,maxItems=len(props),uniqueItems=True),
        'known_values':partial}
    if not delegated:
        spec_props['allowed_view_ids']=arr(views,minItems=1,uniqueItems=True)
    observe_spec=obj(spec_props)
    defs['observe_args']=observe
    defs['scope']=scope;defs['query']=query;defs['subject']=subject
    defs['planned_observe_args']=obj({
        'scope':union(scope,ref('result_ref'),obj({'view_id':union(views,ref('result_ref')),'region_ref':union(TEXT,ref('result_ref'))},['view_id'])),
        'query':union(query,ref('result_ref'),obj({'question':union(TEXT,ref('result_ref')),'answer_type':union({'enum':ANSWERS},ref('result_ref'))})),
        'subjects':union(subjects,ref('result_ref'),arr(obj({'name':TEXT,'ref':union(TEXT,ref('result_ref')),'binding':{'enum':['UNIQUE','SET']}})))}, required)
    if delegated:
        defs['planned_observe_args']['properties'].pop('scope')
    # Replace every embedded old OBSERVE_PARAMS schema, including ASK results.
    def replace(value):
        if isinstance(value,list): return [replace(x) for x in value]
        if not isinstance(value,dict): return version if value=='kaxinguo_feasibility_v4' else value
        properties=value.get('properties',{})
        if properties.get('kind',{}).get('const')=='OBSERVE_PARAMS': return deepcopy(observe_spec)
        if ('value' in properties and properties.get('reply_spec',{}).get('properties',{}).get('kind',{}).get('const')=='OBSERVE_PARAMS'):
            value=deepcopy(value);value['properties']['value']={**deepcopy(partial),'minProperties':1}
        return {k:replace(v) for k,v in value.items()}
    defs=replace(defs)
    data=defs['result']['properties']['data']['anyOf']
    data[:]=[x for x in data if 'target' not in x.get('properties',{})]
    binding=obj({'name':TEXT,'ref':TEXT,'binding':{'enum':['UNIQUE','SET']},
        'origin':{'enum':['EXPLICIT','QUESTION']},'match_status':{'enum':['RESOLVED','EMPTY','AMBIGUOUS']},
        'matches':arr(TEXT,uniqueItems=True)})
    data_base={'scope':scope,'query':query,'subjects':subjects,'bindings':arr(binding),
               'location_id':deepcopy(defs['location_id']),
               'sampled_at_seconds':{'type':'number','minimum':0},'summary':TEXT}
    scalar_types={'BOOLEAN':{'type':'boolean'},'NUMBER':{'type':'number'},'TEXT':{'type':'string'},'RECORD':RECORD}
    statuses = ['ANSWERED','REFERENT_NOT_FOUND','AMBIGUOUS_REFERENT','NO_APPLICABLE_SUBJECTS']
    if delegated:
        data_base.pop('scope')
        coverage = {'view_id':union(views, {'type':'null'}), 'region_ref':union(TEXT, {'type':'null'})}
        statuses.append('INSUFFICIENT_COVERAGE')
    observe_results=[]
    for answer in ANSWERS:
        for status in statuses:
            item_types=list(scalar_types) if answer=='LIST' else [None]
            for item_type in item_types:
                if status!='ANSWERED': value={'type':'null'}
                elif answer=='LIST': value=arr(deepcopy(scalar_types[item_type]))
                else:value=deepcopy(scalar_types[answer])
                answer_schema=obj({'type':const(answer),'value':value,**({'item_type':const(item_type)} if item_type else {})})
                actual = deepcopy(data_base)
                if delegated:
                    actual['coverage'] = obj({**coverage, 'status':const('INSUFFICIENT' if status=='INSUFFICIENT_COVERAGE' else 'COMPLETE')})
                observe_results.append(obj({**actual,'query':obj({'question':TEXT,'answer_type':const(answer)}),
                    'answer_status':const(status),'answer':answer_schema}))
    defs['observe_data']=union(*observe_results)
    data.append(ref('observe_data'))
    if executor_feedback(shared):
        effects = obj({
            'elapsed_seconds':{'type':'number','exclusiveMinimum':0},
            'distance_m':{'type':'number','exclusiveMinimum':0},
            'angle_deg':{'type':'number','exclusiveMinimum':0},
            'spoken_text':TEXT,
        }, [])
        failure = obj({
            'status':{'enum':['FAILED','PARTIAL']},
            'data':obj({
                'reason':TEXT,
                'effects':effects,
                'location_status':{'enum':['CONFIRMED','UNKNOWN']},
                'last_confirmed_location_id':union(ref('location_id'), {'type':'null'}),
            }),
            'robot_state':ref('robot_state'),
        })
        defs['result']=union(defs['result'], failure)
    # New references point at typed answers, with no legacy target/selection.
    paths=defs['result_ref']['properties']['ref']['properties']['path']['enum']
    paths[:]=[p for p in paths if not (len(p)>2 and p[:3]==['data','value','target']) and p!=['data','resolution']]
    for p in [['data','answer','value'],['data','answer_status'],['data','sampled_at_seconds'],
              ['data','bindings'],['data','value','subjects'],['data','value','subjects',0,'ref']]:
        if p not in paths:paths.append(p)
    defs['step_input']['properties']['runtime']['properties']['state']={'enum':['DECIDING','FINISHED']}
    defs['step_input']['properties']['events']['maxItems']=shared['Shared_Protocol']['max_decisions_per_episode']
    props_public={'test_id':TEXT,'protocol_version':const(version),'task_id':TEXT,'instruction':TEXT,
        'initial_robot_state':ref('robot_state'),'resolved_entities':ref('resolved_entities'),
        'initial_events':arr(ref('event')),'profile':{'enum':PROFILES},'constraints':arr(TEXT),
        'completion_description':union(TEXT,{'type':'null'}),
        'family':TEXT,'contrast':union(TEXT,arr(TEXT)),'split':TEXT,'main_category':{'enum':['S','B','A']},
        'coverage':union({'type':'object'},arr(TEXT))}
    defs['public_case']=obj(props_public,['test_id','task_id','instruction','initial_robot_state','resolved_entities','initial_events','profile'])
    # Fixtures are private authoring data. Runtime never uses assertions/reference
    # to derive a response; their formats are validated separately by the harness.
    entity=obj({'id':TEXT,'ref':TEXT,'aliases':arr(TEXT),'category':TEXT,'region':TEXT,
                'attributes':{'type':'object','additionalProperties':union(SCALAR, {'type':'object','additionalProperties':SCALAR})}},['id','ref','category','region','attributes'])
    relation=obj({'subject':TEXT,'relation':TEXT,'object':TEXT})
    scene={'type':'object','additionalProperties':union(SCALAR,{'type':'object','additionalProperties':SCALAR})}
    frame=obj({'at_seconds':{'type':'number','minimum':0},'entities':arr(entity),'relations':arr(relation),'scene_properties':scene},['at_seconds'])
    view=obj({'closed_entities':const(True),'closed_relations':{'type':'boolean'},'entities':arr(entity),'relations':arr(relation),'scene_properties':scene,
              'timeline':arr(frame)},['closed_entities','entities','relations','scene_properties'])
    defs['world']=obj({'version':const('unified_world_v1'),'views':{'type':'object','propertyNames':views,'additionalProperties':view},
                       'continuation':const('HOLD_LAST_STATE'),'authorship':TEXT},['version','views','continuation'])
    fixture_props={**props_public,'world':ref('world'),'interaction_scripts':{'type':'array'},'action_world':{'type':'object'},
        'assertions':union({'type':'object'},{'type':'array'}),'reference_decisions':arr(ref('decision'),minItems=1),
        'family':TEXT,'contrast':union(TEXT,arr(TEXT)),'split':TEXT,'main_category':{'enum':['S','B','A']},
        'coverage':union({'type':'object'},arr(TEXT)),'authorship':{'type':'object'},
        'world_additions':arr({'type':'object'}),'legacy_source':{'type':'object'},'reference_trace_migrated':arr({'type':'object'}),
        'metadata':{'type':'object'},'migrated_bt_reference':union({'type':'object'},{'type':'null'}),
        'native_expanded':{'type':'boolean'},'capability_change':{'type':'object'}}
    defs['fixture']=obj(fixture_props,[k for k in fixture_props if k not in {'protocol_version','constraints','completion_description','authorship','world_additions','legacy_source','reference_trace_migrated','metadata','migrated_bt_reference','native_expanded','capability_change'}])
    return defs


def document(defs,name):
    wanted=set();pending=[name]
    def refs(x):
        if isinstance(x,dict):
            if '$ref' in x:yield x['$ref'].split('/')[-1]
            for v in x.values():yield from refs(v)
        elif isinstance(x,list):
            for v in x:yield from refs(v)
    while pending:
        key=pending.pop()
        if key not in wanted:wanted.add(key);pending.extend(refs(defs[key]))
    version = defs['step_input']['properties']['protocol_version']['const']
    return {'$schema':'https://json-schema.org/draft/2020-12/schema','title':version+':'+name,
            **deepcopy(defs[name]),'$defs':{k:deepcopy(defs[k]) for k in sorted(wanted) if k!=name}}


def profiles():
    old=json.loads((ROOT/'legacy_v4/提示词与接口配置/shared_context.json').read_text())
    def convert(value):
        if isinstance(value,list):return [convert(v) for v in value]
        if isinstance(value,dict):return {k:convert(v) for k,v in value.items() if k not in {'selections','answer_selections'}}
        if value in ('ENTITY_DESCRIPTION_LIST','STRING_LIST'):return 'LIST'
        return VERSION if value=='kaxinguo_feasibility_v4' else value
    base=convert(old)
    base['Default_Policies']['D09']=(
        '先按用户明确的结果交付要求执行；用户明确静默时不SAY，且不因默认交付规则增加返程。'
        '独立定点观察仅在未静默且未指定交付地点时默认回任务起点后通过SAY交付；'
        '只用于条件分支判断的中间观察不自动播报或返程。')
    base['Default_Policies']['D10']=(
        '先读取用户明确的交付地点、静默要求和显式返回要求。明确交付地点时到该地点SAY，'
        '若已在该地点则原地SAY，不再默认返回起点。静默时不SAY，也不因默认交付增加返程；'
        '只执行用户明确要求的返回。仅当独立定点观察需要语音交付、用户未指定交付地点且未要求静默时，'
        '先回task_context.start_location_id再SAY；观察点与起点相同时不移动。'
        '仅用于条件分支的中间观察不触发默认返程或播报；需要默认返程但起点未知时用LOCATION澄清。')
    base['Default_Policies']['D11']=(
        '默认独立观察返回锚点固定为任务开始时的start_location_id；移动不覆盖起点，UNLOCALIZED不能充当地点。')
    base['Default_Policies']['D28']=(
        '子任务依赖与收尾：“只有成功后才……”是成功依赖；“不管是否……最后都……”是无条件收尾；'
        '独立定点观察默认交付按D09/D10，中间分支观察不触发默认返程或播报；普通“然后”不自动构成成功门槛。')
    base['Skill_Definitions']['FOLLOW']={
        'description':'跟随一个明确的语义指代目标，直到指定地点、指定时长或这些受支持条件的合法组合成立。下游负责对象绑定与事件检测。',
        'supported_target_kinds':['HUMAN','CAT','DOG','MOBILE_ROBOT'],
        'args':{
            'target_ref':'原始或上下文补全后的语义指代表达，不生成人物 ID',
            'stop_condition':'REACH_LOCATION(location_id)、DURATION(duration_seconds)，或恰好两项 ANY_OF，必须一项DURATION和一项REACH_LOCATION；两项顺序均合法'},
        'completion_reasons':['REACHED_LOCATION','DURATION_ELAPSED']}
    base['Shared_Protocol']['follow_rule']='规划层仅传递单目标语义指代和明确停止条件；仅支持指定地点、指定时长及其合法组合。对象绑定和物理追踪由下游负责。执行中暂停、中断、取消及临时修改任务不属于本阶段合同。'
    base['Shared_Protocol']['observation_rule']='一次OBSERVE以scope、query和可选subjects提出当前视角内的一个局部问题；答案类型只规定形态。'
    base['Shared_Protocol']['unknown_observation_policy']='无法解析归SEMANTIC_REVIEW_REQUIRED；世界缺项归WORLD_DATA_MISSING；明确超能力归CONTRACT_ERROR，不伪造false/0/空列表。'
    base['Observation_Target_Binding']['normalization_contract']='同义规范化保留颜色、身份、位置、区域和单复数；UNIQUE需要唯一，SET允许零/一/多。存在逻辑来自query，subjects只约束对象。'
    base['Observation_Target_Binding']['note']='内部ID不进入模型输入；显式subjects和question隐含对象均需要按公开范围解析。'
    base['Observation_Query_Contract']={'answer_types':ANSWERS,'bindings':['UNIQUE','SET'],
        'empty_universal':'NO_APPLICABLE_SUBJECTS','negative_existence_empty':True,
        'excluded_domains':['心理与动机','未来预测','未记录的连续事件','听到或理解','锁定状态','精确测距','睡眠判定'],
        'note':'问题决定语义；subjects只限制指代；answer_type只决定形态。UNKNOWN不能伪装为否定。'}
    base['Reply_Parser_Support']['OBSERVE_PARAMS']={'fields':['scope','query','subjects'],
       'natural_replies':['人数','看看孩子在做什么','红衣孩子','书房','只看地面有没有积水'],
       'note':'只问缺失语义，场景无需subjects；接口枚举由软件确定。known_values保留且不得覆盖；用户回复不是视觉证据。'}
    base['Skill_Definitions']['OBSERVE']={'description':'当前视角局部事实查询，模拟语义世界；不是已实现真实视觉后端。',
        'args':{'scope':{'view_id':'公开合法视角ID','region_ref':'可选公开区域语言指代'},
                'query':{'question':'非空自然语言局部问题','answer_type':'BOOLEAN / NUMBER / TEXT / LIST / RECORD'},
                'subjects':'可选数组，项为{name,ref,binding:UNIQUE或SET}；省略等价[]'},
        'result':{'scope':'原样回显','query':'原样回显','subjects':'缺省规范化[]',
            'answer_status':'ANSWERED / REFERENT_NOT_FOUND / AMBIGUOUS_REFERENT / NO_APPLICABLE_SUBJECTS',
            'answer':'type=value类型；LIST还必须item_type；非ANSWERED时value=null',
            'bindings':'显式/隐含指代及匹配结果，仅本次问题所需','location_id':'真实当前位置',
            'sampled_at_seconds':'虚拟时间采样时刻','summary':'忠实的本次事实摘要'}}
    region_aliases={'PEOPLE':['人物区域'],'TABLETOP':['台面','桌面','桌上'],'WALL':['墙面','墙上']}
    for vid,cap in base['Observation_Capabilities'].items():
        cap['regions']={r:deepcopy(region_aliases[r]) for r in cap['visible_regions']}
        cap['entity_categories']=['person']
        # Preserve exactly the object classes already declared by the v4
        # per-view facts; a person-only auxiliary registry must not contradict
        # an existing cup/category/text capability. This grants no object COUNT.
        from unified_observe import _features
        for fact in cap['facts'].values():
            for target in fact.get('target_refs',[]):
                category=_features(target)['category']
                if category and category not in cap['entity_categories']:cap['entity_categories'].append(category)
        cap['attributes']=['activity','appearance','color','age','gender','identity','posture']
        if 'text' in cap['facts']:cap['attributes'].append('text')
        cap['relations']=[];cap['scene_properties']=[]
        if vid=='view_study_top_right_overview':cap['regions']['TABLETOP']+=['书桌','书桌上']
        if vid=='view_kitchen_work_area':cap['regions']['TABLETOP']+=['操作台','操作台上','厨房操作台','厨房操作台上']
        if vid=='view_dining_area_overview':cap['regions']['TABLETOP']+=['餐桌','餐桌上']
    legacy=deepcopy(base);legacy['Observation_Profile']=PROFILES[0]
    expanded=deepcopy(base);expanded['Observation_Profile']=PROFILES[1]
    expanded['Observation_Target_Binding']['reference_aliases'].update({'screen':'屏幕','显示屏':'屏幕'})
    expanded['Observation_Target_Binding']['cross_language_alias_boundary']='仅明确登记screen为屏幕别名；保留颜色、身份及区域限定，不推断任意英文名词。屏幕温度只能读取显示文字，不是环境温度测量。'
    # Extended facts are declared only for views that can observe them.
    attrs=['activity','appearance','color','age','gender','identity','posture','state','text','size']
    rels=['on','under','inside','left_of','near','holding','feeding','sitting_on','distance_rank']
    domains={'object_count':['COUNT'],'categories':['CATEGORIES','COUNT_CATEGORIES'],
       'state':['DESCRIBE','LOCAL_PREDICATE'],'relation':['LOCAL_PREDICATE','FILTER','PROJECT'],
       'comparison':['COMPARE','NEAREST'],'spatial':['LOCATION','RELATION'],'interaction':['PROJECT','FILTER','RELATION'],'color':['PROJECT','LOCAL_PREDICATE'],'text':['READ_TEXT'],'appearance':['DESCRIBE','FILTER','COUNT'],
       'activity':['DESCRIBE','LOCAL_PREDICATE','FILTER'],'existence':['EXISTS'],'people_count':['COUNT']}
    answer_shapes={'object_count':['NUMBER','BOOLEAN'],'categories':['LIST','NUMBER'],
        'state':['BOOLEAN','LIST','TEXT','RECORD'],'relation':['BOOLEAN','TEXT','LIST','RECORD'],
        'comparison':['BOOLEAN','TEXT','LIST'],'spatial':['BOOLEAN','TEXT','LIST','RECORD'],
        'interaction':['BOOLEAN','LIST'],'color':['BOOLEAN','TEXT','LIST','RECORD'],
        'text':['TEXT','LIST','RECORD'],'appearance':['BOOLEAN','TEXT','LIST','RECORD'],
        'activity':['BOOLEAN','TEXT','LIST','RECORD'],'existence':['BOOLEAN'],'people_count':['NUMBER','BOOLEAN']}
    for vid in ['view_study_top_right_overview','view_living_room_overview','view_kitchen_work_area','view_dining_area_overview']:
        cap=expanded['Observation_Capabilities'][vid]
        cap['entity_categories']=['person','cat','dog','cup','bowl','plate','key','table','chair','sofa','door','window','lamp','box','book','card','sign','screen','label']
        cap['attributes']=deepcopy(attrs);cap['relations']=deepcopy(rels)
        for key,ops in domains.items():cap['facts'][key]={'answer_types':answer_shapes[key],'operations':ops,'boundary':'仅已声明可见对象/属性/关系；缺世界字段须报环境缺项'}
        cap['regions'].update({'FLOOR':['地面','地上'],'SOFA':['沙发区域','沙发上'],
             'TABLETOP_LEFT':['桌面左边','桌面左侧'],'TABLETOP_RIGHT':['桌面右边','桌面右侧']})
        if vid in {'view_kitchen_work_area','view_dining_area_overview'}:
            cap['regions'].pop('FLOOR',None);cap['regions'].pop('SOFA',None)
        cap['visible_regions']=list(cap['regions'])
    kitchen=expanded['Observation_Capabilities']['view_kitchen_overview']
    kitchen['regions']['FLOOR']=['地面','地上','厨房地面'];kitchen['visible_regions']=list(kitchen['regions'])
    kitchen['facts']['text']={'answer_types':['TEXT'],'operations':['READ_TEXT'],'target_refs':['通知卡','通知牌']};kitchen['attributes'].append('text');kitchen['entity_categories'].append('card')
    kitchen['scene_properties']=['standing_water'];kitchen['facts']['scene']={'properties':['standing_water'],'answer_types':['BOOLEAN']}
    living=expanded['Observation_Capabilities']['view_living_room_overview']
    living['scene_properties']=['brightness'];living['facts']['scene']={'properties':['brightness'],'answer_types':['BOOLEAN']}
    balcony=expanded['Observation_Capabilities']['view_balcony_left_overview']
    balcony['regions']['FLOOR']=['地面','地上','阳台地面'];balcony['visible_regions']=list(balcony['regions'])
    balcony['scene_properties']=['standing_water'];balcony['facts']['scene']={'properties':['standing_water'],'answer_types':['BOOLEAN']}
    expanded['Observation_Capabilities']['view_balcony_left_outdoor']={'location_id':'balcony_left',
       'visible_regions':['OUTDOOR'],'regions':{'OUTDOOR':['阳台外部','阳台外','外面','室外']},
       'entity_categories':[],'attributes':[],'relations':[],'scene_properties':['raining'],
       'facts':{'scene':{'properties':['raining'],'answer_types':['BOOLEAN'],'operations':['SCENE_PREDICATE']}}}
    balcony_location=next(x for x in expanded['Semantic_Map']['locations'] if x['location_id']=='balcony_left')
    balcony_location['views'].append({'view_id':'view_balcony_left_outdoor','purpose':'从左侧阳台观察当前室外降雨',
        'pose_semantics':{'position_relation':'左侧阳台内面向室外','look_at':['阳台外部'],'framing':'OUTDOOR_WIDE'}})
    expanded['Observation_Scope_Aliases'].update({'阳台外部':'view_balcony_left_outdoor','左侧阳台外':'view_balcony_left_outdoor'})
    return {PROFILES[0]:legacy,PROFILES[1]:expanded}


def _prompts():
    spec=(ROOT.parent/'spec/KAXINGUO_OBSERVE_UNIFIED_R2_UO72_SPEC.md').read_text()
    unified=spec.split('```text\n',1)[1].split('\n```',1)[0]
    out={}
    for kind in ['step','bt']:
        text=(ROOT/'legacy_v4/提示词与接口配置/prompts'/f'{kind}_system.txt').read_text()
        text=text.replace('kaxinguo_feasibility_v4',VERSION)
        old_anchor='task_context含start_location_id和resolved_entities。返回位置使用resolved_entities.return_location_id，不能被移动后的当前位置覆盖。'
        new_anchor=('task_context含start_location_id和resolved_entities。默认独立观察返程使用任务初始绑定的start_location_id；'
                    '只有用户明确指定或已确认的返回地点才使用resolved_entities.return_location_id。'
                    '移动后的当前位置不能改写起点或已确认返回锚点。')
        if old_anchor in text:
            text=text.replace(old_anchor,new_anchor,1)
        start=text.index('【观察：');end=text.index('【等待与有限重复】',start)
        text=text[:start]+unified+'\n\n'+text[end:]
        text=re.sub(r'OBSERVE：args=.*?。下文规定结果和分支。',
             'OBSERVE：args={scope,query,可选subjects}；遵循下文统一观察合同。',text)
        text=text.replace('["target","scope","query"]','["scope","query","subjects"]')
        text=text.replace('全部轴补齐且组合合法才成功','全部必要槽补齐且组合合法才成功；subjects并非场景任务必填')
        if kind in {'step','bt'}:
            old=('信息查询默认通过SAY交付结果，未指定汇报地点就在当前地点汇报，不自动返回。'
                 '中间条件观察不逐项自动播报。静默禁止SAY；若同时明确要求语音而冲突先澄清。')
            new=('独立定点观察先读取用户明确的结果交付要求。用户指定播报地点时到该地点通过成功的SAY交付；'
                 '若已在该地点则原地SAY，不再默认返回起点。用户明确静默时不SAY，也不因默认交付规则增加返程；'
                 '只执行用户明确要求的返回。仅当这是独立定点观察查询、用户未要求静默且未指定播报地点时，'
                 '才先回到任务开始时绑定的task_context.start_location_id，再通过成功的SAY播报结果；'
                 '若观察点就是该起点，不重复移动。仅用于条件分支的中间观察不自动返程或播报。'
                 '需要默认返程但start_location_id未知时，使用LOCATION澄清。')
            if old not in text:
                raise ValueError('DEFAULT_OBSERVATION_DELIVERY_RULE_SOURCE_NOT_FOUND')
            text=text.replace(old,new,1)
        if kind=='bt':
            text=text.replace('引用格式：{"ref":{"node_id":"obs1","path":["data","value"]}}。',
                              '观察答案引用格式：{"ref":{"node_id":"obs1","path":["data","answer","value"]}}。')
            old='OBSERVE参数允许引用ASK的data.value.target、scope、query（及其question、answer_type）及其合法子字段；target.ref本身是语言字符串，不是BT结果引用。读取观察value前必须先判断data.resolution，仅在RESOLVED路径使用value；NOT_FOUND/AMBIGUOUS分支可直接使用summary。'
            new='OBSERVE参数允许引用ASK的data.value.subjects、scope、query及其合法子字段；subjects.ref是语言字符串或合法的ASK结果引用。读取观察data.answer.value前必须先判断data.answer_status，仅在ANSWERED路径使用value；其他业务状态可引用summary。ASK仍使用data.value，与OBSERVE的typed answer分开。'
            text=text.replace(old,new)
            text=text.replace('summary只是同一个value的固定文字表述', 'summary只是本次typed answer的忠实文字表述')
        out[kind]=text
    return out


def generate(root=None):
    root=Path(root or ROOT);config=root/'提示词与接口配置';config.mkdir(exist_ok=True,parents=True)
    ps=profiles()
    for profile,shared in ps.items():
        folder=config/'profiles';folder.mkdir(exist_ok=True)
        (folder/(profile+'.json')).write_text(json.dumps(shared,ensure_ascii=False,indent=2)+'\n')
    shared=ps[PROFILES[1]]
    (config/'shared_context.json').write_text(json.dumps(shared,ensure_ascii=False,indent=2)+'\n')
    defs=definitions(shared);folder=config/'schemas';folder.mkdir(exist_ok=True)
    for name in ['bt_input','bt_output','step_input','step_output','decision','result','observe_args','observe_data','reply_spec','world','fixture','public_case']:
        doc=document(defs,name);Draft202012Validator.check_schema(doc)
        (folder/(name+'.schema.json')).write_text(json.dumps(doc,ensure_ascii=False,indent=2)+'\n')
    prompts=config/'prompts';prompts.mkdir(exist_ok=True)
    for kind,text in _prompts().items():(prompts/(kind+'_system.txt')).write_text(text)
    release=json.loads((ROOT/'legacy_v4/提示词与接口配置/release_config.json').read_text())
    release.update(protocol_version=VERSION,dataset_id=DATASET,status='CANDIDATE_UNIFIED_OBSERVE_R2',
                   environment_revision='20261102-step-unified-v5-environment-repair-r1',spec_revision='observe_unified_r2',
                   observation_profiles=PROFILES)
    # Match the actual fixed302 batch, not the inherited release template (512).
    # Source: 20261102_STEP_fixed302离线修复_r3/configs/frozen_real_experiment.json
    # SHA256: 72d20a4c72d9d7b50bc3237ed9a9d06819b5865b174aa4c98f0f138228cfae88
    release['initial_max_tokens']['step']=2048
    (config/'release_config.json').write_text(json.dumps(release,ensure_ascii=False,indent=2)+'\n')
    example=config/'example';example.mkdir(exist_ok=True)
    samples={'rain_omitted_subjects':{'scope':{'view_id':'view_balcony_left_outdoor','region_ref':'阳台外部'},'query':{'question':'当前阳台外是否正在下雨？','answer_type':'BOOLEAN'}},
       'rain_empty_subjects':{'scope':{'view_id':'view_balcony_left_outdoor'},'query':{'question':'外面下雨了吗？','answer_type':'BOOLEAN'},'subjects':[]},
       'single_subject':{'scope':{'view_id':'view_study_top_right_overview'},'query':{'question':'红衣孩子在做什么？','answer_type':'LIST'},'subjects':[{'name':'child','ref':'红衣孩子','binding':'UNIQUE'}]},
       'multiple_subjects':{'scope':{'view_id':'view_study_top_right_overview'},'query':{'question':'红杯和蓝杯的大小一样吗？','answer_type':'BOOLEAN'},'subjects':[{'name':'first','ref':'红杯','binding':'UNIQUE'},{'name':'second','ref':'蓝杯','binding':'UNIQUE'}]}}
    for name,args in samples.items():
        value={'protocol_version':VERSION,'task_id':'task_unified_example','context_revision':2,'decision':'CALL','skill':'OBSERVE','args':args}
        (example/(name+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    return {'protocol_version':VERSION,'profiles':{k:len(v['Observation_Capabilities']) for k,v in ps.items()},'schemas':12,'examples':len(samples)}


@lru_cache(maxsize=64)
def _validator(name, shared_json):
    return Draft202012Validator(document(definitions(json.loads(shared_json)),name))


def validate(name,value,shared=None):
    if shared is None:
        shared=json.loads((ROOT/'提示词与接口配置/shared_context.json').read_text())
    checker=_validator(name,json.dumps(shared,sort_keys=True,ensure_ascii=False))
    errors=sorted(checker.iter_errors(value),key=lambda e:str(list(e.path)))
    if errors:
        e=errors[0];raise ValueError('SCHEMA_ERROR '+name+' '+str(list(e.path))+': '+e.message)
    def semantic(x):
        if isinstance(x,float) and not math.isfinite(x):raise ValueError('NONFINITE_NUMBER')
        if isinstance(x,list):
            for y in x:semantic(y)
        elif isinstance(x,dict):
            for y in x.values():semantic(y)
            if 'subjects' in x and isinstance(x['subjects'],list):
                names=[s['name'] for s in x['subjects']]
                if len(names)!=len(set(names)):raise ValueError('DUPLICATE_SUBJECT_NAME')
            if x.get('kind') in {'OBSERVE_PARAMS','FOLLOW_PARAMS'} and {'requested_fields','known_values'} <= set(x):
                if set(x['requested_fields']) & set(x['known_values']):raise ValueError('ASK_KNOWN_REQUESTED_OVERLAP')
            if {'binding','match_status','matches'} <= set(x):
                count=len(x['matches']);status=x['match_status']
                if ((status=='EMPTY' and count!=0) or (status=='RESOLVED' and count<1)
                        or (x['binding']=='UNIQUE' and status=='RESOLVED' and count!=1)
                        or (status=='AMBIGUOUS' and (x['binding']!='UNIQUE' or count<2))):
                    raise ValueError('BINDING_CARDINALITY_MISMATCH')
            if x.get('type')=='LIST' and isinstance(x.get('value'),list) and x.get('item_type')=='RECORD' and x['value']:
                keys=set(x['value'][0])
                if any(set(y)!=keys for y in x['value']):raise ValueError('LIST_RECORD_FIELDS_DIFFER')
    semantic(value)
    return value

if __name__=='__main__': print(json.dumps(generate(),ensure_ascii=False))
