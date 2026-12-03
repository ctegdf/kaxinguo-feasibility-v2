"""Run the archived stage 01 planner against the migrated fixed294 suite."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import fcntl
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import time

from verify_scope_migration import DATASET, FIXTURES, LegacyEnvironment, PROJECT, ROOT, public_case
from unified_runtime import accept_step_output, append_completed_event, make_step_input
from unified_schema import SCOPE_VERSION, scope_context
from live_model import LiveModel, LiveModelError

sys.path.insert(0, str(ROOT / "runtime/R25"))
from plan import Planner


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save(path, record):
    raw = json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(gzip.compress(raw, compresslevel=3) if path.suffix == ".gz" else raw + b"\n")
    temp.replace(path)


def load(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def transition(state, env, output, shared):
    pending, decision = accept_step_output(state, output, shared)
    pending["_expected_sample_time"] = env.virtual_time
    feedback = env.step(decision)
    return append_completed_event(pending, decision, feedback, shared), feedback


def is_service_error(error):
    return str(error).startswith(("模型服务连接失败", "模型服务返回 HTTP"))


def result(classification, step=None, stage=None, reason=None, detail=None, outcome=None, scoring=None):
    return {"classification": classification, "last_outcome": outcome, "scoring": scoring,
            "next_error": {"step": step, "stage": stage, "reason": reason, "detail": detail}
            if stage else None}


def evaluate_episode(case, row, shared, turns, env, state):
    from score_full_scope import evaluate
    classification, scoring = evaluate(env, case, row, shared)
    return result(classification, outcome=turns[-1]["output"]["outcome"], scoring=scoring)


def episode(case, row, shared, planner, model, path, score_only):
    record = load(path) if path.exists() else {
        "case": {key: case[key] for key in ("test_id", "instruction", "split", "main_category")},
        "turns": [], "result": None, "started_at": timestamp(),
    }
    final = record["result"]
    if final and not score_only and final["classification"] != "SERVICE_ERROR":
        return final["classification"]
    if score_only and (not final or final["classification"] in {
            "SERVICE_ERROR", "HARNESS_ERROR"} or final["next_error"]):
        return final["classification"] if final else "IN_PROGRESS"
    source = case["legacy_source"]
    env = LegacyEnvironment(source["public"], source["private"], case, shared)
    state = make_step_input(public_case(case), shared)
    turns = record["turns"]
    for previous in turns:
        if previous.get("feedback") is None:
            if previous.get("stage") in {"request", "service"}:
                continue
            raise RuntimeError(f"Cannot restore recorded step {previous['step']}")
        state, feedback = transition(state, env, previous["output"], shared)
        if feedback != previous["feedback"]:
            raise RuntimeError(f"Replay divergence at recorded step {previous['step']}")

    if not score_only:
        record["result"] = None
        save(path, record)
        while state["runtime"]["state"] != "FINISHED":
            step = state["context_revision"]
            if len(state["events"]) >= shared["Shared_Protocol"]["max_decisions_per_episode"]:
                record["result"] = result("MODEL_ERROR", step, "limit", "DECISION_LIMIT",
                                          "尚未结束，已达到公开协议的决策上限")
                break
            turn = {"step": step, "stage": "request", "feedback": None}
            turns.append(turn)
            turn["request"] = planner.build(state, model=model.model)
            save(path, record)
            started = time.monotonic()
            try:
                turn["output"], turn["response"] = model.request(turn["request"])
            except LiveModelError as error:
                turn["response"] = error.original_response
                turn["latency_seconds"] = round(time.monotonic() - started, 3)
                server = is_service_error(error)
                turn["stage"] = "service" if server else "response"
                classification = "SERVICE_ERROR" if server else "MODEL_ERROR"
                record["result"] = result(classification, step, turn["stage"], type(error).__name__, str(error))
                break
            turn["latency_seconds"] = round(time.monotonic() - started, 3)
            try:
                turn["stage"] = "accept"
                pending, decision = accept_step_output(state, turn["output"], shared)
                pending["_expected_sample_time"] = env.virtual_time
                turn["stage"] = "execute"
                feedback = env.step(decision)
                turn["stage"] = "feedback"
                state = append_completed_event(pending, decision, feedback, shared)
            except (ValueError, KeyError, TypeError) as error:
                detail = str(error)
                prefix = detail.split(":")[0].split(" [")[0].split(" ")[0].strip("'")
                classification = "MODEL_ERROR"
                if turn["stage"] == "feedback" or (turn["stage"] == "execute" and prefix.startswith("WORLD_DATA_MISSING")):
                    classification = "ENVIRONMENT_OR_PARSER"
                if detail.startswith("SEMANTIC_REVIEW_REQUIRED"):
                    classification = "SEMANTIC_REVIEW"
                record["result"] = result(classification, step, turn["stage"], prefix, detail)
                break
            turn.update(stage="accepted", feedback=feedback, execution_path=env.execution_paths[-1])
            save(path, record)
    if state["runtime"]["state"] == "FINISHED":
        if score_only:
            record["result"] = evaluate_episode(case, row, shared, turns, env, state)
        else:
            record["result"] = result("CAPTURED", outcome=turns[-1]["output"]["outcome"])
    record["finished_at"] = timestamp()
    record["final_state"] = state
    save(path, record)
    return record["result"]["classification"]


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--out", type=Path, default=ROOT / "run_full")
    options.add_argument("--workers", type=int, default=10)
    options.add_argument("--score-only", action="store_true")
    args = options.parse_args()
    if args.workers < 1:
        options.error("workers must be positive")
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        execute(args)


def execute(args):
    migration_dir = ROOT / "evidence/01"
    fixture_raw = FIXTURES.read_bytes()
    overlay_path = migration_dir / "fixture_overlays.json"
    overlay_data = load(overlay_path)
    ids = sorted(overlay_data["cases"])
    rows = {row["new_id"]: row for row in load(migration_dir / "case_migration.json")["cases"]}
    fixtures = json.loads(fixture_raw)
    assert len(ids) == 294 and set(ids) == set(rows) == set(fixtures)
    assert all(row["replay"]["status"] == "PASS" for row in rows.values())
    planner = Planner(PROJECT)
    model = LiveModel("qwen36")
    shared = scope_context(planner.base.builder.shared)
    source_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    fixed = dict(dataset=DATASET, protocol_version=SCOPE_VERSION, source_commit=source_commit,
                 model_id=model.model_id, endpoint=model.endpoint, case_ids=ids,
                 fixture_sha256=sha256(fixture_raw).hexdigest(),
                 overlays_sha256=sha256(overlay_path.read_bytes()).hexdigest())
    manifest_path = args.out / "manifest.json"
    if manifest_path.is_file():
        manifest = load(manifest_path)
        assert all(manifest[key] == value for key, value in fixed.items()), "Run configuration changed"
    elif args.score_only:
        raise ValueError("No capture manifest for this run")
    else:
        save(manifest_path, {**fixed, "started_at": timestamp(), "workers": args.workers})
    episodes = args.out / "episodes"
    episodes.mkdir(exist_ok=True)
    counts = Counter()
    failed = []
    # Initialize the imported legacy modules before the parallel workers use them.
    from unified_legacy import module
    for name in ("verify_release", "protocol", "semantic_query", "single_task_evaluation"):
        module(name)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = {}
        for test_id in ids:
            case = {**fixtures[test_id], **overlay_data["cases"][test_id]}
            case.pop("reference_trace_migrated", None)
            case.pop("migrated_bt_reference", None)
            path = episodes / f"{test_id}.json.gz"
            jobs[pool.submit(episode, case, rows[test_id], shared, planner, model, path, args.score_only)] = test_id
        for n, completed in enumerate(as_completed(jobs), 1):
            test_id = jobs[completed]
            try:
                status = completed.result()
            except Exception as error:
                failed.append(test_id)
                status = "HARNESS_ERROR"
                print(f"{test_id} {type(error).__name__}: {error}", flush=True)
            counts[status] += 1
            print(f"{n:03}/{len(ids)} {test_id} {status}", flush=True)
            if n % 10 == 0 or n == len(ids):
                save(args.out / "progress.json", {"processed": n, "counts": dict(counts), "errors": failed})
    if failed or counts["IN_PROGRESS"] or counts["SERVICE_ERROR"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
