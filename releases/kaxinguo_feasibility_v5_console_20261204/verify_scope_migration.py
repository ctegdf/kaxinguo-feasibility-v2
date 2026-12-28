"""Migrate and replay the frozen 294 single-task references without model calls."""
from argparse import ArgumentParser
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parent
PROJECT = ROOT / "runtime/handoff/project"
SOURCE = PROJECT / "01_数据集与评测环境/S00范围适配源/运行代码与说明"
FIXTURES = PROJECT / "02_全量测评结果/20261111_V5_r4_P05_fixed294/configs/private_fixtures.json"
DATASET = "fixed294-scope-exec-r1"
sys.path.insert(0, str(SOURCE))

from unified_cases import public_case
from unified_legacy import LegacyEnvironment
from unified_observe import _region
from unified_runtime import profile_context, replay
from unified_schema import SCOPE_VERSION, VERSION, scope_context


def write_json(path, data):
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(payload, encoding="utf-8")
    temporary.replace(path)


def observation_args(args, instruction):
    old_scope = args["scope"]
    view = old_scope["view_id"]
    args = {key: deepcopy(value) for key, value in args.items() if key != "scope"}
    question = args["query"]["question"]
    region = old_scope.get("region_ref")
    if region and region not in question:
        question = f"在{region}内，{question}"
    elif view == "view_kitchen_work_area" and "操作台" not in question:
        if "通知卡" in question and "操作台上的通知卡" in instruction:
            question = question.replace("通知卡", "操作台上的通知卡", 1)
        elif "通知卡" not in question:
            if "物品有哪些种类" in question:
                question = "厨房操作台上有哪些种类的物品？"
            elif "是否存在杯子" in question:
                question = "厨房操作台上有没有杯子？"
            else:
                question = f"在厨房操作区内，{question}"
    elif view == "view_study_top_right_overview" and "书桌" in instruction and "书桌" not in question:
        if "物品有哪些种类" in question:
            question = "书桌上有哪些种类的物品？"
        elif "是否存在杯子" in question:
            question = "书桌上有没有杯子？"
    elif view == "view_dining_area_overview" and "餐桌" in instruction and "餐桌" not in question:
        if "是否存在餐具" in question:
            question = "餐桌上有没有餐具？"
    if "书房里的孩子在做什么" in instruction and question == "孩子现在在做什么？":
        question = "书房里的孩子现在在做什么？"
    args["query"]["question"] = question
    return args


def coverage_requirement(scope, question, shared):
    view = scope["view_id"]
    region = _region(scope.get("region_ref", ""))
    if re.search(r"厨房操作区|厨房工作区", question):
        region = "WORK_AREA"
    elif re.search(r"餐桌上|书桌上|操作台上", question):
        region = "TABLETOP"
    elif view == "view_kitchen_work_area" and "通知卡" in question:
        region = "WORK_AREA"
    return {
        "location_id": shared["Observation_Capabilities"][view]["location_id"],
        "coverage_region": region,
    }


def migrate_spec(spec, shared):
    if spec.get("kind") != "OBSERVE_PARAMS":
        return deepcopy(spec)
    requested = [field for field in spec["requested_fields"] if field != "scope"]
    if requested:
        known = {key: deepcopy(value) for key, value in spec["known_values"].items() if key != "scope"}
        return {"kind": "OBSERVE_PARAMS", "requested_fields": requested, "known_values": known}
    views = shared["Observation_Capabilities"]
    locations = list(dict.fromkeys(views[key]["location_id"] for key in spec["allowed_view_ids"]))
    return {"kind": "LOCATION", "allowed_location_ids": locations}


def migrate_decision(decision, case, shared):
    decision = deepcopy(decision)
    if decision.get("skill") == "OBSERVE":
        decision["args"] = observation_args(decision["args"], case["instruction"])
    if decision.get("reply_spec", {}).get("kind") == "OBSERVE_PARAMS":
        decision["reply_spec"] = migrate_spec(decision["reply_spec"], shared)
        if "question" in decision:
            if decision["reply_spec"]["kind"] == "LOCATION":
                decision["question"] = "您希望我在哪个房间观察？"
            elif decision["reply_spec"]["requested_fields"] == ["subjects"]:
                decision["question"] = "您希望我观察哪一位？"
            elif "尚未明确" in decision["question"]:
                decision["question"] = "您希望我查看什么信息？"
    return decision


def migrate_script(script, case, old_trace, shared):
    script = deepcopy(script)
    spec = script.get("reply_spec")
    if not spec:
        return script
    for requirement in script.get("release_after", {}).get("required_observations", []):
        if "semantic_args" in requirement:
            requirement["semantic_args"] = observation_args(requirement["semantic_args"], case["instruction"])
    if spec["kind"] != "OBSERVE_PARAMS":
        return script
    script["reply_spec"] = migrate_spec(spec, shared)
    old_data = next(
        turn["feedback"]["data"] for turn in old_trace
        if turn["decision"].get("reply_spec") == spec
    )
    if script["reply_spec"]["kind"] == "LOCATION":
        script["value"] = shared["Observation_Capabilities"][old_data["value"]["scope"]["view_id"]]["location_id"]
    else:
        script["value"] = {key: deepcopy(value) for key, value in old_data["value"].items() if key != "scope"}
    script["raw_turns"] = deepcopy(old_data["raw_turns"])
    return script


