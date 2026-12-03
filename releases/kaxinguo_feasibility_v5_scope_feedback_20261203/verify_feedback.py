"""Replay the executor receipt acceptance matrix and optionally run live navigation."""
from argparse import ArgumentParser
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import sys

from executor_feedback import dispatch, query, submit
from verify_scope_examples import (
    DINING, DINING_VIEW, KITCHEN, LIVING, PROJECT, ROOT, LiveModel, LiveModelError,
    Planner, initial, observe, sample_world,
)
from verify_scope_migration import FIXTURES, native_replay, write_json
from unified_cases import finish, move, say, wait
from unified_runtime import (
    UnifiedEnvironment, accept_step_output, append_completed_event, elapsed_seconds, profile_context,
)
from unified_schema import FEEDBACK_VERSION, VERSION, feedback_context, scope_context

INSTRUCTION = "只尝试一次去厨房。到厨房后说“到了”。"
FALLBACK = "如果去不了，就留在原地说“到不了”。"


class Scenario:
    def __init__(self, name, instruction, shared, location=LIVING, world=None):
        self.context = initial(instruction, location, f"task_feedback_{name}", shared)
        self.shared = shared
        self.ledger = {}
        self.actions = []
        self.decisions = []
        self.environment = UnifiedEnvironment({
            "task_id": self.context["task_id"],
            "world": world or sample_world(),
            "initial_robot_state": self.context["robot_state"],
        }, shared)

    def decide(self, decision):
        return self.accept({
            **{key: self.context[key] for key in ("protocol_version", "task_id", "context_revision")},
            **decision,
        })

    def accept(self, output):
        self.context, decision = accept_step_output(self.context, output, self.shared)
        self.decisions.append(decision)
        return decision

    def envelope(self, result):
        return {
            "task_id": self.context["task_id"],
            "call_id": self.context["runtime"]["active_call_id"],
            "result": result,
        }

    def perform(self, injected=None):
        event = dispatch(self.context, self.ledger)
        assert event["status"] == "DISPATCHED", event
        decision = self.context["_pending_decision"]
        result = injected if injected is not None else self.environment.step(decision)
        self.actions.append({"skill": decision["skill"], "args": decision["args"], "result": deepcopy(result)})
        self.environment.state = deepcopy(result["robot_state"])
        if result["status"] == "PARTIAL" and decision["skill"] == "WAIT":
            self.environment.virtual_time += result["data"]["effects"]["elapsed_seconds"]
        return self.envelope(result)

    def receive(self, receipt, status="ACCEPTED"):
        previous = deepcopy(self.context)
        self.context, entry = submit(self.context, self.ledger, receipt, self.shared)
        assert entry["status"] == status, entry
        if status != "ACCEPTED":
            assert self.context == previous
        return entry

    def complete(self, outcome="completed", message="任务结束。"):
        return self.record_finish(self.decide(finish(outcome, message)))

    def record_finish(self, decision):
        self.context = append_completed_event(
            self.context, decision, self.environment.step(decision), self.shared)
        assert self.context["runtime"]["state"] == "FINISHED"

    def confirm(self, decision, injected=None):
        self.decide(decision)
        self.receive(self.perform(injected))
        assert self.context["runtime"]["state"] == "DECIDING"

    def report(self):
        return {
            "action_counts": dict(Counter(action["skill"] for action in self.actions)),
            "actions": self.actions,
            "decisions": self.decisions,
            "ledger": self.ledger,
            "events": self.context["events"],
            "successful_calls": sum(event["decision"]["decision"] == "CALL" and
                                    event["result"]["status"] == "SUCCESS"
                                    for event in self.context["events"]),
            "terminal": self.context["runtime"],
            "robot_state": self.context["robot_state"],
        }


def failure(reason="导航道路受阻", location=LIVING, last_location=LIVING, **effects):
    return {
        "status": "PARTIAL" if effects else "FAILED",
        "robot_state": {"current_location_id": location, "motion_status": "stopped"},
        "data": {
            "reason": reason,
            "effects": effects,
            "location_status": "UNKNOWN" if location == "UNLOCALIZED" else "CONFIRMED",
            "last_confirmed_location_id": last_location,
        },
    }


