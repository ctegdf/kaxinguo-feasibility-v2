"""Run the frozen full comparison, then the separate transfer probes, and return one archive."""
import argparse
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


@contextmanager
def single_pipeline(root):
    root.parent.mkdir(parents=True, exist_ok=True)
    path = root.parent / ('.' + root.name + '.pipeline.lock')
    with path.open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise SystemExit(f'已有进程在处理 {root}，请使用其运行记录。') from error
        yield


def invoke(script, *args):
    result = subprocess.run([sys.executable, '-B', str(HERE / script), *map(str, args)])
    return result.returncode


def bundle(root, output):
    if not (root / 'manifest.json').is_file():
        print('尚未建立本轮运行目录。', file=sys.stderr, flush=True)
        return 1
    transfer = root / 'stages' / 'transfer_wires'
    transfer_error = root / 'stages' / 'transfer_collection_error.json'
    transfer_code = 0
    if (transfer / 'manifest.json').is_file():
        transfer_code = invoke('transfer/run_transfer.py', 'report', '--run-dir', transfer)
        if transfer_code:
            transfer_error.write_text(json.dumps({'transfer_replay_passed':False,
                'return_code':transfer_code}, indent=2) + '\n', encoding='utf-8')
        else:
            transfer_error.unlink(missing_ok=True)
    full_code = invoke('run_r24.py', 'collect', '--run-dir', root, '--output', output)
    if full_code == 0 and (transfer / 'status.json').is_file():
        status = json.loads((transfer / 'status.json').read_bytes())
        print(f'新场景单步验证：{status.get("completed", 0)}/48；与主实验分别计数。', flush=True)
    return full_code or transfer_code


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--verify-only', action='store_true', help='verify both protocols offline')
    mode.add_argument('--collect-only', action='store_true', help='archive existing evidence without calling either model')
    p.add_argument('--run-dir', type=Path, default=Path('R24_run'))
    p.add_argument('--output', type=Path, default=Path('R24_RETURN.zip'))
    p.add_argument('--models', choices=('both','qwen36','qwen35'), default='both')
    args = p.parse_args()
    if args.verify_only:
        return invoke('run_r24.py','verify') or invoke('transfer/run_transfer.py','verify')
    root, output = args.run_dir.resolve(), args.output.resolve()
    if root == output or output.is_relative_to(root) or root.is_relative_to(HERE) or output.is_relative_to(HERE):
        p.error('运行目录与回传 ZIP 请放在 R24 源代码目录外；ZIP 也须放在运行目录外。')
    with single_pipeline(root):
        if args.collect_only:
            return bundle(root, output)
        try:
            print('正在运行 294 题双模型同期对照。', flush=True)
            code = invoke('run_r24.py','run','--run-dir',root,'--models',args.models)
            if not code:
                print('正在运行单独计数的新场景单步验证。', flush=True)
                code = invoke('transfer/run_transfer.py','run','--run-dir',root/'stages/transfer_wires','--models',args.models)
        except KeyboardInterrupt:
            print('已中断。保留此目录，重新执行同一命令即可检查回执并续跑。', file=sys.stderr)
            return 130
        if code:
            print('本轮未跑齐，正在收集当前进度与中断证据。', file=sys.stderr, flush=True)
        archive_code = bundle(root, output)
        if archive_code == 0:
            print(f'回传文件：{output}', flush=True)
        return code or archive_code


if __name__ == '__main__':
    sys.exit(main())
