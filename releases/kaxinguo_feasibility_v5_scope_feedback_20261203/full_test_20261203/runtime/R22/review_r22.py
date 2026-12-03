"""Replay registered R22 episodes, collect blinded public verdicts, and compare paired results."""
from collections import Counter
import csv
import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
from experiment_r22 import R21 as FROZEN
from full_report import FIELDS, population, validate_review
from full_experiment import MODELS, marker
from baseline import canonical, evidence_view
from ask_gate import ready_action
from review import CLASSES, GOOD, packet, packet_id
from run_full import write_csv
from transport import atomic, digest, read, require, save, wire
from wire_store import MissingReply

ASK_FIELDS = [
    "ask_required", "ask_undetermined", "wrong_slot", "wrong_reply_spec",
    "reply_kept", "reply_lost", "reply_unobservable", "reply_no_prior_constraint",
]
FORM = ["evidence_sha256", *[f for f in FIELDS if f not in {"evidence_sha256", "test_id"}],
        *ASK_FIELDS, "ask_reason"]
CASE_FIELDS = ["test_id", "category", "model", "variant", "classification", "native_class",
               "evidence_sha256", "first_error_turn", "error_family", "reason", "model_calls", "total_tokens",
               "submitted_calls", "confirmed_receipts", "uncertain_submissions"]
ASK_COUNTS = [
    "required", "asked", "unnecessary", "missing", "wrong_slot", "wrong_reply_spec",
    "correct_question", "undetermined", "attempt_undetermined", "answered", "kept", "lost",
    "unobservable", "no_prior_constraint",
]


def proposed_ask(turn):
    action = turn.get("proposal")
    return isinstance(action, dict) and action.get("decision") == "ASK"


def valid_answers(data):
    return {t["turn"] for t in data["turns"]
            if (t.get("accepted") or {}).get("decision") == "ASK"
            and (t.get("feedback") or {}).get("status") == "SUCCESS"
            and (t["feedback"].get("data") or {}).get("value") is not None}


def turn_set(value, n):
    value = value.strip()
    require(bool(value), "Each ASK label needs explicit '-' or numbered turns")
    if value == "-":
        return set()
    items = [int(s.strip()) for s in value.split(",")]
    require(len(items) == len(set(items)) and all(1 <= i <= n for i in items),
            "Invalid ASK or reply turn list")
    return set(items)


def validate_entry(row, data, h):
    result = validate_review({**row, "test_id": data["test_id"]}, data, h)
    require(bool(row.get("ask_reason", "").strip()), "Explain ASK and post-reply judgments")
    labels = {f: turn_set(row[f], len(data["turns"])) for f in ASK_FIELDS}
    actual = {t["turn"] for t in data["turns"] if proposed_ask(t)}
    require(not labels["ask_required"] & labels["ask_undetermined"], "ASK necessity conflict")
    for field in ("wrong_slot", "wrong_reply_spec"):
        require(labels[field] <= actual & labels["ask_required"],
                "Wrong slot/spec must concern an actual ASK at a required opportunity")
    answers = valid_answers(data)
    groups = [labels[f] for f in ASK_FIELDS[4:]]
    require(set.union(*groups) == answers and sum(map(len, groups)) == len(answers),
            "Partition all successful ASK replies into one preservation label each")
    return {**result, **{f: ",".join(map(str, sorted(v))) or "-" for f, v in labels.items()},
            "ask_reason": row["ask_reason"].strip()}


def ask_metrics(row, data):
    n = len(data["turns"])
    labels = {f: turn_set(row[f], n) for f in ASK_FIELDS}
    required = labels["ask_required"]
    unknown = labels["ask_undetermined"]
    asked = {t["turn"] for t in data["turns"] if proposed_ask(t)}
    wrong_slot, wrong_spec = labels["wrong_slot"], labels["wrong_reply_spec"]
    return dict(zip(ASK_COUNTS, map(len, [
        required, asked, asked - required - unknown, required - asked, wrong_slot, wrong_spec,
        (asked & required) - wrong_slot - wrong_spec, unknown, asked & unknown,
        valid_answers(data), *[labels[k] for k in ASK_FIELDS[4:]],
    ])))


