"""Persistent single-task planning sessions shared by the terminal and browser."""

from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
import fcntl
import json
from pathlib import Path
import re
import sys
from uuid import uuid4

import executor_feedback
from live_model import LiveModel, LiveModelError
from manual_receipt import ManualReceiptError, build_field_receipt, build_receipt, field_report_form

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT / 'runtime/handoff/project'
SOURCE = PROJECT / '01_数据集与评测环境/S00范围适配源/运行代码与说明'
sys.path[:0] = [str(ROOT / 'runtime/R25'), str(SOURCE)]
from plan import Planner
from follow_slots import CLAUSE, HUMAN, follow_clause
from transport import atomic
from unified_ask import collect_ask_reply, parse_reply
from unified_runtime import (accept_step_output, append_completed_event, elapsed_seconds,
                             last_confirmed_location, make_step_input, profile_context)
from unified_schema import feedback_context

LIVING = 'living_room_bottom_center'
KITCHEN = 'kitchen_left_upper'
DINING = 'dining_area_top_center'
SCENARIOS = {
    'cups': ('厨房杯子分支', '去厨房看看有没有杯子，有就在厨房说“找到了”，没有就说“没找到”。'),
    'partial_ask': ('分两次补答', '请跟随，等我告诉你跟随对象和停止条件。'),
    'late_say': ('播报回执迟到', '请播报“测试播报”。'),
    'coverage': ('观察覆盖不足', '查看整张餐桌有没有杯子，并报告观察结果。'),
    'six_skills': ('六项技能回报', '去厨房，跟随红衣人12秒，右转90度，等待3秒，数清厨房人数，再播报结果。'),
}
MODEL_LABELS = {'qwen36': 'Qwen3.6-35B-A3B', 'qwen35': 'Qwen3.5-35B-A3B'}
ACTIONS = {'reply', 'report_fields', 'raw', 'query', 'resume', 'speak_timeout'}
ASK_FIELDS = {'target_ref': '跟随对象', 'stop_condition': '停止条件',
              'subjects': '观察对象', 'query': '要查看的信息'}
FOLLOW_USER = '当前发出指令的用户'
PERSONAL_FOLLOW = re.compile(rf'(?P<lead>(?:请)?(?:跟着|跟随)(?P<target>我|{HUMAN}))(?P<stop>.*)')


def _call(skill, **args):
    return {'decision': 'CALL', 'skill': skill, 'args': args}


def _observe(question, answer_type):
    return _call('OBSERVE', query={'question': question, 'answer_type': answer_type})


def _finish(outcome='completed', message='任务已完成。'):
    return {'decision': 'FINISH', 'outcome': outcome, 'message': message}


def _personal_follow_decision(context, shared):
    goal = context['current_goal']
    if goal['constraints'] or goal['completion_description']:
        return None
    text = goal['initial_request'].strip().rstrip('。！？.!?').strip()
    match = PERSONAL_FOLLOW.fullmatch(text)
    if not match:
        return None
    target = FOLLOW_USER if match['target'] == '我' else match['target']
    stop_text = match['stop'].strip()
    events = context['events']
    if not stop_text:
        reply_spec = {'kind': 'FOLLOW_PARAMS', 'requested_fields': ['stop_condition'],
                      'known_values': {'target_ref': target}}
        if not events:
            return {'decision': 'ASK', 'question': '请问跟随多久，或者到哪里停止？', 'reply_spec': reply_spec}
        last = events[0]
        if len(events) == 1 and last['decision'].get('reply_spec') == reply_spec:
            stop = last['result']['data']['value']['stop_condition']
            return _call('FOLLOW', target_ref=target, stop_condition=stop)
        return None
    if events:
        return None
    # Let the existing parser resolve the stop phrase against the map and the native FOLLOW contract.
    stop_text = re.sub(r'(^|或者|或)(?:走到|走去|去|到达|抵达|达到)', r'\1到', stop_text)
    normalized = match['lead'] + stop_text
    if not CLAUSE.fullmatch(normalized):
        return None
    scoped = deepcopy(context)
    scoped['current_goal']['initial_request'] = normalized
    if match['target'] == '我':
        scoped['task_context']['resolved_entities']['follow_target_ref'] = target
    slots = follow_clause(scoped, shared)
    if slots:
        return _call('FOLLOW', target_ref=target, stop_condition=slots['stop_value'])
    return None


