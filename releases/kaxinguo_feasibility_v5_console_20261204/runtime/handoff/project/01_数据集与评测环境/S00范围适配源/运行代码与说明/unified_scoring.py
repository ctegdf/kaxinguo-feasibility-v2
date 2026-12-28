"""Deterministic task constraints plus explicit bounded text review.

The scorer is separate from the world executor. Unknown faithful prose remains
reviewable; FINISH text never supplies a successful SAY event.
"""
from copy import deepcopy
from collections import Counter
import re
from unified_observe import (compile_query, realized_request, _coverage_domain, _features, _region,
                             _required_coverage, _scoped_request, normalize, REGION_CHILDREN)


def binding_features(binding):
    """Intersect request and question qualifiers; neither erases the other."""
    features = _features(binding['ref'])
    question = _features(binding.get('question_ref', binding['ref']))
    return {key: question[key] if question[key] is not None else value
            for key, value in features.items()}


def effective_regions(ir):
    regions = {r for r in [ir.get('region'), *[binding_features(b)['region']
               for b in ir.get('bindings', [])]] if r}
    # TABLETOP plus TABLETOP_LEFT is exactly TABLETOP_LEFT. Preserve unrelated
    # or conflicting regions rather than pretending every named scope agrees.
    regions = {r for r in regions if not any(r != child and child in
               (REGION_CHILDREN.get(r) or ()) for child in regions)}
    if ir['operation'] == 'region_count_compare':
        # The ordered two sides already define the comparison domain. A parent
        # tabletop scope adds no restriction; a floor scope still differs.
        sides = set(ir.get('comparison_regions', []))
        regions -= sides
        if sides <= REGION_CHILDREN.get('TABLETOP', set()):regions.discard('TABLETOP')
    return sorted(regions)


def clean(text):
    text=normalize(text)
    for a,b in [('正在',''),('现在',''),('当前',''),('这里','此处'),('红色的','红色'),
                ('没有在下雨','没有下雨'),('并未下雨','没有下雨'),('未下雨','没有下雨'),
                ('正在降雨','下雨'),('没有降雨','没有下雨'),('正在下雨','下雨'),
                ('通知牌','通知卡'),('穿着','穿'),('杯子和碗','杯子、碗')]:text=text.replace(a,b)
    return re.sub(r'[\s。！!，,；;：:？?、]','',text)


def signature(args,shared,compare_view=True):
    ir=compile_query(args,shared)
    fields=('operation','property','predicate','relation','negated','threshold','comparison','comparison_regions','direction')
    sig={k:ir.get(k) for k in fields}
    sig['view_id']=args['scope']['view_id'] if compare_view else None
    sig['regions']=effective_regions(ir)
    if ir['operation']=='region_count_compare':
        reference=ir.get('bindings',[{'ref':'盘子'}])[0]['ref']
        sig['entities']=[{k:v for k,v in _features(reference).items() if k!='region'}]
    else:
        sig['entities']=[{k:v for k,v in binding_features(b).items() if k!='region'}
                         for b in ir.get('bindings',[])]
    if ir['operation']=='logic':
        sig['operator']=ir['operator']
        sig['children']=[signature(child,shared,compare_view) for child in ir['children']]
    if ir['operation']=='parallel_projection':
        sig['children']=[signature(child,shared,compare_view) for child in ir['children']]
    return sig


def observation_requirement(requirement, shared, default_view=None):
    caps = shared['Observation_Capabilities']
    view = requirement.get('view_id') or shared.get('Default_Observation_Views', {}).get(
        requirement.get('location_id')) or default_view
    location = requirement.get('location_id') or caps[view]['location_id']
    wanted = {'query': {'question': requirement['question'], 'answer_type': requirement['answer_type']}}
    if requirement.get('subjects'):
        wanted['subjects'] = requirement['subjects']
    requested = requirement.get('coverage_region', _region(requirement.get('region_ref') or ''))
    if 'coverage_region' not in requirement and requested is None:
        requested, _, _ = _required_coverage(wanted, shared, location, None)
        if requested is None and requirement.get('view_id'):
            requested = _coverage_domain(view, caps[view])
    return location, requested, _scoped_request(wanted, view, requested)