def submitted_reviews(path):
    if path is None:
        return {}
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        rdr = csv.DictReader(f)
        require(set(FORM) <= set(rdr.fieldnames or []), "Missing R22 review columns")
        output = {}
        for row in rdr:
            h = row["evidence_sha256"]
            if not any((row.get(k) or "").strip() for k in FORM[1:]):
                continue
            require(row.get("classification") in CLASSES, "Incomplete review row")
            require(h not in output, "Duplicate public evidence in submitted CSV")
            output[h] = row
    return output


def collect_evidence(exp, root, blind):
    from run_r22 import stores_for
    stores = stores_for(exp, root)
    all_ids = set()
    panel = {p["test_id"]: p for p in exp.panel}
    strata = {key: name for name, keys in exp.reg["strata"].items() for key in keys}
    rows, packets = [], {}
    for lane, store in stores.items():
        ids = set(store.response_ids)
        require(not ids & (all_ids | exp.prior_ids), "Repeated/historical response IDs")
        require(exp.synthetic or not any(i.startswith("synthetic-") for i in ids),
                "Synthetic response in formal evidence")
        all_ids.update(ids)
        info = exp.lanes[lane]
        for key in exp.lane_ids[lane]:
            rec = {"test_id": key, "category": panel[key]["category"], "pilot_stratum": strata.get(key, ""),
                   "model": info["model_key"],
                   "variant": info["variant"], "classification": "UNTESTED", "model_calls": 0,
                   "submitted_calls": sum(k == key for k, n in store.intents),
                   "confirmed_receipts": sum(k == key for k, n in store.receipts),
                   "uncertain_submissions": sum(k == key for k, n in store.unresolved)}
            rows.append(rec)
            stored = store.root / "cases" / f"{key}.json"
            public = store.root / "public_packets" / f"{key}.json"
            if not stored.exists() and not any(k == key for k, n in store.all_keys):
                require(not public.exists(), "Public packet without wire evidence")
                continue
            try:
                trace = exp.episode(key, lane, store.fetch)
            except MissingReply as exc:
                require(not stored.exists() and not public.exists(),
                        "Completed marker/packet without replayable responses")
                rec.update(classification="INTERRUPTED", reason=str(exc))
                continue
            store.require_no_suffix(key, len(trace["turns"]))
            if stored.exists():
                require(read(stored) == marker(trace), "Native closure marker mismatch")
            # Store.fetch already compares request bytes on every replay step.
            for t in trace["turns"]:
                raw = (store.folder((key, t["turn"])) / "request.json").read_bytes()
                require(digest(raw) == t["request_sha256"] and raw == wire(exp.request(t["input"], lane)),
                        "Actual request bytes differ from frozen planner")
            p = packet(evidence_view(trace))
            if public.exists():
                require(read(public) == p, "Saved public packet differs from raw replay")
            h = packet_id(p)
            require(h not in packets or packets[h] == p, "Public evidence hash collision")
            if h not in packets:
                packets[h] = p
                # Packet hash is the stable link to unredacted public evidence in the raw return.
                visible = {k: v for k, v in p.items() if k not in ("test_id", "scoring_error")}
                save(blind / "packets" / f"{h}.json", visible)
            rec["ask_gate_excluded_turns"] = [t["turn"] for t in trace["turns"]
                                               if ready_action(t["input"], exp.rt.shared) is not None]
            tokens = trace["usage"]["total_tokens"]
            receipt_tokens = sum(store.receipts[key, t["turn"]]["usage"]["total_tokens"] for t in trace["turns"])
            require(tokens == receipt_tokens, "Native usage does not match verified wire receipt usage")
            rec.update(classification="PENDING_REVIEW", model_calls=len(trace["turns"]), total_tokens=tokens,
                       evidence_sha256=h, native_class=trace["classification"])
    return rows, packets


def paired_result(a, b):
    if a not in CLASSES or b not in CLASSES:
        return "PENDING"
    if a in GOOD:
        return "BOTH_CORRECT" if b in GOOD else "LOSS"
    return "GAIN" if b in GOOD else "NEITHER_CONFIRMED"


