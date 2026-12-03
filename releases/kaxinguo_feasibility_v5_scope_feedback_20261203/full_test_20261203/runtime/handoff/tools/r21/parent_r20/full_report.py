"""Public-trace adjudication, fixed denominators, and paired S/A/B reporting."""
from collections import Counter
import csv
import json
import re

from full_experiment import HERE, MODELS, marker, normalized_request
from baseline import canonical, evidence_view
from header_schema import public_header
from review import (FIELDS as BASE_FIELDS, CLASSES, GOOD, ERROR_FAMILIES,
                    packet, packet_id, validate, exact_public_checks)
from transport import digest, read, require, save, wire, atomic
from wire_store import MissingReply

PROCESS_FIELDS = ["process_status", "process_error_turns", "process_reason"]
FIELDS = BASE_FIELDS + PROCESS_FIELDS


def validate_review(row, data, key):
    result = validate(row, data, key)
    status = (row.get("process_status") or "UNREVIEWED").strip()
    require(status in {"CLEAN", "RECOVERED", "VIOLATION", "UNDETERMINED", "UNREVIEWED"}, "Unknown process label")
    process_turns = (row.get("process_error_turns") or "").strip()
    reason = (row.get("process_reason") or "").strip()
    turns = []
    if process_turns:
        turns = [int(s.strip()) for s in process_turns.split(",")]
        require(len(turns) == len(set(turns)) and all(1 <= n <= len(data["turns"]) for n in turns),
                "Process review cites nonexistent turns")
    if status == "RECOVERED":
        require(result["classification"] == "GOAL_COMPLETED" and turns and reason,
                "Recovered completion requires completed task evidence and the process deviation")
    if status == "CLEAN":
        require(result["classification"] in GOOD and not turns, "Clean process conflicts with the task verdict")
    if status == "VIOLATION":
        require(result["classification"] == "MODEL_ERROR" and reason, "Violation needs a model error and explanation")
    return {**result, "process_status": status, "process_error_turns": process_turns, "process_reason": reason}