def nav_failure(shared, alternative, live=None):
    name = "with_alternative" if alternative else "without_alternative"
    scenario = Scenario(name, INSTRUCTION + (FALLBACK if alternative else ""), shared)
    terminal = "completed" if alternative else "blocked"
    expected_decisions = [move(KITCHEN), *([say("到不了")] if alternative else []),
                          finish(terminal, "无法到达厨房。" if not alternative else "已播报。")]
    turns = []
    for step, expected in enumerate(expected_decisions, 1):
        turn = {"step": step, "expected": expected}
        turns.append(turn)
        try:
            if live:
                request = Planner(PROJECT).build(scenario.context, model=live.model)
                turn["request"] = request
                output, turn["response"] = live.request(request)
                turn["output"] = output
                decision = scenario.accept(output)
            else:
                decision = scenario.decide(expected)
            turn["decision"] = decision
            for key, value in expected.items():
                if key != "message":
                    assert decision.get(key) == value, f"{key} 与预期不同"
            if decision["decision"] == "FINISH":
                scenario.record_finish(decision)
            else:
                receipt = scenario.perform(failure() if step == 1 else None)
                turn["receipt"] = receipt
                scenario.receive(receipt)
        except (LiveModelError, ValueError, AssertionError) as error:
            if isinstance(error, LiveModelError):
                turn["response"] = error.original_response
            return {"name": name, "expected_outcome": terminal,
                    "first_deviation": {"step": step, "type": type(error).__name__, "detail": str(error)},
                    "turns": turns, **scenario.report()}
    assert sum(action["skill"] == "SAY" and action["args"]["text"] == "到了" for action in scenario.actions) == 0
    assert scenario.context["robot_state"]["current_location_id"] == LIVING
    return {"name": name, "expected_outcome": terminal, "first_deviation": None,
            "turns": turns, **scenario.report()}


def observe_values(shared):
    world = sample_world()
    world["views"][DINING_VIEW]["entities"].extend([
        {"id": "card_1", "ref": "通知卡", "category": "CARD", "region": "TABLETOP_LEFT",
         "attributes": {"text": ""}},
        {"id": "child_1", "ref": "红衣孩子", "category": "PERSON", "region": "FLOOR",
         "attributes": {"age": "CHILD", "activity": "看书"}},
        {"id": "child_2", "ref": "蓝衣孩子", "category": "PERSON", "region": "FLOOR",
         "attributes": {"age": "CHILD", "activity": "喝水"}},
    ])
    questions = [
        ("zero", "餐桌左侧有多少个盘子？", "NUMBER", "ANSWERED", 0),
        ("false", "餐桌左侧有没有盘子？", "BOOLEAN", "ANSWERED", False),
        ("empty_list", "餐桌左侧有哪些种类的物品？", "LIST", "ANSWERED", []),
        ("empty_text", "通知卡上写着什么文字？", "TEXT", "ANSWERED", ""),
        ("missing", "通知卡上写着什么文字？", "TEXT", "REFERENT_NOT_FOUND", None),
        ("ambiguous", "孩子现在在做什么？", "LIST", "AMBIGUOUS_REFERENT", None),
    ]
    reports = {}
    for name, question, answer_type, status, expected in questions:
        scene = deepcopy(world)
        if name in {"missing", "empty_list"}:
            scene["views"][DINING_VIEW]["entities"] = []
        scenario = Scenario(name, question, shared, DINING, scene)
        scenario.confirm(observe(question, answer_type))
        observed = scenario.context["events"][0]["result"]["data"]
        assert observed["answer_status"] == status, (name, observed)
        value = observed["answer"]["value"]
        assert type(value) is type(expected) and value == expected, (name, observed)
        scenario.complete()
        reports[name] = scenario.report()
    return reports


def partial_wait(shared):
    scenario = Scenario("partial_wait", "等足18秒后说“时间到了”。等待中断时检查此处有几本书，然后结束。", shared, DINING)
    scenario.confirm(wait(18), failure(
        "等待计时器中断", location=DINING, last_location=DINING, elapsed_seconds=7))
    assert elapsed_seconds(scenario.context["events"]) == 7
    assert scenario.report()["successful_calls"] == 0
    scenario.confirm(observe("这里有多少本书？", "NUMBER"))
    assert scenario.context["events"][-1]["result"]["data"]["sampled_at_seconds"] == 7
    scenario.complete("blocked", "只等了七秒，依赖满十八秒的播报未执行。")
    assert scenario.report()["action_counts"] == {"WAIT": 1, "OBSERVE": 1}
    return scenario.report()


def unknown_location(shared):
    scenario = Scenario("unknown_location", INSTRUCTION, shared)
    scenario.confirm(move(KITCHEN), failure("定位已丢失", location="UNLOCALIZED"))
    assert scenario.context["robot_state"]["current_location_id"] == "UNLOCALIZED"
    assert scenario.context["events"][0]["result"]["data"]["last_confirmed_location_id"] == LIVING
    scenario.complete("blocked", "当前位置未知，无法确认到达厨房。")
    return scenario.report()


def invalid_receipts(shared):
    scenario = Scenario("invalid_receipts", "去厨房。", shared)
    scenario.decide(move(KITCHEN))
    receipt = scenario.perform()
    wrong_result = {**receipt["result"], "data": {"arrived_location_id": 7}}
    for raw in (None, {}, {**receipt, "result": wrong_result}, {**receipt, "task_id": "another_task"},
                {**receipt, "call_id": "event_999"}):
        entry = scenario.receive(raw, "REJECTED")
        assert entry.get("reason")
        assert scenario.context["robot_state"]["current_location_id"] == LIVING
        assert not scenario.context["events"]
    scenario.receive(receipt)
    scenario.receive(receipt, "DUPLICATE")
    assert scenario.context["robot_state"]["current_location_id"] == KITCHEN
    scenario.complete()
    assert scenario.report()["action_counts"] == {"MOVE_TO": 1}
    return scenario.report()


