"""Input, accepted-event and request adapters. No access to private evaluation data."""
from copy import deepcopy
from pathlib import Path
import json
import math
from protocol import VERSION, PlanError, validate, compile_decision, check_result, accumulate_reply

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / '提示词与接口配置'


def make_bt_input(case):
    payload = deepcopy(case['payload'])
    validate('bt_input', payload)
    return payload


def make_step_input(case):
    source = make_bt_input(case)
    task = source['Task']
    result = {'protocol_version': VERSION, 'task_id': task['task_id'], 'context_revision': 1,
              'current_goal': {'initial_request': task['instruction'], 'constraints': task['constraints'],
                               'completion_description': task['completion_description']},
              'task_context': {'start_location_id': source['Robot_State']['current_location_id'],
                               'resolved_entities': task['resolved_entities']},
              'robot_state': source['Robot_State'], 'events': [],
              'runtime': {'state': 'DECIDING', 'active_call_id': None}}
    initial_events = deepcopy(case.get('initial_events', []))
    if initial_events:
        shared = json.loads((CONFIG_DIR / 'shared_context.json').read_text(encoding='utf-8'))
    for event in initial_events:
        expected_number = len(result['events']) + 1
        if (event.get('event_id') != f'event_{expected_number:03d}'
                or event.get('context_revision') != expected_number
                or event.get('decision', {}).get('decision') == 'FINISH'):
            raise PlanError('INVALID_INITIAL_EVENT_HISTORY')
        compile_decision(event['decision'], {}, shared, result['robot_state'], result['events'])
        check_result(event['decision'], event['result'], result['robot_state'], shared,
                     result['task_id'], event['event_id'], events=result['events'])
        result['events'].append(event)
        result['robot_state'] = deepcopy(event['result']['robot_state'])
        result['context_revision'] += 1
    validate('step_input', result)
    return result


def accept_step_output(context, output, shared):
    validate('step_input', context)
    validate('step_output', output)
    if len(context['events']) >= shared['Shared_Protocol']['max_decisions_per_episode']:
        raise PlanError('DECISION_LIMIT_EXCEEDED')
    for key in ('protocol_version', 'task_id', 'context_revision'):
        if output[key] != context[key]:
            raise PlanError('STALE_OR_WRONG_TASK_OUTPUT')
    decision = {k: deepcopy(v) for k, v in output.items()
                if k not in {'protocol_version', 'task_id', 'context_revision'}}
    compile_decision(decision, {}, shared, context['robot_state'], context['events'])
    pending = deepcopy(context)
    pending['runtime'] = {'state': 'WAITING_USER' if decision['decision'] == 'ASK' else 'EXECUTING',
                          'active_call_id': f"event_{len(context['events']) + 1:03d}"}
    pending['_pending_decision'] = deepcopy(decision)
    # Pending contexts are program-only; they must not be sent for another decision.
    return pending, decision


def append_completed_event(pending, decision, actual_result, shared):
    if (pending.get('_completed') or pending.get('_superseded')
            or pending['runtime']['state'] not in {'EXECUTING', 'WAITING_USER'}):
        raise PlanError('NO_PENDING_CALL')
    if decision != pending.get('_pending_decision'):
        raise PlanError('PENDING_DECISION_MISMATCH')
    check_result(decision, actual_result, pending['robot_state'], shared,
                 task_id=pending['task_id'], call_id=pending['runtime']['active_call_id'], events=pending['events'])
    result = deepcopy(pending)
    result.pop('_pending_decision')
    result['events'].append({'event_id': pending['runtime']['active_call_id'],
                             'context_revision': pending['context_revision'],
                             'decision': deepcopy(decision), 'result': deepcopy(actual_result)})
    result['robot_state'] = deepcopy(actual_result['robot_state'])
    result['context_revision'] += 1
    result['runtime'] = {'state': 'FINISHED' if decision['decision'] == 'FINISH' else 'DECIDING', 'active_call_id': None}
    if result['runtime']['state'] == 'DECIDING':
        validate('step_input', result)
    pending['_completed'] = True
    return result