def summarize(exp, rows):
    sets = {"pilot": set(exp.pilot)}
    if exp.stage == "development":
        sets["development"] = {r["test_id"] for r in exp.panel}
    pops, asks, errors, pairs, historical = [], [], [], [], []
    reference = {(r["test_id"], r["model"]): r
                 for r in read(FROZEN / "r20_development_reference.json")}
    lookup = {(r["test_id"], r["model"], r["variant"]): r for r in rows}
    for scope, ids in sets.items():
        for model in MODELS:
            for variant in (("base", "ask_r22") if scope == "pilot" else ("ask_r22",)):
                rs = [r for r in rows if r["test_id"] in ids and r["model"] == model
                      and r["variant"] == variant]
                for cat in ("ALL", "S", "A", "B"):
                    group = [r for r in rs if cat == "ALL" or r["category"] == cat]
                    meta = {"scope": scope, "model": model, "variant": variant, "category": cat}
                    pop = population(group)
                    pops.append({**meta, **pop})
                    metric = Counter()
                    for r in group:
                        metric.update(r.get("ask_metrics", {}))
                    asks.append({**meta, "registered": len(group), "reviewed": sum("ask_metrics" in r for r in group),
                                 **{k: metric[k] for k in ASK_COUNTS}})
                    by_family = {}
                    for r in group:
                        if r["classification"] in ("MODEL_ERROR", "ENVIRONMENT_OR_PARSER"):
                            by_family.setdefault((r["classification"], r["error_family"]), []).append(r["test_id"])
                    for (label, family), keys in sorted(by_family.items()):
                        errors.append({**meta, "classification": label, "error_family": family,
                                       "count": len(keys), "test_ids": keys})
            for key in sorted(ids):
                b = lookup[key, model, "ask_r22"]
                a = reference[key, model]
                historical.append({"scope": scope, "model": model, "test_id": key, "category": b["category"],
                                   "r20": a["classification"], "ask_r22": b["classification"],
                                   "comparison": paired_result(a["classification"], b["classification"]),
                                   "r20_hash": a["evidence_sha256"], "r22_hash": b.get("evidence_sha256")})
                if scope != "pilot":
                    continue
                left = lookup[key, model, "base"]
                pairs.append({"test_id": key, "model": model, "category": b["category"],
                              "r20_historical_control": a["classification"] in GOOD,
                              "base": left["classification"], "ask_r22": b["classification"],
                              "paired_result": paired_result(left["classification"], b["classification"]),
                              **{prefix + "_" + f: r.get(f) for prefix, r in (("base", left), ("candidate", b))
                                 for f in ("first_error_turn", "error_family", "reason", "evidence_sha256")}})
    pilot_rows = [r for r in rows if r["test_id"] in sets["pilot"]]
    pilot_complete = len(pilot_rows) == 4 * len(exp.pilot) and all("ask_metrics" in r for r in pilot_rows)
    counts = {}
    for model in MODELS:
        ps = [p for p in pairs if p["model"] == model]
        changes = Counter(p["paired_result"] for p in ps)
        first = {v: sum(r["model"] == model and r["variant"] == v
                        and r["classification"] == "MODEL_ERROR" and r.get("error_family") == "ASK"
                        for r in pilot_rows) for v in ("base", "ask_r22")}
        counts[model] = {
            "gains": changes["GAIN"], "losses": changes["LOSS"], "pending_pairs": changes["PENDING"],
            "net": changes["GAIN"] - changes["LOSS"] if pilot_complete else None,
            "model_error_to_correct": sum(p["base"] == "MODEL_ERROR" and p["ask_r22"] in GOOD for p in ps),
            "ask_first_errors": first,
            "fresh_control_regressions": [p["test_id"] for p in ps if p["paired_result"] == "LOSS"],
            "historical_control_failures": [p["test_id"] for p in ps if p["r20_historical_control"]
                                            and p["ask_r22"] in CLASSES - GOOD],
        }
    gates = {"fresh_formal_run": not exp.synthetic, "all_pilot_reviews": pilot_complete}
    if pilot_complete:
        vals = list(counts.values())
        gates.update(
            net_nonnegative_both=all(x["net"] >= 0 for x in vals),
            net_positive_at_least_one=any(x["net"] > 0 for x in vals),
            ask_first_errors_nonincreasing_both=all(x["ask_first_errors"]["ask_r22"] <= x["ask_first_errors"]["base"]
                                                   for x in vals),
            ask_first_errors_strict_drop_at_least_one=any(x["ask_first_errors"]["ask_r22"] < x["ask_first_errors"]["base"]
                                                         for x in vals),
            model_error_repair_on_each_positive_net=all(x["net"] <= 0 or x["model_error_to_correct"] > 0
                                                       for x in vals))
    return pops, asks, errors, pairs, historical, {
        "stage": exp.stage, "purpose": exp.manifest["purpose"], "registered_episodes": len(rows),
        "completed_episodes": sum("evidence_sha256" in r for r in rows),
        "reviewed_episodes": sum("ask_metrics" in r for r in rows), "pilot_review_complete": pilot_complete,
        "development_review_complete": exp.stage == "development" and all("ask_metrics" in r for r in rows),
        "pilot_gate_passed": all(gates.values()), "pilot_gate_checks": gates, "pilot_paired": counts,
        "full_294_measured": False,
    }


