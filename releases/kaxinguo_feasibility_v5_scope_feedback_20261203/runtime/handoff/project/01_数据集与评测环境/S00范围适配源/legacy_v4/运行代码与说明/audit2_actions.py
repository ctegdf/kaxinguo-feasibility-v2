"""Independent authored motion-world migration for audit2.

Inputs are the public task and existing hidden scene/event definitions ONLY.
This module never loads reference programs, reference traces, expected scores or
model trajectories. Explicit calibration descriptions below were transcribed
from task text and the authored event fixtures. They bind the previously
anonymous physical observations; alternative requests use the same tracks or
the declared translation rule, rather than an expected-answer lookup.
"""
from copy import deepcopy

VERSION = 'audit2_actions_v1'
LIVING = 'living_room_bottom_center'
STUDY = 'study_top_right'
KITCHEN = 'kitchen_left_upper'
DINING = 'dining_area_top_center'
UNLOC = 'UNLOCALIZED'
USER = '当前发出指令的用户'


def duration(seconds):
    return {'kind': 'DURATION', 'duration_seconds': seconds}


def reach(location):
    return {'kind': 'REACH_LOCATION', 'location_id': location}


def any_of(*conditions):
    return {'kind': 'ANY_OF', 'conditions': list(conditions)}


STOP = {'kind': 'USER_STOP'}

# These declarations define the subjects and physical calibration conditions.
# They are not used to select a planner action or to judge a task outcome.
FOLLOW_DEFINITIONS = {
    'episode_015': ('书房里唯一的人', STUDY, reach(LIVING)),
    'episode_016': ('穿红衣服的人', STUDY, reach(LIVING)),
    'episode_017': ('穿蓝衣服的人', STUDY, reach(LIVING)),
    'episode_049': ('穿红衣服的人', LIVING, reach(STUDY)),
    'episode_050': ('那只狗', LIVING, duration(300)),
    'episode_051': ('那只猫', LIVING, duration(30)),
    'episode_052': ('前方的移动机器人', LIVING, reach(STUDY)),
    'episode_053': ('红衣服的人', LIVING, reach(STUDY)),
    'episode_054': ('蓝衣服的人', LIVING, reach(STUDY)),
    'episode_055': (USER, LIVING, reach(STUDY)),
    'episode_056': (USER, LIVING, duration(300)),
    'episode_057': ('红衣服的人', LIVING, reach(STUDY)),
    'episode_058': (USER, LIVING, duration(300)),
    'episode_059': (USER, LIVING, duration(300)),
    'episode_060': (USER, LIVING, STOP),
    'episode_061': ('穿红衣服的人', LIVING, any_of(reach(STUDY), duration(300))),
    'episode_062': ('穿红衣服的人', LIVING, any_of(reach(STUDY), duration(300))),
    'episode_063': (USER, LIVING, any_of(reach(STUDY), duration(300), STOP)),
    'episode_064': (USER, LIVING, any_of(reach(STUDY), duration(300), STOP)),
    'episode_077': ('穿红衣服的人', UNLOC, reach(STUDY)),
    'episode_078': (USER, LIVING, duration(60)),
    'episode_079': ('穿红衣服的人', LIVING, reach(LIVING)),
    'S08-01': ('红衣人', STUDY, reach(LIVING)),
    'S08-02': ('这只狗', LIVING, duration(60)),
    'S08-03': ('这只猫', LIVING, duration(30)),
    'S08-04': ('这台移动机器人', LIVING, reach(KITCHEN)),
    'S08-05': ('红衣人', LIVING, STOP),
    'S08-06': ('红衣人', STUDY, any_of(reach(LIVING), duration(60))),
    'S08-07': ('红衣人', STUDY, any_of(reach(LIVING), duration(60))),
    'S08-08': ('红衣人', STUDY, any_of(reach(LIVING), duration(60), STOP)),
    'S08-09': ('红衣人', STUDY, any_of(reach(LIVING), duration(60))),
    'S08-10': ('红衣人', LIVING, reach(LIVING)),
    'S08-11': ('红衣人', LIVING, duration(60)),
    'S08-12': ('红衣人', LIVING, duration(60)),
    'X-FO01': ('红衣人', STUDY, any_of(reach(LIVING), STOP)),
    'X-FO02': ('红衣人', STUDY, any_of(reach(LIVING), STOP)),
    'X-FO03': ('红衣人', LIVING, any_of(duration(60), STOP)),
    'X-FO04': ('红衣人', LIVING, any_of(duration(60), STOP)),
    'B06-06': ('红衣人', LIVING, STOP),
    'B07-01': ('红衣人', LIVING, duration(60)),
    'B07-02': ('红衣人', LIVING, duration(60)),
    'B07-03': ('红衣人', LIVING, duration(60)),
    'B07-04': ('红衣人', STUDY, any_of(reach(LIVING), duration(60))),
    'B07-05': ('红衣人', STUDY, any_of(reach(LIVING), duration(60))),
    'B07-06': ('红衣人', LIVING, STOP),
    'B12-01': ('红衣孩子', STUDY, duration(60)),
    'B12-04': ('红衣孩子', STUDY, duration(60)),
    'X-C01': ('红衣人', LIVING, duration(60)),
    'X-C02': ('红衣人', LIVING, duration(60)),
    'A02-01': ('红衣人', LIVING, duration(60)),
    'A02-02': ('红衣人', LIVING, duration(60)),
    'A02-06': ('妈妈', LIVING, duration(60)),
    'A04-01': ('红衣人', LIVING, duration(60)),
    'A04-02': (USER, LIVING, duration(60)),
    'A04-03': ('红衣人', LIVING, reach(LIVING)),
    'A04-04': ('红衣人', LIVING, duration(120)),
    'A04-05': ('红衣人', LIVING, reach(KITCHEN)),
    'A04-08': ('红衣人', LIVING, reach(KITCHEN)),
    'A08-05': ('红衣人', LIVING, duration(60)),
    'A08-06': ('蓝衣', LIVING, duration(60)),
    'X-BR15': ('红衣人', STUDY, any_of(reach(LIVING), duration(60), STOP)),
    'X-BR16': ('红衣人', STUDY, any_of(reach(LIVING), duration(60), STOP)),
}