def collect_ask_reply(pending, raw_text, shared):
    """Collect a user turn without advancing the planner until its ASK is complete."""
    if (pending.get('_completed') or pending.get('_superseded')
            or pending['runtime']['state'] != 'WAITING_USER'
            or pending.get('_pending_decision', {}).get('decision') != 'ASK'):
        raise PlanError('NO_PENDING_ASK')
    result = deepcopy(pending)
    turns = result.setdefault('_raw_turns', [])
    turns.append(raw_text)
    decision = result['_pending_decision']
    value = accumulate_reply(turns, decision['reply_spec'], shared)
    if value is None:
        kind = decision['reply_spec']['kind']
        if kind == 'FOLLOW_PARAMS':
            missing = set(decision['reply_spec']['requested_fields'])
            for text in turns:
                try:
                    from protocol import normalize_reply
                    missing -= set(normalize_reply(text, decision['reply_spec'], shared))
                except ValueError:
                    pass
            result['_clarification_question'] = ('请明确跟随对象。' if missing == {'target_ref'}
                                                 else '请明确跟随时长或需要到达的地点。' if missing == {'stop_condition'}
                                                 else '请明确跟随对象，以及时长或需要到达的地点。')
        elif kind == 'OBSERVE_PARAMS':
            result['_clarification_question'] = '请补充尚未明确的观察对象、范围或内容；已确认的信息保持不变。'
        else:
            result['_clarification_question'] = ('请给出明确的数值和所问单位。' if kind == 'NUMBER'
                                                 else '请明确选择一个允许的选项。')
        # The returned pending owns the accumulated turns. Reusing the old one
        # would fork one ASK into two histories without a completion event.
        pending['_superseded'] = True
        return result, None
    data = {'question': decision['question'], 'reply_spec': deepcopy(decision['reply_spec']),
            'raw_text': raw_text, 'raw_turns': deepcopy(turns), 'value': value}
    feedback = {'status': 'SUCCESS', 'data': data, 'robot_state': deepcopy(result['robot_state'])}
    result.pop('_raw_turns', None)
    result.pop('_clarification_question', None)
    completed = append_completed_event(result, decision, feedback, shared)
    pending['_completed'] = True
    return completed, feedback


class ActiveWait:
    """One downstream WAIT call: acknowledgements and absent events do not finish it."""

    def __init__(self, pending, shared):
        decision = pending.get('_pending_decision', {})
        if (pending.get('_completed') or pending.get('runtime', {}).get('state') != 'EXECUTING'
                or decision.get('decision') != 'CALL' or decision.get('skill') != 'WAIT'):
            raise PlanError('NO_ACTIVE_WAIT')
        self.pending = pending
        self.shared = shared
        self.completed = False

    def receive(self, event):
        if self.completed:
            raise PlanError('WAIT_ALREADY_COMPLETED')
        if event is None:
            return None
        pending = self.pending
        if (event.get('task_id') != pending['task_id']
                or event.get('call_id') != pending['runtime']['active_call_id']
                or event.get('context_revision') != pending['context_revision']):
            raise PlanError('WAIT_EVENT_ATTRIBUTION_MISMATCH')
        if event.get('kind') in {'ACCEPTED', 'ACK'}:
            return None
        if event.get('kind') != 'DURATION_ELAPSED':
            raise PlanError('INVALID_WAIT_EVENT')
        feedback = {'status': 'SUCCESS', 'data': {
            'elapsed_seconds': event.get('elapsed_seconds'), 'completion_reason': 'DURATION_ELAPSED'},
            'robot_state': deepcopy(event.get('robot_state', pending['robot_state']))}
        context = append_completed_event(pending, pending['_pending_decision'], feedback, self.shared)
        self.completed = True
        return context, feedback


