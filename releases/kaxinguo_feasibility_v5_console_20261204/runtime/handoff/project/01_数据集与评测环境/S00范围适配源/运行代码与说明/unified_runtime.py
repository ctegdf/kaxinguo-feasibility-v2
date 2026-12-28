"""Single-task v5 execution, public event transitions, and offline recording.

Authored decisions are explicitly mock inputs, never claimed as model outputs.
The executor reads world facts/scripts only; task assertions belong to scoring.
"""
from copy import deepcopy
import json
from pathlib import Path
import re

from unified_schema import VERSION, execution_scope, validate
from unified_observe import check_request, observe

ROOT = Path(__file__).resolve().parents[1]


def profile_context(profile):
    return json.loads((ROOT/'提示词与接口配置/profiles'/f'{profile}.json').read_text())


def make_step_input(public,shared=None):
    if 'payload' in public:
        payload=public['payload']; task=payload['Task']
        instruction=task['instruction']; state=payload['Robot_State']; resolved=task['resolved_entities']
        constraints=task['constraints']; description=task['completion_description'];task_id=task['task_id']
    else:
        instruction=public['instruction'];state=public['initial_robot_state'];resolved=public['resolved_entities']
        constraints=public.get('constraints',[]);description=public.get('completion_description');task_id=public['task_id']
    events=deepcopy(public.get('initial_events',[]))
    for i,event in enumerate(events,1):
        if (event.get('event_id')!=f'event_{i:03d}' or event.get('context_revision')!=i
                or event.get('decision',{}).get('decision')=='FINISH'):
            raise ValueError('INVALID_INITIAL_EVENT_HISTORY')
    version=shared.get('protocol_version',VERSION) if shared is not None else VERSION
    context={'protocol_version':version,'task_id':task_id,'context_revision':len(events)+1,
        'current_goal':{'initial_request':instruction,'constraints':constraints,'completion_description':description},
        'task_context':{'start_location_id':state['current_location_id'],'resolved_entities':deepcopy(resolved)},
        'robot_state':deepcopy(events[-1]['result']['robot_state'] if events else state),
        'events':events,'runtime':{'state':'DECIDING','active_call_id':None}}
    validate('step_input',context,shared)
    return context


def accept_step_output(context,output,shared,*,operator_coverage=False,repair_scene_subjects=True):
    validate('step_input',context,shared);validate('step_output',output,shared)
    if context['runtime']['state']!='DECIDING':raise ValueError('NO_DECISION_WINDOW')
    for key in ('protocol_version','task_id','context_revision'):
        if context[key]!=output[key]:raise ValueError('STALE_OR_WRONG_TASK_OUTPUT')
    if len(context['events'])>=shared['Shared_Protocol']['max_decisions_per_episode']:
        raise ValueError('DECISION_LIMIT_EXCEEDED')
    decision={k:deepcopy(v) for k,v in output.items() if k not in {'protocol_version','task_id','context_revision'}}
    if decision.get('skill')=='OBSERVE' and execution_scope(shared):
        from unified_observe import UnifiedObserveError, check_proposal
        try:
            check_proposal(decision['args'],shared,context['robot_state']['current_location_id'],context['events'],
                           operator_coverage=operator_coverage)
        except UnifiedObserveError as error:
            if (error.code != 'CONTRACT_ERROR: SCENE_QUERY_HAS_IRRELEVANT_SUBJECT'
                    or not decision['args'].get('subjects') or not repair_scene_subjects):
                raise
            corrected_args = deepcopy(decision['args'])
            corrected_args.pop('subjects', None)
            check_proposal(corrected_args,shared,context['robot_state']['current_location_id'],context['events'],
                           operator_coverage=operator_coverage)
            decision['args'] = corrected_args
    elif decision.get('skill')=='OBSERVE' and shared['Observation_Profile']!='legacy_observation_v3':
        check_request(decision['args'],shared,context['robot_state']['current_location_id'],context['events'])
    elif decision.get('skill')=='OBSERVE':
        view=decision['args']['scope']['view_id']
        if shared['Observation_Capabilities'][view]['location_id']!=context['robot_state']['current_location_id']:
            raise ValueError('OBSERVATION_LOCATION_MISMATCH')
    if decision['decision']=='ASK':check_ask(decision,context['events'],shared)
    pending=deepcopy(context)
    pending['runtime']={'state':'WAITING_USER' if decision['decision']=='ASK' else 'EXECUTING',
                        'active_call_id':f'event_{len(context["events"])+1:03d}'}
    pending['_pending_decision']=decision
    return pending,decision


