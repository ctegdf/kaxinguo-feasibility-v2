"""Verified wire replay, blind public adjudication and paired whole-task counts."""
from collections import Counter
import csv
from pathlib import Path

from experiment_r23 import HERE, MODELS, VARIANTS
from full_report import FIELDS, population, validate_review
from review import CLASSES, GOOD
from review_r22 import collect_evidence, paired_result, stage_accounting
from run_full import write_csv
from transport import atomic, digest, read, require, save, wire

FORM = [f for f in FIELDS if f != "test_id"] + ["anchor_status", "anchor_turns", "anchor_reason"]
ANCHOR_STATUS = {"USED_CORRECTLY", "MISUSED", "REDUNDANT_ASK", "NOT_REACHED", "NOT_APPLICABLE", "UNDETERMINED"}


def adjudicate(row, data, key):
    validated = validate_review({**row, "test_id": data["test_id"]}, data, key)
    status = row["anchor_status"].strip()
    turns = row["anchor_turns"].strip()
    reason = row["anchor_reason"].strip()
    require(status in ANCHOR_STATUS and reason, "Supply anchor status and public rationale")
    cited = [] if turns == "-" else [int(t.strip()) for t in turns.split(",")]
    require(len(set(cited)) == len(cited) and all(1 <= n <= len(data["turns"]) for n in cited),
            "Invalid anchor evidence turns")
    require(cited or status in {"NOT_REACHED", "NOT_APPLICABLE", "UNDETERMINED"},
            "Observed anchor decision needs turn citations")
    return {**validated, "anchor_status": status, "anchor_turns": turns, "anchor_reason": reason}


def load_submitted(path):
    if path is None:
        return {}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        require(set(FORM) <= set(reader.fieldnames or []), "Missing R23 review fields")
        entries = {}
        for row in reader:
            if not any((row.get(k) or "").strip() for k in FORM if k != "evidence_sha256"):
                continue
            key = row["evidence_sha256"]
            require(key not in entries, "Duplicate evidence hash in submitted CSV")
            entries[key] = row
    return entries


def summarize(exp, rows):
    populations, pairs, changes = [], [], {}
    index = {(r["test_id"], r["model"], r["variant"]): r for r in rows}
    detail = ("classification", "native_class", "first_error_turn", "error_family", "reason", "anchor_status",
              "anchor_turns", "anchor_reason", "evidence_sha256")
    for model in MODELS:
        for variant in VARIANTS:
            group = [r for r in rows if r["model"] == model and r["variant"] == variant]
            for cat in ("ALL", "S", "A", "B"):
                subset = [r for r in group if cat == "ALL" or r["category"] == cat]
                populations.append({"model": model, "variant": variant, "category": cat, **population(subset),
                                    "anchor_status_counts": dict(Counter(r["anchor_status"] for r in subset
                                                                        if "anchor_status" in r))})
        results = []
        for key in exp.ids:
            base, candidate = (index[key, model, v] for v in VARIANTS)
            pair = paired_result(base["classification"], candidate["classification"])
            results.append({"model": model, "test_id": key, "category": base["category"],
                            "stratum": base["pilot_stratum"], "primary": key in exp.reg["primary_ids"],
                            "r20_historically_correct": key in exp.reg["r20_passing_controls"][model],
                            "pair_result": pair,
                            "direct_model_repair": base["classification"] == "MODEL_ERROR" and candidate["classification"] in GOOD,
                            **{f"{arm}_{k}": r.get(k) for arm, r in zip(VARIANTS, (base, candidate)) for k in detail}})
        pairs.extend(results)
        groups = {name: [r["test_id"] for r in results if r["pair_result"] == name]
                  for name in ("GAIN", "LOSS", "BOTH_CORRECT", "NEITHER_CONFIRMED", "PENDING")}
        changes[model] = {"registered_pairs": len(results), "paired_cases": groups,
                          "net_confirmed_correct_on_reviewed_pairs": len(groups["GAIN"]) - len(groups["LOSS"]),
                          "primary_direct_whole_task_repairs": [r["test_id"] for r in results if r["primary"] and r["direct_model_repair"]],
                          "historically_correct_candidate_nonpasses": [
                              r["test_id"] for r in results if r["r20_historically_correct"]
                              and r["anchor_r23_classification"] in CLASSES - GOOD]}
    return populations, pairs, changes


def report(exp, root, review_path=None):
    root = Path(root)
    dest = root / "report" / exp.stage
    blind, out = dest / "blind", dest / "analysis"
    rows, packets = collect_evidence(exp, root, blind)
    prior_path = root / "reviews.json"
    previous = read(prior_path) if prior_path.exists() else {}
    submitted = load_submitted(review_path)
    require((submitted.keys() | previous.keys()) <= packets.keys(), "Review references absent public evidence")
    reviewed = {key: adjudicate(row, packets[key], key) for key, row in {**previous, **submitted}.items()}
    if submitted:
        for key in submitted.keys() & previous.keys():
            if reviewed[key] != previous[key]:
                save(root / "review_history" / key / f"{digest(wire(previous[key]))}.json", previous[key])
        save(prior_path, reviewed)
    pending = sorted(packets.keys() - reviewed.keys(), key=lambda key: digest(("R23" + key).encode()))
    write_csv(blind / "queue.csv", FORM, [{"evidence_sha256": key} for key in pending])
    contract = exp.parent.public_contract()
    save(blind / "shared_contract.json", contract["shared_context"])
    atomic(blind / "frozen_assessment_guidance.txt", contract["common_planner_guidance"].encode())
    atomic(blind / "REVIEW.md", (HERE / "REVIEW.md").read_bytes())
    for row in rows:
        if row.get("evidence_sha256") in reviewed:
            row.update(reviewed[row["evidence_sha256"]])
    pops, pairs, changes = summarize(exp, rows)
    case_fields = ["test_id", "category", "pilot_stratum", "model", "variant", "native_class", "model_calls",
                   "total_tokens", "submitted_calls", "confirmed_receipts", "uncertain_submissions", *FORM]
    write_csv(out / "cases.csv", case_fields, rows)
    write_csv(out / "populations.csv", list(pops[0]), pops)
    write_csv(out / "paired_cases.csv", list(pairs[0]), pairs)
    summary = {"stage": exp.stage, "purpose": exp.manifest["purpose"], "registered_episodes": len(rows),
               "completed_episodes": sum("evidence_sha256" in r for r in rows), "unique_public_packets": len(packets),
               "pending_public_packets": len(pending), "reviewed_episodes": sum(r["classification"] in CLASSES for r in rows),
               "fresh_paired_comparison": changes, "stage_accounting": stage_accounting(rows)}
    save(out / "summary.json", summary)
    return summary
