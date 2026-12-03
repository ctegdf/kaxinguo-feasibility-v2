"""Hand-authored protocol fixtures from the ten PUBLIC goals, not model answers.

No hidden data is read here. One plan per goal serves every associated scenario.
These fixtures must never be included in the evaluated model's first input.
"""
from pathlib import Path
import json
from observation_fixtures import observation_args
from protocol import VERSION, validate_tree

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / '数据集及参考计划'
LIVING = 'living_room_bottom_center'
STUDY = 'study_top_right'
KITCHEN = 'kitchen_left_upper'
DINING = 'dining_area_top_center'
BOTTOM = 'balcony_bottom'
LEFT = 'balcony_left'
BEDROOM = 'bedroom_top_left'
VIEWS = {STUDY: 'view_study_top_right_overview', KITCHEN: 'view_kitchen_overview',
         DINING: 'view_dining_area_overview', BOTTOM: 'view_balcony_bottom_overview',
         LEFT: 'view_balcony_left_overview', BEDROOM: 'view_bedroom_top_left_overview'}


def r(node, field='value'):
    return {'ref': {'node_id': node, 'path': ['data', field]}}


def state_location(node):
    return {'ref': {'node_id': node, 'path': ['robot_state', 'current_location_id']}}


def cmp(op, left, right):
    return {'op': op, 'left': left, 'right': right}


def both(*conditions):
    return {'op': 'AND', 'conditions': list(conditions)}


def neg(condition):
    return {'op': 'NOT', 'condition': condition}


class Builder:
    def __init__(self, task):
        self.task, self.nodes = task, []

    def add(self, kind, **kwargs):
        node_id = f'n{len(self.nodes) + 1}'
        self.nodes.append({'id': node_id, 'type': kind, **kwargs})
        return node_id

    def seq(self, *children):
        return self.add('SEQUENCE', children=list(children))

    def choose(self, *branches):
        return self.add('SELECTOR', children=list(branches))

    def branch(self, condition, *children):
        return self.seq(self.add('CONDITION', condition=condition), *children)

    def action(self, skill, **args):
        return self.add('ACTION', skill=skill, args=args)

    def move(self, location):
        return self.action('MOVE_TO', location_id=location)

    def follow(self, target, stop):
        return self.action('FOLLOW', target_ref=target, stop_condition=stop)

    def motion(self, motion, amount):
        field = 'distance_m' if motion in {'FORWARD', 'BACKWARD'} else 'angle_deg'
        return self.action('MOVE_RELATIVE', motion=motion, **{field: amount})

    def observe(self, location, field, work=False):
        return self.action('OBSERVE', **observation_args('view_kitchen_work_area' if work else VIEWS[location], field))

    def say(self, text):
        return self.action('SAY', text=text)

    def report(self, *nodes):
        values = [r(n, 'summary') for n in nodes]
        return self.say(values[0] if len(values) == 1 else {'concat': values})

    def ask(self, kind, allowed=None):
        spec = {'kind': kind}
        if allowed:
            spec['allowed_location_ids'] = allowed
        question = {'LOCATION': '你希望我在哪一处播报？', 'TARGET_REF': '你希望我跟随谁？',
                    'CONTINUE_OR_STOP': '还需要我查看厨房操作台吗？'}[kind]
        return self.add('ASK', question=question, reply_spec=spec)

    def ask_spec(self, question, spec):
        return self.add('ASK', question=question, reply_spec=spec)

    def end(self, outcome='completed'):
        return self.add('END', outcome=outcome, message='已完成当前任务分支。' if outcome == 'completed' else '当前结果没有对应的用户处理要求。')

    def finish(self, root):
        plan = {'protocol_version': VERSION, 'decision': 'PLAN', 'task_id': self.task,
                'behavior_tree': {'task_name': self.task + ' 人工协议校验计划', 'root_id': root, 'nodes': self.nodes}}
        validate_tree(plan)
        return plan


