"""Prepare a blinded queue and merge previous task verdicts by exact public packet hash."""
import argparse
import csv
from collections import defaultdict
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ANCHOR = ("anchor_status", "anchor_turns", "anchor_reason")


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return list(reader.fieldnames or []), list(reader)


def write(path, fields, data):
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        out = csv.DictWriter(stream, fields, extrasaction="ignore")
        out.writeheader()
        out.writerows(data)


def previous():
    evidence = HERE.parent / "handoff" / "evidence"
    sources = [
        ("R22", rows(HERE / "reference" / "R22_public_reviews.csv")[1]),
        ("R21", json.loads((evidence / "R21_AUDIT/all_public_reviews.json").read_bytes()).values()),
        ("R20", rows(evidence / "R20_AUDIT/R20_all_public_verdicts.csv")[1]),
    ]
    found = defaultdict(list)
    for name, entries in sources:
        for r in entries:
            found[r["evidence_sha256"]].append((name, r))
    return found


def matches(queue):
    history = previous()
    keep = {}
    for row in queue:
        key = row["evidence_sha256"]
        candidates = history[key]
        signatures = {tuple(str(r.get(f) or "") for f in ("classification", "first_error_turn", "error_family"))
                      for _, r in candidates}
        if candidates and len(signatures) == 1:
            keep[key] = candidates[0]
    return keep


def completed(path, fields, expected):
    names, data = rows(path)
    if names != list(fields) or len(data) != len(expected) or {r["evidence_sha256"] for r in data} != expected:
        raise ValueError(f"Wrong headers or changed queue membership in {path}")
    return {r["evidence_sha256"]: r for r in data}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("prepare", "merge"))
    p.add_argument("--queue", required=True, type=Path)
    p.add_argument("--work", required=True, type=Path)
    a = p.parse_args()
    fields, queue = rows(a.queue)
    if not {"classification", "evidence_sha256", *ANCHOR} <= set(fields):
        raise ValueError("Expected R23 blinded review queue")
    keys = {r["evidence_sha256"] for r in queue}
    if len(keys) != len(queue):
        raise ValueError("Duplicate hash in queue")
    keep = matches(queue)
    new, known = a.work/"new_trajectories.csv", a.work/"matching_trajectories.csv"
    subset = ["evidence_sha256", *ANCHOR]
    if a.mode == "prepare":
        a.work.mkdir(parents=True, exist_ok=True)
        if new.exists() or known.exists():
            raise ValueError("Existing review forms: retain these drafts or select a new --work directory")
        write(new, fields, [r for r in queue if r["evidence_sha256"] not in keep])
        write(known, subset, [r for r in queue if r["evidence_sha256"] in keep])
    else:
        new_rows = completed(new, fields, keys - keep.keys())
        anchor_rows = completed(known, subset, set(keep))
        merged = []
        for row in queue:
            key = row["evidence_sha256"]
            if key in keep:
                source, old = keep[key]
                r = {**old, **anchor_rows[key], "reviewer":f"R23 checked anchor; task from {source} ({old['reviewer']})"}
            else:
                r = new_rows[key]
            if not all((r.get(k) or "").strip() for k in ("classification", *ANCHOR)):
                raise ValueError(f"Review incomplete for {key}")
            merged.append(r)
        write(a.work/"completed_reviews.csv", fields, merged)
    print(json.dumps({"unique_packets":len(keys), "task_verdict_reused":len(keep),
                      "fresh_task_reviews":len(queue)-len(keep)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
