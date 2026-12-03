"""Independent negative and lifecycle checks for the OBSERVE / WAIT contract."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '运行代码与说明'))

from adapters import (ActiveWait, accept_step_output, append_completed_event,
                      collect_ask_reply, make_request, make_step_input)
from observation_render import observation_question, observation_summary
from protocol import (VERSION, PlanError, OutOfScopeInput, accumulate_reply,
                      check_result, compile_decision, execute_tree, normalize_reply,
                      resolve, validate_tree)

STUDY = 'study_top_right'
LIVING = 'living_room_bottom_center'
VIEW = 'view_study_top_right_overview'
KITCHEN = 'view_kitchen_work_area'
STATE = {'current_location_id': STUDY, 'motion_status': 'stopped'}


def call(skill, **args):
    return {'decision': 'CALL', 'skill': skill, 'args': args}


def observation(query='PEOPLE_COUNT', selection='ALL_MATCHES', target='视野内所有人', view=VIEW):
    return call('OBSERVE', target={'ref': target, 'selection': selection},
                scope={'view_id': view}, query_type=query)


def result_ref(node, *path):
    return {'ref': {'node_id': node, 'path': list(path)}}


class ObserveWaitContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shared = json.loads((ROOT / '提示词与接口配置/shared_context.json').read_text())
        cls.base_case = {'payload': {'protocol_version': VERSION,
            'Task': {'task_id': 'task_contract', 'mode': 'NEW', 'instruction': '执行当前测试任务',
                     'resolved_entities': {'locations': [], 'return_location_id': None,
                                           'follow_target_ref': None},
                     'constraints': [], 'completion_description': None},
            'Robot_State': deepcopy(STATE), 'Execution_Feedback': None}}

    def rejects(self, operation):
        with self.assertRaises((PlanError, OutOfScopeInput)):
            operation()

    def concrete(self, decision, state=STATE):
        return compile_decision(decision, {}, self.shared, state)

    def observed(self, decision, value, resolution='RESOLVED', state=STATE):
        args = decision['args']
        data = {'location_id': state['current_location_id'], **deepcopy(args),
                'resolution': resolution, 'value': value,
                'question': observation_question(args, self.shared)}
        data['summary'] = observation_summary(data, self.shared)
        return {'status': 'SUCCESS', 'data': data, 'robot_state': deepcopy(state)}

    def pending(self, decision):
        context = make_step_input(deepcopy(self.base_case))
        context['robot_state'] = deepcopy(STATE)
        output = {'protocol_version': VERSION, 'task_id': context['task_id'],
                  'context_revision': context['context_revision'], **deepcopy(decision)}
        pending, concrete = accept_step_output(context, output, self.shared)
        return context, pending, concrete

    def waiting(self):
        context, pending, decision = self.pending(call('WAIT', duration_seconds=60))
        active = ActiveWait(pending, self.shared)
        event = {'task_id': context['task_id'], 'call_id': pending['runtime']['active_call_id'],
                 'context_revision': context['context_revision'],
                 'kind': 'DURATION_ELAPSED', 'elapsed_seconds': 60}
        return context, pending, decision, active, event

    def test_01_unknown_observation_query_rejected(self):
        self.rejects(lambda: self.concrete(observation('MIND_READING')))

    def test_02_selection_must_fit_query(self):
        for query, selection in [('PEOPLE_COUNT', 'SINGLE'), ('OBJECT_CATEGORIES', 'ANY_MATCH'),
                                 ('READ_TEXT', 'ALL_MATCHES'), ('ACTIVITY_DESCRIPTION', 'ANY_MATCH')]:
            with self.subTest(query=query, selection=selection):
                self.rejects(lambda: self.concrete(observation(query, selection)))

    def test_03_scope_and_current_location_must_match(self):
        self.rejects(lambda: self.concrete(observation(view='unknown_view')))
        self.rejects(lambda: self.concrete(observation(), {'current_location_id': LIVING,
                                                          'motion_status': 'stopped'}))
        self.rejects(lambda: self.concrete(observation('READ_TEXT', 'SINGLE', '通知卡')))

    def test_04_one_query_per_observation_and_no_legacy_fields(self):
        self.rejects(lambda: self.concrete(observation(['PEOPLE_COUNT', 'PRESENCE'])))
        self.rejects(lambda: self.concrete(call('OBSERVE', view_id=VIEW, field='people_count')))

    def test_05_feedback_attribution_matches_all_three_axes(self):
        decision = self.concrete(observation())
        good = self.observed(decision, 2)
        check_result(decision, good, STATE, self.shared)
        for mutate in [lambda data: data['target'].__setitem__('ref', '孩子'),
                       lambda data: data['scope'].__setitem__('view_id', 'view_kitchen_overview'),
                       lambda data: data.__setitem__('query_type', 'OBJECT_CATEGORIES')]:
            bad = deepcopy(good)
            mutate(bad['data'])
            self.rejects(lambda: check_result(decision, bad, STATE, self.shared))

    def test_06_resolved_value_has_strict_type(self):
        decision = self.concrete(observation())
        good = self.observed(decision, 2)
        for value in [True, -1, 2.5, '2', None, []]:
            with self.subTest(value=value):
                bad = deepcopy(good); bad['data']['value'] = value
                self.rejects(lambda: check_result(decision, bad, STATE, self.shared))

    def test_07_nonresolved_single_has_null_value(self):
        decision = self.concrete(observation('ACTIVITY_DESCRIPTION', 'SINGLE', '孩子'))
        for resolution in ['NOT_FOUND', 'AMBIGUOUS']:
            good = self.observed(decision, None, resolution)
            check_result(decision, good, STATE, self.shared)
            bad = deepcopy(good); bad['data']['value'] = []
            self.rejects(lambda: check_result(decision, bad, STATE, self.shared))

    def test_08_empty_collection_is_resolved_not_unknown(self):
        for decision, value in [(observation(), 0),
                                (observation('ACTIVITY_DESCRIPTION'), []),
                                (observation('PRESENCE', 'ANY_MATCH', '杯子'), False)]:
            self.concrete(decision)
            good = self.observed(decision, value)
            check_result(decision, good, STATE, self.shared)
            bad = deepcopy(good); bad['data'].update(resolution='NOT_FOUND', value=None)
            self.rejects(lambda: check_result(decision, bad, STATE, self.shared))

    def test_09_single_activity_requires_exactly_one_item(self):
        decision = self.concrete(observation('ACTIVITY_DESCRIPTION', 'SINGLE', '孩子'))
        good = self.observed(decision, [{'target_ref': '孩子', 'description': '在画画'}])
        check_result(decision, good, STATE, self.shared)
        for value in [[], [{'target_ref': '孩子', 'description': '在画画'},
                           {'target_ref': '另一个孩子', 'description': '在看书'}]]:
            bad = deepcopy(good); bad['data']['value'] = value
            self.rejects(lambda: check_result(decision, bad, STATE, self.shared))

    def test_10_object_categories_are_unique(self):
        decision = self.concrete(observation('OBJECT_CATEGORIES', 'ALL_MATCHES', '书桌上的物品'))
        good = self.observed(decision, ['杯子', '碗'])
        check_result(decision, good, STATE, self.shared)
        bad = deepcopy(good); bad['data']['value'] = ['杯子', '杯子']
        self.rejects(lambda: check_result(decision, bad, STATE, self.shared))

    def test_11_wait_requires_positive_duration(self):
        for args in [{}, {'duration_seconds': 0}, {'duration_seconds': -1}]:
            self.rejects(lambda: self.concrete(call('WAIT', **args)))

    def test_12_wait_rejects_bool_and_nonfinite_numbers(self):
        for value in [True, float('nan'), float('inf'), -float('inf')]:
            self.rejects(lambda: self.concrete(call('WAIT', duration_seconds=value)))

    def test_13_wait_cannot_complete_early(self):
        _, _, _, active, event = self.waiting()
        self.rejects(lambda: active.receive({**event, 'elapsed_seconds': 59.99}))
        self.assertFalse(active.completed)
        updated, result = active.receive(event)
        self.assertEqual(updated['runtime']['state'], 'DECIDING')
        self.assertEqual(result['data']['elapsed_seconds'], 60)

    def test_14_receipt_does_not_complete_wait(self):
        _, pending, _, active, event = self.waiting()
        self.assertIsNone(active.receive({**event, 'kind': 'ACK'}))
        self.assertFalse(active.completed)
        self.assertEqual(pending['runtime']['state'], 'EXECUTING')
        self.assertEqual(len(pending['events']), 0)

    def test_15_wait_feedback_cannot_move_robot(self):
        _, _, _, active, event = self.waiting()
        self.rejects(lambda: active.receive({**event,
            'robot_state': {'current_location_id': LIVING, 'motion_status': 'stopped'}}))
        self.assertFalse(active.completed)

    def test_16_wait_duplicate_result_cannot_advance_twice(self):
        _, pending, decision, active, event = self.waiting()
        updated, feedback = active.receive(event)
        self.assertEqual(len(updated['events']), 1)
        self.rejects(lambda: active.receive(event))
        # The lower-level completion boundary must also consume pending exactly once.
        _, separate, decision = self.pending(decision)
        append_completed_event(separate, decision, feedback, self.shared)
        self.rejects(lambda: append_completed_event(separate, decision, feedback, self.shared))

    def test_17_wait_wrong_call_or_revision_is_rejected(self):
        context, _, _, active, event = self.waiting()
        for key, value in [('call_id', 'event_999'), ('task_id', 'task_other'),
                           ('context_revision', context['context_revision'] + 1)]:
            self.rejects(lambda: active.receive({**event, key: value}))
            self.assertFalse(active.completed)

    def test_18_observation_ask_missing_slots_stays_pending(self):
        spec = {'kind': 'OBSERVE_PARAMS', 'requested_fields': ['target', 'scope', 'query_type'],
                'known_values': {}, 'allowed_view_ids': [VIEW]}
        context, pending, _ = self.pending({'decision': 'ASK', 'question': '想观察谁、什么范围和内容？',
                                           'reply_spec': spec})
        pending, result = collect_ask_reply(pending, '孩子', self.shared)
        self.assertIsNone(result)
        self.assertEqual(pending['context_revision'], context['context_revision'])
        self.assertEqual(pending['runtime']['state'], 'WAITING_USER')

    def test_19_observation_ask_cannot_override_known_values(self):
        spec = {'kind': 'OBSERVE_PARAMS', 'requested_fields': ['query_type'],
                'known_values': {'target': {'ref': '孩子', 'selection': 'SINGLE'},
                                 'scope': {'view_id': VIEW}}, 'allowed_view_ids': [VIEW]}
        # Unsupported/contradictory replies must not yield a seemingly complete answer.
        try:
            value = accumulate_reply(['厨房里的人数'], spec, self.shared)
        except OutOfScopeInput:
            return
        self.assertIsNone(value)

    def test_20_duration_units_and_repeat_integer(self):
        duration = {'kind': 'NUMBER', 'quantity': 'DURATION_SECONDS'}
        for text, expected in [('两分钟', 120), ('半小时', 1800), ('0.5秒', .5), ('30', 30)]:
            self.assertEqual(normalize_reply(text, duration, self.shared), expected)
        repeat = {'kind': 'NUMBER', 'quantity': 'REPEAT_COUNT'}
        self.assertEqual(normalize_reply('三次', repeat, self.shared), 3)
        for text in ['2.5', '0', '-1', '一直']:
            self.assertIsNone(accumulate_reply([text], repeat, self.shared))

    def tree(self, nodes, children):
        return {'protocol_version': VERSION, 'decision': 'PLAN', 'task_id': 'task_contract',
                'behavior_tree': {'task_name': '合同验证', 'root_id': 'root',
                                  'nodes': [*nodes, {'id': 'root', 'type': 'SEQUENCE', 'children': children}]}}

    def test_21_step_ref_and_bt_future_reference_rejected(self):
        expr = result_ref('later', 'data', 'value')
        context = make_step_input(deepcopy(self.base_case))
        output = {'protocol_version': VERSION, 'task_id': context['task_id'], 'context_revision': 1,
                  **call('WAIT', duration_seconds=expr)}
        self.rejects(lambda: accept_step_output(context, output, self.shared))
        plan = self.tree([
            {'id': 'early', 'type': 'ACTION', 'skill': 'SAY', 'args': {'text': result_ref('later', 'data', 'summary')}},
            {'id': 'later', 'type': 'ACTION', 'skill': 'OBSERVE', 'args': observation()['args']},
            {'id': 'done', 'type': 'END', 'outcome': 'completed', 'message': '完成'}], ['early', 'later', 'done'])
        self.rejects(lambda: validate_tree(plan))

    def test_22_bt_branches_on_resolution_without_reading_null(self):
        obs = observation('ACTIVITY_DESCRIPTION', 'SINGLE', '孩子')
        nodes = [{'id': 'obs', 'type': 'ACTION', 'skill': 'OBSERVE', 'args': obs['args']}]
        branches = []
        for index, resolution in enumerate(['RESOLVED', 'NOT_FOUND', 'AMBIGUOUS']):
            guard, end, branch = f'guard{index}', f'end{index}', f'branch{index}'
            nodes += [{'id': guard, 'type': 'CONDITION', 'condition': {'op': 'EQ',
                       'left': result_ref('obs', 'data', 'resolution'), 'right': resolution}},
                      {'id': end, 'type': 'END', 'outcome': 'completed' if index == 0 else 'unresolved',
                       'message': resolution},
                      {'id': branch, 'type': 'SEQUENCE', 'children': [guard, end]}]
            branches.append(branch)
        nodes.append({'id': 'select', 'type': 'SELECTOR', 'children': branches})
        runner = execute_tree(self.tree(nodes, ['obs', 'select']), STATE, self.shared)
        self.assertEqual(next(runner), obs)
        result = self.observed(obs, None, 'NOT_FOUND')
        self.assertEqual(runner.send(result)['outcome'], 'blocked')
        self.rejects(lambda: resolve(result_ref('obs', 'data', 'value'), {'obs': result}))

    def test_23_model_request_contains_no_private_case_metadata(self):
        case = deepcopy(self.base_case)
        case.update(hidden_environment={'future': '秘密'}, expected={'answer': '秘密'},
                    reference_trace=[{'answer': '秘密'}], metadata={'split': 'heldout'})
        request = make_request('mock', 'step', make_step_input(case))
        dynamic = json.loads(request['messages'][-1]['content'])
        forbidden = {'hidden_environment', 'expected', 'reference_trace', 'metadata',
                     'split', 'family_id', 'contrast_group_id', 'user_reply_script'}
        def visit(value):
            if isinstance(value, dict):
                self.assertFalse(forbidden & set(value))
                for item in value.values(): visit(item)
            elif isinstance(value, list):
                for item in value: visit(item)
        visit(dynamic)
        self.assertNotIn('秘密', json.dumps(dynamic, ensure_ascii=False))

    def test_24_wait_pending_rejects_say_or_finish(self):
        context, pending, _, _, _ = self.waiting()
        for decision in [call('SAY', text='时间到了'),
                         {'decision': 'FINISH', 'outcome': 'completed', 'message': '完成'}]:
            output = {'protocol_version': VERSION, 'task_id': context['task_id'],
                      'context_revision': context['context_revision'], **decision}
            self.rejects(lambda: accept_step_output(pending, output, self.shared))

    def test_25_blank_card_and_missing_card_remain_distinct(self):
        decision = observation('READ_TEXT', 'SINGLE', '通知卡', KITCHEN)
        state = {'current_location_id': 'kitchen_left_upper', 'motion_status': 'stopped'}
        self.concrete(decision, state)
        empty = self.observed(decision, '', state=state)
        absent = self.observed(decision, None, 'NOT_FOUND', state)
        check_result(decision, empty, state, self.shared)
        check_result(decision, absent, state, self.shared)
        self.assertNotEqual(empty['data']['summary'], absent['data']['summary'])

    def test_26_single_presence_resolved_means_true(self):
        decision = self.concrete(observation('PRESENCE', 'SINGLE', '妈妈'))
        good = self.observed(decision, True)
        check_result(decision, good, STATE, self.shared)
        bad = deepcopy(good); bad['data']['value'] = False
        self.rejects(lambda: check_result(decision, bad, STATE, self.shared))

    def test_27_wait_result_requires_success_not_dispatch_receipt(self):
        decision = self.concrete(call('WAIT', duration_seconds=60))
        feedback = {'status': 'ACCEPTED', 'data': {'elapsed_seconds': 60,
                    'completion_reason': 'DURATION_ELAPSED'}, 'robot_state': deepcopy(STATE)}
        self.rejects(lambda: check_result(decision, feedback, STATE, self.shared))

    def test_28_foreign_target_attributes_are_not_added_to_summary(self):
        decision = observation('ACTIVITY_DESCRIPTION', 'SINGLE', '孩子')
        feedback = self.observed(decision, [{'target_ref': '孩子', 'description': '在画画'}])
        self.assertIn('画画', feedback['data']['summary'])
        for invented in ['开心', '难过', '妈妈', '红衣服']:
            self.assertNotIn(invented, feedback['data']['summary'])

    def test_29_follow_slots_can_arrive_stop_before_target(self):
        spec = {'kind': 'FOLLOW_PARAMS', 'requested_fields': ['target_ref', 'stop_condition'],
                'known_values': {}}
        self.assertIsNone(accumulate_reply(['五分钟后停'], spec, self.shared))
        value = accumulate_reply(['五分钟后停', '跟红衣服的人'], spec, self.shared)
        self.assertEqual(value, {'target_ref': '红衣服的人',
                                'stop_condition': {'kind': 'DURATION', 'duration_seconds': 300}})

    def test_30_negative_or_unsupported_stop_is_not_positive_duration(self):
        spec = {'kind': 'FOLLOW_PARAMS', 'requested_fields': ['stop_condition'],
                'known_values': {'target_ref': '当前发出指令的用户'}}
        for text in ['-1秒后停', '负一分钟后停', '等目标停下', '至少五分钟再到书房']:
            with self.subTest(text=text):
                try:
                    value = accumulate_reply([text], spec, self.shared)
                except OutOfScopeInput:
                    continue
                self.assertIsNone(value)

    def test_31_same_time_slice_never_reads_future_facts(self):
        from observation_fixtures import read_observation
        args = observation()['args']
        def scene(count):
            return {VIEW: {'facts': {'people_count': count}}}
        hidden = {'scenes_by_view': scene(1), 'time_slices': [
            {'at_seconds': 60, 'scenes_by_view': scene(0)},
            {'at_seconds': 120, 'scenes_by_view': scene(3)}]}
        self.assertEqual(read_observation(hidden, args, 0), ('RESOLVED', 1))
        self.assertEqual(read_observation(hidden, args, 59.99), ('RESOLVED', 1))
        self.assertEqual(read_observation(hidden, args, 60), ('RESOLVED', 0))
        self.assertEqual(read_observation(hidden, args, 119.99), ('RESOLVED', 0))
        self.assertEqual(read_observation(hidden, args, 120), ('RESOLVED', 3))

    def test_32_absent_observation_fact_is_not_zero(self):
        from observation_fixtures import read_observation
        with self.assertRaises(ValueError):
            read_observation({'scenes_by_view': {}}, observation()['args'], 0)

    def test_33_bt_cannot_reference_sibling_branch_result(self):
        nodes = [
            {'id': 'guard1', 'type': 'CONDITION', 'condition': {'op': 'EQ', 'left': 1, 'right': 1}},
            {'id': 'guard2', 'type': 'CONDITION', 'condition': {'op': 'EQ', 'left': 1, 'right': 2}},
            {'id': 'seen', 'type': 'ACTION', 'skill': 'OBSERVE', 'args': observation()['args']},
            {'id': 'branch1', 'type': 'SEQUENCE', 'children': ['guard1', 'seen']},
            {'id': 'branch2', 'type': 'SEQUENCE', 'children': ['guard2']},
            {'id': 'select', 'type': 'SELECTOR', 'children': ['branch1', 'branch2']},
            {'id': 'say', 'type': 'ACTION', 'skill': 'SAY',
             'args': {'text': result_ref('seen', 'data', 'summary')}},
            {'id': 'done', 'type': 'END', 'outcome': 'completed', 'message': '完成'}]
        self.rejects(lambda: validate_tree(self.tree(nodes, ['select', 'say', 'done'])))

    def test_34_completed_ask_cannot_emit_a_second_success(self):
        _, pending, _ = self.pending({'decision': 'ASK', 'question': '等待多少秒？',
                                      'reply_spec': {'kind': 'NUMBER', 'quantity': 'DURATION_SECONDS'}})
        updated, feedback = collect_ask_reply(pending, '60秒', self.shared)
        self.assertEqual(len(updated['events']), 1)
        self.assertIsNotNone(feedback)
        self.rejects(lambda: collect_ask_reply(pending, '60秒', self.shared))


if __name__ == '__main__':
    unittest.main()