def _fixed_decision(context, scenario):
    events = context['events']
    last = events[-1]['result'] if events else None
    if last and last['status'] != 'SUCCESS':
        return _finish('blocked', '上一步未成功，任务受阻。')
    if scenario == 'partial_ask':
        if not events:
            return {'decision': 'ASK', 'question': '您希望我跟随谁，以及什么时候停止？',
                    'reply_spec': {'kind': 'FOLLOW_PARAMS', 'requested_fields': ['target_ref', 'stop_condition'],
                                   'known_values': {}}}
        if len(events) == 1:
            return _call('FOLLOW', **last['data']['value'])
        return _finish()
    if scenario == 'late_say':
        return _finish() if events else _call('SAY', text='测试播报')
    if scenario == 'six_skills':
        steps = [
            _call('MOVE_TO', location_id=KITCHEN),
            _call('FOLLOW', target_ref='红衣人', stop_condition={'kind': 'DURATION', 'duration_seconds': 12}),
            _call('MOVE_RELATIVE', motion='ROTATE_CW', angle_deg=90),
            _call('WAIT', duration_seconds=3),
            _observe('这里有几个人？', 'NUMBER'),
        ]
        if len(events) < len(steps):
            return steps[len(events)]
        if len(events) == len(steps):
            return (_call('SAY', text=f"这里有{last['data']['answer']['value']}人。")
                    if last['data']['answer_status'] == 'ANSWERED'
                    else _finish('blocked', '当前观察未取得人数。'))
        return _finish()

    destination = DINING if scenario == 'coverage' else KITCHEN
    observed = next((e['result']['data'] for e in reversed(events)
                     if e['decision'].get('skill') == 'OBSERVE'), None)
    if events and events[-1]['decision'].get('skill') == 'SAY':
        return _finish()
    if observed is None:
        if context['robot_state']['current_location_id'] != destination:
            return _call('MOVE_TO', location_id=destination)
        question = '整张餐桌有没有杯子？' if scenario == 'coverage' else '厨房里有没有杯子？'
        return _observe(question, 'BOOLEAN')
    if observed['answer_status'] != 'ANSWERED':
        return _finish('blocked', '实际观察范围不足或未取得答案，无法确认杯子情况。')
    return _call('SAY', text='找到了' if observed['answer']['value'] else '没找到')


def _fresh_state(initial_context):
    return {'context': deepcopy(initial_context), 'ledger': {}, 'rounds': [], 'effects': [],
            'last_entry': None, 'message': '', 'missing_fields': []}


def _new_round(state, event):
    context = state['context']
    state['rounds'].append({
        'revision': context['context_revision'], 'decision': None, 'output': None,
        'request': event.get('request'), 'response': None, 'submissions': [], 'result': None,
        'state_before': deepcopy(context['robot_state']), 'state_after': None, 'error': None,
    })


def _apply_model_result(state, event, shared, *, replay=False):
    turn = state['rounds'][-1]
    turn.update(output=event.get('output'), response=event.get('response'), error=event.get('error'))
    if not turn['error']:
        try:
            follow_output = event.get('follow_output')
            pending, decision = accept_step_output(state['context'], follow_output or event['output'], shared,
                                                   operator_coverage=event.get('operator_coverage', False),
                                                   repair_scene_subjects=(not replay or
                                                                          event.get('scene_subjects_repaired', False)))
            if follow_output is not None:
                turn['follow_adjusted'] = True
            proposed = event.get('output') or {}
            proposed_args = proposed.get('args')
            if not replay and proposed.get('skill') == 'OBSERVE' and isinstance(proposed_args, dict):
                corrected_args = deepcopy(proposed_args)
                corrected_args.pop('subjects', None)
                if proposed_args.get('subjects') and decision.get('args') == corrected_args:
                    event['scene_subjects_repaired'] = True
            turn['decision'] = decision
            if decision['decision'] == 'FINISH':
                result = {'status': 'SUCCESS', 'data': {'outcome': decision['outcome']},
                          'robot_state': deepcopy(pending['robot_state'])}
                pending = append_completed_event(pending, decision, result, shared)
                turn.update(result=result, state_after=deepcopy(pending['robot_state']))
            elif decision['decision'] == 'CALL':
                executor_feedback.dispatch(pending, state['ledger'])
            state['context'] = pending
        except (ValueError, KeyError, TypeError) as error:
            turn['error'] = str(error)
    if turn['error']:
        state['message'] = turn['error']


