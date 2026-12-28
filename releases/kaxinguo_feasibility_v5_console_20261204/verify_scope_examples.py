"""Exercise execution-owned coverage from authored actions and the real planner."""
from argparse import ArgumentParser
from copy import deepcopy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT / "runtime/handoff/project"
sys.path.insert(0, str(ROOT / "runtime/R25"))
from plan import Planner
from live_model import LiveModel, LiveModelError

DINING = "dining_area_top_center"
LIVING = "living_room_bottom_center"
KITCHEN = "kitchen_left_upper"
DINING_VIEW = "view_dining_area_overview"
BALCONY = "balcony_left"
BALCONY_OUTDOOR_VIEW = "view_balcony_left_outdoor"


def initial(instruction, start, task_id, shared):
    from unified_runtime import make_step_input

    return make_step_input({
        "task_id": task_id,
        "instruction": instruction,
        "initial_robot_state": {"current_location_id": start, "motion_status": "stopped"},
        "resolved_entities": {"locations": [], "return_location_id": None, "follow_target_ref": None},
    }, shared)


def sample_world(raining=True):
    def entity(identifier, ref, category, region):
        return {"id": identifier, "ref": ref, "category": category, "region": region, "attributes": {}}
    dining = [
        entity("plate_1", "白盘子", "PLATE", "TABLETOP_RIGHT"),
        entity("book_1", "红书", "BOOK", "TABLETOP_LEFT"),
        entity("book_2", "蓝书", "BOOK", "FLOOR"),
    ]
    views = {
        view: {"closed_entities": True, "closed_relations": True, "entities": entities,
               "relations": [], "scene_properties": {}}
        for view, entities in ((DINING_VIEW, dining), ("view_kitchen_overview", []))
    }
    views[BALCONY_OUTDOOR_VIEW] = {
        "closed_entities": True,
        "closed_relations": True,
        "entities": [],
        "relations": [],
        "scene_properties": {"raining": raining},
    }
    return {"version": "unified_world_v1", "continuation": "HOLD_LAST_STATE", "views": views}


def observe(question, result_type):
    return {"decision": "CALL", "skill": "OBSERVE", "args": {
        "query": {"question": question, "answer_type": result_type}}}


