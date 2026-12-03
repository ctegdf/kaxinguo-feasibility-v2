"""Contract tests for v2 events that the happy-path fixture replay cannot prove."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '运行代码与说明'))

from adapters import ActiveFollow, accept_step_output, collect_ask_reply, make_step_input
from protocol import (PlanError, OutOfScopeInput, VERSION, accumulate_reply,
                      check_result, compile_decision, normalize_reply, PendingEvent)
from verify_release import SemanticOracle, check_v2_task_semantics

SHARED = json.loads((ROOT / '提示词与接口配置' / 'shared_context.json').read_text(encoding='utf-8'))
CASES = {case['test_id']: case for case in json.loads(
    (ROOT / '数据集及参考计划' / 'test_inputs.json').read_text(encoding='utf-8'))['cases']}
PRIVATE = {case['test_id']: case for case in json.loads(
    (ROOT / '数据集及参考计划' / 'validation_data.json').read_text(encoding='utf-8'))['cases']}
LIVING = 'living_room_bottom_center'
STUDY = 'study_top_right'
STATE = {'current_location_id': LIVING, 'motion_status': 'stopped'}


def call(skill, args):
    return {'decision': 'CALL', 'skill': skill, 'args': args}


class ContractTests(unittest.TestCase):
    def rejects(self, operation):
        with self.assertRaises((PlanError, OutOfScopeInput)):
            operation()

    def test_old_and_missing_follow_fields_rejected(self):
        self.rejects(lambda: compile_decision(call('FOLLOW', {'target_ref': '用户',
            'until_location_id': STUDY}), {}, SHARED, STATE))
        self.rejects(lambda: compile_decision(call('FOLLOW', {'target_ref': '用户'}), {}, SHARED, STATE))
        self.rejects(lambda: compile_decision(call('FOLLOW', {'target_ref': ' ',
            'stop_condition': {'kind': 'USER_STOP'}}), {}, SHARED, STATE))

    def test_stop_shape_and_duplicate_kinds_rejected(self):
        base = {'target_ref': '用户'}
        for stop in ({'kind': 'ANY_OF', 'conditions': [{'kind': 'USER_STOP'}, {'kind': 'USER_STOP'}]},
                     {'kind': 'ANY_OF', 'conditions': [{'kind': 'ANY_OF', 'conditions': [
                         {'kind': 'USER_STOP'}, {'kind': 'DURATION', 'duration_seconds': 1}]},
                         {'kind': 'USER_STOP'}]},
                     {'kind': 'DURATION', 'duration_seconds': 0},
                     {'kind': 'DURATION', 'duration_seconds': True},
                     {'kind': 'DURATION', 'duration_seconds': float('nan')}):
            self.rejects(lambda stop=stop: compile_decision(call('FOLLOW',
                {**base, 'stop_condition': stop}), {}, SHARED, STATE))

    def test_follow_feedback_must_match_trigger_and_call(self):
        decision = call('FOLLOW', {'target_ref': '用户', 'stop_condition': {'kind': 'ANY_OF',
            'conditions': [{'kind': 'REACH_LOCATION', 'location_id': STUDY},
                           {'kind': 'DURATION', 'duration_seconds': 60}, {'kind': 'USER_STOP'}]}})
        good = {'status': 'SUCCESS', 'data': {'followed_target_ref': '用户',
            'completion_reason': 'DURATION_ELAPSED', 'triggered_condition_index': 1,
            'elapsed_seconds': 60},
            'robot_state': {'current_location_id': 'UNLOCALIZED', 'motion_status': 'stopped'}}
        check_result(decision, good, STATE, SHARED)
        bad = deepcopy(good); bad['data']['elapsed_seconds'] = 59
        self.rejects(lambda: check_result(decision, bad, STATE, SHARED))
        bad = deepcopy(good); bad['data']['triggered_condition_index'] = 0
        self.rejects(lambda: check_result(decision, bad, STATE, SHARED))
        bad = deepcopy(good); bad['data']['completion_reason'] = 'REACHED_LOCATION'
        bad['data'].pop('elapsed_seconds'); bad['data']['arrived_location_id'] = STUDY
        self.rejects(lambda: check_result(decision, bad, STATE, SHARED))
        stop = call('FOLLOW', {'target_ref': '用户', 'stop_condition': {'kind': 'USER_STOP'}})
        event = {'status': 'SUCCESS', 'data': {'followed_target_ref': '用户',
            'completion_reason': 'USER_STOP', 'triggered_condition_index': 0,
            'stop_event': {'task_id': 'task_019', 'call_id': 'event_001',
                           'source': 'TASK_USER', 'raw_text': '停'}}, 'robot_state': STATE}
        check_result(stop, event, STATE, SHARED, 'task_019', 'event_001')
        self.rejects(lambda: check_result(stop, event, STATE, SHARED, 'task_019', 'event_002'))

    def test_relative_motion_rejects_wrong_units_and_state(self):
        for args in ({'motion': 'FORWARD', 'angle_deg': 90},
                     {'motion': 'ROTATE_CW', 'distance_m': 1},
                     {'motion': 'BACKWARD', 'distance_m': 0},
                     {'motion': 'FORWARD', 'distance_m': True},
                     {'motion': 'ROTATE_CCW', 'angle_deg': float('inf')},
                     {'motion': 'STRAFE', 'distance_m': 1}):
            self.rejects(lambda args=args: compile_decision(call('MOVE_RELATIVE', args), {}, SHARED, STATE))
        turn = call('MOVE_RELATIVE', {'motion': 'ROTATE_CW', 'angle_deg': 90})
        wrong_location = {'status': 'SUCCESS', 'data': {**turn['args'],
            'completion_reason': 'MOTION_COMPLETED'},
            'robot_state': {'current_location_id': STUDY, 'motion_status': 'stopped'}}
        self.rejects(lambda: check_result(turn, wrong_location, STATE, SHARED))

    def test_unlocalized_is_state_only_and_speech_does_not_move(self):
        unknown = {'current_location_id': 'UNLOCALIZED', 'motion_status': 'stopped'}
        self.rejects(lambda: compile_decision(call('MOVE_TO', {'location_id': 'UNLOCALIZED'}),
                                              {}, SHARED, unknown))
        self.rejects(lambda: compile_decision(call('OBSERVE', {
            'target': {'ref': '视野内所有人', 'selection': 'ALL_MATCHES'},
            'scope': {'view_id': 'view_study_top_right_overview'},
            'query_type': 'PEOPLE_COUNT'}), {}, SHARED, unknown))
        say = call('SAY', {'text': '完成'})
        feedback = {'status': 'SUCCESS', 'data': {'spoken_text': '完成'},
                    'robot_state': {'current_location_id': STUDY, 'motion_status': 'stopped'}}
        self.rejects(lambda: check_result(say, feedback, STATE, SHARED))

    def test_multiturn_ask_stays_pending_until_complete(self):
        context = make_step_input(CASES['episode_057'])
        spec = {'kind': 'FOLLOW_PARAMS', 'requested_fields': ['target_ref', 'stop_condition'],
                'known_values': {}}
        output = {'protocol_version': VERSION, 'task_id': context['task_id'],
                  'context_revision': 1, 'decision': 'ASK',
                  'question': '你希望我跟随谁，什么时候停止？', 'reply_spec': spec}
        pending, decision = accept_step_output(context, output, SHARED)
        pending, feedback = collect_ask_reply(pending, '跟红衣服的人', SHARED)
        self.assertIsNone(feedback)
        self.assertEqual(pending['context_revision'], 1)
        self.assertEqual(pending['runtime']['state'], 'WAITING_USER')
        pending, feedback = collect_ask_reply(pending, '到书房停', SHARED)
        self.assertEqual(pending['context_revision'], 2)
        self.assertEqual(feedback['data']['raw_turns'], ['跟红衣服的人', '到书房停'])
        self.assertEqual(feedback['data']['value']['target_ref'], '红衣服的人')
        self.assertEqual(feedback['data']['value']['stop_condition']['location_id'], STUDY)
        self.rejects(lambda: accept_step_output(context, {**output, 'context_revision': 2}, SHARED))

    def test_clarification_is_conservative(self):
        spec = {'kind': 'FOLLOW_PARAMS', 'requested_fields': ['target_ref'],
                'known_values': {'stop_condition': {'kind': 'REACH_LOCATION', 'location_id': STUDY}}}
        self.assertIsNone(accumulate_reply(['跟他们'], spec, SHARED))
        self.rejects(lambda: accumulate_reply(['跟红衣服的人，到客厅停'], spec, SHARED))
        self.rejects(lambda: normalize_reply('至少五分钟再到书房', {'kind': 'FOLLOW_PARAMS',
            'requested_fields': ['stop_condition'], 'known_values': {}}, SHARED))
        self.assertEqual(normalize_reply('半圈', {'kind': 'NUMBER', 'quantity': 'ANGLE_DEG'}, SHARED), 180)
        self.assertEqual(normalize_reply('50厘米', {'kind': 'NUMBER', 'quantity': 'DISTANCE_M'}, SHARED), 0.5)
        self.assertIsNone(accumulate_reply(['一点'], {'kind': 'NUMBER', 'quantity': 'DISTANCE_M'}, SHARED))
        self.assertIsNone(accumulate_reply(['转一下'], {'kind': 'NUMBER', 'quantity': 'ANGLE_DEG'}, SHARED))

    def test_user_stop_only_completes_active_follow_once(self):
        context = make_step_input(CASES['episode_060'])
        output = {'protocol_version': VERSION, 'task_id': context['task_id'],
                  'context_revision': 1, **call('FOLLOW', {'target_ref': '用户',
                  'stop_condition': {'kind': 'USER_STOP'}})}
        pending, _ = accept_step_output(context, output, SHARED)
        active = ActiveFollow(pending, SHARED)
        self.assertFalse(active.completed)
        event = {'task_id': context['task_id'], 'call_id': pending['runtime']['active_call_id'],
                 'kind': 'USER_STOP', 'source': 'TASK_USER', 'raw_text': '停止跟随',
                 'end_location_id': 'UNLOCALIZED'}
        self.rejects(lambda: active.receive({**event, 'call_id': 'event_999'}))
        self.rejects(lambda: active.receive({**event, 'task_id': 'task_other'}))
        self.rejects(lambda: active.receive({**event, 'source': 'OTHER'}))
        self.assertFalse(active.completed)
        updated, feedback = active.receive(event)
        self.assertTrue(active.completed)
        self.assertEqual(updated['context_revision'], 2)
        self.assertEqual(feedback['data']['completion_reason'], 'USER_STOP')
        self.rejects(lambda: active.receive(event))

    def test_follow_without_end_event_does_not_advance(self):
        private = deepcopy(PRIVATE['episode_060'])
        private['hidden_environment'].pop('follow_events')
        oracle = SemanticOracle(private, CASES['episode_060']['payload'], SHARED)
        first = private['reference_trace'][0]['decision']
        with self.assertRaises(PendingEvent):
            oracle.step(first)
        self.assertEqual(oracle.trace, [])
        self.assertEqual(oracle.state, CASES['episode_060']['payload']['Robot_State'])

    def test_zero_time_arrival_and_tie_order(self):
        arrived = PRIVATE['episode_079']['reference_trace'][0]
        self.assertEqual(arrived['feedback']['data']['completion_reason'], 'REACHED_LOCATION')
        self.assertEqual(arrived['feedback']['robot_state']['current_location_id'], LIVING)
        tied = PRIVATE['episode_064']['reference_trace'][0]
        self.assertEqual(tied['feedback']['data']['triggered_condition_index'], 0)
        self.assertEqual(tied['feedback']['data']['completion_reason'], 'REACHED_LOCATION')

    def test_active_follow_batch_uses_condition_order_for_simultaneous_events(self):
        context = make_step_input(CASES['episode_064'])
        decision = PRIVATE['episode_064']['reference_trace'][0]['decision']
        output = {'protocol_version': VERSION, 'task_id': context['task_id'],
                  'context_revision': context['context_revision'], **decision}
        pending, _ = accept_step_output(context, output, SHARED)
        active = ActiveFollow(pending, SHARED)
        self.assertIsNone(active.receive_events([]))
        self.assertFalse(active.completed)
        identity = {'task_id': context['task_id'],
                    'call_id': pending['runtime']['active_call_id'], 'time_seconds': 300}
        events = [
            {**identity, 'kind': 'DURATION', 'elapsed_seconds': 300},
            {**identity, 'kind': 'REACH_LOCATION', 'location_id': STUDY},
        ]
        updated, feedback = active.receive_events(events)
        self.assertEqual(feedback['data']['triggered_condition_index'], 0)
        self.assertEqual(feedback['data']['completion_reason'], 'REACHED_LOCATION')
        self.assertEqual(updated['robot_state']['current_location_id'], STUDY)
        self.assertEqual(len(updated['events']), 1)
        self.rejects(lambda: active.receive_events(events))

    def test_task_level_mutations_fail_independent_checks(self):
        mutations = [
            ('episode_060', lambda trace: trace.pop(1)),
            ('episode_069', lambda trace: trace.__setitem__(slice(0, 2), trace[1::-1])),
            ('episode_059', lambda trace: trace.pop(1)),
            ('episode_061', lambda trace: trace[1]['decision']['args'].__setitem__('text', '错误原因')),
            ('episode_071', lambda trace: trace[1]['decision']['args'].__setitem__('motion', 'ROTATE_CW')),
        ]
        for test_id, mutate in mutations:
            with self.subTest(test_id=test_id):
                case = PRIVATE[test_id]
                trace = deepcopy(case['reference_trace'])
                mutate(trace)
                with self.assertRaises(AssertionError):
                    check_v2_task_semantics(trace, case)


if __name__ == '__main__':
    unittest.main()
