"""Audit and align the four fixed294 result sets. Does not contact a model."""
import csv
import json
from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from statistics import median, quantiles
from packets import ROOT, read, text, action

GROUPS = {"qwen36": "3.6 关", "qwen4": "4 关", "qwen36_thinking": "3.6 开", "qwen4_thinking": "4 开"}
PAIRS = [("qwen36", "qwen4"), ("qwen36_thinking", "qwen4_thinking"),
         ("qwen36", "qwen36_thinking"), ("qwen4", "qwen4_thinking")]
LABELS = {"GOAL_COMPLETED": "达成", "CORRECT_BLOCKED": "正确受阻", "MODEL_ERROR": "模型错误",
          "ENVIRONMENT_OR_PARSER": "环境或解析", "SEMANTIC_REVIEW": "待复核"}
GOOD = {"GOAL_COMPLETED", "CORRECT_BLOCKED"}
SPLITS = {"development": "开发集", "heldout": "留出集", "regression": "回归集"}


def load(path):
    return json.loads(Path(path).read_text())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def save_csv(name, header, rows):
    with (ROOT / name).open("w", encoding="utf-8-sig", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(header)
        writer.writerows(rows)


def pair(before, after):
    transitions = Counter(zip(before, after, strict=True))
    gains = sum(n for (a, b), n in transitions.items() if a not in GOOD and b in GOOD)
    losses = sum(n for (a, b), n in transitions.items() if a in GOOD and b not in GOOD)
    return {"n": len(before), "gains": gains, "losses": losses, "delta": gains - losses,
            "direct_gains": sum(transitions["MODEL_ERROR", b] for b in GOOD),
            "direct_losses": sum(transitions[b, "MODEL_ERROR"] for b in GOOD),
            "transitions": {f"{a} → {b}": n for (a, b), n in sorted(transitions.items())}}


def first_difference(a, b):
    for i, (step1, step2) in enumerate(zip(a, b), 1):
        if step1 != step2:
            return i
    return min(len(a), len(b)) + 1 if len(a) != len(b) else None


def audit(key, info, base, first, responses):
    folder = ROOT / key
    manifest = load(folder / "manifest.json")
    verification = load(folder / "verification.json")
    summary = load(folder / "summary.json")
    for field in ("dataset", "case_ids", "source_commit", "fixture_sha256", "overlays_sha256", "protocol_version"):
        assert manifest[field] == base[field], (key, field)
    assert manifest["runner_sha256"] == digest(ROOT / "capture/run.py") and manifest["workers"] == 12
    assert verification["verified_episodes"] == summary["recorded_episodes"] == len(manifest["case_ids"]) == 294
    assert summary["complete"] and verification["counts"] == summary["counts"]
    assert not verification["interrupted_attempts"] and set(summary["counts"]) <= LABELS.keys()
    assert info["model"] == verification["model_id"] == manifest["model_id"] == summary["model_id"]
    assert info["endpoint"] + "/chat/completions" == manifest["endpoint"]
    assert manifest["checkpoint"] == info["checkpoint"]
    thinking = key.endswith("_thinking")
    rows = {}
    latencies = []
    fingerprints: Counter[str] = Counter()
    for cid in manifest["case_ids"]:
        path = folder / "episodes" / (cid + ".json.gz")
        assert digest(path) == verification["episode_sha256"][path.name]
        ep = read(path)
        case, turns, result = ep["case"], ep["turns"], ep["result"]
        status = result["classification"]
        assert cid == case["test_id"] and status == summary["episodes"][cid]["classification"]
        first_query = dict(turns[0]["request"])
        first_query.pop("model")
        first_query.pop("chat_template_kwargs")
        h = sha256(text([case, first_query]).encode()).hexdigest()
        assert first.setdefault(cid, h) == h, f"first input mismatch: {key} {cid}"
        reason = (result["next_error"] or {}).get("reason")
        score = result.get("scoring") or {}
        if not reason:
            reason = score.get("first_proven_error_reason") or ",".join(score.get("review_reasons", []))
        detail = (result["next_error"] or {}).get("detail") or ""
        graded = score.get("native") or score.get("legacy") or {}
        if not detail and status == "MODEL_ERROR":
            detail = ",".join(str(v) for v in graded.get("violations", []))
        calls = len(turns)
        out_tokens = in_tokens = reasoning = with_reason = truncated = 0
        commands = []
        full_reasoning_limit = 0
        for turn in turns:
            request = turn["request"]
            response = turn["response"]
            assert response["id"] not in responses
            responses.add(response["id"])
            assert request["model"] == response["model"] == info["model"]
            assert request["chat_template_kwargs"] == {"enable_thinking": thinking}
            assert request["temperature"] == 0 and request["max_tokens"] == 2048 and request["structured_outputs"]
            choice = response["choices"][0]
            usage = response["usage"]
            count = usage["completion_tokens_details"]["reasoning_tokens"]
            assert 0 <= count <= usage["completion_tokens"]
            assert thinking or not (count or choice["message"].get("reasoning"))
            reasoning += count
            with_reason += int(count > 0)
            truncated += int(choice["finish_reason"] == "length")
            full_reasoning_limit += int(choice["finish_reason"] == "length" and count == request["max_tokens"])
            out_tokens += usage["completion_tokens"]
            in_tokens += usage["prompt_tokens"]
            latencies.append(turn["latency_seconds"])
            fingerprints[response.get("system_fingerprint", "unknown")] += 1
            commands.append(action(turn["output"]) if "output" in turn else "（未接收决定）")
        if truncated:
            assert truncated == 1 and status == "MODEL_ERROR" and turns[-1]["stage"] == "response"
            reason = "OUTPUT_LIMIT"
        if thinking:
            assert (folder / "thinking.json").exists()
        rows[cid] = dict(case=case, status=status, outcome=result["last_outcome"], reason=reason,
                         detail=detail, calls=calls, input=in_tokens, output=out_tokens, reasoning=reasoning,
                         with_reason=with_reason, truncated=truncated, full_reasoning_limit=full_reasoning_limit,
                         seconds=round(sum(
                             t["latency_seconds"] for t in turns), 3), commands=commands)
    totals = {k: sum(r[k] for r in rows.values()) for k in
              ("calls", "input", "output", "reasoning", "with_reason", "truncated", "full_reasoning_limit")}
    assert totals["calls"] == verification["unique_model_responses"] == summary["model_usage"]["model_calls"]
    assert totals["input"] == summary["model_usage"]["prompt_tokens"]
    assert totals["output"] == summary["model_usage"]["completion_tokens"]
    assert bool(totals["reasoning"]) == thinking
    assert Counter(r["status"] for r in rows.values()) == summary["counts"]
    end = (folder / "capture.log").read_text().strip().splitlines()[-1].split()[0]
    elapsed = datetime.fromisoformat(end) - datetime.fromisoformat(manifest["started_at"])
    totals.update(episodes_with_reasoning=sum(r["with_reason"] > 0 for r in rows.values()),
                  median_latency=round(median(latencies), 3),
                  p95_latency=round(quantiles(latencies, n=100, method="inclusive")[94], 3),
                  capture_seconds=int(elapsed.total_seconds()), counts=summary["counts"],
                  finished=summary["finished_episodes"], fingerprints=dict(fingerprints),
                  correct=sum(r["status"] in GOOD for r in rows.values()))
    return rows, totals


def review(mode, groups):
    directory = ROOT / "review" / mode
    mapping = load(directory / "mapping.json")
    judgments = {}
    for i in (1, 2):
        items = (directory / f"queue{i}.txt").read_text().strip().split("\n\n")
        expected = {item.split()[0] for item in items if item}
        with (directory / f"verdict{i}.tsv").open(encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream, delimiter="\t"):
                token = row["token"]
                assert token not in judgments and row["verdict"] in {"PASS", "FAIL", "UNSURE"}
                expected.remove(token)
                packet = load(directory / "traces" / (token + ".json"))
                assert sha256(text(packet).encode()).hexdigest()[:12] == token
                n = len(packet["state"]["events"]) - packet["initial_event_count"]
                steps = [int(x) for x in row["turns"].split(",")]
                assert min(steps) >= 1 and max(steps) == n and row["reason"], row
                judgments[token] = row
        assert not expected, expected
    assert judgments.keys() == mapping.keys()
    for token, links in mapping.items():
        for key, cid in links:
            rec = groups[key][cid]
            assert rec["status"] == "SEMANTIC_REVIEW" and rec["outcome"] and "review" not in rec
            ep = read(ROOT / key / "episodes" / (cid + ".json.gz"))
            count = len(ep["final_state"]["events"]) - len(ep["turns"])
            public = {"state": ep["final_state"], "initial_event_count": count}
            assert sha256(text(public).encode()).hexdigest()[:12] == token
            rec["review"] = judgments[token]
    return judgments


def reviewed(row):
    verdict = row.get("review", {}).get("verdict")
    if verdict == "PASS":
        return "CORRECT_BLOCKED" if row["outcome"] == "blocked" else "GOAL_COMPLETED"
    return "MODEL_ERROR" if verdict == "FAIL" else row["status"]


def compare_groups(left, right, ids):
    def paired(test_ids, get):
        return pair([get(left[i]) for i in test_ids], [get(right[i]) for i in test_ids])

    uncut = [i for i in ids if not left[i]["truncated"] and not right[i]["truncated"]]
    result = paired(ids, lambda x: x["status"])
    result["reviewed"] = paired(ids, reviewed)
    result["uncut_only"] = paired(uncut, lambda x: x["status"])
    result["uncut_only"]["before"] = sum(left[i]["status"] in GOOD for i in uncut)
    result["uncut_only"]["after"] = sum(right[i]["status"] in GOOD for i in uncut)
    result["losses_to_limit"] = [i for i in ids if left[i]["status"] in GOOD and right[i]["truncated"]]
    result["gains_from_limit"] = [i for i in ids if left[i]["truncated"] and right[i]["status"] in GOOD]
    result["nonlimit_net"] = result["delta"] - len(result["gains_from_limit"]) + len(result["losses_to_limit"])
    assert result["nonlimit_net"] == result["uncut_only"]["delta"]
    return result


def label(row):
    return "输出截断" if row["truncated"] else LABELS[row["status"]]


def build(keys, include_review=True):
    base_dir = ROOT.parent / "kaxinguo_feasibility_v5_scope_feedback_20261203" / "full_test_20261203" / "run_full"
    base = load(base_dir / "manifest.json")
    ids = base["case_ids"]
    models = load(ROOT / "models.json")
    groups, totals = {}, {}
    first: dict[str, str] = {}
    responses: set[str] = set()
    for key in keys:
        groups[key], totals[key] = audit(key, models[key.split("_")[0]], base, first, responses)
    if include_review:
        seen: dict[str, str] = {}
        for mode in ("off", "on") if "qwen36_thinking" in keys else ("off",):
            for token, entry in review(mode, groups).items():
                assert seen.setdefault(token, entry["verdict"]) == entry["verdict"], token
    for key, records in groups.items():
        for row in records.values():
            if include_review:
                assert ("review" in row) == bool(row["status"] == "SEMANTIC_REVIEW" and row["outcome"])
        totals[key]["supplemental"] = dict(Counter(reviewed(r) for r in records.values()))
        totals[key]["reviewed_correct"] = sum(reviewed(r) in GOOD for r in records.values())
        totals[key]["review_counts"] = dict(Counter(
            r["review"]["verdict"] for r in records.values() if "review" in r))
        totals[key]["segments"] = {}
        for seg in [*SPLITS, "A", "B", "S"]:
            field = "split" if seg in SPLITS else "main_category"
            subset = [r for r in records.values() if r["case"][field] == seg]
            totals[key]["segments"][seg] = dict(n=len(subset), correct=sum(r["status"] in GOOD for r in subset),
                                                truncated=sum(r["truncated"] for r in subset),
                                                reviewed_correct=sum(reviewed(r) in GOOD for r in subset))
    assert len(first) == len(ids) == 294
    pairs = {f"{a} → {b}": compare_groups(groups[a], groups[b], ids) for a, b in PAIRS
             if a in groups and b in groups}
    previous = load(base_dir / "summary.json")
    old = [previous["episodes"][i]["classification"] for i in ids]
    baseline_check = pair(old, [groups["qwen36"][i]["status"] for i in ids])
    metrics = dict(dataset=base["dataset"], n=len(ids), unique_response_ids=len(responses),
                   matched_first_requests=len(first), groups=totals, pairs=pairs, baseline_check=baseline_check)
    return metrics, groups, ids


def export(metrics, groups, ids):
    (ROOT / "comparison.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n")
    cases, details, changes, reviews = [], [], [], []
    for cid in ids:
        context = groups["qwen36"][cid]["case"]
        case = [cid, SPLITS[context["split"]], context["main_category"], context["instruction"]]
        records = [g[cid] for g in groups.values()]
        cases.append(case + [label(r) for r in records] + [LABELS[reviewed(r)] for r in records])
        for key, g in groups.items():
            r = g[cid]
            review_row = r.get("review")
            if review_row:
                reviews.append(case + [GROUPS[key], LABELS[reviewed(r)], review_row["turns"],
                                       review_row["reason"], review_row["token"]])
            details.append(case + [GROUPS[key], label(r), r["reason"], r["detail"], r["calls"], r["input"],
                                   r["output"], r["reasoning"], r["with_reason"], r["seconds"],
                                   " → ".join(r["commands"]), f"{key}/episodes/{cid}.json.gz"])
        for a, b in PAIRS:
            lft, rgt = groups[a][cid], groups[b][cid]
            if (lft["status"] in GOOD) == (rgt["status"] in GOOD):
                continue
            step = first_difference(lft["commands"], rgt["commands"])

            def decision(r):
                if not step:
                    return ""
                return r["commands"][step - 1] if len(r["commands"]) >= step else "已结束"

            changes.append(case + [GROUPS[a] + " → " + GROUPS[b], label(lft), label(rgt),
                                   "新增确认" if rgt["status"] in GOOD else "失去确认",
                                   step, decision(lft), decision(rgt), lft["reason"], rgt["reason"]])
    common = ["题号", "数据划分", "类别", "用户指令"]
    save_csv("逐题对照.csv", common + list(GROUPS.values()) + [f"补充复核后 {g}" for g in GROUPS.values()], cases)
    save_csv("轨迹明细.csv", common + ["模型与思考", "自动判定", "原因", "详情", "请求数", "输入词元",
                                  "输出词元", "推理词元", "有推理词元的请求", "累计请求秒数", "决策序列", "存档"], details)
    save_csv("逐题变化.csv", common + ["对比方向", "原判定", "新判定", "确认状态", "首次表述或动作变化步骤",
                                   "原决策", "新决策", "原原因", "新原因"], changes)
    save_csv("补充复核.csv", common + ["模型与思考", "补充判定", "证据步骤", "理由", "匿名轨迹编号"], reviews)


if __name__ == "__main__":
    results, runs, case_ids = build(GROUPS)
    export(results, runs, case_ids)
    for name, group in results["groups"].items():
        print(name, group["correct"], group["truncated"], group["reviewed_correct"])