def verify(planner, live, out):
    from unified_runtime import UnifiedEnvironment, accept_step_output, append_completed_event
    from unified_schema import feedback_context, scope_context
    from unified_scoring import observation_satisfies

    base = scope_context(planner.base.builder.shared)
    report = []
    partial = deepcopy(base)
    partial["Observation_Capabilities"][DINING_VIEW]["coverage_region"] = "TABLETOP_LEFT"
    feedback = feedback_context(planner.base.builder.shared)
    examples = [
        ("scene_subject_repair", "去阳台看看有没有下雨", BALCONY, [{
            "decision": "CALL",
            "skill": "OBSERVE",
            "args": {
                "query": {"question": "这里有没有下雨？", "answer_type": "BOOLEAN"},
                "subjects": [{"name": "weather", "ref": "雨", "binding": "SET"}],
            },
        }], True, feedback),
        ("no_rain_scene_query", "去阳台看看有没有下雨", BALCONY,
         [observe("这里有没有下雨？", "BOOLEAN")], False, feedback),
        ("positive_rain_polar_query", "去阳台确认是不是在下雨", BALCONY,
         [observe("这里是不是在下雨？", "BOOLEAN")], True, feedback),
        ("negative_rain_scene_query", "确认阳台外没有下雨", BALCONY,
         [observe("这里没有下雨", "BOOLEAN")], False, feedback),
        ("local_book", "看看这里有没有书", DINING, [observe("这里有没有书？", "BOOLEAN")], True, base),
        ("left_plate", "餐桌左侧有盘子吗？", DINING, [observe("餐桌左侧有没有盘子？", "BOOLEAN")], False, base),
        ("whole_plate", "餐桌上有盘子吗？", DINING, [observe("餐桌上有没有盘子？", "BOOLEAN")], True, base),
        ("room_books", "数一下餐区的书", DINING, [observe("餐区有多少本书？", "NUMBER")], 2, base),
        ("table_books", "数一下餐桌的书", DINING, [observe("餐桌上有多少本书？", "NUMBER")], 1, base),
        ("shortage", "数一下整个餐区的书", DINING, [observe("整个餐区有多少本书？", "NUMBER")], None, partial),
        ("wrong_echo", "餐桌左侧有盘子吗？", DINING, [observe("餐桌上有没有盘子？", "BOOLEAN")], True, base),
        ("cross_room", "去厨房看看有没有杯子", LIVING, [
            {"decision": "CALL", "skill": "MOVE_TO", "args": {"location_id": KITCHEN}},
            observe("厨房里有没有杯子？", "BOOLEAN")], False, base),
        ("clarification", "去厨房看看", KITCHEN, [{"decision": "ASK", "question": "您想查看什么信息？",
            "reply_spec": {"kind": "OBSERVE_PARAMS", "requested_fields": ["query"], "known_values": {}}}], None, base),
    ]
    for name, instruction, start, authored, value, shared in examples:
        if live and name == "wrong_echo":
            continue
        state = initial(instruction, start, f"task_scope_{name}", shared)
        world = sample_world(raining=name != "no_rain_scene_query")
        env = UnifiedEnvironment({"task_id": state["task_id"], "world": world,
                                  "initial_robot_state": state["robot_state"]}, shared)
        case = {"name": name, "instruction": instruction, "expected_value": value, "turns": [], "error": None}
        try:
            for index, expected in enumerate(authored, 1):
                header = {k: state[k] for k in ("protocol_version", "task_id", "context_revision")}
                request = planner.build(state, model=live.model if live else "qwen36")
                assert "scope" not in request["structured_outputs"]["json"]["$defs"]["observe_args"]["properties"]
                if name == "scene_subject_repair":
                    assert "场景状态查询必须省略subjects或传空数组" in request["messages"][0]["content"]
                turn = {"request": request}
                case["turns"].append(turn)
                if live:
                    output, turn["response"] = live.request(request)
                else:
                    output = {**header, **expected}
                turn["output"] = output
                pending, decision = accept_step_output(state, output, shared)
                assert decision["decision"] == expected["decision"], "decision differs"
                if decision["decision"] == "ASK":
                    assert decision["reply_spec"]["kind"] == "OBSERVE_PARAMS"
                    break
                assert decision["skill"] == expected["skill"], "skill differs"
                if name == "scene_subject_repair":
                    assert not decision["args"].get("subjects"), "irrelevant scene subjects were not removed"
                result = env.step(decision)
                turn["feedback"] = result
                state = append_completed_event(pending, decision, result, shared)
                if decision["skill"] == "OBSERVE":
                    data = result["data"]
                    assert data["answer"]["value"] == value, "observed value differs"
                    if name in {"left_plate", "whole_plate", "room_books", "table_books"}:
                        region = {"left_plate": "TABLETOP_LEFT", "whole_plate": "TABLETOP",
                                  "room_books": None, "table_books": "TABLETOP"}[name]
                        assert data["coverage"]["region_ref"] == region, "actual coverage differs"
                    if name == "shortage":
                        assert data["answer_status"] == "INSUFFICIENT_COVERAGE"
                    if name in {"scene_subject_repair", "no_rain_scene_query", "positive_rain_polar_query",
                                "negative_rain_scene_query"}:
                        assert data["coverage"]["view_id"] == BALCONY_OUTDOOR_VIEW
                        assert data["coverage"]["region_ref"] == "OUTDOOR"
                    if name == "wrong_echo":
                        same_value_wrong_scope = {"location_id": DINING, "coverage_region": "TABLETOP_LEFT",
                                                  "answer_type": "BOOLEAN", "value": True}
                        assert not observation_satisfies(data, decision["args"], same_value_wrong_scope, shared)
        except (AssertionError, ValueError, LiveModelError) as exc:
            case["error"] = {"step": index, "detail": str(exc)}
            if isinstance(exc, LiveModelError):
                turn["response"] = exc.original_response
        report.append(case)
        out.parent.mkdir(parents=True, exist_ok=True)
        temporary = out.with_suffix(".tmp")
        temporary.write_text(json.dumps({"mode": "live" if live else "fixed", "cases": report},
                                        ensure_ascii=False, indent=2) + "\n")
        temporary.replace(out)
        print(name, case["error"] or "通过", flush=True)
    return all(case["error"] is None for case in report)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--live", choices=("qwen36", "qwen35"))
    args = parser.parse_args()
    ok = verify(Planner(PROJECT), LiveModel(args.live) if args.live else None, args.out)
    return 0 if ok or args.live else 1


if __name__ == "__main__":
    sys.exit(main())
