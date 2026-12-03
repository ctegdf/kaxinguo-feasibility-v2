"""Reject incomplete or inconsistent audit2 datasets before any planner call.

This program is offline. It validates data contracts and authored worlds;
reference outputs and expected scores are never used as world data.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

from jsonschema import Draft202012Validator

from adapters import make_bt_input, make_step_input
from protocol import compile_decision, validate
from generate_testset_schema import schema
from audit2_world import validate_world

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / '数据集及参考计划'
CONFIG = ROOT / '提示词与接口配置'


def read(path):
    return json.loads(path.read_text())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


def source_hashes():
    paths = [*sorted((ROOT / '运行代码与说明').glob('*.py')),
             *sorted(DATA.glob('*.json')), *sorted(CONFIG.glob('*.json')),
             *sorted((CONFIG / 'schemas').glob('*.json'))]
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def require(condition, code):
    if not condition:
        raise ValueError(code)


def validate_actions(hidden, shared):
    locations = {row['location_id'] for row in shared['Semantic_Map']['locations']}
    world = hidden['action_world']
    tracks = [world['default_follow_track'], *world['follow_tracks']]
    for track in tracks:
        times = [p['at_seconds'] for p in track['waypoints']]
        require(all(type(t) in (int, float) and math.isfinite(t) and t >= 0 for t in times),
                'INVALID_FOLLOW_TIMELINE_TIME')
        require(times == sorted(times), 'UNSORTED_FOLLOW_TIMELINE')
        require(all(p['location_id'] in locations | {'UNLOCALIZED'} for p in track['waypoints']),
                'INVALID_FOLLOW_TIMELINE_LOCATION')
        require(math.isfinite(track['user_stop_after_seconds']) and track['user_stop_after_seconds'] >= 0,
                'INVALID_FOLLOW_STOP_TIME')
        require(locations <= {p['location_id'] for p in track['waypoints']},
                'INCOMPLETE_DECLARED_FOLLOW_ROUTE')
    bindings = 0
    for name, skill in [('follow_events', 'FOLLOW'), ('relative_motion_results', 'MOVE_RELATIVE')]:
        for script in hidden.get(name, []):
            binding = script['request_binding']
            state = {'current_location_id': binding['start_location_id'], 'motion_status': 'stopped'}
            decision = {'decision': 'CALL', 'skill': skill, 'args': binding['args']}
            validate('decision', decision)
            compile_decision(decision, {}, shared, state)
            require(script['end_location_id'] in locations | {'UNLOCALIZED'}, 'INVALID_SCRIPT_END_LOCATION')
            if skill == 'MOVE_RELATIVE':
                require('rotation_degrees_since_start' in binding, 'MISSING_TRANSLATION_ORIENTATION_BINDING')
                require(math.isfinite(binding['rotation_degrees_since_start']), 'INVALID_TRANSLATION_ORIENTATION')
            bindings += 1
    return {'tracks': len(tracks), 'bindings': bindings}


def validate_world_structure(hidden, shared):
    stages = [hidden['scenes_by_view'], *[s['scenes_by_view'] for s in hidden.get('time_slices', [])]]
    for scenes in stages:
        for view, scene in scenes.items():
            require(scene['location_id'] == shared['Observation_Capabilities'][view]['location_id'],
                    'VIEW_LOCATION_BINDING_MISMATCH')
            regions = [region['region_id'] for region in scene['regions']]
            require(len(regions) == len(set(regions)), 'DUPLICATE_REGION_ID')
            require(set(scene['visible_region_ids']) <= set(regions), 'UNKNOWN_VISIBLE_REGION')
            require(set(scene['category_region_ids']) <= set(regions), 'UNKNOWN_CATEGORY_REGION')
            require(all(entity['region_id'] in regions for entity in scene['entities']), 'UNKNOWN_ENTITY_REGION')
            for entity in scene['entities']:
                if entity['kind'] == 'PERSON':
                    require({'ACTIVITY_DESCRIPTION', 'APPEARANCE_DESCRIPTION'} <= set(entity['description_refs']),
                            'MISSING_PERSON_DESCRIPTION_BINDING')


def validate_case(public, private, shared, validator=None):
    validator = validator or Draft202012Validator(schema())
    validator.validate(private)
    require(public['test_id'] == private['test_id'], 'TEST_ID_MISMATCH')
    require(public['task_id'] == private['task_id'] == public['payload']['Task']['task_id'], 'TASK_ID_MISMATCH')
    require(public['payload']['Robot_State'] == private['initial_robot_state'], 'INITIAL_STATE_MISMATCH')
    require(public['metadata'] == private['metadata'], 'METADATA_MISMATCH')
    require(public.get('initial_events', []) == private.get('initial_events', []), 'INITIAL_HISTORY_MISMATCH')
    validate('bt_input', make_bt_input(public))
    validate('step_input', make_step_input(public))
    hidden = private['hidden_environment']
    scenes = hidden['scenes_by_view']
    require(set(scenes) == set(shared['Observation_Capabilities']), 'PUBLIC_VIEW_COVERAGE_MISMATCH')
    validate_world_structure(hidden, shared)
    world_counts = validate_world(hidden, shared)
    action_counts = validate_actions(hidden, shared)
    # ASK answers must be syntactically valid under their authored reply spec.
    # Release prerequisites are checked separately by the runtime, after the
    # actual question, without revealing unasked values.
    from protocol import accumulate_reply
    for script in hidden['user_reply_script']:
        for prerequisite in [*script['release_after']['required_observations'],
                             *script['release_after'].get('required_reports', [])]:
            if 'semantic_args' in prerequisite:
                compile_decision({'decision':'CALL','skill':'OBSERVE','args':prerequisite['semantic_args']},
                                 {},shared,{'current_location_id':prerequisite['location_id'],'motion_status':'stopped'})
        turns = script.get('turns', [script.get('text')])
        value = accumulate_reply(turns, script['reply_spec'], shared)
        require(value is not None, 'INCOMPLETE_AUTHORED_USER_REPLY')
    return {'world': world_counts, 'actions': action_counts,
            'reply_scripts': len(hidden['user_reply_script'])}


def run():
    source_before = source_hashes()
    public_doc = read(DATA / 'test_inputs.json')
    private_doc = read(DATA / 'validation_data.json')
    shared = read(CONFIG / 'shared_context.json')
    require(public_doc['shared_context'] == shared, 'EMBEDDED_SHARED_CONTEXT_MISMATCH')
    current_schema = read(DATA / 'fixture.schema.json')
    require(current_schema == schema(), 'FIXTURE_SCHEMA_GENERATOR_MISMATCH')
    Draft202012Validator.check_schema(current_schema)
    validator = Draft202012Validator(current_schema)
    public = {c['test_id']: c for c in public_doc['cases']}
    private = {c['test_id']: c for c in private_doc['cases']}
    v4 = public_doc['protocol_version'] == 'kaxinguo_feasibility_v4'
    catalog = read(DATA / 'catalog_manifest.json')
    expected_count = catalog['total_scenarios']
    require(len(public) == len(public_doc['cases']) == expected_count, 'PUBLIC_CATALOG_COUNT')
    require(len(private) == len(private_doc['cases']) == expected_count, 'PRIVATE_CATALOG_COUNT')
    require(set(public) == set(private), 'PUBLIC_PRIVATE_CASE_SET_MISMATCH')
    if v4:
        from v4_migration import invariant_record
        source_public = read(ROOT / '数据源/v3/test_inputs.json')
        source_private = {c['test_id']:c for c in read(ROOT / '数据源/v3/validation_data.json')['cases']}
        require(set(catalog['original_case_ids']) == set(source_private), 'ORIGINAL_CASE_SET_MISMATCH')
        require(set(public) == set(catalog['original_case_ids'] + catalog['semantic_increment_case_ids']), 'CATALOG_SET_MISMATCH')
        require(len(catalog['fixed302_case_ids']) == 302, 'FIXED302_MEMBERSHIP')
        for case in source_public['cases']:
            cid=case['test_id']
            record=invariant_record(case,source_private[cid],public[cid],private[cid])
            require(record['passed'], cid + ':ORIGINAL_INVARIANT_CHANGED')
    else:
        original = read(DATA / 'audit2_public_source_fingerprints.json')
        require(set(public) == set(original['cases']), 'SOURCE_CASE_SET_MISMATCH')
        for cid, case in public.items():
            for key in ('payload', 'metadata', 'initial_events'):
                require(digest(case.get(key, [] if key == 'initial_events' else None)) == original['cases'][cid][key],
                        cid + ':PUBLIC_' + key.upper() + '_CHANGED')
    records = []
    for cid, case in public.items():
        try:
            details = validate_case(case, private[cid], shared, validator)
            records.append({'test_id': cid, 'passed': True, **details})
        except Exception as exc:
            records.append({'test_id': cid, 'passed': False, 'error_type': type(exc).__name__, 'error': str(exc)})
    source_after = source_hashes()
    require(source_before == source_after, 'PREFLIGHT_SOURCES_CHANGED_DURING_RUN')
    report = {'scope': f'ALL_{expected_count}_PUBLIC_PRIVATE_WORLD_SCRIPT_SCHEMA_PREFLIGHT',
              'repair_id': read(CONFIG / 'release_config.json').get('environment_revision', '20261028-step-audit3-target-parser'), 'source_repair_id': '20261030-step-observe-semantic-v4-r2' if v4 else '20261028-step-audit2', 'model_called': False,
              'cases': len(records), 'passed_cases': sum(r['passed'] for r in records),
              'failed_cases': sum(not r['passed'] for r in records),
              'passed': all(r['passed'] for r in records), 'records': records,
              'source_sha256': source_before, 'sources_unchanged_during_run': True}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, default=ROOT / '运行代码与说明/preflight_report.json')
    args = parser.parse_args()
    report = run()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: v for k, v in report.items() if k not in {'records', 'source_sha256'}}, ensure_ascii=False))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
