#!/usr/bin/env python3
"""Verify, run, replay, and package the R22 paired pilot or eligible development extension."""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

sys.dont_write_bytecode = True
if __name__ == "__main__":
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--handoff", type=Path)
    handoff_arg = pre.parse_known_args()[0].handoff
    if handoff_arg:
        os.environ["R22_HANDOFF"] = str(handoff_arg.resolve())

from experiment_r22 import Experiment, HANDOFF, HERE, MODELS, marker, runtime
from baseline import canonical, evidence_view
from review import packet
from run_full import lock, write_csv
from transport import atomic, digest, ledger, read, require, save, utc_now
from wire_store import WireStore


def stores_for(exp, root, *, live=False, factory=None):
    result = {}
    for lane in exp.lanes:
        path = root / "arms" / lane
        if live:
            path.mkdir(parents=True, exist_ok=True)
        result[lane] = WireStore(path, exp.store_config(lane), live=live,
                                 opener=factory(lane) if factory else None)
    return result


def check_endpoint(st):
    # Keep the last valid checkpoint receipt usable for replay if a later probe fails.
    m = st.rt.manifest
    with st.opener.open(m["endpoint"] + "/models", timeout=20) as response:
        raw = response.read()
    atomic(st.root / "service" / "observed" / (digest(raw) + ".json"), raw)
    service = json.loads(raw)
    require(any(model.get("id") == m["model"] and model.get("root") == m["checkpoint"]
                for model in service["data"]), "Service does not advertise registered model/checkpoint")
    atomic(st.root / "service/models.json", raw)
    ledger(st.root, "SERVICE_VERIFIED", model=m["model"], checkpoint=m["checkpoint"])
    st.checked = True


def save_identical(path, value):
    if path.is_file():
        require(read(path) == value, f"Saved record disagrees with deterministic replay: {path}")
    else:
        save(path, value)


def counts_for(exp, root):
    return {l: sum((root / "arms" / l / "cases" / f"{k}.json").is_file() for k in keys)
            for l, keys in exp.lane_ids.items()}


def record_status(exp, root, status, **fields):
    record = {"status": status, "stage": exp.stage, "completed_by_lane": counts_for(exp, root),
              "registered_by_lane": {l: len(ids) for l, ids in exp.lane_ids.items()}, "at": utc_now(), **fields}
    save(root / "stages" / exp.stage / "status.json", record)
    save(root / "status.json", record)


def run(exp, root, models=MODELS, *, factory=None, verbose=True):
    require(models and set(models) <= set(MODELS), "Unknown model")
    require(factory is None or exp.synthetic, "Injected model service requires a synthetic manifest")
    with lock(root, exp.manifest, create=True):
        key = lane = None
        try:
            for name in ("registration.json", "REVIEW.md", "SELECTION.md", "selection_evidence.csv", "KIT_SHA256.json"):
                path = HERE / name
                if path.is_file():
                    atomic(root / "inputs" / name, path.read_bytes())
            schedule = exp.pilot_schedule
            if exp.stage == "development":
                from review_r22 import report
                summary = report(exp.for_stage("pilot"), root)
                require(not exp.synthetic and summary["pilot_gate_passed"],
                        "Development extension requires a completed, passing, publicly reviewed R22 pilot")
                schedule = exp.complement_schedule
            stores = stores_for(exp, root, live=True, factory=factory)
            seen = {}
            def register_id(rid, owner):
                require(rid not in exp.prior_ids and (exp.synthetic or not rid.startswith("synthetic-")),
                        f"Historical or synthetic response ID in registered run: {owner}")
                require(seen.setdefault(rid, owner) == owner, f"Response ID is shared by different submissions: {owner}")
            for store_lane, st in stores.items():
                for rid, (cid, turn) in st.response_ids.items():
                    register_id(rid, (store_lane, cid, turn))
            selected = [(k, l) for k, l in schedule if exp.lanes[l]["model_key"] in models]
            for lane, st in stores.items():
                if any(l == lane and not (st.root / "cases" / f"{k}.json").is_file() for k, l in selected):
                    check_endpoint(st)
            for i, (key, lane) in enumerate(selected, 1):
                st = stores[lane]
                def fetch(cid, turn, payload):
                    raw = st.fetch(cid, turn, payload)
                    register_id(json.loads(raw)["id"], (lane, cid, turn))
                    return raw
                def interrupted(native):
                    # A prefix can be inspected after a service interruption but has no verdict/marker.
                    data = packet(evidence_view(native))
                    data.update(paused_at_turn=native.get("paused_at_turn"), current_context=native.get("current_context"))
                    save(st.root / "interruptions" / key / f"{native.get('paused_at_turn', 0):02d}.json", data)
                trace = exp.episode(key, lane, fetch, on_interrupted=interrupted)
                st.require_no_suffix(key, len(trace["turns"]))
                public = packet(evidence_view(trace))
                save_identical(st.root / "public_packets" / f"{key}.json", public)
                save_identical(st.root / "cases" / f"{key}.json", marker(trace))
                if verbose:
                    print(f'{i}/{len(selected)} {lane} {key} {len(trace["turns"])} calls', flush=True)
            counts = counts_for(exp, root)
            finished = all(counts[l] == len(ids) for l, ids in exp.lane_ids.items())
            record_status(exp, root, "COMPLETE" if finished else "PARTIAL", selected_models=list(models))
        except (Exception, KeyboardInterrupt) as exc:
            record_status(exp, root, "STOPPED", test_id=key, lane=lane, reason=f"{type(exc).__name__}: {exc}")
            raise


