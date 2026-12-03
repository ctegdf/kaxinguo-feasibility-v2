#!/usr/bin/env python3
"""Run or review the eight registered R25 cases."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
sys.path.insert(0, str(RUNTIME / "R25"))

from execute_r25 import run
from experiment_r25 import Experiment, HANDOFF, MODELS, runtime
from review_round import finish, review
from run_full import lock


def verify_distribution():
    for line in (ROOT / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        expected, name = line.split("  ", 1)
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file():
            raise ValueError(f"包内文件缺失或路径无效：{name}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"包内文件未通过校验：{name}")


def print_summary(summary):
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description="R25 八题整题对照与离线盲审")
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("verify", help="核对包内文件和八题注册，无模型调用")
    live = modes.add_parser("run", help="跑八题，按回执续跑，完成后生成盲审队列")
    live.add_argument("--models", choices=("both", *MODELS), default="both")
    score = modes.add_parser("review", help="离线重放，生成或导入盲审结果")
    close = modes.add_parser("finish", help="离线复算，完成32条真实轨迹及盲审后打包")
    for p in (live, score, close):
        p.add_argument("--run-dir", type=Path, default=Path("R25_run"))
    for p in (score, close):
        p.add_argument("--reviews", type=Path)
    close.add_argument("--output", type=Path, default=Path("R25_RETURN.zip"))
    args = parser.parse_args()

    if args.mode == "verify":
        verify_distribution()
        with runtime(HANDOFF / "project") as rt:
            exp = Experiment(rt)
            print_summary(exp.verification())
        return

    root = args.run_dir.resolve()
    if root == ROOT or root.is_relative_to(RUNTIME):
        parser.error("请使用独立运行目录，例如 R25_run")
    endpoints = {m: os.environ.get("R25_ENDPOINT_" + m.upper()) if args.mode == "run" else None for m in MODELS}
    manifest_path = root / "manifest.json"
    if manifest_path.is_file():
        saved = json.loads(manifest_path.read_bytes())
        if saved.get("synthetic") is not False or saved.get("stage") != "mini":
            parser.error("该目录不属于本轮八题真实运行")
        endpoints = {m: endpoints[m] or saved["models"][m]["endpoint"] for m in MODELS}
    elif args.mode != "run":
        parser.error("找不到本轮运行记录，请先执行 run 或指定其 --run-dir")

    with runtime(HANDOFF / "project") as rt:
        exp = Experiment(rt, endpoints)
        if args.mode == "run":
            chosen = MODELS if args.models == "both" else (args.models,)
            run(exp, root, models=chosen)
        with lock(root, exp.manifest):
            if args.mode == "finish":
                archive = args.output.resolve()
                if archive.is_relative_to(root) or archive.is_relative_to(RUNTIME) or archive.suffix.lower() != ".zip":
                    parser.error("回传 ZIP 应位于运行目录和 runtime 目录之外")
                summary = finish(exp, root, archive, args.reviews)
                print_summary(summary)
                print(f"回传包：{archive}", flush=True)
            else:
                print_summary(review(exp, root, getattr(args, "reviews", None)))
                print(f"八题盲审目录：{root / 'report' / 'blind'}", flush=True)


if __name__ == "__main__":
    main()
