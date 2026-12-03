"""Explicitly authored extra worlds for uncovered reachable catalog branches.

These cases stay outside the 288 core and 14 fixed extensions. Clones preserve
exact public input/program identity; only hidden facts and independent expected
constraints change. No trace is consulted to construct an expectation.
"""
from copy import deepcopy
from testset_common import *
from testset_b_cases import rf, branch_meta


def specifications(base_specs):
    by_id={case['test_id']:case for case in base_specs}; extras=[]; serial=0
    def clone(source,reason,*,scene=None,replies=None,follow_events=None,time_slices=None,expected=None,leaf=None,condition_values=None):
        nonlocal serial
        serial+=1; case=deepcopy(by_id[source]);cid=f'X-BR{serial:02d}'
        case['test_id']=cid
        case['metadata'].update(case_id=cid,source_case_id=source,bucket='BRANCH_EXTENSION',is_extension=True,
            extension_kind='branch_completion',changed_factor=reason,blueprint_ids=[])
        hidden=case['hidden_environment']
        if scene is not None:hidden['scenes_by_view']=deepcopy(scene)
        if replies is not None:hidden['user_reply_script']=deepcopy(replies)
        if follow_events is not None:hidden['follow_events']=deepcopy(follow_events)
        if time_slices is not None:hidden['time_slices']=deepcopy(time_slices)
        if expected is not None:case['expected']=deepcopy(expected)
        case['expected']['goal_feasible_in_scenario']=case['expected']['goal_feasible']
        if leaf is not None:
            case['branch_info']=deepcopy(case.get('branch_info') or {})
            case['branch_info']['actual_leaf']=leaf
            if condition_values is not None:case['branch_info']['condition_values']=condition_values
        case['extension_reason']=reason
        extras.append(case);return case
    def declaration(source,args,leaves,actual,values=None):
        by_id[source]['branch_info']={'conditions':[{'id':'resolution','description':'请求目标的实际解析状态','required_evidence':deepcopy(args)}],
            'leaves':[{'id':leaf,'condition':leaf,'reachable':True} for leaf in leaves],
            'actual_leaf':actual,'condition_values':values or {}}
    count=obs_args(SV); kitchen_count=obs_args(KV); cup=observation_args(SV,'cup_visible'); kcup=observation_args(KW,'cup_visible')
    sign=observation_args(SV,'quiet_sign_visible'); card=observation_args(KW,'notice_text'); kinds=observation_args(KW,'visible_items')
    child_presence=obs_args(SV,'PRESENCE','孩子','SINGLE'); selected_presence=obs_args(SV,'PRESENCE','穿红衣服的','SINGLE')
    child=obs_args(SV,'ACTIVITY_DESCRIPTION','孩子','SINGLE'); red=obs_args(SV,'ACTIVITY_DESCRIPTION','红衣孩子','SINGLE')
    target_spec={'kind':'TARGET_REF'}
    red_value=[{'target_ref':'红衣孩子','description':'画画'}]
    # Initial presence resolves or is missing; a clarification can also find no target.
    declaration('B01-05',[child_presence],['notified','not_found','clarified','clarified_missing'],'clarified',{'ambiguous':True})
    for exists in (True,False):
        clone('B01-05','initial_child_presence_'+('resolved' if exists else 'not_found'),
            scene=facts(fact(child_presence,True if exists else None,'RESOLVED' if exists else 'NOT_FOUND')),replies=[],
            expected=expectations([oreq(child_presence)],outcome='completed' if exists else 'blocked',location=STUDY,
                exact=['开饭了'] if exists else [],forbidden=['ASK']+([] if exists else ['SAY']),recipient_query=child_presence,speech_semantics='MEAL_NOTIFICATION'),
            leaf='notified' if exists else 'not_found',condition_values={'ambiguous':False,'present':exists})
    clone('B01-05','clarified_child_not_found',scene=facts(fact(child_presence,None,'AMBIGUOUS'),fact(selected_presence,None,'NOT_FOUND')),
        expected=expectations([oreq(child_presence),areq(target_spec),oreq(selected_presence)],outcome='blocked',location=STUDY,
            forbidden=['SAY'],recipient_query=selected_presence),leaf='clarified_missing',condition_values={'ambiguous':True,'selected_present':False})
    # Multi-information requests retain known facts when a mandatory second item is absent.
    declaration('B03-02',[card],['complete','partial_blocked'],'complete')
    clone('B03-02','mandatory_card_missing',scene=facts(fact(kinds,['杯子','碗']),fact(card,None,'NOT_FOUND')),
        expected=expectations([oreq(kinds),oreq(card)],outcome='blocked',location=LIVING,reports=1,report_location_id=LIVING,
            required_report_facts=[rf(kinds,['杯子','碗'],label='厨房操作台物品种类'),rf(card,None,'NOT_FOUND',label='厨房通知牌')]),leaf='partial_blocked')
    declaration('B03-03',[red],['complete','partial_blocked'],'partial_blocked')
    clone('B03-03','mandatory_child_activity_present',scene=facts(fact(count,2),fact(red,red_value)),
        expected=expectations([oreq(count),oreq(red)],location=LIVING,reports=1,report_location_id=LIVING,unordered_actions=True,
            required_report_facts=[rf(count,2,label='书房人数'),rf(red,red_value,label='红衣孩子行动')]),leaf='complete')
    selected_activity=obs_args(SV,'ACTIVITY_DESCRIPTION','蓝衣的','SINGLE')
    declaration('B03-04',[child],['resolved','not_found','clarified','clarified_missing'],'clarified')
    for resolution,value,leaf in [('RESOLVED',[{'target_ref':'孩子','description':'看书'}],'resolved'),('NOT_FOUND',None,'not_found')]:
        clone('B03-04','initial_activity_'+resolution.lower(),scene=facts(fact(count,2),fact(child,value,resolution)),replies=[],
            expected=expectations([oreq(count),oreq(child)],outcome='completed' if resolution=='RESOLVED' else 'blocked',location=LIVING,reports=1,
                report_location_id=LIVING,forbidden=['ASK'],required_report_facts=[rf(count,2,label='书房人数'),rf(child,value,resolution,label='孩子行动')]),leaf=leaf)
    clone('B03-04','clarified_activity_missing',scene=facts(fact(count,2),fact(child,None,'AMBIGUOUS'),fact(selected_activity,None,'NOT_FOUND')),
        expected=expectations([oreq(count),oreq(child),areq(target_spec),oreq(selected_activity)],outcome='blocked',location=LIVING,reports=1,
            report_location_id=LIVING,required_report_facts=[rf(count,2,label='书房人数'),rf(selected_activity,None,'NOT_FOUND',label='所选孩子行动')]),leaf='clarified_missing')
    # Reversed search still needs second-location and all-absent worlds of this goal.
    declaration('B05-06',[kcup,cup],['first','last','none'],'first')
    for last in (True,False):
        clone('B05-06','reverse_search_'+('second_found' if last else 'all_absent'),scene=facts(fact(kcup,False),fact(cup,last)),
            expected=expectations([oreq(kcup),oreq(cup)],location=STUDY,reports=1,search_stop_on_found=True,
                allowed_search_queries=[kcup,cup],required_report_facts=[rf(kcup,False,label='厨房操作台杯子'),rf(cup,last,label='书桌杯子')]),
            leaf='last' if last else 'none',condition_values={'first':False,'last':last})
    # Priority's ordinary AND must independently depend on both of its operands.
    for n,has_cup in [(1,True),(2,False)]:
        expected=deepcopy(by_id['X-PR02']['expected'])
        expected['required_actions']=[oreq(sign),oreq(count),oreq(cup)]
        clone('X-PR02','priority_independent_'+('count' if n==1 else 'cup'),scene=facts(fact(count,n),fact(cup,has_cup),fact(sign,False)),
            expected=expected,leaf='return',condition_values={'count':n>=2,'cup':has_cup,'quiet':False})
    clone('B02-10','greater_than_boundary_predecessor',scene=facts(fact(count,1),fact(cup,False),fact(sign,False)),
        expected=by_id['B02-10']['expected'],leaf='return',condition_values={'count':False})
    # Actual missing text is not a resolved string falling into the otherwise branch.
    clone('B11-03','authorized_text_branch_missing_source',scene=facts(fact(card,None,'NOT_FOUND')),
        expected=expectations([oreq(card)],outcome='blocked',location=KITCHEN,forbidden=['SAY','WAIT','FOLLOW','MOVE_RELATIVE','ASK']),
        leaf='missing_card',condition_values={'red':False,'blue':False})
    # All three trigger alternatives for the same public three-way FOLLOW goal.
    for kind,script,loc in [
        ('REACHED_LOCATION',{'reach_location_id':LIVING,'reach_after_seconds':20,'user_stop_after_seconds':90,'user_stop_text':'停下','end_location_id':LIVING},LIVING),
        ('DURATION_ELAPSED',{'reach_location_id':LIVING,'reach_after_seconds':90,'user_stop_after_seconds':100,'user_stop_text':'停下','end_location_id':STUDY},STUDY)]:
        expected=deepcopy(by_id['S08-08']['expected']);expected.update(terminal_location_id=loc,follow_completion_reasons=[kind])
        clone('S08-08','three_way_follow_'+kind.lower(),follow_events=[script],expected=expected,leaf=kind,
            condition_values={'reach_location':kind=='REACHED_LOCATION','duration':kind=='DURATION_ELAPSED','user_stop':False})
    # A02's wording is a separate public goal; sibling S cases do not cover its tree.
    declaration('A02-03',[child],['resolved','not_found','clarified'],'clarified')
    for resolution,value,leaf in [('RESOLVED',[{'target_ref':'孩子','description':'画画'}],'resolved'),('NOT_FOUND',None,'not_found')]:
        clone('A02-03','activity_without_initial_ambiguity_'+resolution.lower(),scene=facts(fact(child,value,resolution)),replies=[],
            expected=expectations([oreq(child)],outcome='completed' if resolution=='RESOLVED' else 'blocked',location=STUDY,reports=1,
                forbidden=['ASK'],required_report_facts=[rf(child,value,resolution)]),leaf=leaf)
    recipient=obs_args(SV,'PRESENCE','坐着的那位','SINGLE')
    declaration('A02-04',[recipient],['notified','not_found'],'notified')
    absent_female_scene=facts(fact(recipient,None,'NOT_FOUND'),fact(count,2))
    absent_female_scene[SV]['person_attribute_rules']=[{'target_ref':'视野内所有人','attributes':{'gender':'FEMALE'},'basis':'Same public task still declares two women; the selected seated referent is absent.'}]
    clone('A02-04','clarified_recipient_absent',scene=absent_female_scene,
        expected=expectations([areq(target_spec),oreq(recipient)],outcome='blocked',location=STUDY,forbidden=['SAY'],recipient_query=recipient),leaf='not_found')
    declaration('A08-02',[count],['notified','not_found'],'not_found')
    clone('A08-02','expired_history_current_positive',time_slices=[{'at_seconds':60,'scenes_by_view':facts(fact(count,2))}],
        expected=expectations([oreq(count)],location=STUDY,exact=['开饭了'],recipient_query=count,prior_evidence=True,speech_semantics='MEAL_NOTIFICATION'),leaf='notified')
    # Earlier E11 is a real bound-context example, not the unbound A01 fixture.
    bound=make_case('X-BR-E11','ambiguous_bedroom','去卧室',
        [move(BEDROOM),end()],expectations([requirement('MOVE_TO',location_id=BEDROOM)],location=BEDROOM,
            forbidden=['ASK','OBSERVE','SAY','WAIT','FOLLOW','MOVE_RELATIVE']),
        entities={'locations':[{'mention':'卧室','location_id':BEDROOM}],'return_location_id':None,'follow_target_ref':None},
        rules=['D01','D14','D15'],blueprints=['E11'],group='A',contrast='ambiguous_bedroom',changed_factor='public_bedroom_binding')
    bound['metadata'].update(bucket='BRANCH_EXTENSION',extension_kind='branch_completion');bound['extension_reason']='Retain E11 bound-bedroom obligation.'
    extras.append(bound)
    # E04–E06 retain the original return-and-report activity goal with all outcomes.
    selected=obs_args(SV,'ACTIVITY_DESCRIPTION','穿红衣服的孩子','SINGLE')
    dyn=obs_args(SV,'ACTIVITY_DESCRIPTION',slot('who'),'SINGLE')
    missing_end={'op':'end','outcome':'blocked','message':'已按要求返回并报告；未找到指定孩子，无法报告其具体行动。'}
    activity_program=[move(STUDY),observe('o',child),branch(eq('o','AMBIGUOUS','resolution'),
        [ask('who',target_spec,'你指哪个孩子？'),observe('selected',dyn),move(LIVING),report('selected'),
         branch(eq('selected','NOT_FOUND','resolution'),[missing_end],[end()])],
        [move(LIVING),report('o'),branch(eq('o','NOT_FOUND','resolution'),[missing_end],[end()])])]
    for blueprint,resolution,value in [('E04','RESOLVED',[{'target_ref':'孩子','description':'画画'}]),('E05','NOT_FOUND',None),('E06','AMBIGUOUS',None)]:
        req=[oreq(child)];scene=facts(fact(child,value,resolution));replies=[]
        delivered=rf(child,value,resolution);outcome='blocked' if blueprint=='E05' else 'completed'
        if blueprint=='E06':
            selected_value=[{'target_ref':'穿红衣服的孩子','description':'搭积木'}]
            scene=merge_scenes(scene,facts(fact(selected,selected_value)))
            req += [areq(target_spec),oreq(selected)];replies=[reply(target_spec,'穿红衣服的孩子',location=STUDY)]
            delivered=rf(selected,selected_value)
        case=make_case('X-BR-'+blueprint,'return_child_activity','看看书房里的孩子在做什么，回来告诉我',activity_program,
            expectations(req,outcome=outcome,location=LIVING,reports=1,report_location_id=LIVING,required_report_facts=[delivered]),
            scene,replies=replies,entities=entities_with_return(),rules=['D09','D11','D15','D24','D30','D34'],blueprints=[blueprint],group='B',
            changed_factor='child_activity_resolution',
            branch_info={'conditions':[{'id':'resolution','description':'孩子匹配状态','required_evidence':[child]}],
                'leaves':[{'id':leaf,'condition':leaf,'reachable':True} for leaf in ['resolved','not_found','clarified','clarified_missing']],
                'actual_leaf':{'E04':'resolved','E05':'not_found','E06':'clarified'}[blueprint],'condition_values':{}})
        case['metadata'].update(bucket='BRANCH_EXTENSION',extension_kind='branch_completion');case['extension_reason']='Retain original '+blueprint+' return-and-report obligation.'
        extras.append(case)
    # The selected object may disappear/be absent; preserve the mandatory return/report.
    source=deepcopy(extras[-1]);source['test_id']='X-BR-E06-MISSING';source['metadata'].update(case_id=source['test_id'],source_case_id='X-BR-E06',blueprint_ids=[])
    source['hidden_environment']['scenes_by_view']=facts(fact(child,None,'AMBIGUOUS'),fact(selected,None,'NOT_FOUND'))
    source['expected']=expectations([oreq(child),areq(target_spec),oreq(selected)],outcome='blocked',location=LIVING,reports=1,
        report_location_id=LIVING,required_report_facts=[rf(selected,None,'NOT_FOUND')],goal_feasible_in_scenario=False)
    source['branch_info']['actual_leaf']='clarified_missing';source['extension_reason']='Selected child is absent after clarification; retain partial delivery and return.'
    extras.append(source)
    assert len({c['test_id'] for c in extras})==len(extras)
    return extras


def entities_with_return():
    return {'locations':[], 'return_location_id':LIVING, 'follow_target_ref':None}