def check_ask(decision,events,shared):
    from unified_ask import check_question
    return check_question(decision,events,shared)


def check_feedback(decision,result,previous_state,shared,events,expected_sample_time=None,start_location=None,
                   *, operator_coverage=False):
    validate('result',result,shared)
    state=result['robot_state'];data=result['data']
    skill=decision.get('skill')
    if result['status'] != 'SUCCESS':
        _check_failure(decision,result,previous_state,events,start_location)
        return
    if skill=='OBSERVE':
        args=decision['args']
        delegated=execution_scope(shared)
        for key in (('query',) if delegated else ('scope','query')):
            if data[key]!=args[key]:raise ValueError('OBSERVATION_ECHO_MISMATCH')
        if data['subjects']!=args.get('subjects',[]):raise ValueError('OBSERVATION_SUBJECT_ECHO_MISMATCH')
        if data['answer']['type']!=args['query']['answer_type']:raise ValueError('ANSWER_TYPE_MISMATCH')
        if state!=previous_state or data['location_id']!=previous_state['current_location_id']:
            raise ValueError('OBSERVATION_STATE_MISMATCH')
        if delegated:
            from unified_observe import validate_coverage
            validate_coverage(args,data,shared,data['location_id'],events,operator_coverage=operator_coverage)
        elif shared['Observation_Capabilities'][args['scope']['view_id']]['location_id']!=data['location_id']:
            raise ValueError('OBSERVATION_LOCATION_MISMATCH')
        elapsed=elapsed_seconds(events)
        expected=elapsed if expected_sample_time is None else expected_sample_time
        if data['sampled_at_seconds']!=expected:raise ValueError('OBSERVATION_SAMPLE_TIME_MISMATCH')
    elif decision['decision']=='ASK':
        if data['question']!=decision['question'] or data['reply_spec']!=decision['reply_spec']:
            raise ValueError('ASK_FEEDBACK_ATTRIBUTION')
        if state!=previous_state:raise ValueError('ASK_CHANGED_LOCATION')
        if not data['raw_turns'] or data['raw_text']!=data['raw_turns'][-1]:raise ValueError('ASK_RAW_TURNS_MISMATCH')
        if decision['reply_spec']['kind']=='OBSERVE_PARAMS':
            if set(data['value'])!=set(decision['reply_spec']['requested_fields']):raise ValueError('ASK_INCOMPLETE_OR_EXCESS_FIELDS')
        if execution_scope(shared) or shared['Observation_Profile']!='legacy_observation_v3':
            from unified_ask import validate_reply_data
            validate_reply_data(decision,data,shared)
    else:
        from unified_legacy import module,shared_context
        module('protocol').check_result(decision,result,previous_state,shared_context())


def elapsed_seconds(events):
    elapsed = 0
    for event in events:
        if event['decision'].get('skill') in {'WAIT', 'FOLLOW'}:
            data = event['result']['data']
            elapsed += data.get('elapsed_seconds', data.get('effects', {}).get('elapsed_seconds', 0))
    return elapsed


def last_confirmed_location(previous_state, events, start_location=None):
    current = previous_state['current_location_id']
    if current != 'UNLOCALIZED':
        return current
    for event in reversed(events):
        result = event['result']
        prior = result['robot_state']['current_location_id']
        if prior != 'UNLOCALIZED':
            return prior
        prior = result['data'].get('last_confirmed_location_id')
        if prior:
            return prior
    return start_location if start_location != 'UNLOCALIZED' else None


