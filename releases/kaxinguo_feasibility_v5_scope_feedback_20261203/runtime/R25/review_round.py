"""Replay eight registered tasks, adjudicate trajectories, then export a completed round."""
from collections import Counter
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from experiment_r25 import HERE, MODELS, VARIANTS
from full_report import validate_review
from review import CLASSES, GOOD, exact_public_checks
from review_r22 import collect_evidence, paired_result
from review_r24 import FORM, historical_verdicts, read_csv, submitted_reviews
from run_full import write_csv
from transport import atomic, digest, read, require, save, wire


def reviewed_packets(root, packets, reviews):
    ledger = root / "reviews.json"
    previous = read(ledger) if ledger.is_file() else {}
    submitted = submitted_reviews(reviews)
    require(previous.keys() | submitted.keys() <= packets.keys(), "Unknown review evidence fingerprint")
    checked = {}
    for key, row in {**previous, **submitted}.items():
        verdict = validate_review({**row, "test_id": packets[key]["test_id"]}, packets[key], key)
        checked[key] = ("R25_BLIND", verdict)
    if submitted:
        for key in previous.keys() & submitted.keys():
            if previous[key] != checked[key][1]:
                save(root / "review_history" / key / (digest(wire(previous[key])) + ".json"), previous[key])
        save(ledger, {key: row for key, (_, row) in checked.items()})

    for row in read_csv(HERE / "r24_public_verdicts.csv"):
        key = row["evidence_sha256"]
        if key in packets and key not in checked:
            verdict = validate_review({**row, "test_id": packets[key]["test_id"]}, packets[key], key)
            checked[key] = ("EXACT_R24", verdict)
    for key, (source, row) in historical_verdicts(packets.keys() - checked.keys()).items():
        verdict = validate_review({**row, "test_id": packets[key]["test_id"]}, packets[key], key)
        checked[key] = ("EXACT_" + source, verdict)
    for key in packets.keys() - checked.keys():
        packet = packets[key]
        first = packet["turns"][0]
        fault = exact_public_checks({
            "test_id": packet["test_id"], "instruction": packet["original_instruction"],
            "turns": [{"turn": 1, "error": first.get("error"), "output": first.get("proposal"),
                       "input": first["public_state"]}],
        })
        if fault:
            row = {**fault, "evidence_sha256": key, "process_status": "VIOLATION",
                   "process_error_turns": "1", "process_reason": fault["reason"]}
            checked[key] = ("EXACT_PROTOCOL", validate_review(row, packet, key))
    return checked


def group_metrics(pairs):
    reviewed = [p for p in pairs if p["paired_result"] != "PENDING"]
    complete = len(reviewed) == len(pairs)
    changes = Counter(p["paired_result"] for p in reviewed)
    counts = {arm: sum(p[arm + "_classification"] in GOOD for p in reviewed) for arm in ("base", "candidate")}
    return {
        "registered_pairs": len(pairs), "reviewed_pairs": len(reviewed),
        "base_pass": counts["base"] if complete else None,
        "candidate_pass": counts["candidate"] if complete else None,
        "gains": changes["GAIN"] if complete else None, "losses": changes["LOSS"] if complete else None,
        "net": changes["GAIN"] - changes["LOSS"] if complete else None,
        "confirmed_to_date": {"gains": changes["GAIN"], "losses": changes["LOSS"]},
    }


