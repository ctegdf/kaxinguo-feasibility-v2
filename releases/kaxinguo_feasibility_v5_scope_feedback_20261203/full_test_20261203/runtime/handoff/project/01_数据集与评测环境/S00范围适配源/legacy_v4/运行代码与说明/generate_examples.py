"""Build current requests and examples using only public inputs/completed events."""
from copy import deepcopy
from pathlib import Path
import json

from adapters import (make_bt_input, make_step_input, make_request,
                      accept_step_output, append_completed_event)
from protocol import VERSION, validate

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / '提示词与接口配置' / 'example'
DATA = ROOT / '数据集及参考计划'


def write(name, value):
    EXAMPLES.mkdir(parents=True, exist_ok=True)
    (EXAMPLES / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def has_unsupported_follow_stop(case):
    for item in case.get('reference_trace', []):
        decision = item.get('decision', {})
        if decision.get('decision') != 'CALL' or decision.get('skill') != 'FOLLOW':
            continue
        stop = decision.get('args', {}).get('stop_condition', {})
        parts = stop.get('conditions', []) if stop.get('kind') == 'ANY_OF' else [stop]
        if any(part.get('kind') == 'USER_STOP' for part in parts):
            return True
    return False


def main():
    public = json.loads((DATA / 'test_inputs.json').read_text(encoding='utf-8'))['cases']
    private = {case['test_id']: case for case in json.loads(
        (DATA / 'validation_data.json').read_text(encoding='utf-8'))['cases']}
    shared = json.loads((ROOT / '提示词与接口配置' / 'shared_context.json').read_text(encoding='utf-8'))
    case = public[0]
    for architecture, dynamic in [('bt', make_bt_input(case)), ('step', make_step_input(case))]:
        write(f'{architecture}_initial_input.json', dynamic)
        for transport in ('sdk', 'http'):
            write(f'{architecture}_{transport}_request.json',
                  make_request('MODEL_NAME_TO_SET', architecture, dynamic, transport=transport))
    # An ASK result is exposed only after the corresponding public decision.
    case = next(case for case in public if case.get('metadata', {}).get('split') != 'heldout'
                and not has_unsupported_follow_stop(private[case['test_id']])
                and any(item['decision']['decision'] == 'ASK'
                        for item in private[case['test_id']]['reference_trace'][:-1]))
    context = make_step_input(case)
    trace = private[case['test_id']]['reference_trace']
    for index, item in enumerate(trace[:-1]):
        output = {'protocol_version': VERSION, 'task_id': context['task_id'],
                  'context_revision': context['context_revision'], **item['decision']}
        pending, decision = accept_step_output(context, output, shared)
        context = append_completed_event(pending, decision, item['feedback'], shared)
        if decision['decision'] == 'ASK':
            write('step_after_reply_simulated_input.json', context)
            output = {'protocol_version': VERSION, 'task_id': context['task_id'],
                      'context_revision': context['context_revision'], **trace[index + 1]['decision']}
            validate('step_output', output)
            write('step_after_reply_example_output.json', output)
            break
    # Each entry is one valid call and its actual completed result, never future facts.
    examples = {}
    for case in private.values():
        if case.get('metadata', {}).get('split') == 'heldout' or has_unsupported_follow_stop(case):
            continue
        for item in case['reference_trace']:
            decision = item['decision']
            if decision['decision'] != 'CALL':
                continue
            skill = decision['skill']
            if skill == 'OBSERVE':
                key = 'OBSERVE_' + decision['args']['query']['answer_type'] + '_' + item['feedback']['data']['resolution']
            elif skill == 'FOLLOW':
                key = 'FOLLOW_' + decision['args']['stop_condition']['kind']
            elif skill == 'MOVE_RELATIVE':
                key = 'MOVE_RELATIVE_' + decision['args']['motion']
            else:
                key = skill
            if key not in examples:
                validate('decision', decision)
                validate('result', item['feedback'])
                examples[key] = {'decision': deepcopy(decision), 'completed_result': deepcopy(item['feedback'])}
    write('skill_completed_examples.json', examples)
    write('follow_any_of_contract_examples.json', {
        'authorship': 'SYNTHETIC_CONTRACT_EXAMPLES_NOT_MODEL_TRAJECTORIES',
        'ask_known_stop_examples': [
            {'decision': {'decision': 'ASK', 'question': '要跟随谁？', 'reply_spec': {
                'kind': 'FOLLOW_PARAMS', 'requested_fields': ['target_ref'],
                'known_values': {'stop_condition': {'kind': 'ANY_OF', 'conditions': [
                    {'kind': 'DURATION', 'duration_seconds': 60},
                    {'kind': 'REACH_LOCATION', 'location_id': 'study_top_right'}]}}}}},
            {'decision': {'decision': 'ASK', 'question': '要跟随谁？', 'reply_spec': {
                'kind': 'FOLLOW_PARAMS', 'requested_fields': ['target_ref'],
                'known_values': {'stop_condition': {'kind': 'ANY_OF', 'conditions': [
                    {'kind': 'REACH_LOCATION', 'location_id': 'study_top_right'},
                    {'kind': 'DURATION', 'duration_seconds': 60}]}}}}},
        ],
        'examples': [
            {
                'decision': {'decision': 'CALL', 'skill': 'FOLLOW', 'args': {
                    'target_ref': '穿红衣服的人', 'stop_condition': {'kind': 'ANY_OF', 'conditions': [
                        {'kind': 'DURATION', 'duration_seconds': 60},
                        {'kind': 'REACH_LOCATION', 'location_id': 'study_top_right'}]}}},
                'completed_result': {'status': 'SUCCESS', 'data': {
                    'followed_target_ref': '穿红衣服的人', 'completion_reason': 'REACHED_LOCATION',
                    'triggered_condition_index': 1, 'arrived_location_id': 'study_top_right'},
                    'robot_state': {'current_location_id': 'study_top_right', 'motion_status': 'stopped'}}
            },
            {
                'decision': {'decision': 'CALL', 'skill': 'FOLLOW', 'args': {
                    'target_ref': '穿红衣服的人', 'stop_condition': {'kind': 'ANY_OF', 'conditions': [
                        {'kind': 'REACH_LOCATION', 'location_id': 'study_top_right'},
                        {'kind': 'DURATION', 'duration_seconds': 60}]}}},
                'completed_result': {'status': 'SUCCESS', 'data': {
                    'followed_target_ref': '穿红衣服的人', 'completion_reason': 'REACHED_LOCATION',
                    'triggered_condition_index': 0, 'arrived_location_id': 'study_top_right'},
                    'robot_state': {'current_location_id': 'study_top_right', 'motion_status': 'stopped'}}
            }
        ]
    })


if __name__ == '__main__':
    main()
