"""Project an existing public return binding when it differs from the task start."""

VARIANTS = ("base", "anchor_r23")


def public_note(state, valid_locations):
    context = state["task_context"]
    target = context["resolved_entities"].get("return_location_id")
    if not isinstance(target, str) or target not in valid_locations or target == context["start_location_id"]:
        return ""
    return (
        "\n\n【当前任务的返回地点】公开状态 task_context.resolved_entities.return_location_id "
        f"已绑定为 {target}。当生效步骤需要解析返回地点时，可直接使用此绑定，无需为此询问任务起点。"
        "若原指令或已确认的补答为本步骤另定目的地，遵循该约定。"
        "是否需要返回及返回时机由当前分支决定。机器人当前位置仍取 robot_state.current_location_id。"
    )


def with_anchor_note(request, state, valid_locations):
    suffix = public_note(state, valid_locations)
    if not suffix:
        return request
    first, *rest = request["messages"]
    if first["role"] != "system":
        raise ValueError("R20 request has no leading system message")
    system = {**first, "content": first["content"] + suffix}
    return {**request, "messages": [system, *rest]}