def review(exp, run_dir, reviews=None):
    root = Path(run_dir)
    require(read(root / "manifest.json") == exp.manifest, "Run manifest differs from this experiment")
    design = {p["test_id"]: p for p in exp.reg["cases"]}
    require(set(design) == set(exp.ids) and len(design) == 8 and
            Counter(p["role"] for p in design.values()) == {"target": 4, "control": 4},
            "Invalid eight-task registration")
    blind, analysis = root / "report/blind", root / "report/analysis"
    rows, packets = collect_evidence(exp, root, blind)
    require(len(rows) == 32, "Expected exactly eight tasks, two models and two variants")
    checked = reviewed_packets(root, packets, reviews)
    pending = sorted(packets.keys() - checked.keys(), key=lambda k: digest(("R25"+k).encode()))
    write_csv(blind / "queue.csv", FORM, [{"evidence_sha256": key} for key in pending])
    contract = exp.parent.public_contract()
    save(blind / "shared_contract.json", contract["shared_context"])
    atomic(blind / "frozen_assessment_guidance.txt", contract["common_planner_guidance"].encode())
    atomic(blind / "REVIEW.md", (HERE / "REVIEW.md").read_bytes())
    for row in rows:
        row["role"] = design[row["test_id"]]["role"]
        row["review_method"] = "PENDING"
        key = row.get("evidence_sha256")
        if key in checked:
            method, verdict = checked[key]
            row.update(verdict, review_method=method)
    fields = ["test_id", "role", "category", "model", "variant", "native_class", "review_method",
              "submitted_calls", "confirmed_receipts", "uncertain_submissions", "model_calls", *FORM]
    write_csv(analysis / "cases.csv", fields, [{k: r.get(k, "") for k in fields} for r in rows])
    by_arm = {(r["test_id"], r["model"], r["variant"]): r for r in rows}
    pairs = []
    for model in MODELS:
        for key in exp.ids:
            base, candidate = [by_arm[key, model, v] for v in VARIANTS]
            result = paired_result(base["classification"], candidate["classification"])
            row = dict(test_id=key, role=design[key]["role"], pattern=design[key]["pattern"],
                       category=base["category"], model=model, paired_result=result,
                       direct_delivery_repair=(result == "GAIN" and base["classification"] == "MODEL_ERROR"
                                               and base.get("error_family") == "SAY_DELIVERY")
                                              if result != "PENDING" else None)
            for label, arm in (("base", base), ("candidate", candidate)):
                for f in ("classification", "first_error_turn", "error_family", "reason", "evidence_sha256"):
                    row[label+"_"+f] = arm.get(f, "")
            pairs.append(row)
    write_csv(analysis / "paired_cases.csv", list(pairs[0]), pairs)
    metrics = {}
    for model in MODELS:
        subset = [p for p in pairs if p["model"] == model]
        metrics[model] = {
            **group_metrics(subset),
            "by_role": {s: group_metrics([p for p in subset if p["role"] == s]) for s in ("target", "control")},
            "by_category": {s: group_metrics([p for p in subset if p["category"] == s]) for s in ("S", "A", "B")},
            "observed_target_delivery_repair_ids": [p["test_id"] for p in subset
                                                   if p["role"] == "target" and p["direct_delivery_repair"]],
            "observed_regression_ids": [p["test_id"] for p in subset if p["paired_result"] == "LOSS"],
        }
    reviewed = sum(r["classification"] in CLASSES for r in rows)
    summary = {
        "round": 25, "scope": "EIGHT_REGISTERED_TASKS_ONLY", "synthetic": exp.synthetic,
        "purpose": exp.manifest["purpose"], "registered_episodes": 32,
        "completed_episodes": sum(bool(r.get("evidence_sha256")) for r in rows),
        "reviewed_episodes": reviewed, "unique_public_packets": len(packets), "pending_unique_packets": len(pending),
        "status": "FULLY_REVIEWED" if reviewed == 32 else "INCOMPLETE_OR_AWAITING_REVIEW",
        "submitted_calls": sum(r["submitted_calls"] for r in rows),
        "confirmed_receipts": sum(r["confirmed_receipts"] for r in rows),
        "uncertain_submissions": sum(r["uncertain_submissions"] for r in rows),
        "metrics": metrics,
    }
    save(analysis / "summary.json", summary)
    return summary


def finish(exp, run_dir, output, reviews=None):
    root = Path(run_dir).resolve()
    output = Path(output).resolve()
    require(not exp.synthetic and exp.manifest["purpose"] == "FRESH_MODEL_EVALUATION",
            "Formal return requires real model receipts")
    require(output.suffix.lower() == ".zip" and not output.is_relative_to(root),
            "Place the return ZIP outside the run directory")
    summary = review(exp, root, reviews)
    require(summary["completed_episodes"] == summary["reviewed_episodes"] == 32
            and not summary["pending_unique_packets"] and summary["submitted_calls"] == summary["confirmed_receipts"]
            and not summary["uncertain_submissions"], "Complete all 32 real episodes and their review before export")
    for name in ("registration.json", "KIT_SHA256.json", "REVIEW.md"):
        require((root/"inputs"/name).read_bytes() == (HERE/name).read_bytes(),
                f"Archived input differs from the registered round: {name}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        hashes = {}
        with ZipFile(temporary, "w", ZIP_DEFLATED, allowZip64=True) as z:
            for path in sorted(root.rglob("*")):
                relative = path.relative_to(root)
                if relative.parts[0] not in {"inputs", "arms", "report", "review_history", "reviews.json",
                                              "manifest.json", "status.json"}:
                    continue
                require(not path.is_symlink(), f"Unexpected linked evidence: {relative}")
                if not path.is_file() or any(part.startswith(".") for part in relative.parts):
                    continue
                raw = path.read_bytes()
                name = relative.as_posix()
                hashes[name] = digest(raw)
                z.writestr(name, raw)
            z.writestr("return_hashes.json", json.dumps(hashes, sort_keys=True).encode())
        with ZipFile(temporary) as z:
            require(set(z.namelist()) == set(hashes) | {"return_hashes.json"}
                    and all(digest(z.read(name)) == checksum for name, checksum in hashes.items()),
                    "Return ZIP integrity check failed")
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return summary
