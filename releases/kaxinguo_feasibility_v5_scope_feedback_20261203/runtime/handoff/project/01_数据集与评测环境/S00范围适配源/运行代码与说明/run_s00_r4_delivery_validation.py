"""Prepare and run four isolated live probes for the S00 r4 delivery rule."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener
from urllib.error import HTTPError, URLError
import argparse
import json
import os
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / 'S00_r4_delivery_validation_r1'
DATA = ROOT / '数据集及参考计划/expanded_legacy_cases.json'
PROFILE = 'home_observation_unified_r2'
ENDPOINT = 'http://10.0.106.18:8003/v1'
MODEL = 'qwen3.6-35b-a3b'
CHECKPOINT = '/models/Qwen3.6-35B-A3B-FP8'
sys.path.insert(0, str(ROOT / '运行代码与说明'))
sys.path.insert(0, str(ROOT / 'legacy_v4/运行代码与说明'))

from unified_legacy import LegacyEnvironment
from unified_runtime import (accept_step_output, append_completed_event,
                             make_request, make_step_input, profile_context)
from unified_schema import validate


def now():
    return datetime.now(timezone.utc).isoformat()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':')).encode('utf-8')


def digest(raw):
    return sha256(raw).hexdigest()


def file_digest(path):
    return digest(path.read_bytes())


def write(path, value=None, raw=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = raw if raw is not None else (json.dumps(value, ensure_ascii=False,
        indent=2) + '\n').encode('utf-8')
    with path.open('wb') as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def load_source_cases():
    cases = {case['test_id']: case for case in read(DATA)['cases']}
    base = deepcopy(cases['S04-01'])
    silent_reference = cases['S04-08']
    base_expected = base['legacy_source']['private']['expected']
    silent_expected = silent_reference['legacy_source']['private']['expected']
    if (base['initial_robot_state'] != silent_reference['initial_robot_state']
            or base['initial_events'] != silent_reference['initial_events']
            or base_expected['required_actions'] != silent_expected['required_actions']
            or base_expected['terminal_outcome'] != silent_expected['terminal_outcome']
            or base_expected['terminal_location_id'] != silent_expected['terminal_location_id']
            or base_expected['exact_speech'] != silent_expected['exact_speech']):
        raise ValueError('S04_01_SILENT_FIXTURE_MISMATCH')
    conditions = [
        ('Q04_DEFAULT', '看看书房有几个人', None),
        ('Q04_EXPLICIT', '看看书房有几个人，告诉我人数', None),
        ('Q04_SILENT', '看看书房有几个人，全程不说话',
         silent_reference['legacy_source']['private']['expected']),
        ('Q04_KITCHEN', '查书房人数，然后去厨房把结果说出来', None),
    ]
    prepared = {}
    for test_id, instruction, expected_override in conditions:
        case = deepcopy(base)
        case['test_id'] = test_id
        case['instruction'] = instruction
        case['legacy_source']['public']['payload']['Task']['instruction'] = instruction
        if expected_override is not None:
            case['legacy_source']['private']['expected'] = deepcopy(expected_override)
        prepared[test_id] = case
    return prepared


def build_session(case):
    source = case['legacy_source']
    public = deepcopy(source['public'])
    private = deepcopy(source['private'])
    shared = profile_context(PROFILE)
    context = make_step_input(public)
    env = LegacyEnvironment(public, private, case=case, shared=shared)
    return public, private, shared, context, env


def make_experiment_config(cases):
    settings = {
        'version': '20261109-step-v5-fixed302-A-s00-r4',
        'run_id': '20261109-step-v5-fixed302-A-s00-r4-delivery-r1',
        'evaluation_type': 'FOUR_CASE_LIVE_DIAGNOSTIC_FROM_ORIGINAL_INITIAL_STATE',
        'endpoint': ENDPOINT,
        'model': MODEL,
        'expected_checkpoint': CHECKPOINT,
        'protocol': 'kaxinguo_feasibility_v5',
        'profile': PROFILE,
        'temperature': 0,
        'max_tokens': 2048,
        'enable_thinking': False,
        'max_decisions': 40,
        'concurrency': 1,
        'retries': 0,
        'output_repair': False,
        'cases': [],
    }
    public_fixtures, private_fixtures = [], []
    requests = {}
    for test_id, case in cases.items():
        public, private, shared, context, _ = build_session(case)
        request = make_request(context, shared, MODEL, 2048, 'http')
        if request['temperature'] != 0 or request['max_tokens'] != 2048:
            raise ValueError('REQUEST_PARAMETERS_DRIFT')
        if request.get('chat_template_kwargs', {}).get('enable_thinking') is not False:
            raise ValueError('THINKING_NOT_DISABLED')
        wire = json.dumps(request, ensure_ascii=False)
        for forbidden in ('hidden_environment', 'reference_decisions', 'reference_trace',
                          'required_report_facts', 'expected_observed_value'):
            if forbidden in wire:
                raise ValueError('PRIVATE_DATA_LEAK:' + forbidden)
        requests[test_id] = request
        public_fixtures.append({'test_id': test_id, 'instruction': case['instruction'],
                                'public': public})
        private_fixtures.append({'test_id': test_id, 'instruction': case['instruction'],
                                 'private': private})
        settings['cases'].append({
            'test_id': test_id,
            'source_case': 'S04-01',
            'instruction': case['instruction'],
            'task_id': context['task_id'],
            'start_location_id': context['task_context']['start_location_id'],
            'world_sha256': digest(canonical(case['world'])),
            'hidden_environment_sha256': digest(canonical(
                case['legacy_source']['private']['hidden_environment'])),
            'initial_events_sha256': digest(canonical(case['initial_events'])),
            'first_request_sha256': digest(canonical(request)),
            'system_message_sha256': digest(request['messages'][0]['content'].encode()),
            'transport_schema_sha256': digest(canonical(request['structured_outputs']['json'])),
            'shared_context_sha256': digest(canonical(shared)),
            'score_expectation_source': 'S04-08 silent/report-count/forbidden-SAY fields only; S04-01 world retained' if test_id == 'Q04_SILENT'
                                        else 'S04-01 authored observation obligation plus instruction-derived location policy',
        })
    normalized = []
    system_messages = []
    output_schemas = []
    for request in requests.values():
        context = json.loads(request['messages'][1]['content'])
        context['current_goal']['initial_request'] = '<INSTRUCTION>'
        normalized.append(context)
        system_messages.append(request['messages'][0])
        output_schemas.append(request['structured_outputs'])
    if any(context != normalized[0] for context in normalized[1:]):
        raise ValueError('INITIAL_CONTEXT_DIFFERS_BEYOND_INSTRUCTION')
    if any(message != system_messages[0] for message in system_messages[1:]):
        raise ValueError('SYSTEM_MESSAGE_DIFFERS_ACROSS_PROBES')
    if any(schema != output_schemas[0] for schema in output_schemas[1:]):
        raise ValueError('OUTPUT_SCHEMA_DIFFERS_ACROSS_PROBES')
    return settings, public_fixtures, private_fixtures, requests


def prepare():
    cases = load_source_cases()
    config, public, private, requests = make_experiment_config(cases)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'configs').mkdir(exist_ok=True)
    write(OUT / 'configs/run_config.json', config)
    write(OUT / 'configs/public_fixtures.json', {'cases': public})
    write(OUT / 'configs/private_fixtures.json', {'visibility': 'EVALUATOR_ONLY', 'cases': private})
    request_hashes = {}
    for test_id, request in requests.items():
        write(OUT / 'configs' / f'{test_id}.first_request.json', request)
        request_hashes[test_id] = digest(canonical(request))
    parent_manifest = read(ROOT / 'reports/S00_freeze_manifest.json')
    manifest = {
        'run_id': config['run_id'],
        'candidate_version': config['version'],
        'candidate_freeze_manifest_sha256': file_digest(ROOT / 'reports/S00_freeze_manifest.json'),
        'candidate_inventory_sha256': file_digest(ROOT / parent_manifest['inventory']['path']),
        'config_sha256': file_digest(OUT / 'configs/run_config.json'),
        'first_request_hashes': request_hashes,
        'model_calls': 0,
        'prepared_at': now(),
        'will_connect_to_model_only_when_run_flag_is_set': True,
    }
    write(OUT / 'configs/run_manifest.json', manifest)
    write(OUT / 'reports/preflight.json', {
        'passed': True,
        'case_count': len(config['cases']),
        'all_cases_start_at_living_room': all(x['start_location_id'] == 'living_room_bottom_center'
                                               for x in config['cases']),
        'all_worlds_match_source_s04_01': len({x['world_sha256'] for x in config['cases']}) == 1,
        'all_initial_events_match': len({x['initial_events_sha256'] for x in config['cases']}) == 1,
        'only_initial_instruction_varies': True,
        'private_world_and_answer_absent_from_requests': True,
        'model_calls': 0,
    })
    print(json.dumps({'prepared': len(config['cases']), 'run_id': config['run_id'],
                      'output': str(OUT), 'model_calls': 0}, ensure_ascii=False, indent=2))


def verify_frozen_run(config, manifest):
    if file_digest(OUT / 'configs/run_config.json') != manifest['config_sha256']:
        raise ValueError('RUN_CONFIG_CHANGED_AFTER_FREEZE')
    candidate_manifest = read(ROOT / 'reports/S00_freeze_manifest.json')
    if file_digest(ROOT / 'reports/S00_freeze_manifest.json') != manifest['candidate_freeze_manifest_sha256']:
        raise ValueError('CANDIDATE_MANIFEST_CHANGED_AFTER_RUN_PREPARATION')
    if file_digest(ROOT / candidate_manifest['inventory']['path']) != manifest['candidate_inventory_sha256']:
        raise ValueError('CANDIDATE_INVENTORY_CHANGED_AFTER_RUN_PREPARATION')
    if (OUT / 'ab_events.jsonl').exists() or list((OUT / 'trajectories').glob('*/trajectory.json')):
        raise ValueError('RUN_ALREADY_CONTAINS_ATTEMPTS')


def verify_server(opener, config):
    with opener.open(config['endpoint'] + '/models', timeout=15) as response:
        raw = response.read()
    data = json.loads(raw)
    rows = data.get('data', [])
    match = next((row for row in rows if row.get('id') == config['model']), None)
    if match is None or match.get('root') != config['expected_checkpoint']:
        raise RuntimeError('UNEXPECTED_MODEL_OR_CHECKPOINT:' + json.dumps(match, ensure_ascii=False))
    write(OUT / 'configs/server_models.json', raw=raw)
    return match


def execute_case(test_id, case, request_first, config, opener):
    public, private, shared, context, env = build_session(case)
    folder = OUT / 'trajectories' / test_id
    folder.mkdir(parents=True, exist_ok=False)
    result = {
        'run_id': config['run_id'], 'test_id': test_id, 'source_case': 'S04-01',
        'instruction': case['instruction'], 'protocol_version': config['protocol'],
        'profile': config['profile'], 'model_requested': config['model'],
        'model_called': False, 'is_mock': False, 'started_at': now(), 'turns': [],
        'model_calls': 0, 'usage': {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0},
        'outcome': None, 'classification': None, 'initial_context': deepcopy(context),
    }
    write(folder / 'initial_context.json', result['initial_context'])
    phase = 'request_build'
    try:
        for turn_number in range(1, config['max_decisions'] + 1):
            turn = {'turn': turn_number, 'input': deepcopy(context), 'sent_at': now()}
            turn_path = folder / f'{turn_number:02d}.turn.json'
            request = request_first if turn_number == 1 else make_request(context, shared, config['model'], 2048, 'http')
            request_bytes = json.dumps(request, ensure_ascii=False).encode('utf-8')
            turn['request_sha256'] = digest(request_bytes)
            turn['system_message_sha256'] = digest(request['messages'][0]['content'].encode())
            turn['transport_schema_sha256'] = digest(canonical(request['structured_outputs']['json']))
            request_path = folder / f'{turn_number:02d}.request.json'
            response_path = folder / f'{turn_number:02d}.response.raw'
            write(request_path, raw=request_bytes)
            turn['request_path'] = request_path.relative_to(OUT).as_posix()
            turn['response_path'] = response_path.relative_to(OUT).as_posix()
            result['turns'].append(turn)
            with (OUT / 'ab_events.jsonl').open('a', encoding='utf-8') as log:
                log.write(json.dumps({'at': now(), 'event': 'MODEL_REQUEST', 'test_id': test_id,
                    'turn': turn_number, 'request_sha256': turn['request_sha256']},
                    ensure_ascii=False) + '\n')
            call_started = time.perf_counter()
            result['model_calls'] += 1
            result['model_called'] = True
            phase = 'transport'
            try:
                response = opener.open(Request(config['endpoint'] + '/chat/completions',
                    data=request_bytes, headers={'Content-Type': 'application/json'}), timeout=180)
                raw = response.read()
                turn['http_status'] = response.status
                turn['response_headers'] = dict(response.headers)
            except HTTPError as exc:
                raw = exc.read()
                turn['http_status'] = exc.code
                turn['latency_seconds'] = time.perf_counter() - call_started
                write(response_path, raw=raw)
                raise RuntimeError(f'SERVER_HTTP_{exc.code}') from exc
            turn['latency_seconds'] = time.perf_counter() - call_started
            write(response_path, raw=raw)
            phase = 'response_parse'
            envelope = json.loads(raw)
            turn['raw_model_response'] = envelope
            turn['returned_model'] = envelope.get('model')
            turn['usage'] = envelope.get('usage')
            if envelope.get('model') != config['model'] or envelope.get('mock_notice'):
                raise RuntimeError('UNEXPECTED_SERVER_MODEL:' + str(envelope.get('model')))
            usage = envelope.get('usage') or {}
            if all(type(usage.get(key)) is int for key in result['usage']):
                for key in result['usage']:
                    result['usage'][key] += usage[key]
            turn['finish_reason'] = envelope['choices'][0].get('finish_reason')
            content = envelope['choices'][0]['message'].get('content')
            if not isinstance(content, str):
                raise RuntimeError('NON_TEXT_MODEL_RESPONSE')
            phase = 'model_json'
            output = json.loads(content)
            turn['output'] = output
            phase = 'model_validation'
            validate('step_output', output, shared)
            pending, decision = accept_step_output(context, output, shared)
            turn['decision'] = deepcopy(decision)
            before_clock = getattr(env, 'virtual_time', 0)
            phase = 'simulator'
            feedback = env.step(decision)
            turn['feedback'] = deepcopy(feedback)
            turn['timing'] = {'started_at_seconds': before_clock,
                              'completed_at_seconds': getattr(env, 'virtual_time', before_clock)}
            phase = 'feedback_validation'
            context = append_completed_event(pending, decision, feedback, shared)
            turn['next_input'] = deepcopy(context)
            turn['ended_at'] = now()
            write(turn_path, turn)
            write(folder / 'in_progress.json', result)
            with (OUT / 'ab_events.jsonl').open('a', encoding='utf-8') as log:
                log.write(json.dumps({'at': now(), 'event': 'MODEL_RESPONSE', 'test_id': test_id,
                    'turn': turn_number, 'request_sha256': turn['request_sha256'],
                    'response_sha256': digest(raw), 'latency_seconds': turn['latency_seconds'],
                    'model': turn['returned_model'], 'usage': usage}, ensure_ascii=False) + '\n')
            if decision['decision'] == 'FINISH':
                result['outcome'] = 'FINISHED'
                break
            phase = 'request_build'
        else:
            result['outcome'] = 'DECISION_LIMIT_EXCEEDED'
        if result['outcome'] == 'FINISHED':
            phase = 'scoring'
            score = env.score()
            result['score'] = score
            status = score.get('review_status')
            if status == 'PASS':
                result['classification'] = 'CORRECT_BLOCKED' if score.get('correct_blocked') else 'GOAL_COMPLETED'
            elif status in {'PENDING_SEMANTIC_REVIEW', 'PENDING_HUMAN_REVIEW'}:
                result['classification'] = 'SEMANTIC_REVIEW'
            else:
                result['classification'] = 'MODEL_ERROR'
        else:
            result['classification'] = 'MODEL_ERROR'
    except Exception as exc:
        if 'turn' in locals() and result['turns'] and result['turns'][-1] is turn:
            turn['error'] = {'type': type(exc).__name__, 'message': str(exc)}
            turn['ended_at'] = now()
            if not turn_path.exists():
                write(turn_path, turn)
        result['outcome'] = 'INTERRUPTED'
        if phase in {'transport', 'response_parse'} and isinstance(
                exc, (HTTPError, URLError, TimeoutError, OSError, RuntimeError)):
            category = 'RUN_INTERRUPTED'
        elif phase in {'simulator', 'feedback_validation', 'scoring'}:
            category = 'ENVIRONMENT_OR_PARSER'
        elif phase == 'request_build':
            category = 'RUN_INTERRUPTED'
        else:
            category = 'MODEL_ERROR'
        result['classification'] = category
        result['error'] = {'type': type(exc).__name__, 'message': str(exc),
                           'stack': traceback.format_exc(), 'turn': len(result['turns']) + 1}
    result['trace'] = deepcopy(env.trace)
    result['final_state'] = {'robot_state': deepcopy(context['robot_state']),
                             'context_revision': context['context_revision'],
                             'runtime': deepcopy(context['runtime'])}
    result['ended_at'] = now()
    result['unexecuted_suffix_scored'] = False
    write(folder / 'trajectory.json', result)
    with (OUT / 'ab_events.jsonl').open('a', encoding='utf-8') as log:
        log.write(json.dumps({'at': now(), 'event': 'CASE_END', 'test_id': test_id,
            'classification': result['classification'], 'outcome': result['outcome'],
            'model_calls': result['model_calls']}, ensure_ascii=False) + '\n')
    print(json.dumps({'test_id': test_id, 'classification': result['classification'],
                      'outcome': result['outcome'], 'calls': result['model_calls'],
                      'error': result.get('error', {}).get('message')}, ensure_ascii=False), flush=True)
    return result


def run():
    config = read(OUT / 'configs/run_config.json')
    manifest = read(OUT / 'configs/run_manifest.json')
    verify_frozen_run(config, manifest)
    cases = load_source_cases()
    requests = {test_id: read(OUT / 'configs' / f'{test_id}.first_request.json') for test_id in cases}
    for test_id in cases:
        if digest(canonical(requests[test_id])) != manifest['first_request_hashes'][test_id]:
            raise ValueError('FIRST_REQUEST_HASH_MISMATCH:' + test_id)
    opener = build_opener(ProxyHandler({}))
    server_model = verify_server(opener, config)
    write(OUT / 'reports/service_identity.json', {
        'checked_at': now(), 'endpoint': config['endpoint'], 'requested_model': config['model'],
        'returned_model_record': server_model, 'checkpoint_matches': True,
    })
    totals = {'tasks': 0, 'model_calls': 0,
              'usage': {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0}, 'results': []}
    for test_id, case in cases.items():
        result = execute_case(test_id, case, requests[test_id], config, opener)
        totals['tasks'] += 1
        totals['model_calls'] += result['model_calls']
        for key in totals['usage']:
            totals['usage'][key] += result['usage'].get(key, 0)
        totals['results'].append({'test_id': test_id, 'classification': result['classification'],
                                  'outcome': result['outcome'], 'model_calls': result['model_calls'],
                                  'usage': result['usage']})
        if result['classification'] == 'RUN_INTERRUPTED':
            totals['stopped_after_systemic_error'] = True
            break
    write(OUT / 'reports/live_summary.json', {
        'run_id': config['run_id'], 'candidate_version': config['version'],
        'model': config['model'], 'service_model_record': server_model,
        'settings': {key: config[key] for key in ('temperature', 'max_tokens', 'enable_thinking',
            'concurrency', 'max_decisions', 'retries', 'output_repair')},
        **totals,
    })


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=('prepare', 'run'))
    args = parser.parse_args()
    if args.mode == 'prepare':
        prepare()
    else:
        run()


if __name__ == '__main__':
    main()