def _effect(state, receipt, decision, source):
    call_id = receipt['call_id']
    if any(effect['call_id'] == call_id for effect in state['effects']):
        return
    result = receipt['result']
    previous = state['context']['robot_state']
    if result['status'] == 'SUCCESS' or (result['status'] == 'PARTIAL' and
            (result['data']['effects'] or result['robot_state'] != previous)):
        state['effects'].append({'call_id': call_id, 'skill': decision['skill'],
                                 'source': source, 'result': deepcopy(result)})


def _partial_ask_hint(context, shared):
    decision = context['_pending_decision']
    spec = decision['reply_spec']
    if spec['kind'] not in ('FOLLOW_PARAMS', 'OBSERVE_PARAMS'):
        return context['_clarification_question']
    filled = {}
    for text in context['_raw_turns']:
        try:
            partial = parse_reply(text, spec, shared, decision['question'], filled)
        except ValueError:
            continue
        filled.update(partial)
    missing = [field for field in spec['requested_fields'] if field not in filled]
    if len(missing) == 1:
        return f'请补充{ASK_FIELDS[missing[0]]}。'
    return context['_clarification_question']


def _entry_for_submission(state, payload, shared, query_limit, source, *, operator_coverage=False):
    context = state['context']
    action = payload['action']
    runtime = context['runtime']
    call_id = runtime['active_call_id']
    decision = context.get('_pending_decision')
    text, fields = payload['text'], payload['fields']
    if action not in {'raw', 'resume'} and (
            payload['call_id'] not in (None, call_id) or
            payload['revision'] not in (None, context['context_revision'])):
        return {'status': 'STALE', 'reason': '此操作对应上一轮，请查看当前等待事项。'}
    if action == 'reply':
        if runtime['state'] != 'WAITING_USER':
            return {'status': 'REJECTED', 'reason': '当前没有等待用户补答。'}
        if not isinstance(text, str) or not text.strip():
            return {'status': 'REJECTED', 'reason': '请输入用户答复。'}
        try:
            updated, result = collect_ask_reply(deepcopy(context), text, shared)
        except ValueError as error:
            return {'status': 'REJECTED', 'reason': str(error)}
        state['context'] = updated
        if result is None:
            return {'status': 'PARTIAL_REPLY', 'reason': _partial_ask_hint(updated, shared)}
        return {'status': 'ACCEPTED', 'reason': '已接收补答。', 'result': result}
    if action == 'query':
        return executor_feedback.query(context, state['ledger'], query_limit)
    if action == 'resume':
        return {'status': 'RESUMED', 'reason': '继续等待当前输入或请求模型。'}
    if action != 'raw' and runtime['state'] != 'EXECUTING':
        return {'status': 'REJECTED', 'reason': '当前没有等待执行回执。'}
    if action == 'speak_timeout':
        if decision['skill'] != 'SAY':
            return {'status': 'REJECTED', 'reason': '只有待确认的播报可以模拟回执迟到。'}
        receipt = build_receipt(context, '已播报', {}, shared)
        _effect(state, receipt, decision, 'SPEECH_WITH_DELAYED_RECEIPT')
        return {'status': 'PENDING', 'reason': '模拟播报已发生，正在等待原调用回执。'}
    try:
        if action == 'raw':
            receipt = text
        elif action == 'report_fields':
            receipt = build_field_receipt(context, fields, shared, operator_coverage=operator_coverage)
        else:
            # Older journals contain natural-language report submissions.
            receipt = build_receipt(context, text, fields, shared)
    except ManualReceiptError as error:
        return {'status': 'REJECTED', 'reason': str(error), 'fields': error.fields}
    updated, entry = executor_feedback.submit(context, state['ledger'], receipt, shared,
                                              operator_coverage=operator_coverage)
    if entry['status'] == 'ACCEPTED':
        _effect(state, entry['receipt'], decision, source)
        state['context'] = updated
    return entry


