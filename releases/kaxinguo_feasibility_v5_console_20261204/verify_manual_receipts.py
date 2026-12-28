"""Validate natural-language and form-based reports through the receipt ledger."""

import json
from tempfile import TemporaryDirectory
from unittest.mock import patch

from verify_scope_examples import DINING, KITCHEN, LIVING, PROJECT, Planner, initial
from manual_receipt import ManualReceiptError, build_receipt
from executor_feedback import dispatch, submit
from interactive_session import SessionStore


def balcony_observation_reports():
    """Exercise the same form submissions and replay used by the web console."""
    finish = {"decision": "FINISH", "outcome": "completed", "message": "观察回报已收到。"}
    cases = [
        ("dog_present", "这里有没有狗？", "狗", "BOOLEAN", "complete", True),
        ("dog_absent", "这里有没有狗？", "狗", "BOOLEAN", "complete", False),
        ("dog_coverage_shortage", "这里有没有狗？", "狗", "BOOLEAN", "unknown", None),
        ("glass", "阳台上有没有玻璃杯？", "玻璃杯", "BOOLEAN", "complete", True),
        ("tripod_without_subjects", "阳台上有没有三脚架？", None, "BOOLEAN", "complete", False),
        ("kaleidoscope_count", "阳台上有几个万花筒？", "万花筒", "NUMBER", "complete", 2),
        ("unusual_object", "阳台上有没有3D打印的小龙？", "3D打印的小龙", "BOOLEAN", "complete", True),
        ("partial_toy_view", "阳台上有没有紫色章鱼玩偶？", "紫色章鱼玩偶", "BOOLEAN", "FLOOR", None),
    ]

    with TemporaryDirectory() as records, patch("interactive_session.LiveModel") as model:
        store = SessionStore(records)
        for name, question, subject, answer_type, region, answer in cases:
            args = {"query": {"question": question, "answer_type": answer_type}}
            if subject:
                args["subjects"] = [{"name": "target", "ref": subject, "binding": "SET"}]
            observe = {"decision": "CALL", "skill": "OBSERVE", "args": args}

            def model_request(request):
                context = json.loads(request["messages"][1]["content"])
                metadata = {key: context[key] for key in ("protocol_version", "task_id", "context_revision")}
                return {**metadata, **(finish if context["events"] else observe)}, None

            model.return_value.request.side_effect = model_request
            state = store.create(question, "balcony_bottom")
            assert state["status"] == "EXECUTING", (name, state["message"])
            status = "ANSWERED" if answer is not None else "INSUFFICIENT_COVERAGE"
            fields = {"status": "SUCCESS", "answer_status": status, "coverage_region": region}
            if answer is not None:
                fields["value"] = answer
            state = store.submit(state["id"], "report_fields", fields=fields,
                                 call_id=state["call_id"], revision=state["revision"])
            assert state["status"] == "FINISHED", (name, state["last_entry"])
            result = state["context"]["events"][0]["result"]["data"]
            assert result["answer_status"] == status and result["answer"] == {"type": answer_type, "value": answer}, (name, result)
            assert result["query"] == args["query"] and result["subjects"] == args.get("subjects", []), (name, result)
            assert result["coverage"]["view_id"] is None and result["location_id"] == "balcony_bottom", (name, result)
            assert result["coverage"]["region_ref"] == ("FLOOR" if region == "FLOOR" else None), (name, result)
            assert store.replay(state["id"])["ok"], name
            yield {"case": name, "status": "ACCEPTED"}


def personal_follow_reports():
    model_ask = {"decision": "ASK", "question": "请问要跟随谁？", "reply_spec": {"kind": "TARGET_REF"}}

    def request_target_again(request):
        context = json.loads(request["messages"][1]["content"])
        metadata = {key: context[key] for key in ("protocol_version", "task_id", "context_revision")}
        return {**metadata, **model_ask}, None

    bedroom = {"kind": "REACH_LOCATION", "location_id": "bedroom_top_left"}
    duration = {"kind": "DURATION", "duration_seconds": 60}
    user = "当前发出指令的用户"
    red = "穿红衣服的人"
    cases = [
        ("self_to_bedroom", "跟着我走到左上卧室", user, bedroom),
        ("person_to_bedroom", "跟着穿黑色衣服的人走到左上卧室", "穿黑色衣服的人", bedroom),
        ("person_for_minute", f"跟着{red}一分钟", red, duration),
        ("self_missing_stop", "跟着我", user, None),
        ("person_missing_stop", f"跟着{red}", red, None),
        ("ambiguous_target", "跟着他走到左上卧室", None, None),
    ]
    with TemporaryDirectory() as records, patch("interactive_session.LiveModel") as model:
        model.return_value.request.side_effect = request_target_again
        store = SessionStore(records)
        for name, instruction, target, stop in cases:
            state = store.create(instruction, LIVING)
            if target is None:
                assert state["decision"] == model_ask, (name, state["decision"])
            else:
                assert state["rounds"][0]["output"]["decision"] == "ASK"
                assert state["rounds"][0]["follow_adjusted"]
                if stop is None:
                    assert state["decision"]["reply_spec"] == {
                        "kind": "FOLLOW_PARAMS", "requested_fields": ["stop_condition"],
                        "known_values": {"target_ref": target},
                    }, (name, state["decision"])
                    state = store.submit(state["id"], "reply", text="一分钟",
                                         call_id=state["call_id"], revision=state["revision"])
                    stop = duration
                assert state["decision"] == {"decision": "CALL", "skill": "FOLLOW", "args": {
                    "target_ref": target, "stop_condition": stop}}, (name, state["decision"])
            assert store.replay(state["id"])["ok"], name
            yield {"case": name, "status": "ACCEPTED"}