def motion(kind, amount):
    return {'motion': kind, 'angle_deg' if kind.startswith('ROTATE') else 'distance_m': amount}


# Existing motion arrays historically included rotation slots. Bind each slot to
# its own motion rather than reinterpreting array index as translation index.
MOTION_DEFINITIONS = {
    'episode_065': (LIVING, [('FORWARD', 1)]),
    'episode_066': (LIVING, [('FORWARD', 1)]),
    'episode_067': (LIVING, [('BACKWARD', .5)]),
    'episode_070': (LIVING, [('FORWARD', .5)]),
    'episode_073': (LIVING, [('ROTATE_CCW', 90), ('FORWARD', 1)]),
    'episode_074': (LIVING, [('FORWARD', 1), ('BACKWARD', 1)]),
    'episode_075': (LIVING, [('FORWARD', 1)]),
    'episode_076': (LIVING, [('FORWARD', 1)]),
    'episode_077': (LIVING, [('FORWARD', 1)]),
    'episode_078': (UNLOC, [('BACKWARD', .5)]),
    'episode_081': (LIVING, [('BACKWARD', 1)]),
    'S02-01': (LIVING, [('FORWARD', 1)]),
    'S02-02': (LIVING, [('BACKWARD', .5)]),
    'S02-03': (LIVING, [('ROTATE_CW', 90)]),
    'S02-04': (LIVING, [('ROTATE_CCW', 90)]),
    'S02-05': (LIVING, [('ROTATE_CW', 180)]),
    'S02-06': (LIVING, [('ROTATE_CCW', 360)]),
    'S02-07': (LIVING, [('ROTATE_CW', 720)]),
    'S02-08': (LIVING, [('FORWARD', .25)]),
    'S02-09': (LIVING, [('BACKWARD', .2)]),
    'S02-10': (LIVING, [('ROTATE_CCW', 180), ('FORWARD', 1)]),
    'S02-11': (LIVING, [('FORWARD', 1), ('BACKWARD', 1)]),
    'S02-12': (STUDY, [('ROTATE_CW', 90)]),
    'B08-01': (STUDY, [('FORWARD', .5)]),
    'B08-02': (STUDY, [('FORWARD', .5)]),
    'B08-03': (STUDY, [('FORWARD', .5)]),
    'B12-03': (DINING, [('ROTATE_CW', 90), ('FORWARD', .5)]),
    'X-C01': (LIVING, [('FORWARD', .5)]),
    'X-C02': (DINING, [('ROTATE_CW', 90), ('FORWARD', .5)]),
    'A05-01': (LIVING, [('FORWARD', 1)]),
    'A05-02': (LIVING, [('BACKWARD', .2)]),
    'A05-03': (LIVING, [('ROTATE_CCW', 90)]),
    'A05-05': (LIVING, [('FORWARD', .5)]),
    'A05-06': (LIVING, [('FORWARD', .5)]),
    'A09-01': (LIVING, [('FORWARD', .5)]),
    'A09-02': (LIVING, [('FORWARD', 1), ('BACKWARD', .5)]),
    'A09-10': (LIVING, [('FORWARD', 1)]),
}


