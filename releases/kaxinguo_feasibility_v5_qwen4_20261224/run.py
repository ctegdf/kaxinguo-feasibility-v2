"""Run a fresh comparison group using the published stage 01 snapshot."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from urllib.request import ProxyHandler, build_opener

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "kaxinguo_feasibility_v5_scope_feedback_20261203" / "full_test_20261203"
sys.path.insert(0, str(BASE))
import run_full_scope as harness
import live_model
import report_full_scope as report
from unified_legacy import module

live_model.MODEL_CONFIG = HERE / "models.json"
models = harness.load(live_model.MODEL_CONFIG)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def run(key, out, workers, score):
    if out.resolve() in {HERE / (m + suffix) for m in models for suffix in ("", "_thinking")}:
        raise ValueError("Use a separate --out directory for a repeat run")
    config = models[key]
    endpoint = (os.environ.get(f"R25_ENDPOINT_{key.upper()}") or config["endpoint"]).rstrip("/")
    model = live_model.LiveModel(key, endpoint=endpoint)
    planner = harness.Planner(harness.PROJECT, models=models)
    shared = harness.scope_context(planner.base.builder.shared)
    base_manifest = harness.load(BASE / "run_full/manifest.json")
    data = BASE / "evidence/01"
    overlay = data / "fixture_overlays.json"
    fixtures = harness.load(harness.FIXTURES)
    extras = harness.load(overlay)["cases"]
    rows = {r["new_id"]: r for r in harness.load(data / "case_migration.json")["cases"]}
    ids = sorted(extras)
    assert len(ids) == 294 and ids == sorted(fixtures) == sorted(rows)
    assert all(row["replay"]["status"] == "PASS" for row in rows.values())
    # The release repository has a different Git history from the frozen harness.
    archived = harness.load(HERE / key / "manifest.json")
    commit = archived["source_commit"]
    common = dict(dataset=harness.DATASET, protocol_version=harness.SCOPE_VERSION,
                  source_commit=commit, case_ids=ids, fixture_sha256=digest(harness.FIXTURES),
                  overlays_sha256=digest(overlay))
    assert all(base_manifest[k] == v for k, v in common.items()), "Frozen suite mismatch"
    files = [BASE / s for s in ("run_full_scope.py", "score_full_scope.py",
             "verify_scope_migration.py", "live_model.py", "runtime/R25/plan.py",
             "runtime/R25/scope_prompt.py", "evidence/01/case_migration.json")]
    fixed = dict(common, model_id=model.model_id, endpoint=model.endpoint, checkpoint=config["checkpoint"],
                 workers=workers, source_hashes={str(p.relative_to(BASE)): digest(p) for p in files},
                 runner_sha256=digest(Path(__file__)))
    if fixed["source_hashes"] != archived["source_hashes"]:
        raise ValueError("Frozen harness differs from the archived experiment")
    manifest = out / "manifest.json"
    if manifest.exists():
        current = harness.load(manifest)
        assert all(current[k] == v for k, v in fixed.items()), "Run configuration changed"
    elif score:
        raise ValueError("Missing run manifest")
    if not score:
        opener = build_opener(ProxyHandler({}))
        with opener.open(endpoint + "/models", timeout=10) as response:
            metadata = json.load(response)
        assert any(r["id"] == model.model_id and r["root"] == config["checkpoint"]
                   and r["max_model_len"] == 32768 for r in metadata["data"]), "Live model mismatch"
        if not manifest.exists():
            harness.save(manifest, dict(fixed, started_at=harness.timestamp(), service=metadata))
    for name in ("verify_release", "protocol", "semantic_query", "single_task_evaluation"):
        module(name)
    episodes = out / "episodes"
    episodes.mkdir(exist_ok=True)
    counts: Counter[str] = Counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = {}
        for test_id in ids:
            case = {**fixtures[test_id], **extras[test_id]}
            case.pop("reference_trace_migrated", None)
            case.pop("migrated_bt_reference", None)
            path = episodes / f"{test_id}.json.gz"
            task = pool.submit(harness.episode, case, rows[test_id], shared, planner, model, path, score)
            jobs[task] = test_id
        for n, task in enumerate(as_completed(jobs), 1):
            try:
                status = task.result()
            except Exception as exc:
                print(jobs[task], repr(exc), flush=True)
                status = "HARNESS_ERROR"
            counts[status] += 1
            print(harness.timestamp(), f"{n:03}/294", jobs[task], status, flush=True)
            harness.save(out / "progress.json", dict(processed=n, counts=counts,
                         phase="score" if score else "capture", updated_at=harness.timestamp()))
    if set(counts) & {"IN_PROGRESS", "HARNESS_ERROR", "SERVICE_ERROR"}:
        raise RuntimeError(dict(counts))
    if score:
        summary = report.summarize(out)
        assert summary["complete"] and set(summary["counts"]) <= set(report.CLASSIFICATIONS)
        harness.save(out / "summary.json", summary)
        report.atomic_text(out / "summary.md", report.markdown(summary))
        print(summary["counts"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=models)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--score-only", action="store_true")
    args = parser.parse_args()
    target = args.out or HERE / "repeat" / args.model
    target.mkdir(parents=True, exist_ok=True)
    with (target / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(args.model, target, args.workers, args.score_only)
