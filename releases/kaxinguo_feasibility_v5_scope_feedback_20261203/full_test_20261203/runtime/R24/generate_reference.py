"""Rebuild evaluator-only R24 references from the distributed R23 kit and its audited return."""
import argparse
import csv
from collections import Counter
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
from zipfile import ZipFile

MODELS = ("qwen36", "qwen35")
SPLITS = ("development", "regression", "heldout")
GOOD = {"GOAL_COMPLETED", "CORRECT_BLOCKED"}
CLASSES = GOOD | {"MODEL_ERROR", "ENVIRONMENT_OR_PARSER", "SEMANTIC_REVIEW"}


def digest(data):
    return sha256(data).hexdigest()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def csv_records(data):
    return list(csv.DictReader(StringIO(data.decode("utf-8-sig"))))


def fresh_response_ids(raw_return):
    ids = []
    with ZipFile(BytesIO(raw_return)) as archive:
        sums = json.loads(archive.read("return_hashes.json"))
        check(set(sums) == set(archive.namelist()) - {"return_hashes.json"}, "R23 raw manifest incomplete")
        for model in MODELS:
            for variant in ("base", "anchor_r23"):
                lane = f"{model}__{variant}"
                stem = f"arms/{lane}/"
                ledger_path = stem + "call_ledger.jsonl"
                ledger = archive.read(ledger_path)
                check(digest(ledger) == sums[ledger_path], f"Ledger hash mismatch {lane}")
                rows = [json.loads(line) for line in ledger.splitlines() if line.strip()]
                receipts = [r for r in rows if r["event"] == "RESPONSE_RECEIVED"]
                wire = {p for p in sums if p.startswith(stem + "wire/") and p.endswith("/response.raw")}
                check(len(receipts) == len(wire), f"Unmatched response inventory {lane}")
                for r in receipts:
                    path = f"{stem}wire/{r['state_id']}/{r['repeat']:02}/response.raw"
                    check(path in wire, f"Orphan or duplicate receipt {path}")
                    wire.remove(path)
                    raw = archive.read(path)
                    rid = json.loads(raw)["id"]
                    check(r["http_status"] == 200 and sums[path] == digest(raw) == r["response_sha256"]
                          and rid == r["response_id"], f"Response mismatch {path}")
                    ids.append(rid)
    check(len(set(ids)) == len(ids) == 208, "Expected 208 unique R23 responses")
    return sorted(ids)


