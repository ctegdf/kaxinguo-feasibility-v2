"""Resumable, evidence-preserving paired runner for the frozen r4/P05 batch.

The runner never repairs model output and never retries a decision. A persisted
request without a persisted response is treated as an unknown in-flight call.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import threading
import time
import traceback
from urllib.error import HTTPError, URLError
from urllib.request import Request, ProxyHandler, build_opener

RUN = Path(__file__).resolve().parents[1]
ROOT = RUN.parent
P05_SCRIPT = ROOT / 'P05_conditional_example_r1/scripts/p05.py'
EXPECTED_P05_SYSTEM = '578080facc422846c50cd4e3964b8798fdfb4f110799e46be6c239ee36864f69'
LOCK = threading.Lock()
STOP_REQUESTS = threading.Event()


def load_runtime():
    spec = importlib.util.spec_from_file_location('full294_p05_runtime', P05_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RT = load_runtime()
F = RT.f


class SystemicPause(RuntimeError):
    """Transport/protocol uncertainty requiring operator reconciliation."""


def now():
    return datetime.now(timezone.utc).isoformat()


def canon(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def digest(value: bytes) -> str:
    return sha256(value).hexdigest()


def read(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def durable(path: Path, value=None, raw: bytes | None = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = raw if raw is not None else (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()
    with path.open('wb') as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    return payload


def event(kind: str, **fields):
    path = RUN / 'call_ledger.jsonl'
    record = {'at': now(), 'event': kind, **fields}
    line = (json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n').encode()
    with LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('ab') as stream:
            stream.write(line)
            stream.flush()
            os.fsync(stream.fileno())


def cfg_load():
    return read(RUN / 'configs/run_config.json')


def resolved_path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else RUN / path


def actual_systems(cfg):
    systems = {}
    for arm in ('r4', 'P05'):
        item = cfg['arms'][arm]
        path = resolved_path(item['system_file'])
        data = path.read_bytes()
        actual = digest(data)
        expected = item['system_sha256']
        if actual != expected:
            raise RuntimeError(f'{arm} actual system hash mismatch: {actual} != {expected}')
        systems[arm] = data.decode('utf-8')
    if digest(systems['P05'].encode()) != EXPECTED_P05_SYSTEM:
        raise RuntimeError('P05 actual system does not match the preregistered SHA-256')
    return systems


def expected_first_request(cfg, arm, cid):
    return read(resolved_path(cfg['first_requests_dir']) / arm / f'{cid}.json')


def context_for(case):
    # Always build the public message with the migrated V5 fixture. Some old
    # source cases contain pre-V5 initial events that cannot be replayed as
    # strict V5 events. LegacyEnvironment remains the frozen compatibility
    # executor for their private world and feedback behavior.
    shared = F.profile_context(F.PROFILE)
    context = F.make_step_input(case)
    if 'legacy_source' in case:
        src = case['legacy_source']
        env = F.LegacyEnvironment(src['public'], src['private'], case, shared)
    else:
        env = RT.NativeTaskEnvironment(case, shared)
    return context, shared, env


def make_request(context, shared, cfg, system):
    request = F.make_request(context, shared, cfg['model'], cfg['max_tokens'], 'http')
    request['messages'][0]['content'] = system
    # Keep all parameters explicit in the exact transmitted object.
    request['temperature'] = cfg['temperature']
    if 'chat_template_kwargs' in request:
        request['chat_template_kwargs']['enable_thinking'] = cfg['thinking']
    else:
        request['chat_template_kwargs'] = {'enable_thinking': cfg['thinking']}
    return request


def load_and_verify():
    cfg = cfg_load()
    ids = cfg['ids']
    if len(ids) != 294 or len(set(ids)) != 294:
        raise RuntimeError(f'Expected 294 unique in-scope IDs, found {len(ids)} / {len(set(ids))}')
    if cfg['model'] != 'qwen3.6-35b-a3b' or cfg['temperature'] != 0 or cfg['max_tokens'] != 2048:
        raise RuntimeError('Frozen model/sampling settings differ from the registered run')
    if cfg['thinking'] is not False or cfg['max_decisions'] != 40 or cfg['concurrency'] > 4:
        raise RuntimeError('Frozen thinking, decision cap, or concurrency differs from the registered run')
    fixtures = read(resolved_path(cfg['private_fixtures_file']))
    if set(fixtures) != set(ids):
        raise RuntimeError(f'Fixture ID mismatch: {len(fixtures)} fixtures for {len(ids)} IDs')
    systems = actual_systems(cfg)
    shared = read(resolved_path(cfg['shared_context_file']))
    source = cfg['source_manifest']
    scope_path = Path(source['path']) if isinstance(source, dict) else resolved_path(source)
    scope = read(scope_path)
    if isinstance(source, dict) and source.get('sha256') != digest(scope_path.read_bytes()):
        raise RuntimeError('Source scope manifest hash changed')
    if (scope.get('original_case_count') != 302 or scope.get('retained_count') != 294
            or len(set(scope.get('retained_ids', []))) != 294 or set(scope['retained_ids']) != set(ids)):
        raise RuntimeError('Source fixed302 scope manifest does not match the frozen 294 IDs')
    if isinstance(source, dict) and source.get('excluded_count') != 8:
        raise RuntimeError('Source manifest must account for all eight excluded cases')
    official_path = ROOT / 'configs/fixed302_manifest.json'
    official = read(official_path)
    scoped_all = set(scope.get('retained_ids', [])) | set(scope.get('excluded_ids', []))
    if (official.get('count') != 302 or len(set(official.get('test_ids', []))) != 302
            or scoped_all != set(official['test_ids'])):
        raise RuntimeError('S00 retained/excluded IDs do not reproduce the official fixed302 set')
    first_dir = resolved_path(cfg['first_requests_dir'])
    for arm in ('r4', 'P05'):
        for cid in ids:
            expected = expected_first_request(cfg, arm, cid)
            if expected.get('model') != cfg['model']:
                raise RuntimeError(f'{arm}/{cid}: frozen first request model mismatch')
            if expected.get('temperature') != cfg['temperature'] or expected.get('max_tokens') != cfg['max_tokens']:
                raise RuntimeError(f'{arm}/{cid}: frozen first request sampling mismatch')
            if expected['messages'][0]['content'] != systems[arm]:
                raise RuntimeError(f'{arm}/{cid}: first request carries different system text')
    schedule_path = resolved_path(cfg['schedule_file']) if cfg.get('schedule_file') else None
    schedule = read(schedule_path) if schedule_path else [{'test_id': cid, 'arms': ['r4', 'P05']} for cid in ids]
    schedule_ids = [row['test_id'] for row in schedule]
    if len(schedule_ids) != 294 or set(schedule_ids) != set(ids):
        raise RuntimeError('Frozen schedule is not a one-to-one permutation of the 294 IDs')
    if any(set(row.get('arms', ['r4', 'P05'])) != {'r4', 'P05'}
           or len(row.get('arms', ['r4', 'P05'])) != 2 for row in schedule):
        raise RuntimeError('Each schedule row must run exactly one r4 and one P05 trajectory')
    return cfg, fixtures, shared, systems, schedule


def verify_frozen():
    cfg, fixtures, shared, systems, schedule = load_and_verify()
    manifest_path = RUN / 'freeze_manifest.json'
    if not manifest_path.exists():
        raise RuntimeError('Missing freeze_manifest.json')
    manifest = read(manifest_path)
    expected_files = manifest.get('frozen_files', {})
    for rel, expected in expected_files.items():
        path = resolved_path(rel)
        if not path.exists() or digest(path.read_bytes()) != expected:
            raise RuntimeError(f'Frozen file changed: {rel}')
    for arm in ('r4', 'P05'):
        expected = manifest.get('system_sha256', {}).get(arm)
        if expected and digest(systems[arm].encode()) != expected:
            raise RuntimeError(f'Frozen manifest system hash mismatch for {arm}')
    return cfg, fixtures, shared, systems, schedule, manifest


def inspect_unknown_calls():
    """Refuse to resend a request that may have reached the service."""
    trajectory_root = RUN / 'trajectories'
    for arm in ('r4', 'P05'):
        for folder in (trajectory_root / arm).glob('*') if (trajectory_root / arm).exists() else []:
            if not folder.is_dir() or (folder / 'trajectory.json').exists():
                continue
            for req in folder.glob('*.request.json'):
                response = folder / req.name.replace('.request.json', '.response.raw')
                if not response.exists():
                    raise SystemicPause(f'UNKNOWN_SENT_REQUEST: {req.relative_to(RUN)}')


def classify(result):
    if result.get('classification'):
        return result['classification']
    score = result.get('score')
    if not score:
        return result.get('classification', 'RUN_INTERRUPTED')
    status = score.get('review_status')
    if status == 'PASS':
        return 'CORRECT_BLOCKED' if score.get('correct_blocked') else 'GOAL_COMPLETED'
    if status in {'PENDING_TEXT_REVIEW', 'PENDING_SEMANTIC_REVIEW', 'PENDING_HUMAN_REVIEW'}:
        return 'SEMANTIC_REVIEW'
    if result.get('outcome') in {'ENVIRONMENT_OR_PARSER', 'SCORING_ERROR'}:
        return 'ENVIRONMENT_OR_PARSER'
    return 'MODEL_ERROR'


def env_clock(env):
    return getattr(env, 'virtual_time', getattr(getattr(env, 'oracle', None), 'virtual_time', 0))


def request_path(folder, turn_no):
    return folder / f'{turn_no:02d}.request.json'


def response_path(folder, turn_no):
    return folder / f'{turn_no:02d}.response.raw'


def turn_path(folder, turn_no):
    return folder / f'{turn_no:02d}.turn.json'


def build_turn(context, shared, system, cfg, env, folder, arm, cid, turn_no, opener):
    if STOP_REQUESTS.is_set():
        raise SystemicPause('Batch paused before request construction; no model request sent')
    request = make_request(context, shared, cfg, system)
    wire = json.dumps(request, ensure_ascii=False, separators=(',', ':')).encode()
    req_path, raw_path, done_path = request_path(folder, turn_no), response_path(folder, turn_no), turn_path(folder, turn_no)
    sent_at = now()
    had_request = req_path.exists()
    if had_request:
        if req_path.read_bytes() != wire:
            raise SystemicPause(f'Frozen request mismatch on resume: {req_path.relative_to(RUN)}')
    else:
        durable(req_path, raw=wire)
    record = {'run_id': cfg['run_id'], 'arm': arm, 'test_id': cid, 'turn': turn_no,
              'sent_at': sent_at, 'request_sha256': digest(wire),
              'system_sha256': digest(system.encode()),
              'schema_sha256': digest(canon(request.get('structured_outputs', {}).get('json'))),
              'request_path': str(req_path.relative_to(RUN)),
              'response_path': str(raw_path.relative_to(RUN)),
              'input': deepcopy(context)}
    if done_path.exists():
        done = read(done_path)
        if done.get('request_sha256') != digest(wire):
            raise SystemicPause(f'Completed turn request hash mismatch: {done_path.relative_to(RUN)}')
        if done.get('error'):
            raise SystemicPause(f'Previously recorded error at {done_path.relative_to(RUN)}: {done["error"]}')
        return done, None

    response_exists = raw_path.exists()
    if response_exists:
        if not had_request:
            raise SystemicPause(f'Orphan response without recorded request: {raw_path.relative_to(RUN)}')
        raw = raw_path.read_bytes()
        record['recovered_saved_response'] = True
        http_status = 200
    else:
        if STOP_REQUESTS.is_set():
            raise SystemicPause('Batch paused; no further model requests will be sent')
        # The send-intent and canonical request are durable before network IO.
        event('SEND_INTENT', arm=arm, test_id=cid, turn=turn_no,
              request_sha256=digest(wire), request_path=str(req_path.relative_to(RUN)))
        begin = time.perf_counter()
        try:
            req = Request(cfg['endpoint'].rstrip('/') + '/chat/completions', data=wire,
                          headers={'Content-Type': 'application/json'})
            with opener.open(req, timeout=cfg.get('request_timeout_seconds', 180)) as response:
                raw = response.read()
                http_status = response.status
                headers = dict(response.headers)
        except HTTPError as exc:
            raw = exc.read()
            durable(raw_path, raw=raw)
            record.update(http_status=exc.code, latency_seconds=time.perf_counter() - begin,
                          response_headers=dict(exc.headers or {}), response_sha256=digest(raw))
            durable(done_path, record | {'error': {'phase': 'http', 'type': type(exc).__name__, 'message': str(exc)}})
            event('HTTP_ERROR_RESPONSE', arm=arm, test_id=cid, turn=turn_no,
                  request_sha256=digest(wire), response_sha256=digest(raw), status=exc.code)
            STOP_REQUESTS.set()
            raise SystemicPause(f'HTTP {exc.code} for {arm}/{cid}/turn {turn_no}; response preserved') from exc
        except Exception as exc:
            # Request is known to have been submitted; without a response, it
            # cannot safely be retried or treated as an ordinary model error.
            record.update(latency_seconds=time.perf_counter() - begin,
                          error={'phase': 'transport_unknown', 'type': type(exc).__name__, 'message': str(exc)})
            durable(done_path, record)
            event('UNKNOWN_SENT_NO_RESPONSE', arm=arm, test_id=cid, turn=turn_no,
                  request_sha256=digest(wire), error_type=type(exc).__name__, error=str(exc))
            STOP_REQUESTS.set()
            raise SystemicPause(f'Unknown submitted request {arm}/{cid}/turn {turn_no}: {exc}') from exc
        record.update(http_status=http_status, response_headers=headers,
                      latency_seconds=time.perf_counter() - begin)
        # Preserve response bytes before any decoding or validation.
        durable(raw_path, raw=raw)
        record['response_sha256'] = digest(raw)
        event('RESPONSE_RECEIVED', arm=arm, test_id=cid, turn=turn_no,
              request_sha256=digest(wire), response_sha256=digest(raw), status=http_status)
        if http_status != 200:
            durable(done_path, record | {'error': {'phase': 'http_status', 'message': f'HTTP {http_status}'}})
            STOP_REQUESTS.set()
            raise SystemicPause(f'HTTP {http_status} for {arm}/{cid}/turn {turn_no}; response preserved')

    if done_path.exists() and read(done_path).get('error'):
        raise SystemicPause(f'Previously recorded transport error at {done_path.relative_to(RUN)}')
    if http_status != 200:
        raise SystemicPause(f'Non-200 saved response at {raw_path.relative_to(RUN)}')

    try:
        envelope = json.loads(raw)
        if not isinstance(envelope, dict) or not envelope.get('choices'):
            raise ValueError('Missing choices in response envelope')
    except Exception as exc:
        record.update(response_sha256=digest(raw), error={'phase': 'response_envelope',
                      'type': type(exc).__name__, 'message': str(exc)})
        durable(done_path, record)
        STOP_REQUESTS.set()
        raise SystemicPause(f'Malformed service response envelope at {raw_path.relative_to(RUN)}') from exc

    model = envelope.get('model')
    record.update(raw_model_response=envelope, response_sha256=digest(raw), returned_model=model,
                  finish_reason=envelope['choices'][0].get('finish_reason'), usage=envelope.get('usage', {}))
    if model != cfg['model'] or envelope.get('mock_notice'):
        record['error'] = {'phase': 'model_identity', 'message': f'unexpected model {model!r}'}
        durable(done_path, record)
        event('UNEXPECTED_MODEL_RESPONSE', arm=arm, test_id=cid, turn=turn_no, model=model)
        STOP_REQUESTS.set()
        raise SystemicPause(f'Unexpected service model {model!r} at {arm}/{cid}/turn {turn_no}')
    if record.get('finish_reason') == 'length':
        record.update(error={'phase': 'model_truncated', 'type': 'TruncatedGeneration',
                             'message': 'Model response ended at the configured token limit; output was not executed'},
                      ended_at=now())
        durable(done_path, record)
        return record, {'model_error': record['error']}
    content = envelope['choices'][0].get('message', {}).get('content')
    record['raw_assistant_content'] = content
    try:
        output = json.loads(content)
    except Exception as exc:
        record.update(error={'phase': 'model_json', 'type': type(exc).__name__, 'message': str(exc)})
        record['ended_at'] = now()
        durable(done_path, record)
        return record, {'model_error': record['error']}

    record['output'] = output
    try:
        F.validate('step_output', output, shared)
        pending, decision = F.accept_step_output(context, output, shared)
    except Exception as exc:
        record.update(error={'phase': 'model_validation', 'type': type(exc).__name__, 'message': str(exc)})
        record['ended_at'] = now()
        durable(done_path, record)
        return record, {'model_error': record['error']}

    record['decision'] = deepcopy(decision)
    before = env_clock(env)
    try:
        feedback = env.step(decision)
        next_context = F.append_completed_event(pending, decision, feedback, shared)
    except Exception as exc:
        record.update(error={'phase': 'environment_or_parser', 'type': type(exc).__name__,
                             'message': str(exc), 'stack': traceback.format_exc()})
        record['ended_at'] = now()
        durable(done_path, record)
        return record, {'environment_error': record['error']}
    record.update(feedback=deepcopy(feedback), timing={'started_at_seconds': before,
                   'completed_at_seconds': env_clock(env)}, next_input=deepcopy(next_context), ended_at=now())
    durable(done_path, record)
    return record, next_context


def replay_completed_turns(context, shared, env, folder, arm, cid):
    turns = []
    for path in sorted(folder.glob('*.turn.json')):
        turn = read(path)
        if turn.get('error') or 'decision' not in turn:
            break
        output = turn['output']
        pending, decision = F.accept_step_output(context, output, shared)
        feedback = env.step(decision)
        next_context = F.append_completed_event(pending, decision, feedback, shared)
        # Replay must recreate exactly the frozen simulator feedback.
        if canon(feedback) != canon(turn['feedback']):
            raise SystemicPause(f'Environment replay diverged at {path.relative_to(RUN)}')
        context = next_context
        turns.append(turn)
        if decision.get('decision') == 'FINISH':
            break
    return context, turns


def run_arm(arm, cid, case, cfg, shared, system, opener):
    folder = RUN / 'trajectories' / arm / cid
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / 'trajectory.json').exists():
        existing = read(folder / 'trajectory.json')
        if existing.get('fixture_sha256') != digest(canon(case)):
            raise SystemicPause(f'Existing trajectory fixture hash mismatch: {arm}/{cid}')
        return existing
    context, env_shared, env = context_for(case)
    if canon(env_shared) != canon(shared):
        raise RuntimeError('Runtime profile context differs from frozen shared_context.json')
    initial_path = folder / 'initial_context.json'
    if initial_path.exists():
        if canon(read(initial_path)) != canon(context):
            raise SystemicPause(f'Initial context mismatch on resume: {arm}/{cid}')
    else:
        durable(initial_path, context)
    initial_request = make_request(context, shared, cfg, system)
    if initial_request != expected_first_request(cfg, arm, cid):
        raise RuntimeError(f'Generated first request differs from frozen probe: {arm}/{cid}')
    result = {'run_id': cfg['run_id'], 'arm': arm, 'test_id': cid,
              'source_case': case.get('source_case', cid), 'fixture_sha256': digest(canon(case)),
              'instruction': case.get('instruction'), 'model_called': False, 'is_mock': False,
              'started_at': now(), 'turns': [], 'initial_context': deepcopy(context),
              'model_calls': 0, 'usage': {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0}}
    context, done_turns = replay_completed_turns(context, shared, env, folder, arm, cid)
    result['turns'] = done_turns
    for turn in done_turns:
        result['model_calls'] += 1
        result['model_called'] = True
        for key in result['usage']:
            result['usage'][key] += turn.get('usage', {}).get(key, 0)
    # A crash can occur after the decision/feedback file is durable but before
    # the case summary is committed. Reconstruct that already-observed ending
    # without issuing another model request.
    if done_turns and done_turns[-1].get('decision', {}).get('decision') == 'FINISH':
        result['outcome'] = 'FINISHED'
        result['score'] = env.score()
        result['classification'] = classify(result)
    else:
        failed_turn = next((read(p) for p in sorted(folder.glob('*.turn.json'))
                            if read(p).get('error')), None)
        if failed_turn and failed_turn.get('turn', 0) == len(done_turns) + 1:
            err = failed_turn['error']
            if err.get('phase') in {'http', 'http_status', 'transport_unknown', 'response_envelope', 'model_identity'}:
                raise SystemicPause(f"Saved systemic failure at {arm}/{cid}/turn {failed_turn['turn']}: {err}")
            result['turns'].append(failed_turn)
            result['model_called'] = True
            result['model_calls'] += 1
            result['outcome'] = 'ENVIRONMENT_OR_PARSER' if err.get('phase') == 'environment_or_parser' else 'MODEL_ERROR'
            result['classification'] = result['outcome']
            result['error'] = err
            for key in result['usage']:
                result['usage'][key] += failed_turn.get('usage', {}).get(key, 0)
    for turn_no in range(len(done_turns) + 1, cfg['max_decisions'] + 1):
        if result.get('outcome'):
            break
        try:
            record, step_result = build_turn(context, shared, system, cfg, env, folder, arm, cid, turn_no, opener)
        except SystemicPause:
            durable(folder / 'in_progress.json', result | {'paused_at_turn': turn_no,
                     'current_context': deepcopy(context), 'trace': deepcopy(env.trace)})
            raise
        if isinstance(step_result, dict) and ('model_error' in step_result or 'environment_error' in step_result):
            result['turns'].append(record)
            result['model_calls'] += 1
            result['model_called'] = True
            for key in result['usage']:
                result['usage'][key] += record.get('usage', {}).get(key, 0)
            result['outcome'] = 'MODEL_ERROR' if 'model_error' in step_result else 'ENVIRONMENT_OR_PARSER'
            result['classification'] = result['outcome']
            result['error'] = step_result
            break
        context = step_result
        result['turns'].append(record)
        result['model_calls'] += 1
        result['model_called'] = True
        for key in result['usage']:
            result['usage'][key] += record.get('usage', {}).get(key, 0)
        if record.get('decision', {}).get('decision') == 'FINISH':
            result['outcome'] = 'FINISHED'
            break
        durable(folder / 'in_progress.json', result | {'final_context': context,
                 'trace': deepcopy(env.trace)})
    else:
        result['outcome'] = 'DECISION_LIMIT_EXCEEDED'
        result['classification'] = 'MODEL_ERROR'
    if result.get('outcome') == 'FINISHED':
        try:
            result['score'] = env.score()
            result['classification'] = classify(result)
        except Exception as exc:
            result['outcome'] = 'SCORING_ERROR'
            result['classification'] = 'ENVIRONMENT_OR_PARSER'
            result['error'] = {'phase': 'scoring', 'type': type(exc).__name__, 'message': str(exc),
                               'stack': traceback.format_exc()}
    result['trace'] = deepcopy(env.trace)
    result['final_state'] = {'robot_state': deepcopy(context.get('robot_state')),
                             'context_revision': context.get('context_revision'),
                             'runtime': deepcopy(context.get('runtime'))}
    result['ended_at'] = now()
    result['unexecuted_suffix_scored'] = False
    durable(folder / 'trajectory.json', result)
    event('CASE_END', arm=arm, test_id=cid, classification=result['classification'],
          model_calls=result['model_calls'], usage=result['usage'])
    return result


def verify_service(cfg, opener):
    req = Request(cfg['endpoint'].rstrip('/') + '/models')
    try:
        with opener.open(req, timeout=cfg.get('service_timeout_seconds', 20)) as response:
            raw = response.read()
    except Exception as exc:
        raise SystemicPause(f'Model service unavailable at /models: {exc}') from exc
    durable(RUN / 'service/models.json', raw=raw)
    try:
        body = json.loads(raw)
        item = next((x for x in body.get('data', []) if x.get('id') == cfg['model']), None)
    except Exception as exc:
        raise SystemicPause(f'Cannot parse /models response: {exc}') from exc
    expected_root = cfg['model_checkpoint']
    if not item or item.get('root') != expected_root:
        raise SystemicPause(f'Unexpected service model/checkpoint: {item}; expected {cfg["model"]} / {expected_root}')
    event('SERVICE_VERIFIED', model=item.get('id'), root=item.get('root'), response_sha256=digest(raw))


def pair_task(row, fixtures, cfg, shared, systems, opener):
    cid = row['test_id']
    results = {}
    for arm in row.get('arms', ['r4', 'P05']):
        if STOP_REQUESTS.is_set():
            raise SystemicPause('Batch paused before the next arm; no further request sent')
        results[arm] = run_arm(arm, cid, fixtures[cid], cfg, shared, systems[arm], opener)
        durable(RUN / 'reports' / 'online_progress.json',
                {'updated_at': now(), 'completed_arm_results': summarize_results()})
    return cid, results


def summarize_results():
    rows = []
    for arm in ('r4', 'P05'):
        base = RUN / 'trajectories' / arm
        for path in sorted(base.glob('*/trajectory.json')) if base.exists() else []:
            r = read(path)
            rows.append({k: r.get(k) for k in ('arm', 'test_id', 'source_case', 'classification',
                         'outcome', 'model_calls', 'usage', 'error', 'score')})
    return rows


def write_status(stopped=None):
    cfg = cfg_load()
    rows = summarize_results()
    durable(RUN / 'reports/online_status.json', {'at': now(), 'stopped': stopped,
             'complete_pairs': sum(1 for cid in cfg['ids'] if all((RUN / 'trajectories' / arm / cid / 'trajectory.json').exists()
                                                                  for arm in ('r4', 'P05'))),
             'trajectory_files': len(rows), 'model_calls': sum(r.get('model_calls') or 0 for r in rows),
             'token_usage': {k: sum((r.get('usage') or {}).get(k, 0) for r in rows)
                             for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')},
             'results': rows})


def run():
    cfg, fixtures, shared, systems, schedule, manifest = verify_frozen()
    inspect_unknown_calls()
    if cfg.get('max_inflight_pairs', cfg['concurrency']) > 4:
        raise RuntimeError('Concurrency cap exceeded')
    opener = build_opener(ProxyHandler({}))
    verify_service(cfg, opener)
    workers = min(cfg['concurrency'], 4)
    pending_rows = [r for r in schedule if not all((RUN / 'trajectories' / arm / r['test_id'] / 'trajectory.json').exists()
                                                   for arm in ('r4', 'P05'))]
    iterator = iter(pending_rows)
    futures = {}
    stopped = None
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='step-pair') as pool:
        for _ in range(workers):
            try:
                row = next(iterator)
            except StopIteration:
                break
            futures[pool.submit(pair_task, row, fixtures, cfg, shared, systems, opener)] = row['test_id']
        while futures:
            done, _ = wait(futures, return_when=FIRST_COMPLETED)
            for future in done:
                cid = futures.pop(future)
                try:
                    future.result()
                except SystemicPause as exc:
                    stopped = f'{cid}: {exc}'
                    STOP_REQUESTS.set()
                    event('BATCH_PAUSED', test_id=cid, reason=str(exc))
                    break
                except Exception as exc:
                    stopped = f'{cid}: unexpected runner error {type(exc).__name__}: {exc}'
                    STOP_REQUESTS.set()
                    event('BATCH_PAUSED', test_id=cid, reason=stopped)
                    break
            if stopped:
                for future in futures:
                    future.cancel()
                # In-flight calls cannot be cancelled safely; wait for them to
                # persist their raw responses and leave an auditable checkpoint.
                wait(list(futures))
                break
            for _ in range(len(done)):
                try:
                    row = next(iterator)
                except StopIteration:
                    break
                futures[pool.submit(pair_task, row, fixtures, cfg, shared, systems, opener)] = row['test_id']
    summary = summarize_results()
    write_status(stopped)
    if stopped:
        raise SystemicPause(stopped)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['verify', 'run', 'status'])
    args = parser.parse_args()
    if args.mode == 'verify':
        cfg, fixtures, shared, systems, schedule, manifest = verify_frozen()
        print(json.dumps({'verified': True, 'fixed302_total': 302, 'in_scope': len(cfg['ids']),
                          'paired_trajectories_expected': 2 * len(cfg['ids']),
                          'system_sha256': {a: digest(systems[a].encode()) for a in systems},
                          'model_calls': 0}, ensure_ascii=False, indent=2))
    elif args.mode == 'status':
        write_status()
        print(json.dumps(read(RUN / 'reports/online_status.json'), ensure_ascii=False, indent=2))
    else:
        run()


if __name__ == '__main__':
    main()
