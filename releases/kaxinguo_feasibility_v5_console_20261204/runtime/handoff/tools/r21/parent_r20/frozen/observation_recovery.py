"""Build an optional planner reminder exclusively from the public state and observation profile."""
from copy import deepcopy
import json

from transport import require

def missing_attribute(event, shared, earlier):
    from unified_observe import check_request, normalize
    decision = event["decision"]
    feedback = event["result"]
    data = feedback["data"]
    if (decision.get("skill") != "OBSERVE" or feedback["status"] != "SUCCESS"
            or data.get("answer_status") != "REFERENT_NOT_FOUND"):
        return None
    args = decision["args"]
    location = data["location_id"]
    ir = check_request(args, shared, location, earlier)
    if ir["operation"] != "project" or not ir.get("property") or ir.get("region"):
        return None
    bindings = sorted((normalize(b["ref"]), b["binding"]) for b in ir["bindings"])
    signature = (location, ir["property"], ir["answer_type"], tuple(bindings), ir["question"])
    return args, signature

def public_scope_is_limited(context, shared, location):
    goal = context["current_goal"]
    text = goal["initial_request"] + " " + json.dumps(
        [goal["constraints"], goal["completion_description"]], ensure_ascii=False)
    # Suppress on explicit scope and on named public regions even if the model omitted region_ref.
    if any(word in text for word in ("只在", "仅在", "不要换", "不要去别", "不去别", "仅限", "限于",
                                      "只查", "只看", "仅查", "仅看", "不要再找", "不用再找", "别换", "全景", "视角", "视野")):
        return True
    aliases = set(shared["Observation_Scope_Aliases"])
    for view, cap in shared["Observation_Capabilities"].items():
        if cap["location_id"] == location:
            aliases.add(view)
            for group in cap.get("regions", {}).values():
                aliases.update(group)
    return any(alias and alias in text for alias in aliases)

def recovery_details(context, shared):
    from unified_observe import UnifiedObserveError, check_request
    events = context["events"]
    if not events:
        return None
    latest = missing_attribute(events[-1], shared, events[:-1])
    if latest is None:
        return None
    args, signature = latest
    location = signature[0]
    if context["robot_state"]["current_location_id"] != location or public_scope_is_limited(context, shared, location):
        return None

    # Continuous observation attempts only. Movement, waiting or a new decision starts a new sequence.
    attempted = {args["scope"]["view_id"]}
    for idx in range(len(events) - 2, -1, -1):
        previous = missing_attribute(events[idx], shared, events[:idx])
        if previous is None or previous[1] != signature:
            break
        attempted.add(previous[0]["scope"]["view_id"])

    remaining = []
    for view, cap in sorted(shared["Observation_Capabilities"].items()):
        if cap["location_id"] != location or view in attempted:
            continue
        alternative = deepcopy(args)
        alternative["scope"]["view_id"] = view
        try:
            check_request(alternative, shared, location, events)
        except UnifiedObserveError:
            continue
        remaining.append(view)
    if not remaining:
        return None
    completed_waits = [e for e in events if e["decision"].get("skill") == "WAIT"
                       and e["result"]["status"] == "SUCCESS"]
    elapsed = completed_waits[-1]["result"]["data"].get("elapsed_seconds") if completed_waits else None
    return {"event_id": events[-1]["event_id"], "tried": sorted(attempted), "available": remaining,
            "last_completed_wait_seconds": elapsed}

def with_recovery_note(request, details):
    if details is None:
        return request
    require(len(request["messages"]) == 2 and request["messages"][0]["role"] == "system",
            "Unexpected planner message shape")
    elapsed = details["last_completed_wait_seconds"]
    prior_wait = f"最近一次等待已完成（{elapsed}秒）。" if type(elapsed) in (int, float) else ""
    reminder = (
        "\n\n【本轮观察反馈】上一条属性查询在其视角内未找到对象，尚未取得属性值。"
        + prior_wait + "同一地点可执行同一查询的其他未查视角有 " + "、".join(details["available"]) +
        "。若原任务允许覆盖该范围且仍需这个属性，保持已完成步骤、对象及所问属性，在未查视角继续。"
        "按原任务的范围、停止条件及交付要求决定下一步。"
    )
    messages = [dict(m) for m in request["messages"]]
    messages[0]["content"] += reminder
    return {**request, "messages": messages}