def _check_failure(decision, result, previous_state, events, start_location):
    if decision['decision'] != 'CALL':
        raise ValueError('FAILURE_REQUIRES_EXECUTOR_CALL')
    skill = decision['skill']
    args = decision['args']
    data = result['data']
    effects = data['effects']
    location = result['robot_state']['current_location_id']
    confirmed = data['location_status'] == 'CONFIRMED'
    if confirmed == (location == 'UNLOCALIZED'):
        raise ValueError('data.location_status: 与实际位置矛盾')
    expected_prior = location if confirmed else last_confirmed_location(previous_state, events, start_location)
    if data['last_confirmed_location_id'] != expected_prior:
        raise ValueError('data.last_confirmed_location_id: 与已确认位置不符')
    if confirmed and skill in {'OBSERVE', 'WAIT', 'SAY'}:
        previous_location = previous_state['current_location_id']
        if previous_location != 'UNLOCALIZED' and location != previous_location:
            raise ValueError('robot_state.current_location_id: 此技能不会改变位置')
    allowed = {'WAIT': {'elapsed_seconds'}, 'FOLLOW': {'elapsed_seconds'},
               'MOVE_RELATIVE': {'distance_m'} if 'distance_m' in args else {'angle_deg'},
               'SAY': {'spoken_text'}}.get(skill, set())
    if set(effects) - allowed:
        raise ValueError('data.effects: 含本技能无法确认的效果字段')
    for field in {'distance_m','angle_deg','elapsed_seconds'} & set(effects):
        requested = args.get('duration_seconds' if field == 'elapsed_seconds' else field)
        if field == 'elapsed_seconds' and skill == 'FOLLOW':
            stop = args['stop_condition']
            requested = next((x['duration_seconds'] for x in stop.get('conditions',[stop])
                              if x['kind'] == 'DURATION'), None)
        if requested is not None and effects[field] >= requested:
            raise ValueError('data.effects.' + field + ': 部分效果须小于请求值')
    if 'spoken_text' in effects and not (
            args['text'].startswith(effects['spoken_text']) and args['text'] != effects['spoken_text']):
        raise ValueError('data.effects.spoken_text: 须为已确认的部分播报')
    if result['status'] == 'FAILED' and effects:
        raise ValueError('data.effects: 有已确认的部分效果时应使用 PARTIAL')
    if result['status'] == 'PARTIAL' and not effects and not (
            skill in {'MOVE_TO', 'MOVE_RELATIVE', 'FOLLOW'} and confirmed
            and location != previous_state['current_location_id']):
        raise ValueError('data.effects: PARTIAL 需要已确认的部分效果')


def append_completed_event(pending,decision,result,shared,*,operator_coverage=False):
    if pending.get('_completed') or pending.get('_superseded') or pending.get('_pending_decision')!=decision:
        raise ValueError('NO_PENDING_CALL_OR_WRONG_DECISION')
    check_feedback(decision,result,pending['robot_state'],shared,pending['events'],pending.get('_expected_sample_time'),
                   pending['task_context']['start_location_id'],operator_coverage=operator_coverage)
    context=deepcopy(pending);context.pop('_pending_decision')
    context.pop('_expected_sample_time',None)
    context['events'].append({'event_id':pending['runtime']['active_call_id'],
        'context_revision':pending['context_revision'],'decision':deepcopy(decision),'result':deepcopy(result)})
    context['robot_state']=deepcopy(result['robot_state']);context['context_revision']+=1
    context['runtime']={'state':'FINISHED' if decision['decision']=='FINISH' else 'DECIDING','active_call_id':None}
    if context['runtime']['state']!='FINISHED':validate('step_input',context,shared)
    pending['_completed']=True
    return context


