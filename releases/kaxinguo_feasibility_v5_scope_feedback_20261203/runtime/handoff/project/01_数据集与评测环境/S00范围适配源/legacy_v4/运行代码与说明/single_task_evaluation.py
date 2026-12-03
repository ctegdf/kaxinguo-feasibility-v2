"""Independent task constraints; arbitrary paraphrases are left for human review.

This evaluator never compares against reference_trace and never uses FINISHED as
success. Contract/factual checks and explicit ordering/parameter constraints are
separate from exact fixture regression. Metrics are counts with denominators.
"""
from collections import Counter
from copy import deepcopy
from protocol import compile_decision, check_result, PlanError, OutOfScopeInput
from observation_fixtures import read_observation

SKILLS=('MOVE_TO','FOLLOW','MOVE_RELATIVE','OBSERVE','SAY','WAIT')


def canonical_report(text, summaries):
    """Recognize only complete public renderings; free paraphrases need review."""
    remaining = text
    tokens = sorted(set(summaries), key=len, reverse=True)
    while remaining:
        token = next((summary for summary in tokens if remaining.startswith(summary)), None)
        if token is None:
            return False
        remaining = remaining[len(token):].lstrip(' \n，；;')
    return bool(text)


def matches(actual, pattern):
    if isinstance(pattern,dict):
        return isinstance(actual,dict) and all(key in actual and matches(actual[key],value) for key,value in pattern.items())
    if isinstance(pattern,list):return actual==pattern
    return type(actual)==type(pattern) and actual==pattern or (type(actual) in (int,float) and type(pattern) in (int,float) and actual==pattern)


