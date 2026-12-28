"""One public reminder after an actual answered observation. All decision branches remain available."""

NOTE = (
    "\n\n【本轮观察结果的用途】这次观察已得到答案。按用户原话判断它用在哪里："
    "明确要求这项静默，继续其余动作；只用来判断条件，执行实际生效的分支；"
    "用户要获知这个事实，包括多步任务末尾的查询，按约定地点和时机用 SAY 交付。"
    "先查实际事件中是否已经成功说过这项结果，保留其他地点、时刻和重复轮次尚待交付的事实。"
    "播报只依据匹配的成功观察，按原约定区分逐次和最后汇总；已到交付点可直接说。"
    "本项需要播报时，收到 SAY 成功反馈后才结束。"
)


def answered_event(state):
    events = state.get("events") or []
    if not events:
        return None
    event = events[-1]
    action, result = event["decision"], event["result"]
    if (action.get("decision") == "CALL" and action.get("skill") == "OBSERVE"
            and result.get("status") == "SUCCESS" and result.get("data", {}).get("answer_status") == "ANSWERED"):
        return event["event_id"]
    return None


def with_delivery_note(request, event_id):
    if event_id is None:
        return request
    message, user = request["messages"]
    if message["role"] != "system" or user["role"] != "user":
        raise ValueError("Unexpected planner message layout")
    return {**request, "messages": [{**message, "content":message["content"] + NOTE}, user]}