class UnifiedEnvironment:
    def __init__(self,case,shared):
        # An allowlist separates independent execution data from scoring truth.
        self.world=deepcopy(case['world']);self.scripts=deepcopy(case.get('interaction_scripts',[]))
        self.action_world=deepcopy(case.get('action_world',{}))
        self.state=deepcopy(case['initial_robot_state'])
        self.events=deepcopy(case.get('initial_events',[]));self.answered=set();self.rotation=0
        self.shared=shared;self.task_id=case['task_id'];self.trace=[]
        for e in self.events:
            self.state=deepcopy(e['result']['robot_state'])
        self.virtual_time=elapsed_seconds(self.events)

    def step(self,decision):
        snapshot=deepcopy(self.__dict__)
        try:return self._step(decision)
        except Exception:
            self.__dict__.clear();self.__dict__.update(snapshot);raise

    def _step(self,decision):
        validate('decision',decision,self.shared)
        before=deepcopy(self.state);kind=decision['decision'];skill=decision.get('skill')
        started=self.virtual_time
        if kind=='FINISH':data={'outcome':decision['outcome']}
        elif kind=='ASK':data=self._ask(decision)
        else:
            args=decision['args']
            if skill=='OBSERVE':
                sampler=observe
                if execution_scope(self.shared):
                    from unified_observe import observe_without_scope
                    sampler=observe_without_scope
                data=sampler(args,self.world,self.shared,self.state['current_location_id'],self.virtual_time,self.events)
            elif skill=='MOVE_TO':
                self.state['current_location_id']=args['location_id'];data={'arrived_location_id':args['location_id']}
            elif skill=='WAIT':
                elapsed=args['duration_seconds'];self.virtual_time+=elapsed
                data={'elapsed_seconds':elapsed,'completion_reason':'DURATION_ELAPSED'}
            elif skill=='SAY':data={'spoken_text':args['text']}
            elif skill=='MOVE_RELATIVE':
                if args['motion'] not in {'ROTATE_CW','ROTATE_CCW'}:raise ValueError('WORLD_DATA_MISSING: relative translation binding')
                self.rotation+=args['angle_deg']*(1 if args['motion']=='ROTATE_CW' else -1)
                data={**deepcopy(args),'completion_reason':'MOTION_COMPLETED'}
            elif skill=='FOLLOW':data=self._follow(args)
            else:raise ValueError('UNKNOWN_SKILL')
        result={'status':'SUCCESS','data':data,'robot_state':deepcopy(self.state)}
        check_feedback(decision,result,before,self.shared,self.events,started)
        event={'event_id':f'event_{len(self.events)+1:03d}','context_revision':len(self.events)+1,
               'decision':deepcopy(decision),'result':deepcopy(result)}
        self.events.append(event);self.trace.append({'decision':deepcopy(decision),'feedback':deepcopy(result),
            'timing':{'started_at_seconds':started,'completed_at_seconds':self.virtual_time}})
        return result

    def _follow(self,args):
        conditions=args['stop_condition'].get('conditions',[args['stop_condition']])
        tracks=[x for x in self.action_world.get('follow_tracks',[])
                if args['target_ref'] in [x['target_ref'],*x.get('aliases',[])] and x['start_location_id']==self.state['current_location_id']]
        if not tracks:raise ValueError('WORLD_DATA_MISSING: FOLLOW binding')
        t=tracks[0];eligible=[]
        for i,c in enumerate(conditions):
            if c['kind']=='DURATION' and c['duration_seconds']<=t['duration_seconds']:
                eligible.append((c['duration_seconds'],i,'DURATION_ELAPSED'))
            elif c['kind']=='REACH_LOCATION' and c['location_id']==t['end_location_id']:
                eligible.append((t['duration_seconds'],i,'REACHED_LOCATION'))
        if not eligible:raise ValueError('WORLD_DATA_MISSING: FOLLOW event')
        elapsed,index,reason=min(eligible);self.virtual_time+=elapsed
        self.state['current_location_id']=t['end_location_id'] if elapsed==t['duration_seconds'] else 'UNLOCALIZED'
        data={'followed_target_ref':args['target_ref'],'completion_reason':reason,'triggered_condition_index':index}
        data.update({'elapsed_seconds':elapsed} if reason=='DURATION_ELAPSED' else {'arrived_location_id':t['end_location_id']})
        return data

    def _ask(self,decision):
        from unified_ask import match_and_answer
        return match_and_answer(decision,self.scripts,self.events,self.state,self.shared,self.answered)


