"""Independent constraints for the ten preserved public goals (48 B00 cases).

This module does not read reference traces, reference programs, or old expected
outcomes. The ten task contracts below are authored from their public user
instructions. Branches are evaluated from the unmodified hidden world, while
actual event evidence and feedback are checked separately by the shared scorer.
It is deliberately not a general natural-language task evaluator.
"""
from copy import deepcopy
from observation_fixtures import observation_args, read_observation
from protocol import normalize_reply
from testset_evaluation import assess_trace as assess_constraints, fact_phrases, norm

LIVING='living_room_bottom_center'
STUDY='study_top_right'
KITCHEN='kitchen_left_upper'
BEDROOM='bedroom_top_left'
DINING='dining_area_top_center'
LEFT='balcony_left'
BOTTOM='balcony_bottom'
VIEWS={STUDY:'view_study_top_right_overview',KITCHEN:'view_kitchen_overview',
       BEDROOM:'view_bedroom_top_left_overview',DINING:'view_dining_area_overview',
       LEFT:'view_balcony_left_overview',BOTTOM:'view_balcony_bottom_overview'}
KW='view_kitchen_work_area'


def authored_constraints(case,shared):
    """Translate only the fixed ten legacy public contracts to atomic assertions."""
    task=case['task_id'];hidden=case['hidden_environment']
    if task not in {f'task_{i:03d}' for i in range(1,11)}:
        raise ValueError('NOT_A_PRESERVED_PUBLIC_GOAL')
    e={'required_actions':[],'terminal_outcome':'completed','goal_feasible':True,
       'goal_feasible_in_scenario':True,'terminal_location_id':None,'report_count':0,
       'exact_speech':[],'forbidden_skills':['WAIT','MOVE_RELATIVE'],
       'allowed_extra_actions':0,'required_report_facts':[],'speech_locations':[],
       'forbidden_move_destinations':[],'happens_before':[]}
    delivery_locations=[]
    def args(loc,field='people_count',work=False):
        view=KW if work else VIEWS[loc]
        if field=='people_present':
            return {'target':{'ref':'视野内所有人','selection':'ANY_MATCH'},
                    'scope':{'view_id':view},
                    'query':{'question':'当前指定视野内有没有人？','answer_type':'BOOLEAN'}}
        return observation_args(view,field)
    def world(a):return read_observation(hidden,a,0)
    def value(loc,field='people_count',work=False):return world(args(loc,field,work))[1]
    def present(loc):return value(loc,'people_present')
    def observe(loc,field='people_count',work=False):
        a=args(loc,field,work);e['required_actions'].append({'skill':'OBSERVE','args':a});return a
    def speech(text,loc):
        e['exact_speech'].append(text);e['speech_locations'].append({'text':text,'location_id':loc});e['terminal_location_id']=loc
    def delivery(a,loc,before_ask=False):
        resolution,v=world(a)
        e['required_report_facts'].append({'args':deepcopy(a),'resolution':resolution,'value':deepcopy(v)})
        e['report_count']+=1;delivery_locations.append({'args':deepcopy(a),'location':loc,'before_ask':before_ask})
        e['terminal_location_id']=loc
    def ask(spec):
        e['required_actions'].append({'decision':'ASK','reply_spec':deepcopy(spec)})
        scripts=hidden['user_reply_script']
        candidate=next((script for script in scripts if script['reply_spec']==spec),None)
        if candidate is None:raise ValueError('MISSING_INDEPENDENT_USER_REPLY_SCRIPT')
        return normalize_reply(candidate.get('turns',[candidate['text']])[-1],spec,shared)
    # Tasks 1/2/3/4/6/9 ask whether people are present, not how many.
    # Tasks 5 and 8 explicitly need cardinality, so their COUNT obligations stay.
    # This follows the fixed public task contracts, independent of any run IDs.
    if task=='task_001':
        a=observe(BEDROOM,'people_present')
        if present(BEDROOM):speech('请到餐区吃饭',BEDROOM)
        else:delivery(a,LIVING)
    elif task=='task_002':
        search=[KITCHEN,STUDY,LEFT]
        visited=[]
        for index,loc in enumerate(search):
            a=observe(loc,'people_present');visited.append(a)
            if present(loc):
                speech('会议开始了',loc)
                e['forbidden_move_destinations']=search[index+1:]
                break
        else:
            for a in visited:delivery(a,LIVING)
        # All evidence in this task is an ordered finite search, not independent queries.
        e['required_observation_order']=[deepcopy(a) for a in visited]
    elif task=='task_003':
        people=observe(STUDY,'people_present')
        if not present(STUDY):
            delivery(people,LIVING);e['forbidden_move_destinations']=[KITCHEN]
        else:
            cup=observe(STUDY,'cup_visible')
            if value(STUDY,'cup_visible'):
                speech('记得喝水',STUDY);e['forbidden_move_destinations']=[KITCHEN]
            else:
                kitchen_cup=observe(KITCHEN,'cup_visible',True);delivery(kitchen_cup,KITCHEN)
    elif task=='task_004':
        people=observe(DINING,'people_present');tableware=observe(DINING,'tableware_visible')
        e['unordered_actions']=True
        if present(DINING) and value(DINING,'tableware_visible'):
            speech('可以来餐区吃饭了',BEDROOM)
        else:
            delivery(people,LIVING);delivery(tableware,LIVING)
            e['forbidden_move_destinations']=[BEDROOM]
    elif task=='task_005':
        people=observe(STUDY);count=value(STUDY)
        if count==0:
            delivery(people,LIVING)
        else:
            target='书房里唯一的人'
            if count>1:target=ask({'kind':'TARGET_REF'})
            e['required_actions'].append({'skill':'FOLLOW','args':{'target_ref':target,'stop_condition':{'kind':'REACH_LOCATION','location_id':LIVING}}})
            e['follow_start_location']=STUDY
            speech('已经跟随到客厅了',LIVING)
    elif task=='task_006':
        a=observe(KITCHEN,'people_present');b=observe(STUDY,'people_present');k=present(KITCHEN);s=present(STUDY)
        if k>0 and s>0:
            destination=ask({'kind':'LOCATION','allowed_location_ids':[KITCHEN,STUDY]})
            speech('会议开始了',destination)
        elif k>0:speech('会议开始了',KITCHEN)
        elif s>0:speech('会议开始了',STUDY)
        else:delivery(a,LIVING);delivery(b,LIVING)
    elif task=='task_007':
        card=observe(KITCHEN,'notice_text',True);resolution,text=world(card)
        branches={'会议开始':('会议开始了',STUDY),'会议取消':('会议取消了',LIVING),'改在餐区':('请到餐区开会',DINING)}
        if resolution=='RESOLVED' and text in branches:speech(*branches[text])
        else:
            e.update(terminal_outcome='blocked',goal_feasible=False,goal_feasible_in_scenario=False,terminal_location_id=KITCHEN)
    elif task=='task_008':
        a=observe(DINING);b=observe(BOTTOM);d=value(DINING);bal=value(BOTTOM)
        if d>bal:speech('请到客厅集合',DINING)
        elif bal>d:speech('请到客厅集合',BOTTOM)
        elif d>0:
            destination=ask({'kind':'LOCATION','allowed_location_ids':[DINING,BOTTOM]})
            speech('请到客厅集合',destination)
        else:delivery(a,LIVING);delivery(b,LIVING)
    elif task=='task_009':
        sign=observe(STUDY,'quiet_sign_visible')
        e['unordered_actions']=True;e['allowed_extra_observations']=True
        if value(STUDY,'quiet_sign_visible'):
            e['terminal_location_id']=LIVING;e['forbidden_move_destinations']=[KITCHEN]
            e['forbidden_skills'].append('SAY')
        else:
            observe(STUDY,'people_present')
            speech('会议开始了',STUDY if present(STUDY) else KITCHEN)
    elif task=='task_010':
        study=observe(STUDY,'visible_items');delivery(study,STUDY,True)
        answer=ask({'kind':'CONTINUE_OR_STOP'})
        if answer=='CONTINUE':
            kitchen=observe(KITCHEN,'visible_items',True);delivery(kitchen,KITCHEN)
        else:e['forbidden_move_destinations']=[KITCHEN]
    if not any(p.get('skill')=='FOLLOW' for p in e['required_actions']):e['forbidden_skills'].append('FOLLOW')
    if not any(p.get('decision')=='ASK' for p in e['required_actions']):e['forbidden_skills'].append('ASK')
    # Each exact utterance in these ten public goals is the dependent branch
    # delivery. Its evidence/clarification/follow completion must already exist.
    # Only active obligations are listed, so priority short-circuits stay legal.
    for text in e['exact_speech']:
        for prerequisite in e['required_actions']:
            e['happens_before'].append({'before':deepcopy(prerequisite),
                'after':{'skill':'SAY','args':{'text':text}}})
    # Several facts can share one utterance; distinct delivery stages cannot.
    e['report_count']=len({(item['location'],item['before_ask']) for item in delivery_locations})
    e['legacy_delivery_locations']=delivery_locations
    return e