def collect(root, destination):
    """Archive even interrupted/unchecked evidence; checksums describe exactly what is inside."""
    destination = destination.resolve()
    require(not destination.is_relative_to(root.resolve()), "Place return ZIP outside run directory")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        hashes = {}
        with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as archive:
            for p in sorted(root.rglob("*")):
                rel = p.relative_to(root)
                require(not p.is_symlink(), f"Unexpected linked evidence: {rel}")
                if not p.is_file() or any(part.startswith(".") for part in rel.parts):
                    continue
                if (rel.parts[0] not in {"inputs", "stages", "report", "review_history", "arms", "reviews"}
                        and str(rel) not in {"manifest.json", "status.json", "reviews.json", "completed_reviews.csv"}):
                    continue
                data = p.read_bytes()
                hashes[rel.as_posix()] = digest(data)
                archive.writestr(rel.as_posix(), data)
            archive.writestr("return_hashes.json", canonical(hashes))
        with ZipFile(tmp) as archive:
            require(archive.testzip() is None and set(archive.namelist()) == {*hashes, "return_hashes.json"}
                    and all(digest(archive.read(name)) == sha for name, sha in hashes.items()), "Invalid return ZIP")
        os.replace(tmp, destination)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("verify", "run", "report", "collect"))
    parser.add_argument("--handoff", type=Path)
    parser.add_argument("--project", type=Path, default=HANDOFF / "project")
    parser.add_argument("--stage", choices=("pilot", "development"), default="pilot")
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--models", choices=("both", *MODELS), default="both")
    parser.add_argument("--reviews", type=Path)
    for m in MODELS:
        parser.add_argument("--endpoint-" + m, default=os.environ.get("R22_ENDPOINT_" + m.upper()))
    a = parser.parse_args()
    if a.mode != "verify" and not a.run_dir:
        parser.error("--run-dir is required")
    if a.mode == "collect" and not a.output:
        parser.error("--output is required")
    if a.reviews and a.mode not in ("report", "collect"):
        parser.error("--reviews belongs to report/collect")
    with runtime(a.project) as rt:
        exp = Experiment(rt, {m: getattr(a, "endpoint_" + m) for m in MODELS}, stage=a.stage)
        if a.mode == "verify":
            print(json.dumps(exp.verification(), ensure_ascii=False))
            return
        root = a.run_dir.resolve()
        if a.mode == "run":
            run(exp, root, MODELS if a.models == "both" else (a.models,))
            return
        from review_r22 import report
        with lock(root, exp.manifest):
            try:
                result = report(exp, root, a.reviews)
            except Exception as exc:
                if a.mode == "collect":
                    save(root / "stages" / a.stage / "collection_error.json",
                         {"reason": f"{type(exc).__name__}: {exc}", "at": utc_now(), "report_verified": False})
                    collect(root, a.output)
                raise
            if a.mode == "collect":
                collect(root, a.output)
        print(json.dumps({k: result[k] for k in ("stage", "registered_episodes", "completed_episodes",
              "pending_public_packets", "reviewed_episodes", "pilot_gate_passed") if k in result}, ensure_ascii=False))


if __name__ == "__main__":
    main()