def main():
    planner = Planner(PROJECT)
    from unified_runtime import accept_step_output
    from unified_schema import feedback_context

    shared = feedback_context(planner.base.builder.shared)
    checked = []

    def evaluate(name, skill, args, report, *, start=LIVING, fields=None, expected=None, outcome="SUCCESS"):
        context = initial("验证执行器回报。", start, "task_manual_" + name, shared)
        metadata = {key: context[key] for key in ("task_id", "protocol_version", "context_revision")}
        pending, _decision = accept_step_output(
            context, {**metadata, "decision": "CALL", "skill": skill, "args": args}, shared)
        try:
            receipt = build_receipt(pending, report, fields, shared)
        except ManualReceiptError as exc:
            assert outcome == "NEEDS_INPUT" and exc.fields, (name, str(exc))
            assert len(pending["events"]) == 0
            checked.append({"case": name, "status": outcome, "missing": [field["name"] for field in exc.fields]})
            return
        assert outcome != "NEEDS_INPUT", name
        ledger = {}
        assert dispatch(pending, ledger)["status"] == "DISPATCHED"
        after, entry = submit(pending, ledger, receipt, shared)
        if outcome == "REJECTED":
            assert entry["status"] == outcome and after == pending
        else:
            assert entry["status"] == "ACCEPTED" and len(after["events"]) == 1, (name, entry)
            assert receipt["result"]["status"] == outcome
            for field, value in (expected or {}).items():
                assert receipt["result"]["data"][field] == value, (name, field, receipt)
        checked.append({"case": name, "status": entry["status"], "receipt": receipt})

    def obs(question, answer_type):
        return {"query": {"question": question, "answer_type": answer_type}}

    move = {"location_id": KITCHEN}
    evaluate("navigate", "MOVE_TO", move, "到了厨房", expected={"arrived_location_id": KITCHEN})
    evaluate("navigate_failed", "MOVE_TO", move, "没到厨房，仍在客厅", outcome="FAILED",
             expected={"last_confirmed_location_id": LIVING})
    evaluate("navigate_unknown", "MOVE_TO", move, "位置未知", outcome="NEEDS_INPUT")
    evaluate("wait", "WAIT", {"duration_seconds": 18}, "等完了", expected={"elapsed_seconds": 18})
    evaluate("wait_interrupted", "WAIT", {"duration_seconds": 18}, "等了7秒，故障中断", outcome="PARTIAL",
             expected={"effects": {"elapsed_seconds": 7}})
    evaluate("follow", "FOLLOW", {"target_ref": "红衣人",
             "stop_condition": {"kind": "DURATION", "duration_seconds": 12}},
             "跟了12秒，停在客厅", expected={"triggered_condition_index": 0, "elapsed_seconds": 12})
    rotate = {"motion": "ROTATE_CCW", "angle_deg": 90}
    evaluate("rotate", "MOVE_RELATIVE", rotate, "转完了", expected={"angle_deg": 90})
    evaluate("rotate_wrong_amount", "MOVE_RELATIVE", rotate, "转了30度", outcome="REJECTED")
    evaluate("translate", "MOVE_RELATIVE", {"motion": "FORWARD", "distance_m": 0.5},
             "走了半米，到了客厅", expected={"distance_m": 0.5})
    evaluate("say", "SAY", {"text": "找到了"}, "已播报", expected={"spoken_text": "找到了"})
    evaluate("count", "OBSERVE", obs("这里有几个人？", "NUMBER"), "看见三个人", start=DINING,
             expected={"answer": {"type": "NUMBER", "value": 3}})
    cup = obs("厨房里有没有杯子？", "BOOLEAN")
    evaluate("no_cup", "OBSERVE", cup, "无", start=KITCHEN, expected={"answer": {"type": "BOOLEAN", "value": False}})
    evaluate("unclear", "OBSERVE", cup, "没看清", start=KITCHEN, outcome="NEEDS_INPUT")
    evaluate("shortage", "OBSERVE", obs("餐桌上有没有杯子？", "BOOLEAN"), "只看清左半桌",
             start=DINING, expected={"answer_status": "INSUFFICIENT_COVERAGE",
                                     "answer": {"type": "BOOLEAN", "value": None}})
    text = obs("通知卡上写着什么文字？", "TEXT")
    evaluate("empty_text", "OBSERVE", text, "无字", start=KITCHEN,
             expected={"answer_status": "ANSWERED", "answer": {"type": "TEXT", "value": ""}})
    evaluate("missing", "OBSERVE", text, "没找到通知卡", start=KITCHEN,
             expected={"answer_status": "REFERENT_NOT_FOUND", "answer": {"type": "TEXT", "value": None}})
    evaluate("empty_list", "OBSERVE", obs("餐桌上有哪些种类的物品？", "LIST"), "",
             start=DINING, fields={"value": []}, expected={"answer": {"type": "LIST", "item_type": "TEXT", "value": []}})
    record = obs("红衣孩子现在在做什么？", "RECORD")
    evaluate("record", "OBSERVE", record, "", start=DINING,
             fields={"value": {"target_ref": "红衣孩子", "description": "画画"}},
             expected={"answer": {"type": "RECORD", "value": {"target_ref": "红衣孩子", "description": "画画"}}})
    checked.extend(balcony_observation_reports())
    checked.extend(personal_follow_reports())
    print(json.dumps({"passed": len(checked), "cases": checked}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
