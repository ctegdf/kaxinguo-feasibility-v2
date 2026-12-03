"""Preflight and replay the retained S00 fixed302 cases without model calls."""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
VERSION = '20261109-step-v5-fixed302-A-s00-r4'
sys.path.insert(0, str(ROOT / '运行代码与说明'))

from unified_cases import public_case
from unified_runtime import profile_context, replay
from unified_schema import validate


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    scope_path = ROOT / 'reports/s00_fixed302_scope_r1.csv'
    manifest_path = ROOT / 'reports/s00_fixed302_scope_manifest.json'
    dataset_path = ROOT / '数据集及参考计划/expanded_legacy_cases.json'
    scope_manifest = read(manifest_path)
    cases = {case['test_id']: case for case in read(dataset_path)['cases']}
    with scope_path.open(newline='', encoding='utf-8-sig') as handle:
        rows = list(csv.DictReader(handle))
    fixed_ids = [row['test_id'] for row in rows]
    retained = [row['test_id'] for row in rows if row['scope_status'] == 'IN_SCOPE']
    excluded = [row['test_id'] for row in rows if row['scope_status'] == 'OUT_OF_SCOPE']
    if (len(rows) != 302 or len(set(fixed_ids)) != 302
            or set(fixed_ids) != set(scope_manifest['retained_ids']) | set(scope_manifest['excluded_ids'])
            or set(retained) != set(scope_manifest['retained_ids'])
            or set(excluded) != set(scope_manifest['excluded_ids'])
            or set(fixed_ids) - set(cases)):
        raise ValueError('S00_SCOPE_DISPOSITION_MISMATCH')

    counts = Counter()
    requested_stop_kinds = Counter()
    completion_reasons = Counter()
    follow_params_asks = 0
    failures = []
    for ordinal, test_id in enumerate(retained, 1):
        case = cases[test_id]
        shared = profile_context(case['profile'])
        try:
            validate('fixture', case, shared)
            public = public_case(case)
            validate('public_case', public, shared)
            trace = case['reference_trace_migrated']
            if not trace or trace[-1]['decision'].get('decision') != 'FINISH':
                raise ValueError('REFERENCE_MISSING_FINISH')
            for turn in trace:
                validate('decision', turn['decision'], shared)
                validate('result', turn['feedback'], shared)
                decision = turn['decision']
                if decision.get('decision') == 'ASK' and decision.get('reply_spec', {}).get('kind') == 'FOLLOW_PARAMS':
                    follow_params_asks += 1
                if decision.get('skill') == 'FOLLOW':
                    stop = decision['args']['stop_condition']
                    conditions = stop.get('conditions', [stop])
                    requested_stop_kinds.update(condition['kind'] for condition in conditions)
            run = replay(public, case, case['reference_decisions'], shared)
            if run['outcome'] != 'FINISHED' or run['real_model_calls'] != 0:
                raise ValueError('REFERENCE_REPLAY_NOT_FINISHED_OR_MODEL_CALLED')
            completion_reasons.update(
                turn['feedback']['data']['completion_reason']
                for turn in run['trace'] if turn['decision'].get('skill') == 'FOLLOW')
            counts[case['main_category']] += 1
        except Exception as exc:
            failures.append({'test_id': test_id, 'error': f'{type(exc).__name__}: {exc}'})
        if ordinal % 50 == 0 or ordinal == len(retained):
            print(f'S00 offline: {ordinal}/{len(retained)} retained, failures={len(failures)}', flush=True)

    e01_path = ROOT / 'legacy_v4/tests/test_e01_01_follow_terminal_semantics.py'
    report = {
        'version': VERSION,
        'evaluation_list_name': scope_manifest['evaluation_list_name'],
        'scope': 'OFFLINE_PREFLIGHT_AND_AUTHORED_REFERENCE_REPLAY_NOT_MODEL_EVALUATION',
        'model_calls': 0,
        'fixed302_cases': len(rows),
        'retained_cases': len(retained),
        'excluded_cases': len(excluded),
        'retained_reference_replays_finished': len(retained) - len(failures),
        'retained_by_main_category': dict(sorted(counts.items())),
        'retained_reference_follow_stop_kinds': dict(sorted(requested_stop_kinds.items())),
        'retained_reference_follow_completion_reasons': dict(sorted(completion_reasons.items())),
        'retained_reference_follow_params_asks': follow_params_asks,
        'excluded_ids': excluded,
        'e01_01_location_regression_test_sha256': sha256(e01_path),
        'failures': failures,
    }
    out = ROOT / 'reports/s00_r4_offline_acceptance.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: value for key, value in report.items() if key != 'failures'},
                     ensure_ascii=False, indent=2))
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