def observation_satisfies(data,args,requirement,shared):
    scope_free = 'scope' not in args
    if scope_free:
        coverage = data.get('coverage', {})
        if coverage.get('status') != 'COMPLETE':return False
        try:
            location, region, wanted = observation_requirement(requirement, shared, coverage['view_id'])
            if location != data['location_id'] or region != coverage['region_ref']:return False
            proposed_region, _, _ = _required_coverage(args, shared, location, None)
            if proposed_region != region:return False
            args = realized_request(args, data)
        except (ValueError, KeyError):return False
    else:
        if data['scope']['view_id']!=requirement['view_id']:return False
        wanted={'scope':{'view_id':requirement['view_id']},'query':{'question':requirement['question'],
                'answer_type':requirement['answer_type']}}
    if requirement.get('region_ref'):wanted['scope']['region_ref']=requirement['region_ref']
    try: actual_sig=signature(args,shared,not scope_free);want_sig=signature(wanted,shared,not scope_free)
    except ValueError:return False
    if data['answer_status']!=requirement['answer_status']:return False
    if data['sampled_at_seconds']<requirement.get('sampled_at_seconds',0):return False
    if actual_sig['operation']=='parallel_projection':
        ir=compile_query(args,shared)
        for child in ir['children']:
            feature=binding_features(compile_query(child,shared)['bindings'][0])
            rows=[row for row in data['answer']['value'] if isinstance(row,dict) and
                  all(value is None or _features(row.get('target_ref',''))[key]==value
                      for key,value in feature.items())]
            if not rows:continue
            projected=deepcopy(data);projected['scope']=deepcopy(child['scope'])
            projected['query']=deepcopy(child['query']);projected['subjects']=deepcopy(child.get('subjects',[]))
            projected['answer']['value']=rows
            if scope_free:
                projected.pop('scope')
                child.pop('scope')
            if observation_satisfies(projected,child,requirement,shared):return True
        return False
    if actual_sig==want_sig and data['answer']['value']==requirement['value']:
        return type(data['answer']['value']) is type(requirement['value'])
    if (actual_sig['operation']=='project' and actual_sig.get('property')=='activity'
            and want_sig['operation']=='predicate' and want_sig.get('property')=='activity'
            and actual_sig['view_id']==want_sig['view_id']
            and actual_sig['regions']==want_sig['regions']
            and actual_sig['entities']==want_sig['entities']
            and data['sampled_at_seconds']==requirement.get('sampled_at_seconds',0)
            and data['answer_status']=='ANSWERED'):
        value=data['answer']['value']
        rows=value if isinstance(value,list) else [{'target_ref':args['subjects'][0]['ref'] if args.get('subjects') else '',
                                                     'description':value}]
        expected=_features(requirement['question'])
        matches=[row for row in rows if isinstance(row,dict) and
                 all(expected[k] is None or _features(row.get('target_ref',''))[k]==expected[k]
                     for k in ('category','color','age','gender','identity','posture'))]
        if len(matches)==1:
            actual=matches[0].get('description',matches[0].get('state'))
            # Only bounded complete visible-activity labels are decidable.
            # Unrecognized prose is not evidence that a predicate is false.
            known={'看书','画画','搭积木','玩积木','喝水','吃食物','整理书桌','整理桌面','站立','躺卧','摆弄杯子'}
            if actual not in known or want_sig['predicate'] not in known:return False
            truth=actual.replace('整理桌面','整理书桌')==want_sig['predicate'].replace('整理桌面','整理书桌')
            if want_sig['negated']:truth=not truth
            return truth is requirement['value']
    # The same object set's exact count is sufficient evidence of existence
    # or a requested count threshold. The inverse implication is forbidden.
    if actual_sig['operation']=='count' and want_sig['operation'] in {'exists','threshold'}:
        if any(actual_sig[k]!=want_sig[k] for k in ('view_id','regions','entities')):return False
        n=data['answer']['value']
        if type(n) is not int:return False
        if want_sig['operation']=='exists':v=n>0
        else:
            t=want_sig['threshold'];op=want_sig['comparison']
            v={'GE':n>=t,'GT':n>t,'LE':n<=t,'LT':n<t,'EQ':n==t}[op]
        if want_sig['negated']:v=not v
        return v is requirement['value']
    if actual_sig['operation']=='region_count_compare' and want_sig['operation']=='region_count_compare':
        if any(actual_sig[k]!=want_sig[k] for k in ('view_id','regions','entities','comparison_regions','comparison')):
            return False
        return data['answer']['value'] is requirement['value']
    return False