def migrate_history(events, case, shared):
    history = deepcopy(events)
    for event in history:
        decision = migrate_decision(event["decision"], case, shared)
        if decision.get("skill") == "OBSERVE":
            data = event["result"]["data"]
            scope = data.pop("scope")
            data["query"] = deepcopy(decision["args"]["query"])
            data["coverage"] = {
                "view_id": scope["view_id"],
                "region_ref": scope.get("region_ref"),
                "status": "COMPLETE",
            }
        event["decision"] = decision
    return history


def migrate_assertion(value, case, shared):
    if isinstance(value, list):
        return [migrate_assertion(item, case, shared) for item in value]
    if not isinstance(value, dict):
        return value
    if value.get("kind") == "OBSERVE_PARAMS":
        return migrate_spec(value, shared)
    if {"scope", "query"} <= value.keys():
        scope = value["scope"]
        result = observation_args(value, case["instruction"])
        result["coverage_requirement"] = coverage_requirement(scope, result["query"]["question"], shared)
        return result
    if {"view_id", "question", "answer_type"} <= value.keys():
        result = deepcopy(value)
        scope = {"view_id": result.pop("view_id")}
        if "region_ref" in result:
            scope["region_ref"] = result.pop("region_ref")
        query = {"question": result["question"], "answer_type": result["answer_type"]}
        result["question"] = observation_args({"scope": scope, "query": query}, case["instruction"])["query"]["question"]
        result.update(coverage_requirement(scope, result["question"], shared))
        return result
    return {key: migrate_assertion(item, case, shared) for key, item in value.items()}


def native_replay(case, shared):
    source = case["legacy_source"]
    env = LegacyEnvironment(source["public"], source["private"], case, shared)
    try:
        run = replay(public_case(case), case, case["reference_decisions"], shared, environment=env)
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"第 {len(env.trace) + 1} 步 {type(exc).__name__}: {exc}") from exc
    return run, env


def expected_observation(old_turn, new_decision, shared):
    result = old_turn["feedback"]["data"]
    scope = result["scope"]
    question = new_decision["args"]["query"]["question"]
    return {
        "question": question,
        "answer_type": result["answer"]["type"],
        **coverage_requirement(scope, question, shared),
        "subjects": new_decision["args"].get("subjects", []),
        "answer_status": result["answer_status"],
        "value": result["answer"]["value"],
        "sampled_at_seconds": result["sampled_at_seconds"],
    }


def migration(case, old, shared):
    expected = {}
    decisions = []
    for index, turn in enumerate(old["trace"], 1):
        old_decision = turn["decision"]
        decision = migrate_decision(old_decision, case, shared)
        decisions.append(decision)
        if old_decision.get("skill") == "OBSERVE":
            scope = old_decision["args"]["scope"]
            expected[index] = {
                "old_view_id": scope["view_id"],
                "old_region_ref": scope.get("region_ref"),
                "requirement": expected_observation(turn, decision, shared),
            }
    scripts = [migrate_script(script, case, old["trace"], shared) for script in case["interaction_scripts"]]
    initial_events = migrate_history(case["initial_events"], case, shared)
    migrated = {
        **case,
        "protocol_version": SCOPE_VERSION,
        "initial_events": initial_events,
        "reference_decisions": decisions,
        "interaction_scripts": scripts,
        "assertions": migrate_assertion(case["assertions"], case, shared),
    }
    migrated.pop("reference_trace_migrated", None)
    migrated.pop("migrated_bt_reference", None)
    return migrated, expected


def compare(old, new, expected, shared):
    from unified_scoring import observation_satisfies

    differences = []
    observations = []
    if new["outcome"] != old["outcome"] or len(new["trace"]) != len(old["trace"]):
        differences.append({"field": "terminal_or_number_of_steps"})
    for index, (before, after) in enumerate(zip(old["trace"], new["trace"]), 1):
        fields = []
        decision = after["decision"]
        feedback = after["feedback"]
        old_feedback = before["feedback"]
        if feedback["robot_state"] != old_feedback["robot_state"]:
            fields.append("robot_state")
        if index in expected:
            data = feedback["data"]
            obligation = expected[index]["requirement"]
            satisfies = (
                data["sampled_at_seconds"] == obligation["sampled_at_seconds"]
                and data["answer"]["type"] == obligation["answer_type"]
                and observation_satisfies(data, decision["args"], obligation, shared)
            )
            sampling_matches = data["coverage"]["view_id"] == expected[index]["old_view_id"]
            observations.append({
                "step": index, **expected[index], "actual": data,
                "satisfies": satisfies, "frozen_simulator_view_matches": sampling_matches,
            })
            if not satisfies:
                fields.append("observation_requirement")
        elif decision["decision"] == "ASK":
            if feedback["data"]["raw_turns"] != old_feedback["data"]["raw_turns"]:
                fields.append("raw_turns")
            if decision == before["decision"] and feedback["data"] != old_feedback["data"]:
                fields.append("ask_result")
        elif after != before:
            fields.append("decision_or_receipt")
        if fields:
            differences.append({"step": index, "fields": fields, "before": before, "after": after})
    return observations, differences


