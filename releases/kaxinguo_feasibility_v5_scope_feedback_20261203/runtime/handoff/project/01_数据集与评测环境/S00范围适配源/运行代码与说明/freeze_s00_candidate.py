"""Freeze the S00 r4 user-first observation-delivery candidate."""
import difflib
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
PARENT = ROOT.parent / 'candidate_s00_03'
VERSION = '20261109-step-v5-fixed302-A-s00-r4'
IGNORED_PARTS = {'__pycache__', '.pytest_cache', '.omx'}

sys.path.insert(0, str(ROOT / '运行代码与说明'))
from unified_cases import public_case
from unified_runtime import make_request, make_step_input, profile_context
from unified_schema import VERSION as PROTOCOL_VERSION


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def file_digest(path):
    return digest(path.read_bytes())


def canonical_digest(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(',', ':')).encode('utf-8')
    return digest(raw)


def files_under(root):
    result = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_PARTS)
        for name in sorted(files):
            path = Path(base) / name
            if path.suffix in {'.pyc', '.pyo'} or name in {
                    'S00_SHA256SUMS', 'S00_freeze_manifest.json'}:
                continue
            result.append(path)
    return sorted(result)


def relative_map(root):
    return {path.relative_to(root).as_posix(): path for path in files_under(root)}