def supporting_observations(observations,requirement,shared):
    """Prove a task proposition from completed facts, retaining scope and time.

    A true conjunction needs every operand; a false conjunction needs one
    false operand. Missing evidence is never a false fact. Separate observations
    can be combined only at the same sampling time in this snapshot model.
    """
    direct=[i for i,x in observations if observation_satisfies(
        x['feedback']['data'],x['decision']['args'],requirement,shared)]
    if direct:return [min(direct)]
    if not observations:return []
    try:
        if 'view_id' in requirement and 'location_id' not in requirement:
            request={'scope':{'view_id':requirement['view_id']},'query':{
                'question':requirement['question'],'answer_type':requirement['answer_type']}}
            if requirement.get('region_ref'):request['scope']['region_ref']=requirement['region_ref']
        else:
            _, _, request=observation_requirement(requirement,shared)
        ir=compile_query(request,shared)
    except (ValueError, KeyError):return []
    if ir['operation']!='logic' or type(requirement['value']) is not bool:return []
    desired=requirement['value']
    need_all=(ir['operator']=='AND' and desired) or (ir['operator']=='OR' and not desired)
    times=sorted({x['feedback']['data']['sampled_at_seconds'] for _,x in observations})
    for sampled in times:
        snapshot=[(i,x) for i,x in observations if x['feedback']['data']['sampled_at_seconds']==sampled]
        groups=[]
        for child in ir['children']:
            req={**requirement,'question':child['query']['question'],'value':desired,
                 'view_id':child['scope']['view_id']}
            groups.append(supporting_observations(snapshot,req,shared))
        if (all(groups) if need_all else any(groups)):
            return sorted({i for group in groups for i in group}) if need_all else next(g for g in groups if g)
    return []


