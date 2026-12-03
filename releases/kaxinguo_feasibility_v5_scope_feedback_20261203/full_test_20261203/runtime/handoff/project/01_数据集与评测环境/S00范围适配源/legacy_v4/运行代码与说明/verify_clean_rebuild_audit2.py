"""Build from authored sources into an empty output tree, without model calls."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
GENERATED_DATA = (
    'test_inputs.json', 'validation_data.json', 'reference_plans.json',
    'coverage_summary.json', 'legacy_case_map.json', 'step_snapshots.json',
    'model_results_template.json', 'catalog_manifest.json', 'architecture_manifest.json',
    'split_manifest.json', 'split_integrity_report.json', 'dedup_report.json',
    'minimal_contrasts.json', 'coverage_matrix.json', 'branch_manifest.json',
    'blueprint_map.json', 'length_composition_report.json', 'fixture.schema.json',
    'migration_v4.json', 'oq_manifest.json',
)
SCRIPTS = ('generate_schemas.py', 'generate_testset_schema.py', 'build_single_task_suite.py',
           'generate_examples.py', 'preflight_audit2.py')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generated_paths(root):
    return [root / '数据集及参考计划' / name for name in GENERATED_DATA] + [
        *sorted((root / '提示词与接口配置/schemas').glob('*.json')),
        *sorted((root / '提示词与接口配置/example').glob('*.json')),
    ]


def check(*, report_path, retain_copy=False):
    temporary = Path(tempfile.mkdtemp(prefix='step-audit2-clean-rebuild-'))
    clean = temporary / 'candidate'
    commands, mismatch, missing = [], [], []
    before = {str(p.relative_to(ROOT)): sha(p) for p in generated_paths(ROOT) if p.exists()}
    source_paths = [*sorted((ROOT / '运行代码与说明').glob('*.py')),
                    *sorted((ROOT / '提示词与接口配置').glob('*.json')),
                    *sorted((ROOT / '提示词与接口配置/prompts').glob('*')),
                    *sorted((ROOT / '数据源').rglob('*.json'))]
    source_hashes = {str(p.relative_to(ROOT)): sha(p) for p in source_paths if p.is_file()}
    try:
        # Only source code and declared authoring inputs are copied. Previous
        # generated data, schema, examples and acceptance reports are absent.
        code = clean / '运行代码与说明'; code.mkdir(parents=True)
        for source in (ROOT / '运行代码与说明').glob('*.py'):
            shutil.copy2(source, code / source.name)
        data = clean / '数据集及参考计划'; data.mkdir()
        shutil.copytree(ROOT / '数据源', clean / '数据源')
        config = clean / '提示词与接口配置'; config.mkdir()
        for source in (ROOT / '提示词与接口配置').glob('*.json'):
            shutil.copy2(source, config / source.name)
        shutil.copytree(ROOT / '提示词与接口配置/prompts', config / 'prompts')
        (config / 'example').mkdir()
        for name in SCRIPTS:
            command = [sys.executable, '-B', str(code / name)]
            if name == 'preflight_audit2.py':
                command += ['--report', str(temporary / 'preflight.json')]
            result = subprocess.run(command, cwd=clean, capture_output=True, text=True)
            commands.append({'script': name, 'exit_code': result.returncode,
                             'stdout': result.stdout, 'stderr': result.stderr})
            if result.returncode:
                break
        for relative, digest in before.items():
            actual = clean / relative
            if not actual.exists():
                missing.append(relative)
            elif sha(actual) != digest:
                mismatch.append({'path': relative, 'candidate_sha256': digest, 'clean_sha256': sha(actual)})
        source_changed = [relative for relative, digest in {**before, **source_hashes}.items()
                          if sha(ROOT / relative) != digest]
        all_commands_passed = len(commands) == len(SCRIPTS) and all(c['exit_code'] == 0 for c in commands)
        report = {'repair_id': json.loads((ROOT / '提示词与接口配置/release_config.json').read_text())['environment_revision'], 'source_repair_id': '20261030-step-observe-semantic-v4-r2', 'model_called': False,
                  'scope': 'EMPTY_GENERATED_OUTPUT_TREE_REBUILD_FROM_AUTHORED_SOURCES',
                  'passed': all_commands_passed and not mismatch and not missing and not source_changed,
                  'generated_files_compared': len(before), 'mismatches': mismatch, 'missing': missing,
                  'source_outputs_changed': source_changed, 'commands': commands,
                  'authoring_source_sha256': source_hashes, 'generated_file_sha256': before,
                  'authoring_inputs': ['数据源/v3 immutable source manifest and authored fixtures',
                                      'v4_migration.py', 'oq_cases.py', 'build_observe_semantic_suite.py',
                                      'shared_context.json', 'release_config.json', 'v4 interface prompts'],
                  'copied_prior_acceptance_reports': [],
                  'temporary_copy': str(temporary) if retain_copy else None}
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        return report
    finally:
        if not retain_copy:
            shutil.rmtree(temporary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, default=ROOT / '运行代码与说明/clean_rebuild_report.json')
    parser.add_argument('--retain-copy', action='store_true')
    args = parser.parse_args()
    report = check(report_path=args.report, retain_copy=args.retain_copy)
    print(json.dumps({k: v for k, v in report.items()
                      if k not in {'commands', 'authoring_source_sha256', 'generated_file_sha256'}}, ensure_ascii=False))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