def read_reviews(path):
    if path is None:
        return {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        require(reader.fieldnames and set(BASE_FIELDS) <= set(reader.fieldnames), "Review columns missing")
        rows = [r for r in reader if (r.get("classification") or "").strip()]
    keyed = {r["evidence_sha256"]: r for r in rows}
    require(len(keyed) == len(rows), "Review the same public packet only once")
    return keyed


def population(rows):
    counts = Counter(r["classification"] for r in rows)
    good = sum(counts[k] for k in GOOD)
    pending = sum(n for k, n in counts.items() if k not in CLASSES)
    complete = sum("evidence_sha256" in r for r in rows)
    native = Counter(r["native_class"] for r in rows if "native_class" in r)
    native_good = sum(native[k] for k in GOOD)
    return {"registered": len(rows), "completed": complete, "classification_counts": dict(counts),
            "confirmed_correct": good, "confirmed_correct_rate": good / len(rows) if rows and not pending else None,
            "confirmed_lower_bound_rate": good / len(rows) if rows else None,
            "model_errors": counts["MODEL_ERROR"], "environment_or_parser": counts["ENVIRONMENT_OR_PARSER"],
            "semantic_review": counts["SEMANTIC_REVIEW"], "pending_or_unrun": pending,
            "native_class_counts": dict(native), "native_correct": native_good,
            "native_correct_rate": native_good / len(rows) if rows and complete == len(rows) else None,
            "reviewed_recovered_completions": sum(r.get("process_status") == "RECOVERED" for r in rows),
            "process_label_counts": dict(Counter(r.get("process_status", "UNREVIEWED") for r in rows))}


def metrics(exp, trace, store):
    observations = []; says = []; rotations = []; route = []
    schema_errors = []; bad_headers = []; ask_removed = []
    from ask_gate import ready_action
    for t in trace["turns"]:
        n = t["turn"]; state = t["input"]
        req = exp.request(state, trace["arm"])
        raw = (store.folder((trace["test_id"], n)) / "request.json").read_bytes()
        require(raw == wire(req) and t["request_sha256"] == digest(raw), "Actual wire differs from frozen planner")
        other = MODELS[1] if trace["arm"] == MODELS[0] else MODELS[0]
        require(normalized_request(req) == normalized_request(exp.request(state, other)),
                "Same public state has different prompts or decoder constraints across models")
        out = t.get("output")
        if out is None or not exp.validator(req).is_valid(out):
            schema_errors.append(n)
        if isinstance(out, dict) and any(out.get(k) != v or type(out.get(k)) != type(v)
                                         for k, v in public_header(state).items()):
            bad_headers.append(n)
        proof = ready_action(state, exp.rt.shared)
        if proof is not None:
            ask_removed.append(n)
        route.append({"turn": n, "state_sha256": digest(canonical(state)),
                      "normalized_request_sha256": digest(canonical(normalized_request(req)))})
        action = t.get("decision") or {}; feedback = t.get("feedback") or {}
        data = feedback.get("data") or {}; skill = action.get("skill")
        if skill == "OBSERVE":
            observations.append({"turn": n, "scope": action.get("args", {}).get("scope"),
                "query": action.get("args", {}).get("query"), "subjects": action.get("args", {}).get("subjects"),
                "feedback_status": feedback.get("status"), "answer_status": data.get("answer_status"),
                "answer": data.get("answer"), "error": t.get("error")})
        if skill == "SAY" and feedback.get("status") == "SUCCESS":
            says.append({"turn": n, "text": data.get("spoken_text"),
                         "location": (feedback.get("robot_state") or {}).get("current_location_id")})
        if skill == "MOVE_RELATIVE" and feedback.get("status") == "SUCCESS":
            args = action.get("args", {})
            if args.get("motion") in {"ROTATE_CW", "ROTATE_CCW"}:
                rotations.append({"turn": n, "motion": data.get("motion"), "angle_deg": data.get("angle_deg")})
    absent = [o["turn"] for o in observations if o["answer_status"] == "REFERENT_NOT_FOUND"]
    text_answers = [o for o in observations if o["feedback_status"] == "SUCCESS"
                    and o["answer_status"] == "ANSWERED" and (o["answer"] or {}).get("type") == "TEXT"]
    recovery_candidate = any(a < o["turn"] for a in absent for o in text_answers)
    return {"model_calls": len(trace["turns"]), "total_tokens": trace["usage"]["total_tokens"],
            "schema_violation_turns": schema_errors, "header_mismatch_turns": bad_headers,
            "ask_removed_turns": ask_removed, "observations": observations, "successful_says": says,
            "executed_rotations": rotations, "request_audit": route,
            "notification_card_task": bool(re.search("通知(?:牌|卡)", trace["instruction"])),
            "successful_text_answers": text_answers,
            "not_found_then_text_answered_candidate": recovery_candidate}


def paired(rows):
    lookup = {(r["test_id"], r["model"]): r for r in rows}
    ids = sorted({r["test_id"] for r in rows})
    cells = Counter(); details = []; shared = []; pending = []
    for key in ids:
        left, right = [lookup[key, m] for m in MODELS]
        lc, rc = left["classification"], right["classification"]
        if lc not in CLASSES or rc not in CLASSES:
            state = "PENDING"; pending.append(key)
        elif lc in GOOD and rc in GOOD:
            state = "BOTH_CORRECT"
        elif lc in GOOD:
            state = "QWEN36_ONLY_CONFIRMED"
        elif rc in GOOD:
            state = "QWEN35_ONLY_CONFIRMED"
        else:
            state = "NEITHER_CONFIRMED"
        cells[state] += 1
        details.append({"test_id": key, "category": left["category"], "split": left["split"],
                        "qwen36": lc, "qwen35": rc, "paired_result": state})
        by_state = {t["state_sha256"]: t for t in left.get("request_audit", [])}
        for t in right.get("request_audit", []):
            if t["state_sha256"] in by_state:
                before = by_state[t["state_sha256"]]
                require(before["normalized_request_sha256"] == t["normalized_request_sha256"],
                        "Matched public state differs beyond model ID")
                shared.append({"test_id": key, "qwen36_turn": before["turn"], "qwen35_turn": t["turn"],
                               "state_sha256": t["state_sha256"], "normalized_request_sha256": t["normalized_request_sha256"]})
    good_counts = {m: sum(r["classification"] in GOOD for r in rows if r["model"] == m) for m in MODELS}
    return {"worlds": len(ids), "cells": dict(cells), "pending_pairs": pending,
            "qwen36_minus_qwen35_correct": good_counts[MODELS[0]] - good_counts[MODELS[1]] if not pending else None,
            "matched_public_states": len(shared), "shared_request_checks": shared, "cases": details}


def report(exp, root, review_path=None):
    from run_full import open_stores, write_csv
    stores = open_stores(exp, root)
    previous = read(root / "reviews.json") if (root / "reviews.json").exists() else {}
    submitted = read_reviews(review_path); manual = {**previous, **submitted}
    packets = {}; rows = []; native_evidence = {}; ids = set()
    for store in stores.values():
        require(not ids.intersection(store.response_ids) and not exp.prior_ids.intersection(store.response_ids),
                "A response ID duplicates this run or historical inference")
        ids.update(store.response_ids)
    destination = root / "report"
    for meta in exp.panel:
        key = meta["test_id"]
        for model in MODELS:
            row = {**meta, "model": model, "classification": "UNTESTED", "review_method": "NONE",
                   "model_calls": 0, "total_tokens": 0, "error_family": "", "first_error_turn": "",
                   "process_status": "UNREVIEWED",
                   "notification_card_task": bool(re.search("通知(?:牌|卡)",
                       exp.initial_state[key]["current_goal"]["initial_request"]))}
            rows.append(row)
            store = stores[model]; saved = store.root / "cases" / (key + ".json")
            if not saved.exists() and not any(k == key for k, n in store.all_keys):
                continue
            try:
                trace = exp.episode(key, model, store.fetch)
            except MissingReply as exc:
                require(not saved.exists(), "Complete marker lacks its response")
                row.update(classification="INTERRUPTED", reason=str(exc)); continue
            store.require_no_suffix(key, len(trace["turns"]))
            if saved.exists():
                require(read(saved) == marker(trace), "Marker does not match native replay")
            evidence = evidence_view(trace); public = packet(evidence); h = packet_id(public)
            require(h not in packets or packets[h] == public, "Public packet collision")
            packets[h] = public; native_evidence[h] = evidence
            save(destination / "packets" / (h + ".json"), public)
            row.update(classification="PENDING_REVIEW", native_class=trace["classification"],
                       execution_outcome=trace["outcome"], evidence_sha256=h,
                       review_method="AWAITING_PUBLIC_REVIEW", **metrics(exp, trace, store))
    require(set(manual) <= set(packets), "Review has no corresponding completed trace")
    validated = {h: validate_review(r, packets[h], h) for h, r in manual.items()}
    inherited = {}; deferred = []; auto = {}
    for h, public in packets.items():
        prior = exp.history.get(h)
        # Re-review completed negative traces under the explicit recovery policy.
        if prior and not (prior["classification"] == "MODEL_ERROR" and public["execution_outcome"] == "FINISHED"):
            inherited[h] = validate_review(prior, public, h)
        elif prior:
            deferred.append(h)
        exact = exact_public_checks(native_evidence[h])
        if exact:
            auto[h] = validate_review({**exact, "evidence_sha256": h}, public, h)
    changed_reviews = []
    for row in rows:
        h = row.get("evidence_sha256")
        chosen = validated.get(h) or inherited.get(h) or auto.get(h)
        if chosen is None:
            continue
        row.update({k: chosen[k] for k in ["classification", "reason", "first_error_turn", "error_family", *PROCESS_FIELDS]})
        row["evidence_turns"] = chosen["evidence_turns"]
        row["review_method"] = "PUBLIC_REVIEW" if h in validated else "IDENTICAL_PUBLIC_PACKET" if h in inherited else "EXACT_PROTOCOL_CHECK"
        old = exp.history.get(h)
        if old and chosen["classification"] != old["classification"]:
            changed_reviews.append({"test_id": row["test_id"], "model": row["model"],
                                    "old": old["classification"], "new": chosen["classification"], "reason": chosen["reason"]})
    if submitted:
        for h, chosen in validated.items():
            if h in previous and previous[h] != chosen:
                save(root / "review_history" / h / (digest(canonical(previous[h])) + ".json"), previous[h])
        save(root / "reviews.json", validated)
    pending = sorted(set(packets) - set(validated) - set(inherited) - set(auto),
                     key=lambda h: digest(("R20-blind-review:" + h).encode()))
    write_csv(destination / "to_review.csv", FIELDS,
              [{"test_id": packets[h]["test_id"], "evidence_sha256": h} for h in pending])
    # Optional process labels never silently manufacture clean or recovered completions.
    process_pending = sorted({r["evidence_sha256"] for r in rows if r["classification"] == "GOAL_COMPLETED"
                              and r.get("process_status") == "UNREVIEWED"})
    write_csv(destination / "process_to_review.csv", FIELDS,
              [validated.get(h) or inherited.get(h) or auto.get(h) for h in process_pending])
    save(destination / "common_public_contract.json", exp.public_contract())
    atomic(destination / "review_policy.md", (HERE / "review_policy.md").read_bytes())
    save(destination / "results.json", rows)
    fields = ["test_id", "category", "split", "family", "model", "classification", "native_class",
              "review_method", "model_calls", "total_tokens", "error_family", "first_error_turn", "reason",
              *PROCESS_FIELDS, "ask_removed_turns", "schema_violation_turns", "header_mismatch_turns",
              "successful_says", "executed_rotations", "evidence_sha256"]
    write_csv(destination / "cases.csv", fields, rows)
    cards = [r for r in rows if r.get("notification_card_task")]
    write_csv(destination / "notification_card_cases.csv", fields + ["observations", "successful_text_answers",
              "not_found_then_text_answered_candidate"], cards)
    comparison = paired(rows)
    write_csv(destination / "paired_cases.csv", ["test_id", "category", "split", "qwen36", "qwen35", "paired_result"], comparison.pop("cases"))
    shared = comparison.pop("shared_request_checks")
    write_csv(destination / "matched_request_checks.csv", ["test_id", "qwen36_turn", "qwen35_turn", "state_sha256", "normalized_request_sha256"], shared)
    grouped = {}
    error_rows = []
    for model in MODELS:
        group = [r for r in rows if r["model"] == model]
        store = stores[model]
        errors = [r for r in group if r["classification"] == "MODEL_ERROR"]
        first_errors = [{"error_family": family, "count": count,
                         "test_ids": [r["test_id"] for r in errors if r["error_family"] == family]}
                        for family, count in Counter(r["error_family"] for r in errors).most_common()]
        grouped[model] = {"overall": population(group),
                          "category": {c: population([r for r in group if r["category"] == c]) for c in "SAB"},
                          "split": {s: population([r for r in group if r["split"] == s])
                                    for s in sorted({r["split"] for r in group})},
                          "first_errors": first_errors,
                          "accounting": {"send_intents": len(store.intents), "receipts": len(store.receipts),
                            "total_tokens": sum((e.get("usage") or {}).get("total_tokens", 0) for e in store.receipts.values()),
                            "unresolved_submissions": len(store.unresolved)},
                          "notification_cards": population([r for r in cards if r["model"] == model])}
        for category in ["ALL", "S", "A", "B"]:
            selected = errors if category == "ALL" else [r for r in errors if r["category"] == category]
            for family, count in Counter(r["error_family"] for r in selected).most_common():
                error_rows.append({"model": model, "category": category, "error_family": family, "count": count,
                                   "test_ids": [r["test_id"] for r in selected if r["error_family"] == family]})
    write_csv(destination / "first_errors_by_SAB.csv", ["model", "category", "error_family", "count", "test_ids"], error_rows)
    summary = {"experiment": exp.manifest["experiment"], "registered_worlds_per_model": 294,
               "registered_episodes": 588, "completed_episodes": sum("evidence_sha256" in r for r in rows),
               "fresh_response_ids": len(ids), "unique_public_packets": len(packets),
               "pending_public_packets": len(pending), "optional_process_packets": len(process_pending),
               "models": grouped, "paired": comparison,
               "inherited_finished_negative_packets_deferred": len(deferred), "review_changes": changed_reviews,
               "historical_r19": {"correct": 97, "denominator": 152, "rate": 97 / 152,
                    "sampling_caveat": "R20 explicitly pins neutral sampling defaults; R19 is not a contemporaneous control."},
               "rating_notes": ["Correct = GOAL_COMPLETED + CORRECT_BLOCKED; every model denominator remains 294.",
                    "Environment, unresolved semantics, and unreviewed cases are not credited.",
                    "A text answer or FINISH.completed alone does not certify task success.",
                    "Native reference-path scores and public task verdicts are separate; raw outputs are never rewritten.",
                    "Process recovery candidates are diagnostic only until reviewed."],
               "status": read(root / "status.json") if (root / "status.json").exists() else None}
    save(destination / "summary.json", summary)
    markdown(summary, destination / "REPORT.md")
    return summary


def markdown(summary, path):
    def rate(value):
        return "待完成/复核" if value is None else f"{value:.2%}"
    lines = ["# R20 两模型全量测试", "", "同一 R18/R19 规划器；每模型固定294题，S=78、A=82、B=134。",
             "原生评分与公开轨迹复核分开。未完成或未审题不从分母删除。", "",
             "| 类型 | 题数/模型 | Qwen3.6确认正确 | 正确率 | Qwen3.5确认正确 | 正确率 |",
             "|---|---:|---:|---:|---:|---:|"]
    for category in ["S", "A", "B", "合计"]:
        groups = [summary["models"][m]["overall"] if category == "合计" else summary["models"][m]["category"][category] for m in MODELS]
        a, b = groups
        lines.append(f"| {category} | {a['registered']} | {a['confirmed_correct']} | {rate(a['confirmed_correct_rate'])} | {b['confirmed_correct']} | {rate(b['confirmed_correct_rate'])} |")
    lines += ["", "| 模型 | 原生正确数 | 复核模型错误 | 环境问题 | 语义待定 | 未审/未运行 | 已复核纠错后完成 |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for m in MODELS:
        g = summary["models"][m]["overall"]
        lines.append(f"| {m} | {g['native_correct']} | {g['model_errors']} | {g['environment_or_parser']} | {g['semantic_review']} | {g['pending_or_unrun']} | {g['reviewed_recovered_completions']} |")
    lines += ["", "‘纠错后完成’只统计已填写过程复核标签的案例，未标注不等于没有纠错。",
              "通知卡详见 notification_card_cases.csv；按S/A/B的首错详见 first_errors_by_SAB.csv。",
              "同题配对详见 paired_cases.csv；只有模型不同的同状态请求检查详见 matched_request_checks.csv。",
              "", "R19历史开发集为97/152。R20显式统一其余采样参数，历史差值不能单独解释为提示词提升。"]
    atomic(path, ("\n".join(lines) + "\n").encode())