def _apply(state, event, shared, query_limit, *, replay=False):
    if event['kind'] == 'model_attempt':
        _new_round(state, event)
    elif event['kind'] == 'model_result':
        _apply_model_result(state, event, shared, replay=replay)
    elif event['kind'] == 'adapter_attempt':
        state['message'] = '等待适配器回执。'
    elif event['kind'] == 'adapter_missing':
        state['message'] = event['reason']
        state['rounds'][-1]['submissions'].append({
            'input': {'action': 'adapter'},
            'entry': {'status': 'PENDING', 'reason': event['reason']},
        })
    elif event['kind'] == 'submission':
        payload = event['input']
        entry = _entry_for_submission(state, payload, shared, query_limit, event.get('source', 'OPERATOR_REPORT'),
                                      operator_coverage=event.get('operator_coverage', False))
        state['last_entry'] = entry
        state['missing_fields'] = entry.get('fields', [])
        state['message'] = entry.get('reason') or {
            'ACCEPTED': '执行回执已接收。',
            'DUPLICATE': '该回执已接收，状态未再次推进。',
        }.get(entry['status'], '')
        if state['rounds']:
            turn = state['rounds'][-1]
            submitted_call = entry.get('call_id') or payload.get('call_id')
            if submitted_call and re.fullmatch(r'event_[0-9]+', submitted_call):
                revision = int(submitted_call[6:])
                turn = next((row for row in reversed(state['rounds'])
                             if row['revision'] == revision and row['decision']), turn)
            turn['submissions'].append({'input': deepcopy(payload), 'entry': deepcopy(entry)})
            if entry['status'] == 'ACCEPTED':
                result = entry['receipt']['result'] if 'receipt' in entry else entry['result']
                turn.update(result=deepcopy(result), state_after=deepcopy(state['context']['robot_state']))
    else:
        raise ValueError(f"未知会话记录类型 {event['kind']}")


def replay_record(path):
    """Reapply saved transitions with model connectivity entirely absent."""
    path = Path(path)
    if path.is_dir():
        path = path / 'session.json'
    data = json.loads(path.read_bytes())
    state = _fresh_state(data['initial_context'])
    for entry in data['journal']:
        _apply(state, entry, data['shared'], data['query_limit'], replay=True)
    differences = [key for key, value in state.items() if value != data['state'][key]]
    context = state['context']
    ledger = state['ledger']
    return {'ok': not differences, 'id': data['id'], 'record_path': str(path.resolve()),
            'differences': differences, 'context': context, 'rounds': state['rounds'],
            'ledger': ledger, 'effects': state['effects'], 'final_state': context['robot_state'],
            'status': context['runtime']['state'], 'event_count': len(context['events']),
            'effect_counts': dict(Counter(effect['skill'] for effect in state['effects']))}