def assess_trace(trace,case,shared):
    assertions=case['assertions'];violations=[];reviews=[];checks=[]
    def check(name,ok,indices=None,detail=None):
        record={'assertion':name,'passed':bool(ok),'event_indices':indices or [],'detail':detail}
        checks.append(record)
        if not ok:violations.append(record)
    decisions=[x['decision'] for x in trace]
    successful=[(i,x) for i,x in enumerate(trace) if x['feedback'].get('status')=='SUCCESS']
    completed=[(i,x['decision']) for i,x in successful]
    observations=[(i,x) for i,x in successful if x['decision'].get('skill')=='OBSERVE']
    speech=[(i,x) for i,x in successful if x['decision'].get('skill')=='SAY']
    check('terminal',bool(decisions) and decisions[-1].get('decision')=='FINISH' and decisions[-1].get('outcome')==assertions['outcome'],[len(trace)-1])
    check('final_location',bool(trace) and trace[-1]['feedback']['robot_state']['current_location_id']==assertions['final_location_id'])
    if assertions.get('minimum_observations') is not None:
        check('minimum_observations',len(observations)>=assertions['minimum_observations'],
              [index for index,_ in observations])
    for skill in assertions.get('forbidden_skills',[]):
        check('forbidden_'+skill,not any(d.get('skill',d['decision'])==skill for d in decisions))
    if assertions.get('require_say'):
        check('actual_say',bool(speech))
        expected_deliveries=len(assertions.get('speech_requirements',[]))
        if expected_deliveries:check('requested_delivery_count',len(speech)==expected_deliveries)
    # Navigation/wait/follow/rotation obligations are distinct from choice of
    # observation strategy. Do not require one reference's exact OBSERVE list.
    required=Counter(x for x in assertions.get('required_skills',[]) if x not in {'OBSERVE','SAY','FINISH'})
    actual=Counter(d.get('skill',d['decision']) for _,d in completed)
    for skill,count in required.items():check('required_'+skill,actual[skill]>=count)
    if assertions.get('ordered_skills'):
        needed=[s for s in assertions['ordered_skills'] if s not in {'OBSERVE'}]
        got=[d.get('skill',d['decision']) for _,d in completed if d.get('skill')!='OBSERVE']
        check('task_action_order',got==needed)
    matches=[]
    for requirement in assertions.get('task_required_observations',assertions.get('required_observations',[])):
        hits=supporting_observations(observations,requirement,shared)
        check('required_observation',bool(hits),hits,requirement)
        matches.extend(hits)
    for index,x in speech:
        requirements=assertions.get('speech_requirements',[])
        places={r['location_id'] for r in requirements if r.get('location_id')}
        if places:check('delivery_location',x['feedback']['robot_state']['current_location_id'] in places,[index])
        if matches:check('delivery_after_evidence',all(i<index for i in matches),[index,*matches])
    # Exact quoted task text is strict. Nonliteral descriptions have bounded
    # lexical equivalence; unsupported reformulations are explicitly reviewed.
    actual_texts=[x['feedback']['data']['spoken_text'] for _,x in speech]
    reqs=assertions.get('speech_requirements',[])
    literal=[r['text'] for r in reqs if r.get('literal') or r.get('kind')=='LITERAL']
    for text in literal:check('literal_speech',text in actual_texts)
    from unified_text import assess_delivery
    delivery=assess_delivery(trace,case,shared)
    for error in delivery['violations']:
        check(error['reason'],False,error.get('event_indices'),error.get('detail'))
    reviews.extend(delivery['reviews'])
    # Preserve wait intervals and parameters independently from whether a
    # reference uses separate observations or one sufficient local question.
    params=deepcopy(assertions.get('action_constraints',[]))
    if not params:
        task=case.get('instruction','')
        for motion,pattern in [('ROTATE_CW',r'顺时针转([0-9]+)度'),('ROTATE_CCW',r'逆时针转([0-9]+)度')]:
            found=re.search(pattern,task)
            if found:params.append({'skill':'MOVE_RELATIVE','args':{'motion':motion,'angle_deg':int(found[1])}})
        follow=re.search(r'跟随([^；;，,]+?)([0-9]+)秒',task)
        if follow:params.append({'skill':'FOLLOW','args':{'target_ref':follow[1],'stop_condition':{'kind':'DURATION','duration_seconds':int(follow[2])}}})
    task=case.get('instruction','')
    if assertions['outcome']=='completed':
        for interval,seconds in [('一分钟',60),('十秒',10)]:
            if re.search(r'(?:等|过|等待)'+interval+'|'+interval+'后',task):
                params.append({'skill':'WAIT','args':{'duration_seconds':seconds}})
    for req in params:
        hits=[i for i,d in completed if d.get('skill')==req['skill'] and all(d.get('args',{}).get(k)==v for k,v in req.get('args',{}).items())]
        check('action_parameters',bool(hits),hits,req)
    status='FAIL' if violations else 'PENDING_TEXT_REVIEW' if reviews else 'PASS'
    return {'review_status':status,'deterministic_passed':not violations,
        'goal_completed':status=='PASS' and assertions['outcome']=='completed',
        'correct_blocked':status=='PASS' and assertions['outcome']=='blocked',
        'violations':violations,'text_reviews':reviews,'checks':checks,
        'first_proven_error_event':min((i for v in violations for i in v['event_indices'] if i>=0),default=None),
        'real_model_score':False}