def build(kit, audit_path):
    sources = {}

    def get(relative):
        data = (kit / relative).read_bytes()
        sources[relative] = digest(data)
        return data

    registry_path = "handoff/tools/r21/parent_r20/panel_registry.json"
    panel = json.loads(get(registry_path))
    index = {r["test_id"]: r for r in panel}
    check(len(index) == len(panel) == 294, "Incorrect frozen panel")
    strata = {split: [r["test_id"] for r in panel if r["split"] == split] for split in SPLITS}
    check([len(x) for x in strata.values()] == [152, 48, 94], "Unexpected split")
    check(Counter(r["category"] for r in panel) == {"S": 78, "A": 82, "B": 134}, "Unexpected S/A/B")
    cases = {k: {"category": r["category"], "split": r["split"], "models": {}} for k, r in index.items()}

    for r in csv_records(get("handoff/evidence/R20_AUDIT/R20_case_verdicts.csv")):
        k, model = r["test_id"], r["model"]
        check(k in cases and model in MODELS and model not in cases[k]["models"], f"Unexpected baseline row {k}")
        check(r["split"] == index[k]["split"] and r["category"] == index[k]["category"]
              and r["classification"] in CLASSES, f"Invalid adjudication {model}/{k}")
        cases[k]["models"][model] = {"classification": r["classification"], "evidence_sha256": r["evidence_sha256"],
                                     "error_family": r["error_family"], "ever_repaired": False, "prior_repairs": []}
    check(all(set(r["models"]) == set(MODELS) for r in cases.values()), "Missing R20 adjudication")

    with ZipFile(audit_path) as audit:
        sums = json.loads(audit.read("SHA256.json"))
        data = audit.read("analysis/cases.csv")
        raw = audit.read("source/R23_RETURN.zip")
        check(digest(data) == sums["analysis/cases.csv"] and digest(raw) == sums["source/R23_RETURN.zip"],
              "R23 audit hashes do not match")
        sources["R23_DUAL_MODEL_AUDIT.zip!/analysis/cases.csv"] = digest(data)
        sources["R23_DUAL_MODEL_AUDIT.zip!/source/R23_RETURN.zip"] = digest(raw)

    by_round = [(21, get("handoff/evidence/R21_AUDIT/cases.csv"), {"ask", "delivery", "combined"}, 448),
                (22, get("R23/reference/R22_audited_cases.csv"), {"ask_r22"}, 96),
                (23, data, {"anchor_r23"}, 48)]
    for rnd, content, variants, n in by_round:
        entries = csv_records(content)
        check(len(entries) == n, f"Unexpected R{rnd} count")
        seen = set()
        for r in entries:
            key, model, variant = r["test_id"], r["model"], r["variant"]
            identity = (key, model, variant)
            check(identity not in seen and variant in variants | {"base"}, f"Unexpected R{rnd} row {identity}")
            seen.add(identity)
            check(index[key]["split"] == "development" and index[key]["category"] == r["category"]
                  and r["classification"] in CLASSES, f"R{rnd} registered metadata differs")
            baseline = cases[key]["models"][model]
            if variant in variants and r["classification"] in GOOD and baseline["classification"] not in GOOD:
                baseline["ever_repaired"] = True
                baseline["prior_repairs"].append({"round": rnd, "variant": variant,
                                                  "evidence_sha256": r["evidence_sha256"]})

    denominators = {}
    for model, expected in zip(MODELS, [(188, 106, 93, 11, 10), (177, 117, 99, 13, 13)]):
        entries = [c["models"][model] for c in cases.values()]
        ok = sum(e["classification"] in GOOD for e in entries)
        n_error = sum(e["classification"] == "MODEL_ERROR" for e in entries)
        hits = [e for e in entries if e["ever_repaired"]]
        model_hits = sum(e["classification"] == "MODEL_ERROR" for e in hits)
        check((ok, len(entries) - ok, n_error, len(hits), model_hits) == expected,
              f"Historical R20 denominators or repair inventory differ for {model}")
        denominators[model] = {"registered": len(entries), "r20_correct": ok, "r20_nonpass": len(entries) - ok,
                               "r20_model_error": n_error, "ever_repaired": len(hits),
                               "ever_repaired_model_error": model_hits}

    resp_ids = fresh_response_ids(raw)
    for last in ("handoff/tools/r21/prior_response_ids.json", "R22/r21_fresh_response_ids.json",
                 "R23/r22_response_ids.json"):
        check(set(resp_ids).isdisjoint(json.loads(get(last))), "R23 ID collides with an older response")
    registration = {"round": 24, "models": MODELS, "variants": ["base", "semantic_r24"], "panel": panel,
                    "registered_ids": list(index), "strata": strata, "panel_source_sha256": sources[registry_path]}
    reference = {"models": MODELS, "cases": cases, "denominators": denominators,
                 "ever_repaired_definition": "R20 nonpass and any R21 ask/delivery/combined, R22 ask_r22 or audited "
                 "R23 anchor_r23 whole-task success. These historical candidate arms were only tested on "
                 "development. False outside development is untested, and does not mean unrepairable.",
                 "source_sha256": sources}
    return {"registration.json": registration, "reference.json": reference, "r23_response_ids.json": resp_ids}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kit", required=True, type=Path, help="R23 kit root containing handoff/, R22/ and R23/")
    p.add_argument("--r23-audit", required=True, type=Path, help="R23_DUAL_MODEL_AUDIT.zip")
    p.add_argument("--output", required=True, type=Path, help="Destination for the three JSON files")
    args = p.parse_args()
    result = build(args.kit, args.r23_audit)
    args.output.mkdir(parents=True, exist_ok=True)
    for name, obj in result.items():
        data = (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()
        path = args.output / name
        if path.exists():
            check(data == path.read_bytes(), f"{path} already exists with different content")
        else:
            path.write_bytes(data)


if __name__ == "__main__":
    main()