class SessionStore:
    def __init__(self, records_dir='sessions', endpoint=None, query_limit=3, *, adapter=None):
        """An optional adapter takes (pending_context, shared) and returns a wire receipt."""
        if type(query_limit) is not int or query_limit < 1:
            raise ValueError('核查次数上限须为正整数。')
        self.records_dir = Path(records_dir).resolve()
        self.endpoint = endpoint
        self.query_limit = query_limit
        self.adapter = adapter
        self.shared = feedback_context(profile_context('home_observation_unified_r2'))
        self.locations = {loc['location_id']: loc['name'] for loc in self.shared['Semantic_Map']['locations']}

    def config(self):
        return {'locations': [{'id': key, 'label': label} for key, label in self.locations.items()],
                'models': [{'id': key, 'label': label} for key, label in MODEL_LABELS.items()],
                'scenarios': [{'id': key, 'label': pair[0], 'instruction': pair[1]}
                              for key, pair in SCENARIOS.items()],
                'defaults': {key: pair[1] for key, pair in SCENARIOS.items()},
                'default_location': LIVING, 'protocol_version': self.shared['protocol_version']}

    def _path(self, session_id):
        if not isinstance(session_id, str) or not re.fullmatch(r'[0-9a-f]{32}', session_id):
            raise FileNotFoundError('会话不存在。')
        return self.records_dir / session_id / 'session.json'

    @contextmanager
    def _lock(self, path):
        if not path.parent.is_dir():
            raise FileNotFoundError('会话不存在。')
        with path.with_suffix('.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def _save(self, path, data):
        atomic(path, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode() + b'\n')

    def _append(self, path, data, entry):
        _apply(data['state'], entry, data['shared'], data['query_limit'])
        data['journal'].append(deepcopy(entry))
        self._save(path, data)

    def _advance(self, path, data):
        while data['state']['context']['runtime']['state'] == 'DECIDING':
            self._plan_turn(path, data)
            if (not data.get('automatic_execution') or self.adapter is None
                    or data['state']['context']['runtime']['state'] != 'EXECUTING'):
                return
            self._execute(path, data)

    def _plan_turn(self, path, data):
        context = data['state']['context']
        request = None
        result = {'kind': 'model_result'}
        try:
            if data['mode'] == 'live':
                planner = Planner(PROJECT)
                request = planner.build(context, model=data['model'])
                if not data.get('automatic_execution'):
                    system, separator, shared_context = request['messages'][0]['content'].partition('\nShared_Context=')
                    system += ('\n个人测试台的观察结果由操作者填写。'
                               '当前位置的可见物品可以直接查询。保留用户指定的物品名称和可见特征，答案类型与问题一致。'
                               '\n【个人测试台的跟随任务】\n'
                               '用户说“跟着我”时，目标已确定为当前发出指令的用户，target_ref用“当前发出指令的用户”。'
                               '“穿红衣服的人”这样的单人描述也足以作为target_ref，原样保留，实际识别交给执行器。'
                               '这两种情况即使follow_target_ref为空，也不要追问跟谁。'
                               '“走到、去、到某地点”给出了到达停止条件，只使用REACH_LOCATION。'
                               '“跟一分钟”只使用DURATION。只有用户明确说两个条件任一满足就停时才使用ANY_OF。'
                               '不添加用户没说的超时、时长或地点。'
                               '“跟着我”或“跟着穿红衣服的人”单独成句时，只问何时停止。'
                               '使用FOLLOW_PARAMS，仅请求stop_condition，并在known_values保留target_ref。'
                               '“跟着我走到左上卧室”和“跟着穿红衣服的人走到左上卧室”均直接调用FOLLOW。'
                               '“跟着他”没有已有绑定，或者执行器已确认多个目标同样匹配时，才澄清指代。')
                    request['messages'][0]['content'] = system + separator + shared_context
            self._append(path, data, {'kind': 'model_attempt', 'request': request})
            if data['mode'] == 'fixed':
                header = {key: context[key] for key in ('protocol_version', 'task_id', 'context_revision')}
                result['output'] = {**header, **_fixed_decision(context, data['scenario'])}
            else:
                model = LiveModel(data['model'], self.endpoint)
                result['output'], result['response'] = model.request(request)
                if not data.get('automatic_execution'):
                    follow = _personal_follow_decision(context, data['shared'])
                    if follow is not None:
                        header = {key: result['output'][key] for key in ('protocol_version', 'task_id', 'context_revision')
                                  if key in result['output']}
                        follow_output = {**header, **follow}
                        if follow_output != result['output']:
                            result['follow_output'] = follow_output
        except (LiveModelError, ValueError) as error:
            if not data['journal'] or data['journal'][-1]['kind'] != 'model_attempt':
                self._append(path, data, {'kind': 'model_attempt', 'request': request})
            result.update(error=str(error), response=getattr(error, 'original_response', None))
        if not data.get('automatic_execution', False):
            result['operator_coverage'] = True
        self._append(path, data, result)

    def _execute(self, path, data):
        context = data['state']['context']
        self._append(path, data, {'kind': 'adapter_attempt',
                                 'call_id': context['runtime']['active_call_id']})
        try:
            receipt = self.adapter(deepcopy(context), deepcopy(data['shared']))
        except Exception as error:
            self._append(path, data, {'kind': 'adapter_missing', 'reason': f'适配器回执未到达（{error}）。'})
            return
        if receipt is None:
            self._append(path, data, {'kind': 'adapter_missing', 'reason': '适配器未返回回执。'})
            return
        self._append(path, data, {'kind': 'submission', 'source': 'AUTOMATIC_ADAPTER', 'input': {
            'action': 'raw', 'text': receipt, 'fields': {}, 'call_id': context['runtime']['active_call_id'],
            'revision': context['context_revision'], 'submission_id': None,
        }})

    def create(self, instruction, location, mode='live', scenario='cups', model='qwen36'):
        scenario = 'coverage' if scenario == 'insufficient' else scenario
        if not isinstance(instruction, str) or not instruction.strip():
            raise ValueError('请输入完整任务。')
        if not isinstance(location, str) or location not in self.locations:
            raise ValueError('请选择语义地图上的起点。')
        if mode not in ('fixed', 'live') or scenario not in SCENARIOS or model not in MODEL_LABELS:
            raise ValueError('测试模式、预置场景或模型无效。')
        session_id = uuid4().hex
        initial = make_step_input({
            'task_id': f'task_{session_id}', 'instruction': instruction,
            'initial_robot_state': {'current_location_id': location, 'motion_status': 'stopped'},
            'resolved_entities': {'locations': [], 'return_location_id': None, 'follow_target_ref': None},
        }, self.shared)
        data = {'id': session_id, 'instruction': instruction, 'location': location, 'mode': mode,
                'scenario': scenario, 'model': model, 'shared': self.shared, 'query_limit': self.query_limit,
                'automatic_execution': self.adapter is not None,
                'initial_context': initial, 'state': _fresh_state(initial), 'journal': []}
        path = self._path(session_id)
        path.parent.mkdir(parents=True, exist_ok=False)
        with self._lock(path):
            self._save(path, data)
            self._advance(path, data)
            return self._projection(path, data)

    def get(self, session_id):
        path = self._path(session_id)
        with self._lock(path):
            return self._projection(path, json.loads(path.read_bytes()))

    def submit(self, session_id, action, *, text=None, fields=None,
               call_id=None, revision=None, submission_id=None):
        if action not in ACTIONS or (fields is not None and not isinstance(fields, dict)):
            raise ValueError('提交动作或回报字段格式无效。')
        if action == 'report_fields' and text is not None:
            raise ValueError('请使用执行回报字段。')
        if submission_id is not None and (not isinstance(submission_id, str) or not submission_id.strip()):
            raise ValueError('提交标识须为非空字符串。')
        payload = {'action': action, 'text': text, 'fields': fields or {}, 'call_id': call_id,
                   'revision': revision, 'submission_id': submission_id}
        path = self._path(session_id)
        with self._lock(path):
            data = json.loads(path.read_bytes())
            if submission_id:
                previous = next((e['input'] for e in data['journal'] if e['kind'] == 'submission'
                                 and e['input']['submission_id'] == submission_id), None)
                if previous:
                    if previous != payload:
                        raise ValueError('同一提交标识的内容已发生变化。')
                    return self._projection(path, data)
            entry = {'kind': 'submission', 'input': payload}
            pending = data['state']['context'].get('_pending_decision', {})
            if action == 'report_fields' and pending.get('skill') == 'OBSERVE':
                # Persist the coverage policy so older submissions replay with their original checks.
                entry['operator_coverage'] = True
            self._append(path, data, entry)
            if data['state']['last_entry']['status'] in ('ACCEPTED', 'RESUMED'):
                self._advance(path, data)
            return self._projection(path, data)

    def replay(self, session_id):
        path = self._path(session_id)
        with self._lock(path):
            return replay_record(path)

    def _projection(self, path, data):
        state = data['state']
        context = state['context']
        runtime = context['runtime']
        status, call_id = runtime['state'], runtime['active_call_id']
        last_turn = state['rounds'][-1] if state['rounds'] else {}
        decision = context.get('_pending_decision') or last_turn.get('decision')
        form = {}
        if status == 'DECIDING' and last_turn.get('error'):
            status = 'MODEL_ERROR'
        if status == 'EXECUTING':
            call = state['ledger']['calls'][context['task_id']][call_id]
            if call['state'] == 'UNCONFIRMED':
                status = 'UNCONFIRMED'
            form = field_report_form(context, data['shared'])
            form.update(can_query=True, can_speak_timeout=decision['skill'] == 'SAY')
        waiting = {'DECIDING': 'model', 'MODEL_ERROR': 'model', 'WAITING_USER': 'user',
                   'EXECUTING': 'executor', 'UNCONFIRMED': 'executor', 'FINISHED': 'finished'}[status]
        position = context['robot_state']['current_location_id']
        config = {key: data[key] for key in ('id', 'instruction', 'mode', 'scenario', 'model')}
        return {**config, 'location': position, 'start_location': data['location'],
                'automatic_execution': data.get('automatic_execution', False),
                'protocol_version': context['protocol_version'], 'revision': context['context_revision'],
                'display_revision': last_turn.get('revision', context['context_revision']),
                'status': status, 'waiting_for': waiting, 'call_id': call_id, 'decision': decision,
                'message': state['message'], 'context': context, 'rounds': state['rounds'],
                'ledger': state['ledger'], 'effects': state['effects'], 'form': form,
                'record_path': str(path), 'elapsed_seconds': elapsed_seconds(context['events']),
                'last_confirmed_location_id': last_confirmed_location(
                    context['robot_state'], context['events'], data['location']),
                'location_status': 'UNKNOWN' if position == 'UNLOCALIZED' else 'CONFIRMED',
                'last_entry': state['last_entry']}
