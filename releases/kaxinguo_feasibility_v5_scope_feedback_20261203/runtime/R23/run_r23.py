#!/usr/bin/env python3
"""Verify, run, replay and collect the registered R23 dual-model diagnostic."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from experiment_r23 import Experiment, HANDOFF, HERE, INPUTS, MODELS, marker, runtime
from baseline import evidence_view
from review import packet
from run_full import lock
from run_r22 import check_endpoint, collect, counts_for, record_status, save_identical, stores_for
from transport import atomic, read, require, save, utc_now
from review_r23 import report


def run(exp, root, models=MODELS, *, factory=None, verbose=True):
    require(models and set(models) <= set(MODELS), "Unknown model")
    require(factory is None or exp.synthetic, "Injected service requires a synthetic manifest")
    root = Path(root)
    with lock(root, exp.manifest, create=True):
        key = lane = None
        try:
            for name in (*INPUTS, "KIT_SHA256.json", "SELECTION.md"):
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
            for lane, st in stores.items():
                if any(arm == lane and not (st.root / "cases" / f"{k}.json").is_file() for k, arm in selected):
                    check_endpoint(st)
            for i, (key, lane) in enumerate(selected, 1):
                store = stores[lane]

                def fetch(cid, turn, payload):
                    raw = store.fetch(cid, turn, payload)
                    register_id(json.loads(raw)["id"], (lane, cid, turn))
                    return raw

                def interrupted(native):
                    data = packet(evidence_view(native))
                    data.update(paused_at_turn=native.get("paused_at_turn"), current_context=native.get("current_context"))
                    save(store.root / "interruptions" / key / f"{native.get('paused_at_turn', 0):02d}.json", data)

                trace = exp.episode(key, lane, fetch, on_interrupted=interrupted)
                store.require_no_suffix(key, len(trace["turns"]))
                save_identical(store.root / "public_packets" / f"{key}.json", packet(evidence_view(trace)))
                save_identical(store.root / "cases" / f"{key}.json", marker(trace))
                if verbose:
                    print(f'{i}/{len(selected)} {lane} {key} {len(trace["turns"])} calls', flush=True)
            counts = counts_for(exp, root)
            done = all(counts[arm] == len(keys) for arm, keys in exp.lane_ids.items())
            record_status(exp, root, "COMPLETE" if done else "PARTIAL", selected_models=list(models))
        except (Exception, KeyboardInterrupt) as exc:
            record_status(exp, root, "STOPPED", test_id=key, lane=lane, reason=f"{type(exc).__name__}: {exc}")
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("verify", "run", "report", "collect"))
    parser.add_argument("--project", type=Path, default=HANDOFF / "project")
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--models", choices=("both", *MODELS), default="both")
    parser.add_argument("--reviews", type=Path)
    for model in MODELS:
        parser.add_argument("--endpoint-" + model, default=os.environ.get("R23_ENDPOINT_" + model.upper()))
    args = parser.parse_args()
    if args.mode != "verify" and not args.run_dir:
        parser.error("--run-dir is required")
    if args.mode == "collect" and not args.output:
        parser.error("--output is required")
    if args.reviews and args.mode not in ("report", "collect"):
        parser.error("--reviews belongs to report/collect")
    with runtime(args.project) as rt:
        exp = Experiment(rt, {m: getattr(args, "endpoint_" + m) for m in MODELS})
        if args.mode == "verify":
            print(json.dumps(exp.verification(), ensure_ascii=False))
            return
        root = args.run_dir.resolve()
        if args.mode == "run":
            run(exp, root, MODELS if args.models == "both" else (args.models,))
            return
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
        print(json.dumps({k: result[k] for k in ("stage", "registered_episodes", "completed_episodes",
                         "pending_public_packets", "reviewed_episodes")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
