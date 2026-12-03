"""Replay fresh R24 evidence and compare R20-history and contemporaneous denominators."""
from collections import Counter, defaultdict
import csv
from pathlib import Path

from experiment_r24 import HERE
from full_report import FIELDS, population, validate_review
from review import CLASSES, GOOD
from review_r22 import collect_evidence, paired_result, stage_accounting
from run_full import write_csv
from transport import atomic, digest, read, require, save, wire

FORM = [name for name in FIELDS if name != "test_id"]
MODELS = ("qwen36", "qwen35")
VARIANTS = ("base", "semantic_r24")


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def historical_verdicts(hashes):
    """Reuse only adjudicated judgments on a complete matching public packet."""
    if not hashes:
        return {}
    evidence = HERE.parent / "handoff" / "evidence"
    sources = [
        ("R23", read_csv(HERE / "R23_public_reviews.csv")),
        ("R22", read_csv(HERE.parent / "R23/reference/R22_public_reviews.csv")),
        ("R21", read(evidence / "R21_AUDIT/all_public_reviews.json").values()),
        ("R20", read_csv(evidence / "R20_AUDIT/R20_all_public_verdicts.csv")),
    ]
    found = defaultdict(list)
    for source, rows in sources:
        for row in rows:
            key = row["evidence_sha256"]
            if key in hashes:
                found[key].append((source, row))
    matched = {}
    for key, choices in found.items():
        signatures = {(r["classification"], r["first_error_turn"], r["error_family"]) for _, r in choices}
        if len(signatures) == 1:
            matched[key] = choices[0]
    return matched


def submitted_reviews(path):
    if path is None:
        return {}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        require(set(FORM) <= set(reader.fieldnames or []), "R24 review columns missing")
        rows = [row for row in reader if any((row.get(k) or "").strip() for k in FORM if k != "evidence_sha256")]
    indexed = {r["evidence_sha256"]: r for r in rows}
    require(len(indexed) == len(rows), "Duplicate packet in review submission")
    return indexed


def reviewed_packets(root, packets, review_path):
    path = root / "reviews.json"
    previous = read(path) if path.exists() else {}
    submitted = submitted_reviews(review_path)
    require((previous.keys() | submitted.keys()) <= packets.keys(), "Review contains absent evidence")
    manual = {}
    for key, row in {**previous, **submitted}.items():
        manual[key] = validate_review({**row, "test_id": packets[key]["test_id"]}, packets[key], key)
    if submitted:
        for key in previous.keys() & submitted.keys():
            if manual[key] != previous[key]:
                save(root / "review_history" / key / f"{digest(wire(previous[key]))}.json", previous[key])
        save(path, manual)
    reviewed = {key: ("R24", row) for key, row in manual.items()}
    for key, (source, row) in historical_verdicts(packets.keys() - reviewed.keys()).items():
        verdict = validate_review({**row, "test_id": packets[key]["test_id"]}, packets[key], key)
        reviewed[key] = (f"EXACT_{source}", verdict)
    return reviewed


def pair_rows(exp, rows, reference):
    lookup = {(r["model"], r["test_id"], r["variant"]): r for r in rows}
    result = []
    for model in MODELS:
        for key in exp.ids:
            meta = reference[key]
            old = meta["models"][model]
            base, candidate = (lookup[model, key, v] for v in VARIANTS)
            row = {"model": model, "test_id": key, "split": meta["split"], "category": meta["category"],
                   "r20_classification": old["classification"], "r20_hash": old["evidence_sha256"],
                   "ever_repaired": old["ever_repaired"],
                   "base_hash_matches_r20": base.get("evidence_sha256") == old["evidence_sha256"]
                                            if "evidence_sha256" in base else None,
                   "paired_result": paired_result(base["classification"], candidate["classification"])}
            for name, group in (("base", base), ("candidate", candidate)):
                for field in ("classification", "first_error_turn", "error_family", "reason", "evidence_sha256"):
                    row[f"{name}_{field}"] = group.get(field)
            result.append(row)
    return result