def main():
    cases = json.loads((ROOT / '数据集及参考计划/test_inputs.json').read_text(encoding='utf-8'))['cases']
    probe = next(case for case in cases if case['test_id'] == 'S04-01')
    shared = profile_context(probe['profile'])
    context = make_step_input(probe)
    request = make_request(context, shared, 'OFFLINE_FREEZE_PROBE')
    if (request['messages'][0]['role'] != 'system'
            or shared['Shared_Protocol']['protocol_version'] != PROTOCOL_VERSION):
        raise ValueError('UNEXPECTED_REQUEST_ENVELOPE')
    system = request['messages'][0]['content']
    transport_schema = request['structured_outputs']['json']
    request_probe = {
        'candidate_version': VERSION,
        'model_call_performed': False,
        'probe_case_id': probe['test_id'],
        'probe_source': 'public S04-01 input only; no private world, answer, or reference decisions',
        'constructed_request': request,
    }
    request_probe_path = ROOT / 'reports/S00_r4_effective_step_request_probe.json'
    request_probe_path.write_text(
        json.dumps(request_probe, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    active_config = [ROOT / '提示词与接口配置']
    active_legacy = [ROOT / 'legacy_v4/提示词与接口配置/prompts',
                     ROOT / 'legacy_v4/提示词与接口配置/schemas',
                     ROOT / 'legacy_v4/提示词与接口配置/example']
    active_files = [p for base in active_config + active_legacy
                    for p in files_under(base)]
    remaining_user_stop = [str(path.relative_to(ROOT)) for path in active_files
                           if b'USER_STOP' in path.read_bytes()]
    if remaining_user_stop:
        raise ValueError('ACTIVE_GENERATED_USER_STOP_REMAINS: ' + ', '.join(remaining_user_stop))
    if PROTOCOL_VERSION not in system:
        raise ValueError('V5_SYSTEM_PROTOCOL_MISMATCH')

    parent_prompt = PARENT / '提示词与接口配置/prompts/step_system.txt'
    candidate_prompt = ROOT / '提示词与接口配置/prompts/step_system.txt'
    before = parent_prompt.read_text(encoding='utf-8').splitlines(keepends=True)
    after = candidate_prompt.read_text(encoding='utf-8').splitlines(keepends=True)
    prompt_diff = ''.join(difflib.unified_diff(
        before, after, fromfile='candidate_s00_03/提示词与接口配置/prompts/step_system.txt',
        tofile='candidate_s00_04/提示词与接口配置/prompts/step_system.txt'))
    (ROOT / 'reports/S00_r4_prompt_diff.patch').write_text(prompt_diff, encoding='utf-8')

    parent_files = relative_map(PARENT)
    candidate_files = relative_map(ROOT)
    added, removed, modified = [], [], []
    for name in sorted(set(parent_files) | set(candidate_files)):
        if name not in parent_files:
            added.append(name)
        elif name not in candidate_files:
            removed.append(name)
        elif file_digest(parent_files[name]) != file_digest(candidate_files[name]):
            modified.append(name)

    exact_diff = []
    hash_only_large_files = []
    for name in modified:
        old_path, new_path = parent_files[name], candidate_files[name]
        if max(old_path.stat().st_size, new_path.stat().st_size) > 262144:
            hash_only_large_files.append({
                'path': name,
                'parent_sha256': file_digest(old_path),
                'candidate_sha256': file_digest(new_path),
                'parent_bytes': old_path.stat().st_size,
                'candidate_bytes': new_path.stat().st_size,
                'reason': 'Large generated artifact; exact byte hashes are in the inventory, semantic case changes are summarized separately.',
            })
            continue
        try:
            old = old_path.read_text(encoding='utf-8').splitlines(keepends=True)
            new = new_path.read_text(encoding='utf-8').splitlines(keepends=True)
        except UnicodeDecodeError:
            continue
        exact_diff.extend(difflib.unified_diff(
            old, new, fromfile=f'S00-r3/{name}', tofile=f'S00-r4/{name}'))
    for name in added:
        try:
            new = candidate_files[name].read_text(encoding='utf-8').splitlines(keepends=True)
        except UnicodeDecodeError:
            continue
        exact_diff.extend(difflib.unified_diff([], new, fromfile='/dev/null',
                                                tofile=f'S00-r4/{name}'))
    (ROOT / 'reports/S00_r4_parent_diff.patch').write_text(''.join(exact_diff), encoding='utf-8')

    case_changes = []
    case_file = '数据集及参考计划/expanded_legacy_cases.json'
    if case_file in modified:
        old_cases = json.loads(parent_files[case_file].read_text(encoding='utf-8'))['cases']
        new_cases = json.loads(candidate_files[case_file].read_text(encoding='utf-8'))['cases']
        old_by_id = {case['test_id']: case for case in old_cases}
        new_by_id = {case['test_id']: case for case in new_cases}
        for test_id in sorted(set(old_by_id) | set(new_by_id)):
            old_case, new_case = old_by_id.get(test_id), new_by_id.get(test_id)
            if old_case != new_case:
                keys = sorted(set(old_case or {}) | set(new_case or {}))
                case_changes.append({'test_id': test_id,
                    'changed_fields': [key for key in keys
                                       if (old_case or {}).get(key) != (new_case or {}).get(key)]})

    inventory_paths = files_under(ROOT)
    inventory_lines = [f'{file_digest(path)}  {path.relative_to(ROOT).as_posix()}'
                       for path in inventory_paths]
    inventory = '\n'.join(inventory_lines) + '\n'
    inventory_path = ROOT / 'S00_SHA256SUMS'
    inventory_path.write_text(inventory, encoding='utf-8')
    scope_manifest = json.loads((ROOT / 'reports/s00_fixed302_scope_manifest.json').read_text())
    offline = json.loads((ROOT / 'reports/s00_r4_offline_acceptance.json').read_text())
    report = {
        'candidate_version': VERSION,
        'evaluation_list_name': scope_manifest['evaluation_list_name'],
        'parent_candidate': '20261109-step-v5-fixed302-A-s00-r3',
        'source_freeze_manifest': '../configs/freeze_manifest.json',
        'source_freeze_manifest_sha256': file_digest(ROOT.parent / 'configs/freeze_manifest.json'),
        'parent_s00_manifest_sha256': file_digest(PARENT / 'reports/S00_freeze_manifest.json'),
        'protocol_version': PROTOCOL_VERSION,
        'model_calls': 0,
        'model_success_rate': 'NOT_MEASURED',
        'scope': {
            'fixed302_cases': scope_manifest['original_case_count'],
            'retained_cases': scope_manifest['retained_count'],
            'retained_by_main_category': scope_manifest['retained_by_main_category'],
            'excluded_cases': scope_manifest['excluded_count'],
            'excluded_by_reason': scope_manifest['excluded_by_reason'],
            'excluded_ids': scope_manifest['excluded_ids'],
            'a02_02_marker': scope_manifest['a02_02_marker'],
            'disposition_exhaustive': scope_manifest['retained_count'] + scope_manifest['excluded_count'] == 302,
        },
        'effective_configuration': {
            'step_prompt_file_sha256': file_digest(candidate_prompt),
            'step_prompt_body_sha256': file_digest(candidate_prompt),
            'effective_system_message_sha256': digest(system.encode('utf-8')),
            'shared_context_sha256': file_digest(ROOT / '提示词与接口配置/shared_context.json'),
            'local_strict_step_output_schema_sha256': file_digest(
                ROOT / '提示词与接口配置/schemas/step_output.schema.json'),
            'local_strict_step_input_schema_sha256': file_digest(
                ROOT / '提示词与接口配置/schemas/step_input.schema.json'),
            'transport_step_output_schema_sha256': canonical_digest(transport_schema),
            'request_builder_probe_path': 'reports/S00_r4_effective_step_request_probe.json',
            'request_builder_probe_sha256': file_digest(request_probe_path),
            'execution_entry': 'unified_runtime.accept_step_output -> unified_schema.validate; legacy-compatible calls route through unified_legacy.LegacyEnvironment and legacy_v4.protocol.compile_decision',
            'execution_entry_files': {
                name: file_digest(ROOT / name) for name in (
                    '运行代码与说明/unified_runtime.py',
                    '运行代码与说明/unified_schema.py',
                    'legacy_v4/运行代码与说明/protocol.py',
                    'legacy_v4/运行代码与说明/adapters.py',
                    'legacy_v4/运行代码与说明/ask_environment.py')},
            'active_generated_files_containing_USER_STOP': remaining_user_stop,
        },
        'inputs': {
            'fixed302_manifest_sha256': file_digest(ROOT.parent / 'configs/fixed302_manifest.json'),
            's00_scope_csv_sha256': file_digest(ROOT / 'reports/s00_fixed302_scope_r1.csv'),
            's00_scope_manifest_sha256': file_digest(ROOT / 'reports/s00_fixed302_scope_manifest.json'),
            'expanded_legacy_cases_sha256': file_digest(ROOT / '数据集及参考计划/expanded_legacy_cases.json'),
        },
        'clean_rebuild': {
            'generator_order': [
                'python 运行代码与说明/unified_migration.py',
                'python 运行代码与说明/generate_schemas.py',
                'python legacy_v4/运行代码与说明/generate_schemas.py',
                'python legacy_v4/运行代码与说明/generate_testset_schema.py',
                'python legacy_v4/运行代码与说明/generate_examples.py',
                'python 运行代码与说明/generate_s00_scope.py',
            ],
            'no_active_USER_STOP': True,
            'preflight_and_reference_replay': offline['retained_reference_replays_finished'],
            'retained_reference_replay_failures': len(offline['failures']),
        },
        'e01_01': {
            'scoring_rule_retained': True,
            'real_trace_and_synthetic_contrasts_test_file_sha256': file_digest(
                ROOT / 'legacy_v4/tests/test_e01_01_follow_terminal_semantics.py'),
            'report_polarity': 'Original FAIL -> review GOAL_COMPLETED is a scoring false negative when PASS is the positive class.',
        },
        'changes_vs_parent': {'modified': modified, 'added': added, 'removed': removed},
        'exact_diff_file': 'reports/S00_r4_parent_diff.patch',
        'exact_diff_sha256': file_digest(ROOT / 'reports/S00_r4_parent_diff.patch'),
        'large_generated_file_hash_diffs': hash_only_large_files,
        'expanded_legacy_case_semantic_changes': case_changes,
        'prompt_diff_vs_r3': {
            'parent_step_prompt_sha256': file_digest(parent_prompt),
            'candidate_step_prompt_sha256': file_digest(candidate_prompt),
            'diff_file': 'reports/S00_r4_prompt_diff.patch',
            'diff_file_sha256': file_digest(ROOT / 'reports/S00_r4_prompt_diff.patch'),
        },
        'inventory': {
            'path': inventory_path.name,
            'file_count': len(inventory_paths),
            'sha256': file_digest(inventory_path),
        },
        'historical_score_note': '121/302 remains the original batch score and denominator; it is not a score for the S00 retained list.',
    }
    (ROOT / 'reports/S00_freeze_manifest.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: report[key] for key in (
        'candidate_version', 'evaluation_list_name', 'scope', 'effective_configuration',
        'changes_vs_parent', 'prompt_diff_vs_r3', 'inventory', 'model_calls',
        'model_success_rate')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