def replay(public,case,decisions,shared=None,environment=None,decision_provider=None):
    shared=shared or profile_context(case['profile'])
    if environment is None and not execution_scope(shared) and case.get('legacy_source') and not case.get('capability_change'):
        from unified_legacy import LegacyEnvironment
        environment=LegacyEnvironment(case['legacy_source']['public'],case['legacy_source']['private'],case,shared)
    env=environment or UnifiedEnvironment(case,shared)
    context=make_step_input(public,shared if execution_scope(shared) else None);turns=[]
    for decision in decisions:
        visible=deepcopy(context)
        output={'protocol_version':context['protocol_version'],'task_id':context['task_id'],'context_revision':context['context_revision'],**deepcopy(decision)}
        if decision_provider is not None:output=decision_provider(deepcopy(context))
        pending,accepted=accept_step_output(context,output,shared)
        clock=getattr(env,'virtual_time',getattr(getattr(env,'oracle',None),'virtual_time',None))
        if clock is not None:pending['_expected_sample_time']=clock
        feedback=env.step(accepted)
        context=append_completed_event(pending,accepted,feedback,shared)
        turns.append({'turn':len(turns)+1,'input':visible,'output':output,'feedback':feedback,'next_input':deepcopy(context)})
    if context['runtime']['state']!='FINISHED':raise ValueError('REFERENCE_DID_NOT_FINISH')
    return {'test_id':case['test_id'],'profile':case['profile'],'protocol_version':context['protocol_version'],
            'is_mock':True,'model_called':False,'real_model_calls':0,'turns':turns,
            'final_state':context,'outcome':'FINISHED','trace':[{'decision':{k:v for k,v in t['output'].items()
             if k not in {'protocol_version','task_id','context_revision'}},'feedback':t['feedback']} for t in turns]}


def make_request(context,shared,model_name,max_tokens=2048,transport='http'):
    """Prepare an inference request without connecting to a model service."""
    validate('step_input',context,shared)
    from unified_schema import definitions,document
    schema=document(definitions(shared),'step_output')
    def backend_schema(value):
        if isinstance(value,list):return [backend_schema(v) for v in value]
        if not isinstance(value,dict):return value
        # The constrained-decoding transport accepts array length bounds, but
        # not JSON Schema contains predicates. The local strict schema retains
        # that predicate and rejects duplicate stop kinds before execution.
        unsupported_array_predicates = {'contains', 'minContains', 'maxContains'}
        return {k:backend_schema(v) for k,v in value.items()
                if k not in unsupported_array_predicates | {'uniqueItems'}
                and not (k=='pattern' and v==r'\S')}
    schema=backend_schema(schema)
    prompt=(ROOT/'提示词与接口配置/prompts/step_system.txt').read_text()
    request={'model':model_name,'temperature':0,'stream':False,'max_tokens':max_tokens,
        'messages':[{'role':'system','content':prompt+'\nShared_Context='+json.dumps(shared,ensure_ascii=False)},
                    {'role':'user','content':json.dumps(context,ensure_ascii=False)}],
        }
    extra={'structured_outputs':{'json':schema},'chat_template_kwargs':{'enable_thinking':False}}
    if transport=='http':request.update(extra)
    elif transport=='sdk':request['extra_body']=extra
    else:raise ValueError('UNKNOWN_TRANSPORT')
    return request