def cohort_summary(model, name, pairs, full_review):
    done = [r for r in pairs if r["paired_result"] != "PENDING"]
    cells = Counter(r["paired_result"] for r in done)
    failed = [r for r in pairs if r["r20_classification"] not in GOOD]
    historical_model_errors = [r for r in failed if r["r20_classification"] == "MODEL_ERROR"]
    restored = sum(r["paired_result"] == "GAIN" for r in failed)
    model_origin_restored = sum(r["paired_result"] == "GAIN" for r in historical_model_errors)
    direct_model_restored = sum(r["paired_result"] == "GAIN" and r["base_classification"] == "MODEL_ERROR"
                                for r in historical_model_errors)
    formerly_good = [r for r in pairs if r["r20_classification"] in GOOD]

    def rate(n, denominator):
        return n / denominator if full_review and denominator else None

    return {
        "model": model, "scope": name, "registered_pairs": len(pairs), "reviewed_pairs": len(done),
        "pending_pairs": len(pairs) - len(done),
        "r20_nonpasses": len(failed), "r20_model_errors": len(historical_model_errors),
        "r20_confirmed_correct": len(formerly_good),
        "r20_nonpass_fresh_base_pass": sum(r["base_classification"] in GOOD for r in failed),
        "r20_nonpass_fresh_base_nonpass": sum(r["base_classification"] in CLASSES - GOOD for r in failed),
        "r20_nonpass_fresh_candidate_pass": sum(r["candidate_classification"] in GOOD for r in failed),
        "r20_nonpass_fresh_base_nonpass_candidate_pass": restored,
        "gross_repair_rate_on_fixed_r20_nonpasses": rate(restored, len(failed)),
        "r20_model_error_fresh_base_nonpass_candidate_pass": model_origin_restored,
        "gross_repair_rate_on_fixed_r20_model_errors": rate(model_origin_restored, len(historical_model_errors)),
        "r20_model_error_fresh_base_model_error_candidate_pass": direct_model_restored,
        "direct_model_repair_rate_on_fixed_r20_model_errors": rate(direct_model_restored, len(historical_model_errors)),
        "r20_nonpass_fresh_base_pass_candidate_nonpass": sum(r["paired_result"] == "LOSS" for r in failed),
        "r20_pass_fresh_base_nonpass": sum(r["base_classification"] in CLASSES - GOOD for r in formerly_good),
        "r20_pass_fresh_candidate_nonpass": sum(r["candidate_classification"] in CLASSES - GOOD for r in formerly_good),
        "r20_pass_fresh_base_pass_candidate_nonpass": sum(r["paired_result"] == "LOSS" for r in formerly_good),
        "fresh_both_pass": cells["BOTH_CORRECT"], "fresh_neither_confirmed": cells["NEITHER_CONFIRMED"],
        "fresh_gain": cells["GAIN"], "fresh_loss": cells["LOSS"],
        "fresh_net": cells["GAIN"] - cells["LOSS"] if full_review else None,
        "fresh_net_rate": rate(cells["GAIN"] - cells["LOSS"], len(pairs)),
        "fresh_base_packet_equals_r20": sum(r["base_hash_matches_r20"] is True for r in pairs),
    }


def report(exp, root, review_path=None):
    root = Path(root)
    dest = root / "report" / exp.stage
    blind, out = dest / "blind", dest / "analysis"
    rows, packets = collect_evidence(exp, root, blind)
    reference = read(HERE / "reference.json")["cases"]
    require(set(reference) == set(exp.ids), "Historical panel mismatch")
    reviewed = reviewed_packets(root, packets, review_path)
    pending = sorted(packets.keys() - reviewed.keys(), key=lambda h: digest(("R24" + h).encode()))
    write_csv(blind / "queue.csv", FORM, [{"evidence_sha256": key} for key in pending])
    contract = exp.parent.public_contract()
    save(blind / "shared_contract.json", contract["shared_context"])
    atomic(blind / "frozen_assessment_guidance.txt", contract["common_planner_guidance"].encode())
    atomic(blind / "REVIEW.md", (HERE / "REVIEW.md").read_bytes())
    for row in rows:
        row["split"] = reference[row["test_id"]]["split"]
        row["review_method"] = "PENDING"
        key = row.get("evidence_sha256")
        if key in reviewed:
            source, verdict = reviewed[key]
            row.update(verdict, review_method=source)
    complete = all(r["classification"] in CLASSES for r in rows)
    cases_fields = ["test_id", "category", "split", "model", "variant", "native_class", "model_calls", "total_tokens",
                    "submitted_calls", "confirmed_receipts", "uncertain_submissions", "review_method", *FORM]
    write_csv(out / "cases.csv", cases_fields, rows)
    pairs = pair_rows(exp, rows, reference)
    write_csv(out / "paired_cases.csv", list(pairs[0]), pairs)
    pops, cohorts, by_model = [], [], {}
    for model in MODELS:
        model_pairs = [r for r in pairs if r["model"] == model]
        scopes = {"ALL": model_pairs,
                  **{split: [r for r in model_pairs if r["split"] == split] for split in sorted(exp.reg["strata"])},
                  **{cat: [r for r in model_pairs if r["category"] == cat] for cat in ("S", "A", "B")},
                  "historically_repaired": [r for r in model_pairs if r["ever_repaired"]]}
        for scope, subset in scopes.items():
            counts = cohort_summary(model, scope, subset, complete)
            cohorts.append(counts)
            if scope == "ALL":
                by_model[model] = counts
            keys = {r["test_id"] for r in subset}
            for variant in VARIANTS:
                population_rows = [r for r in rows if r["model"] == model and r["variant"] == variant and r["test_id"] in keys]
                stats = population(population_rows)
                if not complete:
                    stats["confirmed_correct_rate"] = None
                    stats["native_correct_rate"] = None
                pops.append({"model": model, "variant": variant, "scope": scope, **stats})
    write_csv(out / "populations.csv", list(pops[0]), pops)
    write_csv(out / "cohorts.csv", list(cohorts[0]), cohorts)
    summary = {"stage": exp.stage, "purpose": exp.manifest["purpose"], "registered_episodes": len(rows),
               "completed_episodes": sum("evidence_sha256" in r for r in rows), "unique_public_packets": len(packets),
               "pending_public_packets": len(pending), "reviewed_episodes": sum(r["classification"] in CLASSES for r in rows),
               "status": "FULLY_REVIEWED" if complete else "INCOMPLETE_OR_AWAITING_REVIEW",
               "exact_history_reused_packets": sum(s.startswith("EXACT_") for s, _ in reviewed.values()),
               "fresh_manual_verdict_packets": sum(s == "R24" for s, _ in reviewed.values()),
               "fixed_denominator_comparison": by_model, "stage_accounting": stage_accounting(rows)}
    save(out / "summary.json", summary)
    return summary