def assess_trace(trace,case,shared):
    adapted=deepcopy(case)
    try:adapted['expected']=authored_constraints(case,shared)
    except ValueError as exc:
        return {'policy_correct':None,'goal_completed':None,'goal_feasible':None,
                'review_status':'PENDING_HUMAN_REVIEW','violations':[],
                'assertion_evidence':[],'metrics':{},'pending_review':[{'reason':str(exc)}]}
    result=assess_constraints(trace,adapted,shared)
    extra=[];evidence=result.setdefault('assertion_evidence',[])
    def check(name,passed,indices,detail=None):
        evidence.append({'assertion':name,'passed':bool(passed),'event_indices':indices,'detail':detail})
        if not passed:extra.append(name)
    state=deepcopy(case['initial_robot_state'])
    observed=[];spoken=[];asks=[]
    for i,item in enumerate(trace):
        d=item['decision'];feedback=item.get('feedback')
        if d['decision']=='ASK':asks.append(i)
        if d.get('skill')=='OBSERVE' and feedback and feedback.get('status')=='SUCCESS':
            observed.append({'index':i,'args':d['args'],'data':feedback['data']})
        if d.get('skill')=='SAY' and feedback and feedback.get('status')=='SUCCESS':spoken.append({'index':i,'location':state['current_location_id'],'text':d['args']['text']})
        if d.get('skill')=='FOLLOW' and adapted['expected'].get('follow_start_location'):
            check('legacy_follow_starts_at_observed_person',state['current_location_id']==adapted['expected']['follow_start_location'],[i])
        if feedback and 'robot_state' in feedback:state=deepcopy(feedback['robot_state'])
    for obligation in adapted['expected']['legacy_delivery_locations']:
        from semantic_scoring import project_observation
        sources=[p for o in observed for p in [project_observation(o,obligation['args'],shared)] if p is not None]
        if not sources:continue # The common scorer already reports missing evidence.
        source=sources[0];phrases=fact_phrases(source['data'],shared)
        matching=[s for s in spoken if s['index']>source['index'] and any(p in norm(s['text']) for p in phrases)]
        if matching:
            check('legacy_delivery_location',any(s['location']==obligation['location'] for s in matching),[s['index'] for s in matching],obligation)
            if obligation['before_ask']:
                check('legacy_delivery_before_clarification',bool(asks) and any(s['index']<asks[0] for s in matching),[s['index'] for s in matching]+asks,obligation)
        # Unknown faithful prose keeps the common scorer's explicit pending review.
    result['evaluation_scope']='INDEPENDENT_TEN_LEGACY_PUBLIC_GOAL_CONSTRAINTS'
    result['violations']=sorted(set(result['violations']+extra))
    if extra:
        result.update(policy_correct=False,goal_completed=False,review_status='FAIL')
        result['metrics']['constraint_preservation_error_count']=result['metrics'].get('constraint_preservation_error_count',0)+len(extra)
    return result
