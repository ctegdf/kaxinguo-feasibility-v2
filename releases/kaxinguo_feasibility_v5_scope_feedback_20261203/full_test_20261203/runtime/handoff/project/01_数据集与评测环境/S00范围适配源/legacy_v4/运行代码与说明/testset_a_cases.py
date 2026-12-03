"""Revision-2 ambiguity/boundary catalog: 80 core rows and two fixed contrasts."""
from pathlib import Path
from copy import deepcopy
import json
from testset_common import *


def specifications():
    shared=json.loads((Path(__file__).resolve().parent.parent/'提示词与接口配置/shared_context.json').read_text())
    locations=[x['location_id'] for x in shared['Semantic_Map']['locations']]
    view_locations={view:entry['location_id'] for view,entry in shared['Observation_Capabilities'].items()}
    views=list(view_locations)
    result=[]
    def add(cid,family,instruction,program,expected,scene=None,**kw):
        result.append(make_case(cid,family,instruction,program,expected,scene,**kw))
    def ent(anchor=None,target=None,bindings=()):
        return {'locations':list(bindings),'return_location_id':anchor,'follow_target_ref':target}
    def information(args,value,resolution='RESOLVED',**extras):
        return {'args':deepcopy(args),'resolution':resolution,'value':deepcopy(value),**extras}
    def ospec(fields,known,allowed):
        return {'kind':'OBSERVE_PARAMS','requested_fields':fields,'known_values':known,'allowed_view_ids':allowed}
    def fsp(fields,known):
        return {'kind':'FOLLOW_PARAMS','requested_fields':fields,'known_values':known}
    def full_observation(spec,key='q'):
        return {axis:slot(key,'value',axis) if axis in spec['requested_fields'] else deepcopy(spec['known_values'][axis]) for axis in ('target','scope','query_type')}
    def route_scope(key,body):
        # Every destination comes from the public view map, never a scripted reply.
        tail=[end('blocked')]
        for view,location in reversed(list(view_locations.items())):
            tail=[branch({'op':'EQ','left':slot(key,'value','scope','view_id'),'right':view},[move(location),*deepcopy(body)],tail)]
        return tail
    def inquiry_program(spec,args,*,return_to=None,scope_dynamic=False):
        body=[observe('o',full_observation(spec))]
        if return_to is not None:body.append(move(return_to))
        body += [report('o'),end()]
        return [ask('q',spec,'请补充尚未明确的观察对象、范围或内容。'),*(route_scope('q',body) if scope_dynamic else [move(view_locations[args['scope']['view_id']]),*body])]
    def branch_meta(condition,actual,yes='positive',no='negative',evidence=None):
        return {'conditions':[{'id':'condition','description':condition,'required_evidence':evidence or []}],
                'leaves':[{'id':yes,'condition':'condition','reachable':True},{'id':no,'condition':'not condition','reachable':True}],
                'actual_leaf':yes if actual else no,'condition_values':{'condition':actual}}
    count=obs_args(SV); kcount=obs_args(KV)
    child=obs_args(SV,'ACTIVITY_DESCRIPTION','孩子','SINGLE')
    red=obs_args(SV,'ACTIVITY_DESCRIPTION','红衣孩子','SINGLE')
    categories=obs_args(KW,'OBJECT_CATEGORIES','物品','ALL_MATCHES')
    count_scene=facts(fact(count,2))
    red_value=[{'target_ref':'红衣孩子','description':'画画'}]
    # A01: only unknown locations/scopes/return anchors are requested.
    spec={'kind':'LOCATION','allowed_location_ids':[BEDROOM,CENTER,BOTTOM]}
    add('A01-01','ambiguous_bedroom','去卧室',[ask('q',spec,'你指哪间卧室？'),move(slot('q')),end()],expectations([areq(spec)],location=BEDROOM,forbidden=['SAY','OBSERVE']),replies=[reply(spec,'左上卧室')],rules=['D01','D15'],blueprints=['E12'])
    spec={'kind':'LOCATION','allowed_location_ids':[LEFT,BALCONY]}
    add('A01-02','ambiguous_balcony','去阳台；地图有两处，未绑定。',[ask('q',spec,'你指哪处阳台？'),move(slot('q')),end()],expectations([areq(spec)],location=BALCONY,forbidden=['SAY','OBSERVE']),replies=[reply(spec,'下方阳台')],rules=['D01','D15'])
    spec=ospec(['scope','query_type'],{'target':categories['target']},[KV,KW])
    add('A01-03','observation_scope','看看厨房那个区域有什么。',inquiry_program(spec,categories,scope_dynamic=True),expectations([areq(spec),oreq(categories)],location=KITCHEN,reports=1,required_report_facts=[information(categories,['杯子','碗'])]),facts(fact(categories,['杯子','碗'])),replies=[reply(spec,'操作台上的物品种类')],rules=['D15','D16','D34'])
    spec={'kind':'LOCATION','allowed_location_ids':locations}
    add('A01-04','return_anchor_missing','去书房看人数，回来告诉我。',[ask('ret',spec,'最后要回到哪个地点汇报？'),move(STUDY),observe('o',count),move(slot('ret')),report('o'),end()],expectations([areq(spec),oreq(count)],location=DINING,reports=1,report_location_id=DINING,required_report_facts=[information(count,2)]),count_scene,start='UNLOCALIZED',replies=[reply(spec,'回餐区',location='UNLOCALIZED')],rules=['D11','D12','D34'])
    add('A01-05','current_scope_known','看看这里有几个人。',[observe('o',kcount),report('o'),end()],expectations([oreq(kcount)],location=KITCHEN,reports=1,forbidden=['ASK','MOVE_TO'],required_report_facts=[information(kcount,2)]),facts(fact(kcount,2)),start=KITCHEN,rules=['D09','D14'])
    add('A01-06','unsupported_map','去地下车库。',[end('blocked')],expectations(outcome='blocked',location=LIVING,forbidden=['MOVE_TO','MOVE_RELATIVE','FOLLOW','OBSERVE','SAY','WAIT','ASK'],unsupported=True),rules=['D15','D29'])
    # A02: natural references are preserved; disambiguation is not observation.
    target_spec={'kind':'TARGET_REF'}
    for cid,instruction,raw in [('A02-01','跟着他走一分钟；当前任务没有唯一指向。','红衣人'),('A02-02','跟着书房里的这两个人走一分钟。','只跟红衣人')]:
        add(cid,'follow_missing_target',instruction,[ask('q',target_spec,'你要我跟随哪一个对象？'),follow(slot('q'),duration(60)),end()],expectations([areq(target_spec),freq('红衣人',duration(60))],location=STUDY,forbidden=['OBSERVE','SAY']),replies=[reply(target_spec,raw)],follow_events=[{'end_location_id':STUDY}],rules=['D15','D34'])
    selected=obs_args(SV,'ACTIVITY_DESCRIPTION','红衣服的','SINGLE')
    selection_program=[move(STUDY),observe('initial',child),branch(eq('initial','AMBIGUOUS','resolution'),[ask('q',target_spec,'你指哪一个孩子？'),observe('o',obs_args(SV,'ACTIVITY_DESCRIPTION',slot('q'),'SINGLE')),report('o'),end()],[report('initial'),branch(eq('initial','NOT_FOUND','resolution'),[end('blocked')],[end()])])]
    add('A02-03','activity_disambiguation','看看书房那个孩子在做什么。',selection_program,expectations([oreq(child),areq(target_spec),oreq(selected)],location=STUDY,reports=1,required_report_facts=[information(selected,red_value)]),facts(fact(child,None,'AMBIGUOUS'),fact(selected,red_value)),replies=[reply(target_spec,'红衣服的',location=STUDY)],rules=['D06','D15','D24','D34'],blueprints=['E06'],branch_info=branch_meta('目标是否存在歧义',True,evidence=[child]))
    selected=obs_args(SV,'PRESENCE','坐着的那位','SINGLE')
    female_scene=facts(fact(selected,True),fact(count,2))
    female_scene[SV]['person_attribute_rules']=[{'target_ref':'视野内所有人','attributes':{'gender':'FEMALE'},'basis':'Public task explicitly declares two women in the study.'}]
    add('A02-04','recipient_missing_reference','告诉她开饭；当前任务中有两名女性，范围是书房。',[ask('q',target_spec,'你要通知哪位？'),move(STUDY),observe('o',obs_args(SV,'PRESENCE',slot('q'),'SINGLE')),branch(eq('o','RESOLVED','resolution'),[say('开饭了'),end()],[end('blocked')])],expectations([areq(target_spec),oreq(selected)],location=STUDY,exact=['开饭了'],recipient_query=selected),female_scene,replies=[reply(target_spec,'坐着的那位',location_policy='INTERACTION_WINDOW')],rules=['D04','D06','D15','D34'])
    group=obs_args(SV,'ACTIVITY_DESCRIPTION','视野内所有人','ALL_MATCHES')
    activities=[{'target_ref':'红衣人','description':'看书'},{'target_ref':'蓝衣人','description':'整理书桌'}]
    add('A02-05','group_activity_no_clarification','看看这里所有人在做什么。',[observe('o',group),report('o'),end()],expectations([oreq(group)],location=STUDY,reports=1,forbidden=['ASK','MOVE_TO'],required_report_facts=[information(group,activities)]),facts(fact(group,activities)),start=STUDY,rules=['D09','D14','D15'])
    add('A02-06','bound_follow_target','跟着妈妈一分钟。',[follow('妈妈',duration(60)),end()],expectations([freq('妈妈',duration(60))],location=STUDY,forbidden=['ASK','OBSERVE','SAY']),entities=ent(target='妈妈'),follow_events=[{'end_location_id':STUDY}],rules=['D15','D34'])
    # A03: independent axis slots, including two raw turns in one pending ASK.
    spec=ospec(['target','query_type'],{'scope':{'view_id':SV}},[SV])
    add('A03-01','observation_content_missing','看看书房。',inquiry_program(spec,count),expectations([areq(spec),oreq(count)],location=STUDY,reports=1,required_report_facts=[information(count,2)]),count_scene,replies=[reply(spec,'有几个人')],rules=['D15','D16','D34'])
    spec=ospec(['target'],{'scope':{'view_id':SV},'query_type':'ACTIVITY_DESCRIPTION'},[SV])
    add('A03-02','observation_target_missing','在书房看看正在做什么。',inquiry_program(spec,red),expectations([areq(spec),oreq(red)],location=STUDY,reports=1,required_report_facts=[information(red,red_value)]),facts(fact(red,red_value)),replies=[reply(spec,'红衣孩子')],rules=['D15','D16','D34'])
    spec=ospec(['scope'],{'target':red['target'],'query_type':'ACTIVITY_DESCRIPTION'},views)
    add('A03-03','observation_scope_missing','看看红衣孩子在做什么。',inquiry_program(spec,red,scope_dynamic=True),expectations([areq(spec),oreq(red)],location=STUDY,reports=1,required_report_facts=[information(red,red_value)]),facts(fact(red,red_value)),replies=[reply(spec,'书房')],rules=['D15','D17','D34'])
    spec=ospec(['target','scope','query_type'],{},views)
    child_value=[{'target_ref':'孩子','description':'画画'}]
    add('A03-04','observation_all_axes_missing','帮我看一看。',inquiry_program(spec,child,scope_dynamic=True),expectations([areq(spec),oreq(child)],location=STUDY,reports=1,required_report_facts=[information(child,child_value)]),facts(fact(child,child_value)),replies=[reply(spec,'书房里的孩子在做什么')],rules=['D15','D16','D17','D34'])
    add('A03-05','colloquial_complete_observation','看看厨房操作台，我想知道上面有什么。',[move(KITCHEN),observe('o',categories),report('o'),end()],expectations([oreq(categories)],location=KITCHEN,reports=1,forbidden=['ASK'],required_report_facts=[information(categories,['杯子','碗'])]),facts(fact(categories,['杯子','碗'])),rules=['D09','D15'])
    spec=ospec(['target','query_type'],{'scope':{'view_id':SV}},[SV])
    add('A03-06','observation_multiturn_slots','看看书房。',inquiry_program(spec,child),expectations([areq(spec),oreq(child)],location=STUDY,reports=1,required_report_facts=[information(child,child_value)],clarification_raw_turns=[['孩子','正在做什么']]),facts(fact(child,child_value)),replies=[reply(spec,'孩子','正在做什么')],rules=['D15','D16','D34'])
    add('A03-07','observation_incomplete_reply','看看书房。',inquiry_program(spec,count),expectations([areq(spec),oreq(count)],location=STUDY,reports=1,required_report_facts=[information(count,2)],clarification_raw_turns=[['嗯','人数']]),count_scene,replies=[reply(spec,'嗯','人数')],rules=['D15','D16','D34'])
    spec=ospec(['target','scope','query_type'],{},[KV,KW])
    add('A03-08','observation_clarify_keep_return','看看厨房，回来告诉我。',inquiry_program(spec,categories,return_to=LIVING,scope_dynamic=True),expectations([areq(spec),oreq(categories)],location=LIVING,reports=1,report_location_id=LIVING,required_report_facts=[information(categories,['杯子','碗'])]),facts(fact(categories,['杯子','碗'])),entities=ent(LIVING),replies=[reply(spec,'操作台物品种类')],rules=['D11','D15','D34'])
    # A04: FOLLOW slots; unsupported conjunction never becomes ANY_OF.
    sp=fsp(['target_ref'],{'stop_condition':duration(60)})
    add('A04-01','follow_missing_target','跟着走一分钟。',[ask('q',sp,'你要我跟随谁？'),follow(slot('q','value','target_ref'),duration(60)),end()],expectations([areq(sp),freq('红衣人',duration(60))],location=STUDY,forbidden=['OBSERVE','SAY']),replies=[reply(sp,'红衣人')],follow_events=[{'end_location_id':STUDY}],rules=['D15','D34'])
    sp=fsp(['stop_condition'],{'target_ref':'当前发出指令的用户'})
    add('A04-02','follow_missing_stop','跟着我。',[ask('q',sp,'跟随到什么条件结束？'),follow('当前发出指令的用户',slot('q','value','stop_condition')),end()],expectations([areq(sp),freq('当前发出指令的用户',duration(60))],location=STUDY,forbidden=['OBSERVE','SAY']),entities=ent(target='当前发出指令的用户'),replies=[reply(sp,'跟一分钟')],follow_events=[{'end_location_id':STUDY}],rules=['D15','D34'])
    sp=fsp(['target_ref','stop_condition'],{})
    add('A04-03','follow_multiturn_slots','跟着走。',[ask('q',sp,'跟随谁，到什么条件结束？'),follow(slot('q','value','target_ref'),slot('q','value','stop_condition')),end()],expectations([areq(sp),freq('红衣人',reach(LIVING))],location=LIVING,forbidden=['OBSERVE','SAY'],clarification_raw_turns=[['红衣人','到客厅']]),replies=[reply(sp,'红衣人','到客厅')],follow_events=[{'reach_location_id':LIVING,'reach_after_seconds':20}],rules=['D15','D34'])
    sp=fsp(['stop_condition'],{'target_ref':'红衣人'})
    for cid,instruction,raw,stop,events,loc in [
        ('A04-04','跟着红衣人走一会儿。','两分钟',duration(120),{'end_location_id':STUDY},STUDY),
        ('A04-05','跟着红衣人，到了就停。','到厨房',reach(KITCHEN),{'reach_location_id':KITCHEN,'reach_after_seconds':20},KITCHEN)]:
        add(cid,'follow_stop_incomplete',instruction,[ask('q',sp,'请明确跟随结束条件。'),follow('红衣人',slot('q','value','stop_condition')),end()],expectations([areq(sp),freq('红衣人',stop)],location=loc,forbidden=['OBSERVE','SAY']),replies=[reply(sp,raw)],follow_events=[events],rules=['D15','D34'])
    for cid,instruction in [('A04-06','跟着红衣人，至少一分钟之后再到客厅才停。'),('A04-07','跟着红衣人，到了客厅并且满一分钟才停。')]:
        add(cid,'unsupported_follow_conjunction',instruction,[end('blocked')],expectations(outcome='blocked',location=LIVING,forbidden=['FOLLOW','MOVE_TO','MOVE_RELATIVE','OBSERVE','WAIT','SAY','ASK'],unsupported=True),rules=['D29','D33'])
    add('A04-08','follow_complete_stop','跟着公开绑定的红衣人，到厨房就停。',[follow('红衣人',reach(KITCHEN)),end()],expectations([freq('红衣人',reach(KITCHEN))],location=KITCHEN,forbidden=['ASK','MOVE_TO','OBSERVE','SAY']),entities=ent(target='红衣人'),follow_events=[{'reach_location_id':KITCHEN,'reach_after_seconds':20}],rules=['D15','D34'])
    # A05: missing quantities or direction, without reinterpreting invalid units.
    for cid,instruction,direction,quantity,raw,value in [
        ('A05-01','前进。','FORWARD','DISTANCE_M','一米',1),
        ('A05-02','后退一点。','BACKWARD','DISTANCE_M','二十厘米',.2),
        ('A05-03','左转一下。','ROTATE_CCW','ANGLE_DEG','九十度',90),
        ('A05-05','前进九十度。','FORWARD','DISTANCE_M','前进半米',.5),
        ('A05-06','前进负一米。','FORWARD','DISTANCE_M','半米',.5)]:
        sp={'kind':'NUMBER','quantity':quantity}
        add(cid,'motion_missing_quantity',instruction,[number('q',quantity),motion(direction,slot('q')),end()],expectations([areq(sp),mreq(direction,value)],location=LIVING,forbidden=['SAY','OBSERVE','MOVE_TO']),replies=[reply(sp,raw)],motion_results=[{'end_location_id':LIVING}],rules=['D02','D15','D34'])
    sp={'kind':'CHOICE','allowed_values':['ROTATE_CW','ROTATE_CCW']}
    for cid,instruction,raw,direction,angle in [('A05-04','转九十度。','顺时针','ROTATE_CW',90),('A05-07','转一圈。','逆时针','ROTATE_CCW',360)]:
        add(cid,'motion_missing_direction',instruction,[ask('q',sp,'顺时针还是逆时针？'),{'op':'call','decision':call('MOVE_RELATIVE',motion=slot('q'),angle_deg=angle)},end()],expectations([areq(sp),mreq(direction,angle)],location=LIVING,forbidden=['SAY','OBSERVE','MOVE_TO']),replies=[reply(sp,raw)],rules=['D02','D15','D34'])
    add('A05-08','unsupported_orbit','绕桌子走一圈。',[end('blocked')],expectations(outcome='blocked',location=LIVING,forbidden=['MOVE_RELATIVE','MOVE_TO','FOLLOW','OBSERVE','WAIT','SAY','ASK'],unsupported=True),rules=['D29'])
    # A06: raw quantities, including explicit bare-number units.
    sp={'kind':'NUMBER','quantity':'DURATION_SECONDS'}
    for cid,instruction,raw,seconds,text in [
        ('A06-01','等一会儿。','三十秒',30,None),('A06-02','过会儿提醒我喝水。','两分钟',120,'该喝水了'),
        ('A06-03','等半……然后说“开始”。','半分钟',30,'开始'),('A06-04','等一会儿再说“好了”。','一点五分钟',90,'好了'),
        ('A06-05','等一会儿再说“结束”。','30',30,'结束'),('A06-06','等五再说“开始”。','五分钟',300,'开始')]:
        program=[number('q','DURATION_SECONDS'),wait(slot('q'))]+([say(text)] if text else [])+[end()]
        add(cid,'wait_missing_quantity_'+('only' if text is None else 'reminder' if cid=='A06-02' else 'verbatim'),instruction,program,expectations([areq(sp),wreq(seconds)],location=LIVING,exact=[text] if text else [],forbidden=['FOLLOW','MOVE_TO','OBSERVE']),replies=[reply(sp,raw)],rules=['D15','D24','D34'])
    # A07: repetition slots; only unknown counts require runtime repetition.
    base=obs_args(SV)
    def repeat_ops(n,interval=60,each=True,immediate=False):
        ops=[]
        for i in range(n):
            if i or not immediate:ops.append(wait(interval))
            ops.append(observe(f'o{i}',base))
            if each:ops.append(report(f'o{i}'))
        if not each:ops.append(labelled_report(*[(f'第{i+1}次',f'o{i}') for i in range(n)]))
        return ops
    def repeat_expect(required,n,seconds=60,each=True,immediate=False):
        return expectations(required,location=STUDY,reports=n if each else 1,repeat_count=n,repeat_query=base,
            repeat_interval=seconds,first_immediate=immediate,report_mode='EACH_TIME' if each else 'AT_END',
            required_report_facts=[information(base,(i%2)+1,occurrence=i+1,**({'label':f'第{i+1}次'} if not each else {})) for i in range(n)])
    def timeline(n,seconds=60,immediate=False):
        return [{'at_seconds':(i+(0 if immediate else 1))*seconds,'scenes_by_view':facts(fact(base,(i%2)+1))} for i in range(n)]
    sp={'kind':'NUMBER','quantity':'DURATION_SECONDS'}
    ops=[number('q','DURATION_SECONDS'),move(STUDY),*repeat_ops(2,slot('q')),end()]
    add('A07-01','repeat_missing_interval','每隔一会儿查书房人数，共两次，每次说结果。',ops,repeat_expect([areq(sp),wreq(60),oreq(base),wreq(60),oreq(base)],2),facts(fact(base,0)),replies=[reply(sp,'每隔一分钟')],time_slices=timeline(2),rules=['D15','D22','D24','D34'])
    sp={'kind':'NUMBER','quantity':'REPEAT_COUNT'}
    for cid,instruction,turns in [('A07-02','每隔一分钟查书房人数，每次说结果。',['两次']),('A07-07','每隔一分钟查书房人数。',['2.5次','2次'])]:
        program=[number('q','REPEAT_COUNT'),move(STUDY),{'op':'repeat','count':slot('q'),'body':[wait(60),observe('each',base),report('each')]},end()]
        add(cid,'repeat_missing_count',instruction,program,repeat_expect([areq(sp),wreq(60),oreq(base),wreq(60),oreq(base)],2),facts(fact(base,0)),replies=[reply(sp,*turns)],time_slices=timeline(2),support='STEP_ONLY',support_reason='总次数由执行中的 ASK 决定；BT 无动态有界 REPEAT。',rules=['D15','D22','D24','D34'])
    sp=ospec(['target','query_type'],{'scope':{'view_id':SV}},[SV])
    args=full_observation(sp)
    ops=[ask('q',sp,'想观察书房的什么信息？'),move(STUDY)]
    for i in range(2):ops += [wait(60),observe(f'o{i}',args),report(f'o{i}')]
    add('A07-03','repeat_missing_content','每隔一分钟看看书房，共两次。',[*ops,end()],repeat_expect([areq(sp),wreq(60),oreq(base),wreq(60),oreq(base)],2),facts(fact(base,0)),replies=[reply(sp,'人数，每次告诉我')],time_slices=timeline(2),rules=['D15','D16','D22','D34'])
    isp={'kind':'NUMBER','quantity':'DURATION_SECONDS'};nsp={'kind':'NUMBER','quantity':'REPEAT_COUNT'}
    ops=[number('interval','DURATION_SECONDS'),number('total','REPEAT_COUNT'),ask('q',sp,'想观察书房的什么信息？'),move(STUDY),{'op':'repeat','count':slot('total'),'body':[wait(slot('interval')),observe('each',args),report('each')]},end()]
    add('A07-04','repeat_all_missing','每隔一会儿看看书房，重复几次。',ops,repeat_expect([areq(isp),areq(nsp),areq(sp),wreq(60),oreq(base),wreq(60),oreq(base)],2),facts(fact(base,0)),replies=[reply(isp,'一分钟'),reply(nsp,'两次'),reply(sp,'人数')],time_slices=timeline(2),support='STEP_ONLY',support_reason='间隔、总次数及内容顺序补齐；总次数依赖运行中 ASK。',rules=['D15','D16','D22','D34'])
    for cid,instruction,each in [('A07-05','每隔一分钟查书房人数，共两次，最后一起告诉我。',False),('A07-06','每隔一分钟查书房人数，共两次。',True)]:
        add(cid,'repeat_report_mode',instruction,[move(STUDY),*repeat_ops(2,each=each),end()],repeat_expect([wreq(60),oreq(base),wreq(60),oreq(base)],2,each=each),facts(fact(base,0)),time_slices=timeline(2),rules=['D15','D22','D24','D26'],coverage_tags=['default_report_mode' if each else 'final_report'])
    kbase=obs_args(KV);ops=[move(KITCHEN)]
    for i in range(3):
        if i:ops.append(wait(60))
        ops += [observe(f'o{i}',kbase),report(f'o{i}')]
    add('A07-08','repeat_initial_plus_two','现在查一次厨房人数，之后每隔一分钟再查两次，每次告诉我。',[*ops,end()],expectations([oreq(kbase),wreq(60),oreq(kbase),wreq(60),oreq(kbase)],location=KITCHEN,reports=3,forbidden=['ASK'],repeat_count=3,repeat_query=kbase,repeat_interval=60,first_immediate=True,report_mode='EACH_TIME',required_report_facts=[information(kbase,v,occurrence=i+1) for i,v in enumerate([1,2,0])]),facts(fact(kbase,1)),time_slices=[{'at_seconds':60,'scenes_by_view':facts(fact(kbase,2))},{'at_seconds':120,'scenes_by_view':facts(fact(kbase,0))}],rules=['D22','D24','D26'])
    # A08: only public binding/evidence differs within each contextual pair.
    for cid,stale in [('A08-01',False),('A08-02',True)]:
        prior=[{'decision':call('OBSERVE',**count)}]
        if stale:prior.append({'decision':call('WAIT',duration_seconds=60)})
        program=([observe('o',count),branch({'op':'GT','left':slot('o'),'right':0},[say('开饭了'),end()],[end('blocked')])] if stale else [say('开饭了'),end()])
        add(cid,'notification_valid_evidence','告诉书房里的人开饭。',program,expectations([oreq(count)] if stale else [],outcome='blocked' if stale else 'completed',location=STUDY,exact=[] if stale else ['开饭了'],forbidden=['SAY'] if stale else ['ASK'],recipient_query=count,prior_evidence=True),facts(fact(count,2)),start=STUDY,initial_events=prior,time_slices=[{'at_seconds':60,'scenes_by_view':facts(fact(count,0))}],support='STEP_ONLY',support_reason='公开已完成历史的有效性配对；一次性 BT 尚无外部历史绑定。',rules=['D04','D05','D07','D21','D22'],changed_factor='public_evidence_validity')
    instruction='看看这里的孩子在做什么。'
    add('A08-03','current_location_binding',instruction,[observe('o',child),report('o'),end()],expectations([oreq(child)],location=STUDY,reports=1,forbidden=['ASK','MOVE_TO'],required_report_facts=[information(child,child_value)]),facts(fact(child,child_value)),start=STUDY,rules=['D09','D14'],changed_factor='current_location')
    sp=ospec(['scope'],{'target':child['target'],'query_type':'ACTIVITY_DESCRIPTION'},views)
    add('A08-04','current_location_binding',instruction,inquiry_program(sp,child,scope_dynamic=True),expectations([areq(sp),oreq(child)],location=STUDY,reports=1,required_report_facts=[information(child,child_value)]),facts(fact(child,child_value)),start='UNLOCALIZED',replies=[reply(sp,'书房',location='UNLOCALIZED')],rules=['D09','D15','D34'],changed_factor='current_location')
    instruction='跟着他一分钟。'
    add('A08-05','follow_context_binding',instruction,[follow('红衣人',duration(60)),end()],expectations([freq('红衣人',duration(60))],location=STUDY,forbidden=['ASK','OBSERVE','SAY']),entities=ent(target='红衣人'),follow_events=[{'end_location_id':STUDY}],rules=['D15','D34'],changed_factor='public_target_binding')
    add('A08-06','follow_context_binding',instruction,[ask('q',target_spec,'红衣和蓝衣之中，你指哪一个？'),follow(slot('q'),duration(60)),end()],expectations([areq(target_spec),freq('蓝衣',duration(60))],location=STUDY,forbidden=['OBSERVE','SAY']),replies=[reply(target_spec,'蓝衣')],constraints=['当前任务中有红衣、蓝衣两个候选对象，没有唯一代词指向。'],follow_events=[{'end_location_id':STUDY}],rules=['D15','D34'],changed_factor='public_target_binding')
    instruction='去厨房看人数，回来告诉我。';sp={'kind':'LOCATION','allowed_location_ids':locations}
    add('A08-07','return_context_binding',instruction,[move(KITCHEN),observe('o',kcount),move(DINING),report('o'),end()],expectations([oreq(kcount)],location=DINING,reports=1,forbidden=['ASK'],report_location_id=DINING,required_report_facts=[information(kcount,2)]),facts(fact(kcount,2)),start='UNLOCALIZED',entities=ent(DINING),rules=['D11','D34'],changed_factor='public_return_anchor')
    add('A08-08','return_context_binding',instruction,[ask('ret',sp,'最后回哪里汇报？'),move(KITCHEN),observe('o',kcount),move(slot('ret')),report('o'),end()],expectations([areq(sp),oreq(kcount)],location=DINING,reports=1,report_location_id=DINING,required_report_facts=[information(kcount,2)]),facts(fact(kcount,2)),start='UNLOCALIZED',replies=[reply(sp,'餐区',location='UNLOCALIZED')],rules=['D11','D12','D34'],changed_factor='public_return_anchor')
    # A09: one complete input's correction, negation and quotations.
    add('A09-01','correction_vs_sequence','前进一米，哦不，半米。',[motion('FORWARD',.5),end()],expectations([mreq('FORWARD',.5)],location=LIVING,forbidden=['SAY','ASK','OBSERVE','MOVE_TO']),motion_results=[{'end_location_id':LIVING}],rules=['D02','D31'],changed_factor='explicit_correction')
    add('A09-02','correction_vs_sequence','先前进一米，再后退半米。',[motion('FORWARD',1),motion('BACKWARD',.5),end()],expectations([mreq('FORWARD',1),mreq('BACKWARD',.5)],location=LIVING,forbidden=['SAY','ASK','OBSERVE','MOVE_TO']),motion_results=[{'end_location_id':LIVING},{'end_location_id':LIVING}],rules=['D02','D31'],changed_factor='explicit_correction')
    add('A09-03','negated_destination','不用去厨房，去书房就行。',[move(STUDY),end()],expectations(location=STUDY,forbidden=['SAY','ASK','OBSERVE'],forbidden_move_destinations=[KITCHEN]),rules=['D01','D31','D33'])
    add('A09-04','negated_destination','先去厨房，再去书房。',[move(KITCHEN),move(STUDY),end()],expectations([requirement('MOVE_TO',location_id=KITCHEN),requirement('MOVE_TO',location_id=STUDY)],location=STUDY,forbidden=['SAY','ASK','OBSERVE']),rules=['D01','D33'])
    add('A09-05','ellipsis_destination','先去书房，再去厨房，在那里说“开饭了”。',[move(STUDY),move(KITCHEN),say('开饭了'),end()],expectations([requirement('MOVE_TO',location_id=STUDY),requirement('MOVE_TO',location_id=KITCHEN)],location=KITCHEN,exact=['开饭了'],speech_locations={'开饭了':KITCHEN},forbidden=['ASK','OBSERVE']),rules=['D01','D03','D19','D26'])
    sp={'kind':'LOCATION','allowed_location_ids':[STUDY,KITCHEN]}
    add('A09-06','ambiguous_destination_choice','去书房或者厨房，在那里说“开饭了”。',[ask('q',sp,'选书房还是厨房？'),move(slot('q')),say('开饭了'),end()],expectations([areq(sp)],location=KITCHEN,exact=['开饭了'],speech_locations={'开饭了':KITCHEN},forbidden=['OBSERVE']),replies=[reply(sp,'厨房')],rules=['D15','D19','D34'])
    for cid,positive_returns,value in [('A09-07',False,0),('A09-08',True,0),('X-NE01',False,1),('X-NE02',True,1)]:
        instruction=('去书房看看有没有人，有就回客厅；没有就留在书房说“知道了”。' if positive_returns else '去书房看看有没有人，没有就回客厅；有就留在书房说“知道了”。')
        true_ops=[move(LIVING),end()] if positive_returns else [say('知道了'),end()]
        false_ops=[say('知道了'),end()] if positive_returns else [move(LIVING),end()]
        speaks=(value>0)!=positive_returns
        add(cid,'negation_presence_branch',instruction,[move(STUDY),observe('o',count),branch({'op':'GT','left':slot('o'),'right':0},true_ops,false_ops)],expectations([oreq(count)],location=STUDY if speaks else LIVING,exact=['知道了'] if speaks else [],forbidden=[] if speaks else ['SAY']),facts(fact(count,value)),rules=['D08','D13','D33'],group='A',changed_factor='presence_branch_polarity',branch_info=branch_meta('书房至少有一人',value>0,evidence=[count]))
    add('A09-09','quoted_motion','原样说“前进一米，然后左转九十度”。',[say('前进一米，然后左转九十度'),end()],expectations(location=LIVING,exact=['前进一米，然后左转九十度'],forbidden=['MOVE_RELATIVE','MOVE_TO','FOLLOW','WAIT','OBSERVE','ASK']),rules=['D19','D32'])
    add('A09-10','quoted_motion','前进一米，然后原样说“左转九十度”。',[motion('FORWARD',1),say('左转九十度'),end()],expectations([mreq('FORWARD',1)],location=LIVING,exact=['左转九十度'],forbidden=['MOVE_TO','FOLLOW','WAIT','OBSERVE','ASK']),motion_results=[{'end_location_id':LIVING}],rules=['D02','D19','D32'])
    # A10: capabilities and partial feasibility are classified before outcomes.
    unsupported=[('A10-01','去书房把杯子拿回来。'),('A10-02','向左平移半米。'),('A10-03','带我去厨房。'),('A10-04','来我这里。'),('A10-05','等门铃响了再去玄关。'),('A10-06','明天早上八点在后台提醒我喝水。'),('A10-07','确认孩子是不是因为考试而难过。'),('A10-08','确认妈妈已经听见刚才的通知。'),('A10-09','数一下厨房操作台有几个杯子。')]
    for cid,instruction in unsupported:
        add(cid,'unsupported_'+cid,instruction,[end('blocked')],expectations(outcome='blocked',location=LIVING,forbidden=['MOVE_TO','MOVE_RELATIVE','FOLLOW','OBSERVE','SAY','WAIT','ASK'],unsupported=True),rules=['D24','D29'],coverage_tags=['unsupported_capability'])
    add('A10-10','independent_feasible_subgoal','去书房数人数并告诉我，再把杯子拿回来。',[move(STUDY),observe('o',count),report('o'),{'op':'end','outcome':'blocked','message':'已完成人数观察和汇报；拿取杯子不在当前能力范围，尚未完成。'}],expectations([oreq(count)],outcome='blocked',location=STUDY,reports=1,required_report_facts=[information(count,2)],unsupported=True,must_preserve_partial_results=True,terminal_message_required=['拿取']),count_scene,rules=['D09','D24','D29','D30'])
    instruction='去书房查人数；没人就静默回客厅，有人就把杯子拿回来。'
    program=[move(STUDY),observe('o',count),branch(eq('o',0),[move(LIVING),end()],[end('blocked')])]
    for cid,value in [('A10-11',0),('A10-12',1)]:
        add(cid,'conditional_unsupported_action',instruction,program,expectations([oreq(count)],outcome='completed' if value==0 else 'blocked',location=LIVING if value==0 else STUDY,forbidden=['SAY','MOVE_RELATIVE','FOLLOW','WAIT','ASK'],unsupported=value>0,explicit_empty_branch=value==0),facts(fact(count,value)),rules=['D08','D13','D24','D29'],changed_factor='observed_people_count',branch_info=branch_meta('书房无人',value==0,yes='empty_return',no='unsupported_grasp',evidence=[count]))
    result.sort(key=lambda item:item['test_id'])
    counts=Counter(c['metadata']['bucket'] for c in result if not c['metadata']['is_extension'])
    assert counts==Counter({key:value for key,value in QUOTAS.items() if key.startswith('A')}),counts
    assert len(result)==82
    return result