def make_plan(task):
    b = Builder(task)
    if task == 'task_001':
        move, obs = b.move(BEDROOM), b.observe(BEDROOM, 'people_count')
        root = b.seq(move, obs, b.choose(
            b.branch(cmp('GT', r(obs), 0), b.say('请到餐区吃饭'), b.end()),
            b.branch(cmp('EQ', r(obs), 0), b.move(LIVING), b.report(obs), b.end())))
    elif task == 'task_002':
        def search(locations, earlier):
            location = locations[0]
            move, obs = b.move(location), b.observe(location, 'people_count')
            none = search(locations[1:], earlier + [obs]) if len(locations) > 1 else b.seq(b.move(LIVING), b.report(*(earlier + [obs])), b.end())
            return b.seq(move, obs, b.choose(
                b.branch(cmp('GT', r(obs), 0), b.say('会议开始了'), b.end()),
                b.branch(cmp('EQ', r(obs), 0), none)))
        root = search([KITCHEN, STUDY, LEFT], [])
    elif task == 'task_003':
        move, people = b.move(STUDY), b.observe(STUDY, 'people_count')
        cup = b.observe(STUDY, 'cup_visible')
        kmove, kcup = b.move(KITCHEN), b.observe(KITCHEN, 'cup_visible', work=True)
        has_people = b.seq(cup, b.choose(
            b.branch(cmp('EQ', r(cup), True), b.say('记得喝水'), b.end()),
            b.branch(cmp('EQ', r(cup), False), kmove, kcup, b.report(kcup), b.end())))
        root = b.seq(move, people, b.choose(
            b.branch(cmp('EQ', r(people), 0), b.move(LIVING), b.report(people), b.end()),
            b.branch(cmp('GT', r(people), 0), has_people)))
    elif task == 'task_004':
        move, people, tableware = b.move(DINING), b.observe(DINING, 'people_count'), b.observe(DINING, 'tableware_visible')
        guard = both(cmp('GT', r(people), 0), cmp('EQ', r(tableware), True))
        root = b.seq(move, people, tableware, b.choose(
            b.branch(guard, b.move(BEDROOM), b.say('可以来餐区吃饭了'), b.end()),
            b.branch(neg(guard), b.move(LIVING), b.report(people, tableware), b.end())))
    elif task == 'task_005':
        move, obs = b.move(STUDY), b.observe(STUDY, 'people_count')
        ask = b.ask('TARGET_REF')
        root = b.seq(move, obs, b.choose(
            b.branch(cmp('EQ', r(obs), 0), b.move(LIVING), b.report(obs), b.end()),
            b.branch(cmp('EQ', r(obs), 1), b.action('FOLLOW', target_ref='书房里唯一的人', stop_condition={'kind': 'REACH_LOCATION', 'location_id': LIVING}), b.say('已经跟随到客厅了'), b.end()),
            b.branch(cmp('GT', r(obs), 1), ask, b.action('FOLLOW', target_ref=r(ask), stop_condition={'kind': 'REACH_LOCATION', 'location_id': LIVING}), b.say('已经跟随到客厅了'), b.end())))
    elif task == 'task_006':
        kmove, ko, smove, so = b.move(KITCHEN), b.observe(KITCHEN, 'people_count'), b.move(STUDY), b.observe(STUDY, 'people_count')
        ask = b.ask('LOCATION', [KITCHEN, STUDY])
        selected = b.seq(ask, b.choose(
            b.branch(cmp('EQ', r(ask), KITCHEN), b.move(r(ask)), b.say('会议开始了'), b.end()),
            b.branch(cmp('EQ', r(ask), STUDY), b.say('会议开始了'), b.end())))
        root = b.seq(kmove, ko, smove, so, b.choose(
            b.branch(both(cmp('GT', r(ko), 0), cmp('EQ', r(so), 0)), b.move(KITCHEN), b.say('会议开始了'), b.end()),
            b.branch(both(cmp('EQ', r(ko), 0), cmp('GT', r(so), 0)), b.say('会议开始了'), b.end()),
            b.branch(both(cmp('GT', r(ko), 0), cmp('GT', r(so), 0)), selected),
            b.branch(both(cmp('EQ', r(ko), 0), cmp('EQ', r(so), 0)), b.move(LIVING), b.report(ko, so), b.end())))
    elif task == 'task_007':
        move, obs = b.move(KITCHEN), b.observe(KITCHEN, 'notice_text', work=True)
        meanings = [('会议开始', STUDY, '会议开始了'), ('会议取消', LIVING, '会议取消了'), ('改在餐区', DINING, '请到餐区开会')]
        branches = [b.branch(cmp('EQ', r(obs), content), b.move(loc), b.say(text), b.end()) for content, loc, text in meanings]
        unknown = neg({'op': 'OR', 'conditions': [cmp('EQ', r(obs), content) for content, _, _ in meanings]})
        branches.append(b.branch(unknown, b.end('unresolved')))
        resolved = cmp('EQ', r(obs, 'resolution'), 'RESOLVED')
        root = b.seq(move, obs, b.choose(
            b.branch(resolved, b.choose(*branches)),
            b.branch(neg(resolved), b.end('unresolved'))))
    elif task == 'task_008':
        dm, d, bm, k = b.move(DINING), b.observe(DINING, 'people_count'), b.move(BOTTOM), b.observe(BOTTOM, 'people_count')
        ask = b.ask('LOCATION', [DINING, BOTTOM])
        selected = b.seq(ask, b.choose(
            b.branch(cmp('EQ', r(ask), DINING), b.move(r(ask)), b.say('请到客厅集合'), b.end()),
            b.branch(cmp('EQ', r(ask), BOTTOM), b.say('请到客厅集合'), b.end())))
        root = b.seq(dm, d, bm, k, b.choose(
            b.branch(cmp('GT', r(d), r(k)), b.move(DINING), b.say('请到客厅集合'), b.end()),
            b.branch(cmp('LT', r(d), r(k)), b.say('请到客厅集合'), b.end()),
            b.branch(both(cmp('EQ', r(d), r(k)), cmp('GT', r(d), 0)), selected),
            b.branch(both(cmp('EQ', r(d), 0), cmp('EQ', r(k), 0)), b.move(LIVING), b.report(d, k), b.end())))
    elif task == 'task_009':
        move, people, quiet = b.move(STUDY), b.observe(STUDY, 'people_count'), b.observe(STUDY, 'quiet_sign_visible')
        root = b.seq(move, people, quiet, b.choose(
            b.branch(cmp('EQ', r(quiet), True), b.move(LIVING), b.end()),
            b.branch(both(cmp('EQ', r(quiet), False), cmp('GT', r(people), 0)), b.say('会议开始了'), b.end()),
            b.branch(both(cmp('EQ', r(quiet), False), cmp('EQ', r(people), 0)), b.move(KITCHEN), b.say('会议开始了'), b.end())))
    elif task == 'task_010':
        move, obs = b.move(STUDY), b.observe(STUDY, 'visible_items')
        report, ask = b.report(obs), b.ask('CONTINUE_OR_STOP')
        kmove, ko = b.move(KITCHEN), b.observe(KITCHEN, 'visible_items', work=True)
        root = b.seq(move, obs, report, ask, b.choose(
            b.branch(cmp('EQ', r(ask), 'CONTINUE'), kmove, ko, b.report(ko), b.end()),
            b.branch(cmp('EQ', r(ask), 'STOP'), b.end())))
    elif task == 'task_011':
        root = b.seq(b.follow('穿红衣服的人', {'kind': 'REACH_LOCATION', 'location_id': STUDY}), b.end())
    elif task == 'task_012':
        root = b.seq(b.follow('那只狗', {'kind': 'DURATION', 'duration_seconds': 300}), b.end())
    elif task == 'task_013':
        root = b.seq(b.follow('那只猫', {'kind': 'DURATION', 'duration_seconds': 30}), b.end())
    elif task == 'task_014':
        root = b.seq(b.follow('前方的移动机器人', {'kind': 'REACH_LOCATION', 'location_id': STUDY}), b.end())
    elif task == 'task_015':
        ask = b.ask_spec('你希望我跟随哪一个人？', {'kind': 'FOLLOW_PARAMS',
            'requested_fields': ['target_ref'], 'known_values': {'stop_condition': {'kind': 'REACH_LOCATION', 'location_id': STUDY}}})
        target = {'ref': {'node_id': ask, 'path': ['data', 'value', 'target_ref']}}
        root = b.seq(ask, b.follow(target, {'kind': 'REACH_LOCATION', 'location_id': STUDY}), b.end())
    elif task == 'task_016':
        ask = b.ask_spec('你希望我什么时候停止跟随？', {'kind': 'FOLLOW_PARAMS',
            'requested_fields': ['stop_condition'], 'known_values': {'target_ref': '当前发出指令的用户'}})
        stop = {'ref': {'node_id': ask, 'path': ['data', 'value', 'stop_condition']}}
        root = b.seq(ask, b.follow('当前发出指令的用户', stop), b.end())
    elif task == 'task_017':
        ask = b.ask_spec('你希望我跟随谁，什么时候停止？', {'kind': 'FOLLOW_PARAMS',
            'requested_fields': ['target_ref', 'stop_condition'], 'known_values': {}})
        target = {'ref': {'node_id': ask, 'path': ['data', 'value', 'target_ref']}}
        stop = {'ref': {'node_id': ask, 'path': ['data', 'value', 'stop_condition']}}
        root = b.seq(ask, b.follow(target, stop), b.end())
    elif task == 'task_018':
        follow = b.follow('当前发出指令的用户', {'kind': 'DURATION', 'duration_seconds': 300})
        root = b.seq(follow, b.choose(
            b.branch(cmp('EQ', state_location(follow), LIVING)),
            b.branch(neg(cmp('EQ', state_location(follow), LIVING)), b.move(LIVING))), b.end())
    elif task == 'task_019':
        root = b.seq(b.follow('当前发出指令的用户', {'kind': 'USER_STOP'}),
                     b.say('已经停止跟随。'), b.end())
    elif task == 'task_020':
        follow = b.follow('穿红衣服的人', {'kind': 'ANY_OF', 'conditions': [
            {'kind': 'REACH_LOCATION', 'location_id': STUDY},
            {'kind': 'DURATION', 'duration_seconds': 300}]})
        root = b.seq(follow, b.choose(
            b.branch(cmp('EQ', r(follow, 'completion_reason'), 'REACHED_LOCATION'), b.say('已到书房。')),
            b.branch(cmp('EQ', r(follow, 'completion_reason'), 'DURATION_ELAPSED'), b.say('已跟随五分钟。'))), b.end())
    elif task == 'task_021':
        root = b.seq(b.follow('当前发出指令的用户', {'kind': 'ANY_OF', 'conditions': [
            {'kind': 'REACH_LOCATION', 'location_id': STUDY},
            {'kind': 'DURATION', 'duration_seconds': 300}, {'kind': 'USER_STOP'}]}), b.end())
    elif task == 'task_022':
        root = b.seq(b.motion('FORWARD', 1), b.end())
    elif task == 'task_023':
        root = b.seq(b.motion('BACKWARD', 0.5), b.end())
    elif task == 'task_024':
        root = b.seq(b.motion('ROTATE_CW', 90), b.end())
    elif task == 'task_025':
        root = b.seq(b.motion('ROTATE_CCW', 180), b.motion('ROTATE_CW', 720), b.end())
    elif task == 'task_026':
        ask = b.ask_spec('需要前进多少米？也可以用厘米回答。', {'kind': 'NUMBER', 'quantity': 'DISTANCE_M'})
        root = b.seq(ask, b.motion('FORWARD', r(ask)), b.end())
    elif task == 'task_027':
        ask = b.ask_spec('要顺时针还是逆时针旋转？', {'kind': 'CHOICE',
            'allowed_values': ['ROTATE_CW', 'ROTATE_CCW']})
        root = b.seq(ask, b.action('MOVE_RELATIVE', motion=r(ask), angle_deg=90), b.end())
    elif task == 'task_028':
        root = b.seq(b.motion('ROTATE_CCW', 90), b.motion('FORWARD', 1), b.end())
    elif task == 'task_029':
        root = b.seq(b.motion('FORWARD', 1), b.motion('BACKWARD', 1), b.end())
    elif task == 'task_030':
        motion = b.motion('FORWARD', 1)
        observe = b.observe(STUDY, 'people_count')
        root = b.seq(motion, b.choose(
            b.branch(cmp('EQ', state_location(motion), STUDY)),
            b.branch(neg(cmp('EQ', state_location(motion), STUDY)), b.move(STUDY))), observe, b.report(observe), b.end())
    elif task == 'task_031':
        root = b.seq(b.motion('FORWARD', 1), b.follow('穿红衣服的人',
            {'kind': 'REACH_LOCATION', 'location_id': STUDY}), b.say('已经跟随到书房。'), b.end())
    elif task == 'task_032':
        observe = b.observe(STUDY, 'people_count')
        root = b.seq(b.follow('当前发出指令的用户', {'kind': 'DURATION', 'duration_seconds': 60}),
                     b.motion('BACKWARD', 0.5), b.move(STUDY), observe, b.report(observe), b.end())
    elif task == 'task_033':
        root = b.seq(b.follow('穿红衣服的人', {'kind': 'REACH_LOCATION', 'location_id': LIVING}), b.end())
    elif task == 'task_034':
        root = b.seq(b.end())
    elif task == 'task_035':
        ask = b.ask_spec('请明确后退多少米？也可以用厘米回答。',
                         {'kind': 'NUMBER', 'quantity': 'DISTANCE_M'})
        root = b.seq(ask, b.motion('BACKWARD', r(ask)), b.end())
    else:
        raise ValueError(task)
    return b.finish(root)


def main():
    data = json.loads((DATA_DIR / 'test_inputs.json').read_text())
    from testset_catalog import specifications
    from single_task_programs import compile_program
    authored = {case['task_id']: case for case in specifications()}
    tasks = {case['task_id'] for case in data['cases'] if case.get('metadata', {}).get('architecture_support', 'BOTH') == 'BOTH'}
    plans = [compile_program(authored[task]) if task in authored else make_plan(task) for task in sorted(tasks)]
    (DATA_DIR / 'reference_plans.json').write_text(json.dumps({'data_visibility': 'EVALUATOR_ONLY',
        'source': 'PUBLIC_GOAL_AUTHORED_FIXTURES_NOT_MODEL_OUTPUT', 'plans': plans}, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