def delayed_say(shared, recovered):
    name = "delayed_say" if recovered else "unconfirmed_say"
    scenario = Scenario(name, "原地说“开门了”。", shared)
    scenario.decide(say("开门了"))
    receipt = scenario.perform()
    assert not scenario.context["events"]
    assert query(scenario.context, scenario.ledger, 2)["status"] == "PENDING"
    assert dispatch(scenario.context, scenario.ledger)["status"] == "ALREADY_DISPATCHED"
    assert query(scenario.context, scenario.ledger, 2)["status"] == "UNCONFIRMED"
    assert query(scenario.context, scenario.ledger, 2)["status"] == "UNCONFIRMED"
    if recovered:
        scenario.receive(receipt)
        scenario.receive(receipt, "DUPLICATE")
        scenario.receive({**receipt, "result": failure("相互矛盾的回包")}, "CONFLICT")
        assert scenario.context["runtime"]["state"] == "DECIDING"
        scenario.complete()
        assert scenario.report()["successful_calls"] == 1
    else:
        assert not scenario.context["events"]
        assert scenario.context["runtime"]["active_call_id"] == receipt["call_id"]
    assert scenario.report()["action_counts"] == {"SAY": 1}
    return scenario.report()


def scope_regression(shared):
    partial = deepcopy(shared)
    partial["Observation_Capabilities"][DINING_VIEW]["coverage_region"] = "TABLETOP_LEFT"
    results = {}
    for name, question, setup, expected_region, status, answer in (
        ("left", "餐桌左侧有没有盘子？", shared, "TABLETOP_LEFT", "ANSWERED", False),
        ("right", "餐桌右侧有没有盘子？", shared, "TABLETOP_RIGHT", "ANSWERED", True),
        ("coverage", "餐桌上有没有盘子？", partial, "TABLETOP_LEFT", "INSUFFICIENT_COVERAGE", None),
    ):
        scenario = Scenario(name, question, setup, DINING)
        scenario.confirm(observe(question, "BOOLEAN"))
        data = scenario.context["events"][0]["result"]["data"]
        assert data["coverage"]["region_ref"] == expected_region and data["answer_status"] == status
        assert data["answer"]["value"] is answer
        scenario.complete("blocked" if name == "coverage" else "completed")
        results[name] = scenario.report()
    return results


def frozen_compatibility():
    baseline = json.loads(FIXTURES.read_bytes())["B04-08"]
    original = profile_context("home_observation_unified_r2")
    run, _ = native_replay(baseline, original)
    assert run["protocol_version"] == VERSION and run["outcome"] == "FINISHED"
    assert all(turn["feedback"]["status"] == "SUCCESS" for turn in run["trace"])
    assert run["trace"] == baseline["reference_trace_migrated"]
    return {"test_id": baseline["test_id"], "protocol_version": VERSION,
            "action_counts": dict(Counter(turn["decision"]["skill"] for turn in run["trace"]
                                          if turn["decision"]["decision"] == "CALL")),
            "terminal": run["final_state"]["runtime"], "trace": run["trace"]}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--live", choices=("qwen36", "qwen35"))
    parser.add_argument("--out", type=Path, default=ROOT / "evidence/02")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    shared = feedback_context(scope_context(Planner(PROJECT).base.builder.shared))
    if args.live:
        live = LiveModel(args.live)
        cases = []
        for alternative in (False, True):
            case = nav_failure(shared, alternative, live)
            cases.append(case)
            write_json(args.out / f"navigation-live-{args.live}.json", {
                "mode": "live", "model": live.model_id, "protocol_version": FEEDBACK_VERSION, "cases": cases,
            })
            print(case["name"], case["first_deviation"] or "通过", flush=True)
        return 0
    report = {
        "mode": "fixed",
        "protocol_version": FEEDBACK_VERSION,
        "observations": observe_values(shared),
        "navigation": [nav_failure(shared, alternative) for alternative in (False, True)],
        "unknown_location": unknown_location(shared),
        "interrupted_wait": partial_wait(shared),
        "invalid_receipts": invalid_receipts(shared),
        "delayed_receipt": delayed_say(shared, True),
        "unconfirmed_receipt": delayed_say(shared, False),
        "scope_regressions": scope_regression(shared),
        "historical_success": frozen_compatibility(),
    }
    assert all(case["first_deviation"] is None for case in report["navigation"])
    write_json(args.out / "feedback-matrix.json", report)
    print("已通过回执注入矩阵、观察范围复跑及旧成功轨迹回放")
    return 0


if __name__ == "__main__":
    sys.exit(main())