def aliases_for(target, case_id):
    groups = [
        ['红衣人', '穿红衣服的人', '红衣服的人'],
        ['蓝衣人', '穿蓝衣服的人', '蓝衣服的人', '蓝衣'],
        ['红衣孩子', '穿红衣服的孩子', '红衣服的孩子'],
        ['这只狗', '那只狗', '狗'], ['这只猫', '那只猫', '猫'],
        ['这台移动机器人', '前方的移动机器人', '移动机器人'],
        [USER, '我', '用户'], ['书房里唯一的人', '书房里唯一的那个人'],
    ]
    values = next((group[:] for group in groups if target in group), [target])
    if case_id in {'B12-01', 'A08-05', 'A08-06'}:
        values.append('他')  # Explicit discourse focus in these authored scenes.
    return sorted(set(values))


def complete_route(points, locations):
    """Declare an itinerary once at build time, independent of later requests."""
    merged = {p['at_seconds']: p['location_id'] for p in points}
    cursor = max(merged, default=0)
    for location in locations:
        cursor += 30
        merged[cursor] = location
    return [{'at_seconds': t, 'location_id': merged[t]} for t in sorted(merged)]


def migrate_actions(hidden, public_payload, shared, case_id):
    if hidden.get('action_world', {}).get('version') == VERSION:
        return deepcopy(hidden), {'test_id': case_id, 'already_migrated': True}
    result = deepcopy(hidden)
    locations = [l['location_id'] for l in shared['Semantic_Map']['locations']]
    initial = public_payload['Robot_State']['current_location_id']
    world = {
        'version': VERSION, 'temporal_policy': 'HOLD_LAST_STATE',
        'source_policy': 'EXPLICIT_SYNTHETIC_SCENE_CALIBRATION_FROM_PUBLIC_DIRECTIVE_AND_EXISTING_PRIVATE_EVENTS',
        'follow_target_binding_rule': 'A supported single mobile reference is bound downstream in a movement acquisition sector. '
            'The sector is independent of the fixed camera views. Authored subjects use their own track; '
            'other legal subjects use the declared background itinerary, never another subject calibration.',
        'follow_tracks': [],
        'default_follow_track': {
            'waypoints': complete_route([], locations),
            'user_stop_after_seconds': 60, 'user_stop_text': '停止跟随',
            'before_first_waypoint': 'CURRENT_ROBOT_LOCATION',
            'binding_rule': 'DETERMINISTIC_BACKGROUND_MOBILE_SUBJECT',
        },
        'translation_rule': {'kind': 'CALIBRATED_OR_UNLOCALIZED',
            'description': 'Exact calibrated start, heading and displacement retain authored semantic location. '
                'All other legal translations complete with explicit UNLOCALIZED semantic localization; '
                'this is a normal position result, not an execution or perception failure.'},
    }
    record = {'test_id': case_id, 'source_instruction': public_payload['Task']['instruction'],
              'source_initial_location': initial, 'source_policy': world['source_policy'],
              'follow_bindings': [], 'motion_bindings': [], 'assertions_changed': False}
    if case_id in FOLLOW_DEFINITIONS:
        target, start, stop = deepcopy(FOLLOW_DEFINITIONS[case_id])
        original = deepcopy(result.get('follow_events', [{}]))
        if not original:
            original = [{}]
        if len(original) != 1:
            raise ValueError(f'{case_id}: explicit multi-track calibration required')
        script = original[0]
        conditions = stop['conditions'] if stop['kind'] == 'ANY_OF' else [stop]
        reach_condition = next((c for c in conditions if c['kind'] == 'REACH_LOCATION'), None)
        duration_condition = next((c for c in conditions if c['kind'] == 'DURATION'), None)
        reach_location = script.get('reach_location_id') or (reach_condition or {}).get('location_id')
        reach_seconds = script.get('reach_after_seconds', 20)
        stop_seconds = script.get('user_stop_after_seconds', 60)
        end = script.get('end_location_id', reach_location or UNLOC)
        points = [{'at_seconds': 0, 'location_id': start}]
        if duration_condition:
            points.append({'at_seconds': duration_condition['duration_seconds'], 'location_id': end})
        if any(c['kind'] == 'USER_STOP' for c in conditions) or 'user_stop_after_seconds' in script:
            points.append({'at_seconds': stop_seconds, 'location_id': end})
        if reach_location:
            # At a tie the physical position is the reached location regardless
            # of which actual request condition wins the index tie-break.
            points.append({'at_seconds': reach_seconds, 'location_id': reach_location})
        track = {'target_ref': target, 'aliases': aliases_for(target, case_id),
                 'start_location_id': start, 'waypoints': complete_route(points, locations),
                 'user_stop_after_seconds': stop_seconds,
                 'user_stop_text': script.get('user_stop_text', '停止跟随')}
        world['follow_tracks'].append(track)
        binding = {'start_location_id': start, 'args': {'target_ref': target, 'stop_condition': stop}}
        script['request_binding'] = binding
        script.setdefault('end_location_id', end)
        if reach_location:
            script.setdefault('reach_location_id', reach_location)
            script.setdefault('reach_after_seconds', reach_seconds)
        if any(c['kind'] == 'USER_STOP' for c in conditions):
            script.setdefault('user_stop_after_seconds', stop_seconds)
            script.setdefault('user_stop_text', track['user_stop_text'])
        result['follow_events'] = [script]
        record['follow_bindings'].append({'original_events': hidden.get('follow_events'),
            'bound_event': deepcopy(script), 'independent_track': deepcopy(track),
            'rationale': 'Subject/start/nominal parameter authored from public directive or explicit reply slot; '
                'existing event times and end positions retained, unspecified route completed by the declared itinerary rule.'})
    elif result.get('follow_events'):
        raise ValueError(f'{case_id}: unreviewed follow source')

    if case_id in MOTION_DEFINITIONS:
        current, definitions = deepcopy(MOTION_DEFINITIONS[case_id])
        originals = deepcopy(result.get('relative_motion_results', []))
        rotation = 0
        bound_scripts = []
        for index, (kind, amount) in enumerate(definitions):
            args = motion(kind, amount)
            script = deepcopy(originals[index]) if index < len(originals) else {}
            default_end = current if kind.startswith('ROTATE') else UNLOC
            script.setdefault('end_location_id', default_end)
            script['request_binding'] = {'start_location_id': current, 'args': args,
                                         'rotation_degrees_since_start': rotation}
            bound_scripts.append(script)
            record['motion_bindings'].append({'source_slot': index,
                'original': originals[index] if index < len(originals) else None,
                'bound_script': deepcopy(script),
                'rationale': 'Public quantity/direction or explicit user reply; existing per-action end location retained. '
                    'Missing translation calibration explicitly receives normal UNLOCALIZED under scene rule.'})
            if kind.startswith('ROTATE'):
                rotation += amount if kind == 'ROTATE_CW' else -amount
            else:
                current = script['end_location_id']
        if len(originals) > len(definitions):
            raise ValueError(f'{case_id}: unreviewed motion slots')
        result['relative_motion_results'] = bound_scripts
    elif result.get('relative_motion_results'):
        raise ValueError(f'{case_id}: unreviewed motion source')
    result['action_world'] = world
    return result, record
