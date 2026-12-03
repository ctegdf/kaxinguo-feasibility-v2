#!/usr/bin/env python3
"""Run, resume, review, and package two fresh 294-world evaluations."""
import argparse
import csv
import fcntl
import io
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED

sys.dont_write_bytecode = True
from full_experiment import HERE, MODELS, FullExperiment, marker, runtime
from baseline import canonical
from transport import atomic, digest, read, require, save, utc_now, check_service
from wire_store import WireStore


def check_kit():
    for name, expected in read(HERE / "KIT_SHA256.json").items():
        require(digest((HERE / name).read_bytes()) == expected, f"Changed kit file: {name}")


@contextmanager
def lock(root, manifest, create=False):
    if create:
        root.mkdir(parents=True, exist_ok=True)
    require(root.is_dir(), "Missing run directory")
    with (root / ".run.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        p = root / "manifest.json"
        if p.exists():
            require(read(p) == manifest, "Run belongs to different models, endpoints, settings, or kit")
        else:
            require(create and all(x.name == ".run.lock" for x in root.iterdir()), "Use a new run directory")
            save(p, manifest)
        yield


def write_csv(path, fields, rows):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                         for k, v in row.items()})
    atomic(path, buf.getvalue().encode("utf-8-sig"))


def open_stores(exp, root, live=False, opener_factory=None):
    stores = {}
    for model in MODELS:
        p = root / "arms" / model
        if live:
            p.mkdir(parents=True, exist_ok=True)
        stores[model] = WireStore(p, exp.store_config(model), live=live,
                                  opener=opener_factory(model) if opener_factory else None)
    return stores


def run(exp, root, selected=MODELS, *, opener_factory=None, verbose=True):
    require(selected and set(selected) <= set(MODELS), "Choose a registered model")
    with lock(root, exp.manifest, create=True):
        key = model = None
        try:
            stores = open_stores(exp, root, True, opener_factory)
            # All selected services must be correct before any new inference is sent.
            for model in selected:
                st = stores[model]
                if any(not (st.root / "cases" / (k + ".json")).exists() for k in exp.ids):
                    check_service(st.root, st.opener, st.rt.manifest)
                    st.checked = True
            schedule = [(k, m) for k, m in exp.schedule if m in selected]
            for i, (key, model) in enumerate(schedule, 1):
                st = stores[model]
                trace = exp.episode(key, model, st.fetch)
                st.require_no_suffix(key, len(trace["turns"]))
                dest = st.root / "cases" / (key + ".json")
                result = marker(trace)
                if dest.exists():
                    require(read(dest) == result, "Saved case does not replay")
                else:
                    save(dest, result)
                if verbose:
                    print(f"{i}/{len(schedule)} {model} {key}: {len(trace['turns'])} calls", flush=True)
        except Exception as exc:
            save(root / "status.json", {"status": "STOPPED", "test_id": key, "model": model,
                 "reason": f"{type(exc).__name__}: {exc}", "at": utc_now()})
            raise
        done = {m: sum((root / "arms" / m / "cases" / (k + ".json")).exists() for k in exp.ids)
                for m in MODELS}
        save(root / "status.json", {"status": "COMPLETE" if all(n == 294 for n in done.values()) else "PARTIAL",
                                    "completed_by_model": done, "at": utc_now()})


def collect(root, destination):
    destination = destination.resolve()
    require(not destination.is_relative_to(root.resolve()), "Place return archive outside run directory")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        hashes = {}
        with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as z:
            for p in sorted(root.rglob("*")):
                rel = p.relative_to(root)
                require(not p.is_symlink(), "Unexpected evidence symlink")
                if not p.is_file() or any(s.startswith(".") for s in rel.parts):
                    continue
                allowed = (rel.as_posix() in {"manifest.json", "status.json", "reviews.json"}
                           or rel.parts[0] in {"report", "review_history"}
                           or (len(rel.parts) >= 3 and rel.parts[0] == "arms" and rel.parts[1] in MODELS
                               and rel.parts[2] in {"wire", "cases", "service", "call_ledger.jsonl"}))
                if allowed:
                    raw = p.read_bytes(); hashes[rel.as_posix()] = digest(raw)
                    z.writestr(rel.as_posix(), raw)
            z.writestr("return_hashes.json", canonical(hashes))
        with ZipFile(tmp) as z:
            require(z.testzip() is None and set(z.namelist()) == set(hashes) | {"return_hashes.json"}
                    and all(digest(z.read(n)) == h for n, h in hashes.items()), "Bad return archive")
        os.replace(tmp, destination)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("verify", "run", "report", "collect"))
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--models", choices=("both", *MODELS), default="both")
    parser.add_argument("--endpoint-qwen36", default=os.environ.get("R20_ENDPOINT_QWEN36"))
    parser.add_argument("--endpoint-qwen35", default=os.environ.get("R20_ENDPOINT_QWEN35"))
    args = parser.parse_args()
    if args.mode != "verify" and not args.run_dir:
        parser.error("--run-dir is required")
    if args.mode == "collect" and not args.output:
        parser.error("--output is required")
    if args.reviews and args.mode not in {"report", "collect"}:
        parser.error("--reviews is only for report/collect")
    check_kit()
    with runtime(args.project) as rt:
        exp = FullExperiment(rt, {"qwen36": args.endpoint_qwen36, "qwen35": args.endpoint_qwen35})
        if args.mode == "verify":
            from verify_full import verify
            print(json.dumps(verify(exp), ensure_ascii=False)); return
        root = args.run_dir.resolve()
        if args.mode == "run":
            run(exp, root, MODELS if args.models == "both" else (args.models,)); return
        from full_report import report
        with lock(root, exp.manifest):
            summary = report(exp, root, args.reviews)
            if args.mode == "collect":
                collect(root, args.output)
        print(json.dumps({"completed_episodes": summary["completed_episodes"],
                          "fresh_response_ids": summary["fresh_response_ids"],
                          "pending_public_packets": summary["pending_public_packets"],
                          "models": {m: summary["models"][m]["overall"] for m in MODELS}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
