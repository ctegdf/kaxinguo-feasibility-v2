#!/usr/bin/env python3
"""Run or resume the fixed R24 comparison, replay the evidence, and package the return."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from experiment_r24 import Experiment, HANDOFF, HERE, INPUTS, MODELS, marker, runtime
from baseline import evidence_view
from review import packet
from run_full import lock
from run_r22 import check_endpoint, collect, counts_for, record_status, save_identical, stores_for
from transport import atomic, read, require, save, utc_now


def run(exp, root, models=MODELS, *, factory=None, verbose=True):
    """A repeated run verifies completed steps and submits only missing calls."""
    require(models and set(models) <= set(MODELS), "Unknown model selection")
    require(factory is None or exp.synthetic, "Test services require a synthetic manifest")
    root = Path(root)
    with lock(root, exp.manifest, create=True):
        key = lane = None
        try:
            for name in (*INPUTS, "KIT_SHA256.json", "REVIEW.md"):
                source = HERE / name
                if source.is_file():
                    atomic(root / "inputs" / name, source.read_bytes())
            stores = stores_for(exp, root, live=True, factory=factory)
            seen = {}

            def register_id(rid, owner):
                require(rid not in exp.prior_ids and (exp.synthetic or not rid.startswith("synthetic-")),
                        f"Historical or synthetic response ID: {owner}")
                require(seen.setdefault(rid, owner) == owner, f"Duplicate response ID: {owner}")

            for arm, store in stores.items():
                for rid, (cid, turn) in store.response_ids.items():
                    register_id(rid, (arm, cid, turn))
            selected = [(k, arm) for k, arm in exp.schedule if exp.lanes[arm]["model_key"] in models]
            for arm, store in stores.items():
                if any(lane_id == arm and not (store.root / "cases" / f"{k}.json").is_file()
                       for k, lane_id in selected):
                    check_endpoint(store)
            for i, (key, lane) in enumerate(selected, 1):
                store = stores[lane]

                def fetch(cid, turn, payload):
                    raw = store.fetch(cid, turn, payload)
                    register_id(json.loads(raw)["id"], (lane, cid, turn))
                    return raw

                def interrupted(native):
                    public = packet(evidence_view(native))
                    public.update(paused_at_turn=native.get("paused_at_turn"), current_context=native.get("current_context"))
                    save(store.root / "interruptions" / key / f"{native.get('paused_at_turn', 0):02d}.json", public)

                trace = exp.episode(key, lane, fetch, on_interrupted=interrupted)
                store.require_no_suffix(key, len(trace["turns"]))
                save_identical(store.root / "public_packets" / f"{key}.json", packet(evidence_view(trace)))
                save_identical(store.root / "cases" / f"{key}.json", marker(trace))
                if verbose:
                    print(f'{i}/{len(selected)} {lane} {key} {len(trace["turns"])} calls', flush=True)
            counts = counts_for(exp, root)
            complete = all(counts[arm] == len(keys) for arm, keys in exp.lane_ids.items())
            record_status(exp, root, "COMPLETE" if complete else "PARTIAL", selected_models=list(models))
        except (Exception, KeyboardInterrupt) as exc:
            record_status(exp, root, "STOPPED", test_id=key, lane=lane, reason=f"{type(exc).__name__}: {exc}")
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("verify", "run", "report", "collect"))
    parser.add_argument("--project", type=Path, default=HANDOFF / "project")
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--output", type=Path, help="return ZIP, outside the run directory")
    parser.add_argument("--models", choices=("both", *MODELS), default="both")
    parser.add_argument("--reviews", type=Path, help="optional completed blind review CSV")
    for model in MODELS:
        parser.add_argument("--endpoint-" + model, default=os.environ.get("R24_ENDPOINT_" + model.upper()))
    args = parser.parse_args()
    if args.mode != "verify" and not args.run_dir:
        parser.error("--run-dir is required")
    if args.mode == "collect" and not args.output:
        parser.error("--output is required for collect")
    if args.reviews and args.mode not in ("report", "collect"):
        parser.error("--reviews belongs to report/collect")
    root = args.run_dir.resolve() if args.run_dir else None
    endpoints = {m: getattr(args, "endpoint_" + m) for m in MODELS}
    if root and (root / "manifest.json").is_file():
        recorded = read(root / "manifest.json")["models"]
        endpoints = {m: override or recorded[m]["endpoint"] for m, override in endpoints.items()}
    with runtime(args.project.resolve()) as rt:
        exp = Experiment(rt, endpoints)
        if args.mode == "verify":
            print(json.dumps(exp.verification(), ensure_ascii=False))
            return
        if args.mode == "run":
            run(exp, root, MODELS if args.models == "both" else (args.models,))
            return
        from review_r24 import report
        with lock(root, exp.manifest):
            error_path = root / "stages" / exp.stage / "collection_error.json"
            try:
                result = report(exp, root, args.reviews)
            except Exception as exc:
                if args.mode == "collect":
                    save(error_path, {"reason": f"{type(exc).__name__}: {exc}", "at": utc_now(), "report_verified": False})
                    collect(root, args.output)
                raise
            error_path.unlink(missing_ok=True)
            if args.mode == "collect":
                collect(root, args.output)
        fields = ("stage", "registered_episodes", "completed_episodes", "pending_public_packets", "reviewed_episodes")
        print(json.dumps({k: result[k] for k in fields}, ensure_ascii=False))


if __name__ == "__main__":
    main()