def stage_accounting(rows):
    by_lane = {}
    for r in rows:
        lane = f"{r['model']}__{r['variant']}"
        counters = by_lane.setdefault(lane, Counter({
            "registered_episodes": 0, "closed_episodes": 0, "closed_model_calls": 0,
            "closed_total_tokens": 0, "submitted_calls": 0, "confirmed_receipts": 0,
            "uncertain_submissions": 0, "unclosed_submitted_calls": 0, "unclosed_confirmed_receipts": 0,
        }))
        counters["registered_episodes"] += 1
        for k in ("submitted_calls", "confirmed_receipts", "uncertain_submissions"):
            counters[k] += r[k]
        if "evidence_sha256" in r:
            counters["closed_episodes"] += 1
            counters["closed_model_calls"] += r["model_calls"]
            counters["closed_total_tokens"] += r["total_tokens"]
        else:
            counters["unclosed_submitted_calls"] += r["submitted_calls"]
            counters["unclosed_confirmed_receipts"] += r["confirmed_receipts"]
    totals = Counter()
    for value in by_lane.values():
        totals.update(value)
    return {"total": dict(totals), "by_model_variant": {k: dict(v) for k, v in by_lane.items()}}


def report(exp, root, review_path=None):
    root = Path(root)
    dest = root / "report" / exp.stage
    blind, out = dest / "blind", dest / "analysis"
    rows, packets = collect_evidence(exp, root, blind)
    prevpath = root / "reviews.json"
    previous = read(prevpath) if prevpath.exists() else {}
    submitted = submitted_reviews(review_path)
    require(submitted.keys() <= packets.keys(), "Submitted review references a packet outside this stage")
    reviewed = {}
    for h, p in packets.items():
        row = submitted.get(h) or previous.get(h)
        if row:
            reviewed[h] = validate_entry(row, p, h)
    if submitted:
        for h in submitted.keys() & previous.keys():
            if reviewed[h] != previous[h]:
                save(root / "review_history" / h / f"{digest(canonical(previous[h]))}.json", previous[h])
        save(prevpath, {**previous, **reviewed})
    pending = sorted(packets.keys() - reviewed.keys(), key=lambda h: hashlib.sha256(("R22" + h).encode()).digest())
    write_csv(blind / "queue.csv", FORM, [{"evidence_sha256": h} for h in pending])
    shared = exp.public_contract("base")
    save(blind / "shared_contract.json", shared["shared_context"])
    atomic(blind / "frozen_assessment_guidance.txt", shared["common_planner_guidance"].encode("utf-8"))
    atomic(blind / "REVIEW.md", (HERE / "REVIEW.md").read_bytes())
    for r in rows:
        h = r.get("evidence_sha256")
        if h in reviewed:
            r.update(reviewed[h], ask_metrics=ask_metrics(reviewed[h], packets[h]))
    pops, asks, errors, pairs, history, summary = summarize(exp, rows)
    summary.update(unique_public_packets=len(packets), pending_public_packets=len(pending),
                   stage_accounting=stage_accounting(rows))
    details = [{**r, **r.get("ask_metrics", {})} for r in rows]
    write_csv(out / "cases.csv", list(dict.fromkeys(CASE_FIELDS + FORM[1:] + ASK_COUNTS +
                                                    ["pilot_stratum", "ask_gate_excluded_turns"])), details)
    write_csv(out / "populations.csv", list(pops[0]), pops)
    write_csv(out / "ask_metrics.csv", list(asks[0]), asks)
    write_csv(out / "first_errors.csv", ["scope", "model", "variant", "category", "classification",
                                          "error_family", "count", "test_ids"], errors)
    write_csv(out / "paired_cases.csv", list(pairs[0]), pairs)
    write_csv(out / "r20_historical_comparison.csv", list(history[0]), history)
    save(out / "summary.json", summary)
    return summary