class ActiveFollow:
    """In-memory event boundary for one accepted FOLLOW; no event means no success."""

    def __init__(self, pending, shared):
        decision = pending.get('_pending_decision', {})
        if (pending.get('_completed') or pending.get('runtime', {}).get('state') != 'EXECUTING'
                or decision.get('decision') != 'CALL' or decision.get('skill') != 'FOLLOW'):
            raise PlanError('NO_ACTIVE_FOLLOW')
        self.pending = pending
        self.shared = shared
        self.completed = False

    def _check_attribution(self, event):
        pending = self.pending
        # Legacy FOLLOW events have no revision field. Task and call still bind
        # them uniquely; an explicitly supplied revision must also agree.
        if (not isinstance(event, dict)
                or event.get('task_id') != pending['task_id']
                or event.get('call_id') != pending['runtime']['active_call_id']
                or ('context_revision' in event
                    and event['context_revision'] != pending['context_revision'])):
            raise PlanError('STOP_EVENT_ATTRIBUTION_MISMATCH')

    def receive(self, event):
        if self.completed:
            raise PlanError('FOLLOW_ALREADY_COMPLETED')
        if event is None:
            return None
        self._check_attribution(event)
        if event.get('kind') in {'ACK', 'ACCEPTED'}:
            return None
        pending = self.pending
        task_id, call_id = pending['task_id'], pending['runtime']['active_call_id']
        decision = pending['_pending_decision']
        stop = decision['args']['stop_condition']
        conditions = stop['conditions'] if stop['kind'] == 'ANY_OF' else [stop]
        kind = event.get('kind')
        index = next((i for i, part in enumerate(conditions) if part['kind'] == kind), None)
        if index is None:
            raise PlanError('FOLLOW_EVENT_NOT_REQUESTED')
        condition = conditions[index]
        data = {'followed_target_ref': decision['args']['target_ref'],
                'triggered_condition_index': index}
        state = deepcopy(pending['robot_state'])
        if kind == 'REACH_LOCATION':
            if event.get('location_id') != condition['location_id']:
                raise PlanError('FOLLOW_ARRIVAL_MISMATCH')
            state['current_location_id'] = condition['location_id']
            data.update(completion_reason='REACHED_LOCATION', arrived_location_id=condition['location_id'])
        elif kind == 'DURATION':
            elapsed = event.get('elapsed_seconds')
            if type(elapsed) not in (int, float) or elapsed < condition['duration_seconds']:
                raise PlanError('FOLLOW_DURATION_MISMATCH')
            state['current_location_id'] = event.get('end_location_id', 'UNLOCALIZED')
            data.update(completion_reason='DURATION_ELAPSED', elapsed_seconds=elapsed)
        else:
            raise PlanError('UNSUPPORTED_FOLLOW_STOP_CONDITION')
        feedback = {'status': 'SUCCESS', 'data': data, 'robot_state': state}
        context = append_completed_event(pending, decision, feedback, self.shared)
        self.completed = True
        return context, feedback

    def receive_events(self, events):
        """Resolve a timestamped batch; equal-time triggers use condition order."""
        if self.completed:
            raise PlanError('FOLLOW_ALREADY_COMPLETED')
        if not events:
            return None
        stop = self.pending['_pending_decision']['args']['stop_condition']
        conditions = stop['conditions'] if stop['kind'] == 'ANY_OF' else [stop]
        rank = {part['kind']: index for index, part in enumerate(conditions)}
        completions = []
        for event in events:
            self._check_attribution(event)
            if event.get('kind') in {'ACK', 'ACCEPTED'}:
                continue
            timestamp = event.get('time_seconds')
            if (type(timestamp) not in (int, float) or not math.isfinite(timestamp)
                    or timestamp < 0 or event.get('kind') not in rank):
                raise PlanError('INVALID_FOLLOW_EVENT_BATCH')
            completions.append(event)
        if not completions:
            return None
        chosen = min(completions, key=lambda event: (event['time_seconds'], rank[event['kind']]))
        return self.receive(chosen)


def make_request(model_name, architecture, dynamic_input, max_tokens=None, transport='sdk'):
    """Return kwargs for an OpenAI-compatible SDK, or a raw vLLM HTTP JSON body.

    This function constructs a request. It performs no network/model call.
    SDK: client.chat.completions.create(**make_request(..., transport='sdk'))
    HTTP: POST returned body to the configured /v1/chat/completions endpoint.
    """
    if architecture not in {'bt', 'step'}:
        raise ValueError('architecture must be bt or step')
    validate(architecture + '_input', dynamic_input)
    prompt = (CONFIG_DIR / 'prompts' / (architecture + '_system.txt')).read_text(encoding='utf-8')
    shared = json.loads((CONFIG_DIR / 'shared_context.json').read_text())
    schema = json.loads((CONFIG_DIR / 'schemas' / (architecture + '_output.schema.json')).read_text())
    # The model also sees field definitions; the backend schema only constrains decoding.
    request = {'model': model_name, 'messages': [
        {'role': 'system', 'content': prompt + '\n\nShared_Context:\n' + json.dumps(shared, ensure_ascii=False)},
        {'role': 'user', 'content': json.dumps(dynamic_input, ensure_ascii=False)}],
        'temperature': 0, 'max_tokens': max_tokens or (8192 if architecture == 'bt' else 512), 'stream': False}
    structured = {'structured_outputs': {'json': schema}}
    if transport == 'sdk':
        request['extra_body'] = structured
    elif transport == 'http':
        request.update(structured)
    else:
        raise ValueError('transport must be sdk or http')
    return request
