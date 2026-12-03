"""Generate or check the current repository file manifest, excluding itself."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / '运行代码与说明' / 'release_manifest.json'
ORIGINAL = ROOT / '运行代码与说明' / '原始release_manifest_frozen.json'


def build():
    config = json.loads((ROOT / '提示词与接口配置' / 'release_config.json').read_text(encoding='utf-8'))
    listed = subprocess.check_output(
        ['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], cwd=ROOT)
    paths = sorted({Path(item.decode('utf-8')) for item in listed.split(b'\0') if item})
    files = []
    for relative in paths:
        if ROOT / relative == MANIFEST:
            continue
        path = ROOT / relative
        if not path.is_file():
            continue
        raw = path.read_bytes()
        files.append({'path': relative.as_posix(), 'sha256': hashlib.sha256(raw).hexdigest(),
                      'bytes': len(raw)})
    return {'kind': 'repo_protocol_v3_manifest',
            'note': 'Current repository files; excludes this manifest and ignored runtime state.',
            'protocol_version': config['protocol_version'],
            'dataset_id': config['dataset_id'],
            'frozen_core_manifest_path': str(ORIGINAL.relative_to(ROOT)),
            'frozen_core_manifest_sha256': hashlib.sha256(ORIGINAL.read_bytes()).hexdigest(),
            'file_count': len(files), 'files': files}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    expected = json.dumps(build(), ensure_ascii=False, indent=2) + '\n'
    if args.check:
        if MANIFEST.read_text(encoding='utf-8') != expected:
            parser.exit(1, 'release_manifest.json is stale\n')
        print('release_manifest.json matches current files')
    else:
        MANIFEST.write_text(expected, encoding='utf-8')
        print(f'wrote {MANIFEST.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