def stable_trace(run):
    return {
        "trace": run["trace"],
        "terminal_state": run["final_state"]["robot_state"],
        "runtime_state": run["final_state"]["runtime"]["state"],
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "evidence/01")
    parser.add_argument("--case", action="append", help="Replay only this case; repeat for several")
    args = parser.parse_args()
    if args.case and args.out == ROOT / "evidence/01":
        parser.error("partial runs require a different --out")
    args.out.mkdir(parents=True, exist_ok=True)
    fixtures = json.loads(FIXTURES.read_bytes())
    picked = args.case or sorted(fixtures)
    unknown = set(picked) - fixtures.keys()
    if unknown:
        parser.error(f"unknown fixture IDs: {sorted(unknown)}")
    old_shared = profile_context("home_observation_unified_r2")
    new_shared = scope_context(old_shared)
    summary = Counter()
    legacy_scores = Counter()
    manifest = []
    overlays = {}
    replays = {}
    for test_id in picked:
        case = fixtures[test_id]
        baseline, old_env = native_replay(case, old_shared)
        migrated, expected = migration(case, baseline, old_shared)
        changed = (
            migrated["reference_decisions"] != case["reference_decisions"]
            or migrated["initial_events"] != case["initial_events"]
            or migrated["interaction_scripts"] != case["interaction_scripts"]
        )
        summary["rewritten" if changed else "retained"] += 1
        summary["scenes_with_observation"] += bool(expected)
        summary["observations"] += len(expected)
        summary["view_requirements_moved_to_executor_checks"] += len(expected)
        old_score = old_env.score()
        legacy_scores[old_score["review_status"]] += 1
        row = {
            "old_id": test_id,
            "new_id": test_id,
            "split": case["split"],
            "disposition": "重写" if changed else "保留",
            "reason": (
                "观察问句、澄清脚本或已有观察事件改用新版协议，旧技术视角移至执行覆盖校验。"
                if changed else "原任务行为和操作序列沿用，协议统一升级。"
            ),
            "new_criterion": (
                "核对问句、地点、实际覆盖、答案类型与值、采样时刻及原动作和交付义务。"
                if expected else "核对原动作及回执顺序、播报和终态。"
            ),
            "executor_checks": expected,
            "baseline_score": old_score["review_status"],
        }
        manifest.append(row)
        overlays[test_id] = {
            key: migrated[key] for key in (
                "protocol_version", "initial_events", "reference_decisions", "interaction_scripts", "assertions"
            )
        }
        try:
            new, _ = native_replay(migrated, new_shared)
        except ValueError as exc:
            summary["replay_errors"] += 1
            row["replay"] = {"status": "ERROR", "first_difference": str(exc)}
            continue
        observations, differences = compare(baseline, new, expected, new_shared)
        summary["frozen_simulator_view_matches"] += sum(
            observation["frozen_simulator_view_matches"] for observation in observations
        )
        summary["replayed_to_terminal"] += 1
        summary["replay_matches" if not differences else "replay_differences"] += 1
        row["replay"] = {
            "status": "PASS" if not differences else "DIFFERENT",
            "first_difference": differences[0] if differences else None,
        }
        replays[test_id] = {**stable_trace(new), "observations": observations, "differences": differences}
    metadata = {
        "dataset_version": DATASET,
        "protocol_version": SCOPE_VERSION,
        "source_version": VERSION,
        "source_fixture": str(FIXTURES.relative_to(ROOT)),
        "source_sha256": sha256(FIXTURES.read_bytes()).hexdigest(),
        "overlay_usage": "Apply each overlay to the source fixture with the same ID and remove its reference_trace_migrated and migrated_bt_reference fields. Source legacy_source stays as the simulator compatibility fixture. Old view IDs in the manifest remain execution-layer evidence.",
        "model_calls": 0,
        "denominator": len(picked),
        "summary": {"cases_moved_to_executor_only": 0, **dict(summary)},
        "frozen_reference_scoring": dict(sorted(legacy_scores.items())),
    }
    write_json(args.out / "case_migration.json", {**metadata, "cases": manifest})
    write_json(args.out / "fixture_overlays.json", {**metadata, "cases": overlays})
    write_json(args.out / "reference_replays.json", {**metadata, "cases": replays})
    print(json.dumps(metadata, ensure_ascii=False, indent=2))
    if summary["replay_errors"] or summary["replay_differences"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