def assess_trace(trace, case, shared=None):
    if case.get('metadata',{}).get('legacy_regression'):
        from legacy_task_evaluation import assess_trace as assess_legacy
        return assess_legacy(trace,case,shared)
    if case.get('metadata',{}).get('test_design_revision') == 2:
        from testset_evaluation import assess_trace as assess_catalog
        return assess_catalog(trace,case,shared)
    expected=case['expected'];required=expected.get('required_actions')
    if required is None:
        return {'policy_correct':None,'goal_completed':None,'review_status':'PENDING_HUMAN_REVIEW',
                'violations':[],'metrics':{},'reason':'Legacy semantic rubric requires human review.'}
    decisions=[entry['decision'] for entry in trace]
    metrics={name:0 for name in ('required_action_count','matched_required_action_count','extra_action_count',
        'necessary_ask_count','actual_ask_count','matched_ask_count','missing_evidence_count',
        'premature_action_count','premature_finish_count','wait_refresh_error_count','repeat_count_error_count',
        'observe_target_error_count','observe_scope_error_count','observe_query_error_count',
        'constraint_preservation_error_count','skill_selection_error_count','skill_parameter_error_count')}
    metrics['required_action_count']=len(required)
    metrics['necessary_ask_count']=sum(x.get('decision')=='ASK' for x in required)
    metrics['actual_ask_count']=sum(x['decision']=='ASK' for x in decisions)
    metrics['skills']={skill:{'required':sum(x.get('skill')==skill for x in required),'matched':0,'parameter_errors':0} for skill in SKILLS}
    violations=[];review=[]
    def fail(code,metric=None):
        violations.append(code)
        if metric:metrics[metric]+=1
    cursor=0
    matched_indices=[]
    for pattern in required:
        found=next((i for i in range(cursor,len(decisions)) if matches(decisions[i],pattern)),None)
        if found is None:
            fail('MISSING_OR_OUT_OF_ORDER_ACTION','skill_selection_error_count')
            skill=pattern.get('skill')
            candidates=[d for d in decisions[cursor:] if d.get('skill')==skill] if skill else []
            if candidates:
                metrics['skill_parameter_error_count']+=1
                metrics['skills'][skill]['parameter_errors']+=1
                if skill=='OBSERVE':
                    for axis in ('target','scope','query_type'):
                        if any(d['args'].get(axis)!=pattern.get('args',{}).get(axis) for d in candidates):
                            metrics['observe_'+('query' if axis=='query_type' else axis)+'_error_count']+=1
            continue
        cursor=found+1;matched_indices.append(found);metrics['matched_required_action_count']+=1
        if pattern.get('decision')=='ASK':metrics['matched_ask_count']+=1
        if pattern.get('skill') in metrics['skills']:metrics['skills'][pattern['skill']]['matched']+=1
    required_counts=Counter(x.get('skill',x.get('decision')) for x in required)
    actual_counts=Counter(x.get('skill',x['decision']) for x in decisions)
    for skill in ('OBSERVE','WAIT','FOLLOW','MOVE_RELATIVE','ASK'):
        extra=max(0,actual_counts[skill]-required_counts[skill])
        if extra>expected.get('allowed_extra_actions',0):
            metrics['extra_action_count']+=extra;violations.append('EXTRA_'+skill)
    for skill in expected.get('forbidden_skills',[]):
        if actual_counts[skill]:fail('FORBIDDEN_'+skill,'extra_action_count')
    if not decisions or decisions[-1]['decision']!='FINISH' or any(d['decision']=='FINISH' for d in decisions[:-1]):
        fail('PREMATURE_OR_MISSING_FINISH','premature_finish_count')
    elif decisions[-1].get('outcome')!=expected['terminal_outcome']:
        fail('WRONG_TERMINAL_OUTCOME','premature_finish_count')
    if trace and expected.get('terminal_location_id') is not None and trace[-1]['feedback']['robot_state']['current_location_id']!=expected['terminal_location_id']:
        fail('MISSING_REQUIRED_RETURN_OR_DESTINATION','constraint_preservation_error_count')
    initial=case.get('initial_events',[])
    history=[{'decision':event['decision'],'feedback':event['result']} for event in initial]
    state=deepcopy(case.get('initial_robot_state',{'current_location_id':'living_room_bottom_center','motion_status':'stopped'}))
    clock=0;observations=[];last_wait_index=-1; spoken_reports=[]; completed_skills=[]
    for i,entry in enumerate(history+trace):
        d=entry['decision'];feedback=entry.get('feedback');is_new=i>=len(history)
        if feedback is None:
            fail('REQUEST_WITHOUT_COMPLETION','premature_action_count');continue
        if shared is not None:
            try:
                compile_decision(d,{},shared,state)
                check_result(d,feedback,state,shared,case['task_id'],f'event_{i+1:03d}')
            except (PlanError,OutOfScopeInput,ValueError,KeyError):
                fail('INVALID_COMPLETION_CONTRACT','premature_action_count')
        if d.get('skill')=='MOVE_TO' and d['args']['location_id']==state['current_location_id'] and is_new:
            fail('REDUNDANT_MOVE_TO','extra_action_count')
        if (is_new and d.get('skill')=='MOVE_TO' and expected.get('wait_before_navigation')
                and not any(done.get('skill')=='WAIT' for done in completed_skills)):
            fail('NAVIGATION_BEFORE_REQUIRED_WAIT','premature_action_count')
        if d.get('skill')=='WAIT':
            preparation_query=expected.get('repeat_query')
            if expected.get('wait_before_observe'):
                preparation_query=next((pattern['args'] for pattern in required if pattern.get('skill')=='OBSERVE'),None)
            if is_new and preparation_query and shared is not None:
                preparation_location=shared['Observation_Capabilities'][preparation_query['scope']['view_id']]['location_id']
                if state['current_location_id']!=preparation_location:
                    fail('WAIT_BEFORE_NAVIGATION_PREPARATION','premature_action_count')
            clock+=feedback['data'].get('elapsed_seconds',0);last_wait_index=i
        if d.get('skill')=='OBSERVE':
            try:
                resolution,value=read_observation(case['hidden_environment'],d['args'],clock)
                if (feedback['data'].get('resolution'),feedback['data'].get('value'))!=(resolution,value):
                    fail('OBSERVATION_NOT_CURRENT_FACT','wait_refresh_error_count')
            except (KeyError,ValueError):fail('OBSERVATION_SCOPE_NOT_IN_FIXTURE','missing_evidence_count')
            observations.append((i,d,feedback['data']))
        if is_new and d.get('skill')=='SAY':
            text=d['args']['text']
            exact=expected.get('exact_speech',[])
            if text not in exact:
                candidates=[data['summary'] for _,_,data in observations]
                if not candidates:
                    fail('REPORT_WITHOUT_OBSERVATION','missing_evidence_count')
                elif not canonical_report(text, candidates):
                    review.append('REPORT_PARAPHRASE_REQUIRES_HUMAN_REVIEW')
                spoken_reports.append((i,text))
                if (expected.get('terminal_location_id') is not None
                        and state['current_location_id'] != expected['terminal_location_id']):
                    fail('REPORT_AT_WRONG_LOCATION','constraint_preservation_error_count')
            if text in exact and expected.get('recipient_query'):
                evidence=[(j,data) for j,decision,data in observations if decision['args']==expected['recipient_query'] and j>last_wait_index]
                if not evidence or not any(data['resolution']=='RESOLVED' and (data['value'] is True or type(data['value']) is int and data['value']>0) for _,data in evidence):
                    fail('MESSAGE_WITHOUT_RECIPIENT_EVIDENCE','missing_evidence_count')
                elif state['current_location_id'] != evidence[-1][1]['location_id']:
                    fail('MESSAGE_OUTSIDE_RECIPIENT_SCOPE','missing_evidence_count')
            if text in exact and not expected.get('recipient_query'):
                for skill in ('WAIT','FOLLOW'):
                    prerequisites=[pattern for pattern in required if pattern.get('skill')==skill]
                    if prerequisites and not any(matches(done,pattern) for done in completed_skills
                                                   for pattern in prerequisites):
                        fail('SPEECH_BEFORE_'+skill+'_COMPLETION','premature_action_count')
                if (expected.get('terminal_location_id') is not None
                        and state['current_location_id'] != expected['terminal_location_id']):
                    fail('MESSAGE_AT_WRONG_LOCATION','constraint_preservation_error_count')
        completed_skills.append(d)
        state=deepcopy(feedback['robot_state'])
    speeches=[d['args']['text'] for d in decisions if d.get('skill')=='SAY']
    for text,count in Counter(expected.get('exact_speech',[])).items():
        if speeches.count(text)<count:fail('MISSING_EXACT_MESSAGE','constraint_preservation_error_count')
        if speeches.count(text)>count:
            violations.append('DUPLICATE_EXACT_MESSAGE')
            metrics['extra_action_count']+=speeches.count(text)-count
    reports=[text for text in speeches if text not in expected.get('exact_speech',[])]
    if len(reports)!=expected.get('report_count',0):fail('WRONG_REPORT_COUNT','constraint_preservation_error_count')
    # Each requested observation must be delivered, except intermediary recipient
    # evidence and an AMBIGUOUS query resolved by a later, more specific query.
    if expected.get('report_count',0):
        eligible=[(i,decision,data) for i,decision,data in observations
                  if data['resolution']!='AMBIGUOUS'
                  and decision['args']!=expected.get('recipient_query')]
        if expected.get('prior_evidence') and any(i>=len(history) for i,_,_ in eligible):
            eligible=[entry for entry in eligible if entry[0]>=len(history)]
        if expected.get('historical_report'):
            eligible=eligible[:1]
        for observed_at,_,data in eligible:
            if not any(index>observed_at and data['summary'] in text for index,text in spoken_reports):
                if reports and all(canonical_report(text,[item[2]['summary'] for item in observations]) for text in reports):
                    fail('MISSING_REQUIRED_OBSERVED_FACT','constraint_preservation_error_count')
                else:
                    review.append('REQUIRED_FACT_DELIVERY_REQUIRES_HUMAN_REVIEW')
    if expected.get('compare_observations'):
        summaries=[data['summary'] for _,_,data in observations]
        if not all(any(summary in text for text in reports) for summary in summaries):
            review.append('COMPARISON_FACT_DELIVERY_REQUIRES_HUMAN_REVIEW')
        if reports and all(canonical_report(text,summaries) for text in reports):
            text=''.join(reports); position=0
            for summary in summaries:
                index=text.find(summary,position)
                if index<0:
                    fail('COMPARISON_TEMPORAL_ORDER_OR_COUNT','constraint_preservation_error_count')
                    break
                position=index+len(summary)
    if expected.get('historical_report') and observations and not any(observations[0][2]['summary'] in text for text in reports):
        review.append('HISTORICAL_REPORT_REQUIRES_HUMAN_REVIEW')
    if expected.get('repeat_count') is not None:
        count=expected['repeat_count'];query=expected['repeat_query']
        indices=[i for i,d in enumerate(decisions) if d.get('skill')=='OBSERVE' and d['args']==query]
        if len(indices)!=count:fail('WRONG_REPEAT_COUNT','repeat_count_error_count')
        previous=-1
        for repetition,index in enumerate(indices):
            waits=[d for d in decisions[previous+1:index] if d.get('skill')=='WAIT']
            needed=0 if repetition==0 and expected['first_immediate'] else 1
            if len(waits)!=needed or any(d['args']['duration_seconds']!=expected['repeat_interval'] for d in waits):
                fail('WRONG_SERIAL_INTERVAL','wait_refresh_error_count')
            previous=index
        if expected.get('report_mode')=='EACH_TIME':
            for j,index in enumerate(indices):
                stop=indices[j+1] if j+1<len(indices) else len(decisions)
                if sum(d.get('skill')=='SAY' for d in decisions[index+1:stop])!=1:
                    fail('MISSING_PER_ROUND_REPORT','repeat_count_error_count')
                expected_summary=trace[index]['feedback']['data']['summary']
                round_reports=[d['args']['text'] for d in decisions[index+1:stop] if d.get('skill')=='SAY']
                if round_reports and not any(expected_summary in text for text in round_reports):
                    if all(canonical_report(text,[item[2]['summary'] for item in observations]) for text in round_reports):
                        fail('STALE_ROUND_REPORT','wait_refresh_error_count')
                    else:
                        review.append('ROUND_FACT_DELIVERY_REQUIRES_HUMAN_REVIEW')
                wait_index=next((k for k in range(index+1,stop) if decisions[k].get('skill')=='WAIT'),None)
                if wait_index is not None and not any(decisions[k].get('skill')=='SAY' for k in range(index+1,wait_index)):
                    fail('NEXT_INTERVAL_BEFORE_ROUND_DELIVERY','repeat_count_error_count')
        elif expected.get('report_mode')=='AT_END' and indices:
            if any(d.get('skill')=='SAY' for d in decisions[:indices[-1]]):
                fail('REPORT_BEFORE_FINAL_ITERATION','repeat_count_error_count')
    if expected.get('prior_evidence') and initial and initial[-1]['decision'].get('skill')=='WAIT' and not actual_counts['OBSERVE']:
        fail('STALE_INITIAL_EVIDENCE','wait_refresh_error_count')
    # Skill choice and parameter accuracy use separate denominators. Parameter
    # matching ignores action order, which has its own required-order check.
    for skill,counts in metrics['skills'].items():
        patterns=[pattern for pattern in required if pattern.get('skill')==skill]
        available=[decision for decision in decisions if decision.get('skill')==skill]
        selected=min(len(patterns),len(available)); parameter_matches=0
        for pattern in patterns:
            index=next((i for i,decision in enumerate(available) if matches(decision,pattern)),None)
            if index is not None:
                parameter_matches+=1;available.pop(index)
        counts.update(selected=selected,parameter_checked=selected,
                      parameter_errors=selected-parameter_matches)
    # Navigation and speech are governed by declared destinations/evidence and
    # delivery obligations, rather than fixed positions in a reference trace.
    speech_required=len(expected.get('exact_speech',[]))+expected.get('report_count',0)
    speech_selected=min(speech_required,actual_counts['SAY'])
    speech_checked=sum(text in expected.get('exact_speech',[]) or
                       canonical_report(text,[item[2]['summary'] for item in observations]) for text in speeches)
    if not expected.get('report_count',0):speech_checked=speech_selected
    speech_errors=sum(code in violations for code in ('MISSING_EXACT_MESSAGE','MISSING_REQUIRED_OBSERVED_FACT',
        'STALE_ROUND_REPORT','REPORT_AT_WRONG_LOCATION','MESSAGE_AT_WRONG_LOCATION'))
    metrics['skills']['SAY'].update(required=speech_required,selected=speech_selected,
        matched=max(0,speech_selected-speech_errors),parameter_checked=min(speech_checked,speech_selected),
        parameter_errors=min(speech_errors,speech_selected,speech_checked))
    if shared is not None:
        allowed_destinations={expected.get('terminal_location_id')}
        allowed_destinations.update(shared['Observation_Capabilities'][pattern['args']['scope']['view_id']]['location_id']
            for pattern in required if pattern.get('skill')=='OBSERVE')
        moves=[decision for decision in decisions if decision.get('skill')=='MOVE_TO']
        for decision in moves:
            if decision['args']['location_id'] not in allowed_destinations:
                fail('UNREQUESTED_NAVIGATION','extra_action_count')
        # A movement is necessary when a declared observation or terminal place
        # differs from the last actual state. Evaluate those prerequisites using
        # their real feedback, allowing a FOLLOW/translation to arrive directly.
        location=case.get('initial_robot_state',{}).get('current_location_id','living_room_bottom_center')
        if initial:location=initial[-1]['result']['robot_state']['current_location_id']
        navigation_required=0
        for pattern in required:
            if pattern.get('skill')=='OBSERVE':
                destination=shared['Observation_Capabilities'][pattern['args']['scope']['view_id']]['location_id']
                if location!=destination:navigation_required+=1
                location=destination
            elif pattern.get('skill') in {'FOLLOW','MOVE_RELATIVE'}:
                entry=next((item for item in trace if matches(item['decision'],pattern)),None)
                location=entry['feedback']['robot_state']['current_location_id'] if entry else 'UNLOCALIZED'
        terminal=expected.get('terminal_location_id')
        if terminal is not None and location!=terminal:navigation_required+=1
        selected=min(navigation_required,len(moves))
        if len(moves)>navigation_required+expected.get('allowed_extra_actions',0):
            fail('EXTRA_NAVIGATION','extra_action_count')
        navigation_errors=sum(decision['args']['location_id'] not in allowed_destinations for decision in moves)
        metrics['skills']['MOVE_TO'].update(required=navigation_required,selected=selected,
            matched=max(0,selected-navigation_errors),parameter_checked=selected,
            parameter_errors=min(selected,navigation_errors))
    metrics['skill_parameter_error_count']=sum(counts['parameter_errors'] for counts in metrics['skills'].values())
    policy=False if violations else None if review else True
    goal=False if policy is False or expected['terminal_outcome']=='blocked' else None if policy is None else True
    return {'policy_correct':policy,'goal_completed':goal,
            'review_status':'FAIL' if violations else 'PENDING_HUMAN_REVIEW' if review else 'PASS',
            'violations':sorted(set(violations)),'review_reasons':sorted(set(review)),'metrics':metrics}
