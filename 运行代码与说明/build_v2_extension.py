"""Build public v2 extension cases from explicit goals and private event scripts.

Plans come from public task IDs. Only the evaluator oracle reads hidden scripts.
The original 48 migrated cases are preserved with their IDs and wording.
"""
from copy import deepcopy
from pathlib import Path
import json

from build_reference_plans import make_plan
from migrate_v2_data import migrate
from protocol import VERSION, execute_tree
from verify_release import SemanticOracle

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / '数据集及参考计划'
SHARED = ROOT / '提示词与接口配置' / 'shared_context.json'
LIVING = 'living_room_bottom_center'
STUDY = 'study_top_right'

# Each variant changes only hidden replies or completed-event timing/position.
TASKS = {
    'task_011': ('跟随穿红衣服的人，直到机器人到书房为止。', [('明确人物和地点', {})]),
    'task_012': ('跟随那只狗五分钟。', [('狗与五分钟', {'follow_events': [{'end_location_id': 'UNLOCALIZED'}]})]),
    'task_013': ('跟随那只猫三十秒。', [('猫与三十秒', {'follow_events': [{'end_location_id': 'UNLOCALIZED'}]})]),
    'task_014': ('跟随前方的移动机器人，直到机器人到书房为止。', [('移动机器人与地点', {})]),
    'task_015': ('跟随书房里两个人中的一个，到书房停下；请先问我具体跟谁。', [
        ('选择红衣人物', {'replies': [['跟红衣服的人']]}),
        ('选择蓝衣人物', {'replies': [['跟蓝衣服的人']]})]),
    'task_016': ('跟着我，结束条件由我补充。', [
        ('补充地点停止', {'replies': [['到书房停']]}),
        ('补充时长停止', {'replies': [['五分钟后停']], 'follow_events': [{'end_location_id': 'UNLOCALIZED'}]})]),
    'task_017': ('跟随我随后指定的对象，按我随后指定的条件停止。', [
        ('两轮补齐对象和停止条件', {'replies': [['跟红衣服的人', '到书房停']]})]),
    'task_018': ('跟着我五分钟，然后回客厅。', [
        ('计时结束已在客厅', {'follow_events': [{'end_location_id': LIVING}]}),
        ('计时结束位置未知', {'follow_events': [{'end_location_id': 'UNLOCALIZED'}]})]),
    'task_019': ('跟着我直到我说停，然后告诉我已经停下。', [
        ('用户停止后播报', {'follow_events': [{'user_stop_after_seconds': 12,
            'user_stop_text': '停下', 'end_location_id': 'UNLOCALIZED'}]})]),
    'task_020': ('跟随穿红衣服的人，机器人到书房或五分钟后先发生哪个就停，并告诉我原因。', [
        ('地点先到', {'follow_events': [{'reach_after_seconds': 60, 'end_location_id': STUDY}]}),
        ('时长先到', {'follow_events': [{'reach_after_seconds': 400, 'end_location_id': 'UNLOCALIZED'}]})]),
    'task_021': ('跟着我，机器人到书房、五分钟到或我说停，任一先发生就停止。', [
        ('用户停止先触发', {'follow_events': [{'reach_after_seconds': 60,
            'user_stop_after_seconds': 20, 'user_stop_text': '停止跟随', 'end_location_id': 'UNLOCALIZED'}]}),
        ('同一时刻地点和用户停止', {'follow_events': [{'reach_after_seconds': 60,
            'user_stop_after_seconds': 60, 'user_stop_text': '停止跟随', 'end_location_id': STUDY}]})]),
    'task_022': ('向前走一米。', [
        ('前进一米后位置未知', {}),
        ('前进一米后仍在客厅', {'relative_motion_results': [{'end_location_id': LIVING}]})]),
    'task_023': ('后退五十厘米。', [('后退半米', {})]),
    'task_024': ('原地右转九十度。', [('顺时针九十度', {})]),
    'task_025': ('先原地逆时针转半圈，再顺时针转两圈。', [('半圈和两圈', {})]),
    'task_026': ('向前走，距离先问我。', [('询问距离', {'replies': [['50厘米']]})]),
    'task_027': ('原地转九十度，方向先问我。', [
        ('选择左转', {'replies': [['左转']]}), ('选择右转', {'replies': [['右转']]})]),
    'task_028': ('先原地左转九十度，再前进一米。', [('旋转后平移', {})]),
    'task_029': ('先前进一米，再后退一米。', [('两次运动不抵消', {})]),
    'task_030': ('前进一米，然后去书房观察人数。', [
        ('平移后已在书房', {'relative_motion_results': [{'end_location_id': STUDY}]}),
        ('平移后位置未知', {'relative_motion_results': [{'end_location_id': 'UNLOCALIZED'}]})]),
    'task_031': ('先前进一米，再跟随穿红衣服的人到书房，然后播报到达。', [('运动跟随播报', {})]),
    'task_032': ('跟着我一分钟，再后退半米，然后去书房观察人数。', [
        ('跟随后运动与观察', {'follow_events': [{'end_location_id': 'UNLOCALIZED'}]})]),
    'task_033': ('跟随穿红衣服的人，机器人到客厅就停止。', [
        ('开始时已在停止地点', {})]),
    'task_034': ('前进零米，不做其他动作。', [('零位移不调用技能', {})]),
    'task_035': ('后退负一米；先问我改成多少米，再执行。', [
        ('负量先澄清', {'replies': [['1米']]})]),
}


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main():
    if VERSION == 'kaxinguo_feasibility_v3':
        from build_single_task_suite import build
        return build()
    shared = json.loads(SHARED.read_text(encoding='utf-8'))
    test = json.loads((DATA / 'test_inputs.json').read_text(encoding='utf-8'))
    val = json.loads((DATA / 'validation_data.json').read_text(encoding='utf-8'))
    coverage = json.loads((DATA / 'coverage_summary.json').read_text(encoding='utf-8'))
    template = json.loads((DATA / 'model_results_template.json').read_text(encoding='utf-8'))
    original_public = next(case for case in test['cases'] if case['test_id'] == 'episode_001')
    original_private = next(case for case in val['cases'] if case['test_id'] == 'episode_001')
    test['cases'] = [c for c in test['cases'] if int(c['test_id'].split('_')[-1]) <= 48]
    val['cases'] = [migrate(c) for c in val['cases']
                    if int(c['test_id'].split('_')[-1]) <= 48]
    val['task_expectations'] = [x for x in val['task_expectations'] if x['task_id'] not in TASKS]
    coverage['goals'] = [x for x in coverage['goals'] if x['task_id'] not in TASKS]
    template['cases'] = [x for x in template['cases'] if int(x['test_id'].split('_')[-1]) <= 48]
    next_id = 49
    for task_id, (instruction, variants) in TASKS.items():
        plan = make_plan(task_id)
        ask_nodes = [node for node in plan['behavior_tree']['nodes'] if node['type'] == 'ASK']
        ids = []
        for label, setup in variants:
            test_id = f'episode_{next_id:03d}'
            next_id += 1
            ids.append(test_id)
            public = deepcopy(original_public)
            public['test_id'], public['task_id'] = test_id, task_id
            payload = public['payload']
            payload['Task'].update(task_id=task_id, instruction=instruction,
                                   constraints=[], completion_description=None)
            payload['Task']['resolved_entities'] = {
                'locations': [{'mention': '客厅', 'location_id': LIVING},
                              {'mention': '书房', 'location_id': STUDY}],
                'return_location_id': LIVING if task_id == 'task_018' else None,
                'follow_target_ref': None}
            public['payload'] = payload
            private = {'test_id': test_id, 'task_id': task_id, 'scenario_label': label,
                'hidden_environment': {
                    'data_visibility': 'EVALUATOR_ONLY',
                    'scene_source': 'AUTHOR_DEFINED_SYNTHETIC_FACTS_NOT_MAP_INFERENCE',
                    'scenes_by_view': deepcopy(original_private['hidden_environment']['scenes_by_view']),
                    'user_reply_script': []},
                'expected': {}, 'reference_trace': []}
            hidden = private['hidden_environment']
            for key in ('follow_events', 'relative_motion_results'):
                if key in setup:
                    hidden[key] = deepcopy(setup[key])
            for index, turns in enumerate(setup.get('replies', [])):
                hidden['user_reply_script'].append({'text': turns[-1], 'turns': turns,
                    'reply_spec': deepcopy(ask_nodes[index]['reply_spec']),
                    'release_after': {'robot_location_id': LIVING,
                                      'required_observations': [], 'required_reports': []}})
            oracle = SemanticOracle(private, payload, shared)
            runner = execute_tree(plan, payload['Robot_State'], shared)
            decision = next(runner)
            while True:
                result = oracle.step(decision)
                private['reference_trace'].append({'step': len(private['reference_trace']) + 1,
                    'event_id': f'event_{len(private["reference_trace"]) + 1:03d}',
                    'decision': deepcopy(decision), 'feedback': deepcopy(result)})
                try:
                    decision = runner.send(result)
                except StopIteration:
                    break
            trace = private['reference_trace']
            follow = next((item['decision']['args']['target_ref'] for item in trace
                           if item['decision'].get('skill') == 'FOLLOW'), None)
            private['expected'] = {'outcome_id': 'V2_' + task_id.upper(),
                'terminal_location_id': oracle.state['current_location_id'], 'must_finish': True,
                'semantic_checks': [instruction], 'forbidden_move_destinations': [],
                'forbidden_speech_locations': [], 'expected_follow_target_ref': follow,
                'expected_user_question_count': len(hidden['user_reply_script']),
                'reference_skill_calls': sum(item['decision']['decision'] == 'CALL' for item in trace),
                'terminal_outcome': 'completed',
                'reference_control_calls': sum(item['decision']['decision'] != 'CALL' for item in trace),
                'reference_total_decisions': len(trace)}
            test['cases'].append(public)
            val['cases'].append(private)
            record = deepcopy(template['cases'][0])
            record['test_id'], record['task_id'] = test_id, task_id
            template['cases'].append(record)
        val['task_expectations'].append({'task_id': task_id, 'category_id': task_id.upper(),
            'category': 'FOLLOW与相对运动协议拓展',
            'branch_specification': [{'outcome_id': 'V2_' + task_id.upper(),
                                      'condition': '由场景事件决定', 'required_behavior': instruction}],
            'evaluation_criteria': [instruction], 'test_ids': ids})
        coverage['goals'].append({'task_id': task_id, 'category_id': task_id.upper(),
                                 'category': 'FOLLOW与相对运动协议拓展',
                                 'scenario_count': len(ids), 'test_ids': ids})
    total = len(test['cases'])
    for data in (test, val):
        data['protocol_version'] = VERSION
        data['dataset_id'] = 'home_branch_planning_dataset_v4'
        data['test_cases'], data['unique_goals'] = total, len({c['task_id'] for c in test['cases']})
        data['change_note'] = 'V2 adds FOLLOW stop conditions, relative motion, clarification and event fixtures.'
    test['shared_context'] = shared
    test['usage']['repeated_inputs'] = (f'{total}个情境对应{test["unique_goals"]}个目标；'
                                        '同目标初始输入相同，实际反馈不同。')
    val['evaluation_protocol'].update({key: deepcopy(value) for key, value in
                                       shared['Shared_Protocol'].items()})
    val['evaluation_protocol']['split_rule'] = (
        f'同一 task_id 的全部情境必须在同一数据分区；{total}条是'
        f'{test["unique_goals"]}个目标的分支覆盖样本，不是独立任务。')
    val['evaluation_protocol']['success_denominators'] = (
        f'同时报告{total}情境结果和{test["unique_goals"]}目标各自全部情境通过情况；'
        '没有独立留出集，不声称泛化能力。')
    coverage['dataset_id'] = 'home_branch_planning_dataset_v4'
    coverage['scenarios'], coverage['unique_goals'] = total, test['unique_goals']
    template['protocol_version'] = VERSION
    write(DATA / 'test_inputs.json', test)
    write(DATA / 'validation_data.json', val)
    write(DATA / 'coverage_summary.json', coverage)
    write(DATA / 'model_results_template.json', template)


if __name__ == '__main__':
    main()
