"""Build a simulator receipt from an operator's report and explicit form values."""

from copy import deepcopy
import json
import re


ANSWERS = {
    "ANSWERED": "得到答案",
    "INSUFFICIENT_COVERAGE": "覆盖不足",
    "REFERENT_NOT_FOUND": "未找到对象",
    "AMBIGUOUS_REFERENT": "多个可能对象",
    "NO_APPLICABLE_SUBJECTS": "没有适用对象",
}
REGIONS = {
    "TABLETOP_LEFT": "桌面左侧", "TABLETOP_RIGHT": "桌面右侧",
    "TABLETOP": "桌面", "WORK_AREA": "厨房操作区", "FLOOR": "地面",
    "WALL": "墙面", "PEOPLE": "人物区域", "OUTDOOR": "室外",
}
PLACEHOLDERS = {
    "MOVE_TO": "例如：到了厨房",
    "MOVE_RELATIVE": "例如：转完了",
    "FOLLOW": "例如：跟了 12 秒，停在客厅",
    "WAIT": "例如：等完了",
    "SAY": "例如：已播报",
    "OBSERVE": "例如：有、看见三个人、只看清左半桌",
}


def field(name, label, kind="text", choices=None, required=False):
    entry = {"name": name, "label": label, "type": kind, "required": required}
    if choices is not None:
        entry["options"] = [{"value": value, "label": title} for value, title in choices.items()]
    return entry


class ManualReceiptError(ValueError):
    def __init__(self, message, *fields):
        super().__init__(message)
        self.fields = list(fields)


def locations(shared):
    return {"UNLOCALIZED": "未知", **{
        loc["location_id"]: loc["name"] for loc in shared["Semantic_Map"]["locations"]}}


def stop_conditions(args):
    stop = args["stop_condition"]
    return stop.get("conditions", [stop])


def report_form(context, shared):
    decision = context["_pending_decision"]
    skill, args = decision["skill"], decision["args"]
    fields = [field("status", "执行情况", "select", {
        "SUCCESS": "成功", "FAILED": "确认失败", "PARTIAL": "部分完成"}),
        field("reason", "失败或中断原因")]
    if skill in {"MOVE_TO", "MOVE_RELATIVE", "FOLLOW"}:
        fields += [field("location", "实际位置", "select", locations(shared))]
    if skill in {"WAIT", "FOLLOW"}:
        fields += [field("elapsed_seconds", "实际已执行秒数", "number")]
    if skill == "FOLLOW":
        fields += [field("completion_reason", "实际停止原因", "select", {
            "REACHED_LOCATION": "到达指定地点", "DURATION_ELAPSED": "已到指定时长"})]
    if skill == "MOVE_RELATIVE":
        amount = "distance_m" if "distance_m" in args else "angle_deg"
        fields += [field(amount, "已移动距离（米）" if amount == "distance_m" else "已旋转角度（度）", "number")]
    if skill == "SAY":
        fields += [field("spoken_text", "确认已播报的文字")]
    if skill == "OBSERVE":
        typ = args["query"]["answer_type"]
        answer = (field("value", "答案", "select", {"true": "有 / 是", "false": "无 / 否"})
                  if typ == "BOOLEAN" else field("value", "答案", {
                      "TEXT": "textarea", "NUMBER": "number", "LIST": "json", "RECORD": "json"}[typ]))
        fields += [field("answer_status", "观察结果", "select", ANSWERS), answer,
                   field("coverage_region", "实际看清的区域", "select", {"unknown": "无法确认", **REGIONS})]
        if typ == "LIST":
            fields += [field("item_type", "列表元素类型", "select", {
                "TEXT": "文字", "NUMBER": "数字", "BOOLEAN": "布尔值", "RECORD": "结构化记录"})]
    return {"placeholder": PLACEHOLDERS[skill], "fields": fields}


def field_report_form(context, shared):
    """Describe the required fields for each explicitly selected result."""
    decision = context["_pending_decision"]
    skill, args = decision["skill"], decision["args"]
    by_name = {item["name"]: item for item in report_form(context, shared)["fields"]}
    result = []

    def add(name, *, statuses=(), when=None, required=True, **metadata):
        conditions = {**({"status": list(statuses)} if statuses else {}), **(when or {})}
        result.append({**by_name[name], "required": required, "when": conditions, **metadata})

    success = ("SUCCESS",)
    partial = ("PARTIAL",)
    failure = ("FAILED", "PARTIAL")
    if skill == "OBSERVE":
        add("status", options=[option for option in by_name["status"]["options"] if option["value"] != "PARTIAL"])
    else:
        add("status")
    add("reason", statuses=failure)
    if skill in {"MOVE_TO", "FOLLOW"} or (skill == "MOVE_RELATIVE" and "distance_m" in args):
        add("location", statuses=(*success, *failure))
    elif skill == "MOVE_RELATIVE":
        add("location", statuses=failure)
    if skill == "FOLLOW":
        allowed_reasons = {{"REACH_LOCATION": "REACHED_LOCATION", "DURATION": "DURATION_ELAPSED"}[stop["kind"]]
                           for stop in stop_conditions(args)}
        options = [option for option in by_name["completion_reason"]["options"]
                   if option["value"] in allowed_reasons]
        add("completion_reason", statuses=success, options=options)
        add("elapsed_seconds", statuses=success, when={"completion_reason": ["DURATION_ELAPSED"]})
        add("elapsed_seconds", statuses=partial, required=False)
    elif skill == "WAIT":
        add("elapsed_seconds", statuses=(*success, *partial))
    elif skill == "MOVE_RELATIVE":
        amount = "distance_m" if "distance_m" in args else "angle_deg"
        add(amount, statuses=success)
        add(amount, statuses=partial, required=False)
    elif skill == "SAY":
        add("spoken_text", statuses=(*success, *partial))
    elif skill == "OBSERVE":
        add("answer_status", statuses=success)
        add("coverage_region", statuses=success, when={"answer_status": ["INSUFFICIENT_COVERAGE"]})
        add("coverage_region", statuses=success,
            when={"answer_status": [status for status in ANSWERS if status != "INSUFFICIENT_COVERAGE"]},
            options=[{"value": "complete", "label": "已覆盖问题要求的范围"}])
        answered = {"answer_status": ["ANSWERED"]}
        add("value", statuses=success, when=answered, allow_empty=args["query"]["answer_type"] == "TEXT")
        if "item_type" in by_name:
            add("item_type", statuses=success, when=answered)
    return {"fields": result}


def build_field_receipt(context, fields, shared, *, operator_coverage=False):
    visible = {item["name"]: item for item in field_report_form(context, shared)["fields"]
               if all(fields.get(name) in choices for name, choices in item["when"].items())}
    unexpected = set(fields) - set(visible)
    if unexpected:
        raise ManualReceiptError("含有与当前回报选项不符的字段：" + "、".join(sorted(unexpected)))
    missing = [item for name, item in visible.items() if item["required"] and
               (name not in fields or fields[name] is None or
                (isinstance(fields[name], str) and not fields[name].strip() and not item.get("allow_empty")))]
    if missing:
        raise ManualReceiptError("请填写：" + "、".join(item["label"] for item in missing), *missing)
    for name, value in fields.items():
        item = visible[name]
        kind = item["type"]
        if item.get("options"):
            valid = any(type(value) is type(option["value"]) and value == option["value"]
                        for option in item["options"])
            if name == "value" and type(value) is bool:
                valid = any(str(value).lower() == option["value"] for option in item["options"])
        elif kind == "number":
            valid = type(value) in (int, float)
        elif kind == "json":
            answer_type = context["_pending_decision"]["args"]["query"]["answer_type"]
            valid = isinstance(value, list if answer_type == "LIST" else dict)
        else:
            valid = isinstance(value, str)
        if not valid:
            raise ManualReceiptError(item["label"] + "格式无效。", item)
    return build_receipt(context, None, fields, shared, operator_coverage=operator_coverage)


def parse_location(text, shared):
    if re.search(r"位置未知|位置不明|不知道在哪|未定位", text):
        return "UNLOCALIZED"
    statements = re.findall(r"(?:仍在|还在|停在|位于|留在|已到|到了|到达)([^，。；,;]+)", text)
    if statements:
        text = statements[-1]
    hits = {}
    for loc in shared["Semantic_Map"]["locations"]:
        for name in [loc["name"], *loc.get("aliases", [])]:
            if name in text:
                hits[name] = loc["location_id"]
    if hits:
        longest = max(map(len, hits))
        matched = {loc for name, loc in hits.items() if len(name) == longest}
        if len(matched) == 1:
            return matched.pop()
    return None


def numeric(value, label):
    from unified_observe import _integer

    if type(value) in (int, float):
        return value
    if not isinstance(value, str):
        raise ManualReceiptError(label + "应为数字")
    value = value.strip()
    if re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)", value):
        return float(value) if "." in value else int(value)
    match = re.fullmatch(r"(?:看见|看到|数到|一共|有|跟了|等了|等待了)?\s*([零〇一二两三四五六七八九十百千0-9]+(?:\.\d+)?)(?:\s*(?:秒钟?|人|个人|个|本|只|位|米|度|件))?", value)
    if match:
        token = match[1]
        if "." in token:
            return float(token)
        number = 0 if token in {"零", "〇"} else _integer(token)
        if type(number) is int:
            return number
    raise ManualReceiptError(label + "应为明确的数字")


def elapsed_from_text(text):
    found = re.search(r"([零〇一二两三四五六七八九十百千0-9]+(?:\.\d+)?)\s*秒", text)
    return numeric(found[1], "实际秒数") if found else None


def _boolean(value):
    if type(value) is bool:
        return value
    if not isinstance(value, str):
        raise ManualReceiptError("答案应为有或无")
    text = value.strip().strip("。！!.")
    if re.fullmatch(r"(?:没有看见|没有看到|没有|没看见|没看到|无|否|不是|不在|false)(?:杯子|盘子|书|人)?", text, re.I):
        return False
    if re.fullmatch(r"(?:有|看见|看到|是|在|true)(?:杯子|盘子|书|人)?", text, re.I):
        return True
    raise ManualReceiptError("请明确回答有或无，或选择相应的无答案原因")


def _observation(args, context, text, fields, shared, required, *, operator_coverage):
    from unified_observe import _required_coverage, _summary, _typed, check_proposal
    from unified_runtime import elapsed_seconds

    location = context["robot_state"]["current_location_id"]
    events = context["events"]
    query = args["query"]
    coverage = check_proposal(args, shared, location, events, operator_coverage=operator_coverage)
    requested, _, ir = _required_coverage(args, shared, location, events, operator_coverage=operator_coverage)
    status = fields.get("answer_status")
    if not status:
        if re.search(r"只看清|覆盖不足|只看了|仅看清", text):
            status = "INSUFFICIENT_COVERAGE"
        elif re.fullmatch(r"(?:没看清|看不清|不知道|不确定)[。！!.]?", text):
            required("“没看清”需要补充实际范围或选择具体原因。", "answer_status", "coverage_region")
        elif re.search(r"找不到对象|未找到对象|没找到对象|没找到牌子|没找到通知卡", text):
            status = "REFERENT_NOT_FOUND"
        elif re.search(r"指代不明|有多个候选|无法区分", text):
            status = "AMBIGUOUS_REFERENT"
        elif "没有适用对象" in text:
            status = "NO_APPLICABLE_SUBJECTS"
        else:
            status = "ANSWERED"
    if status not in ANSWERS:
        required("请选择合法的观察结果。", "answer_status")
    if coverage["status"] == "INSUFFICIENT" and status != "INSUFFICIENT_COVERAGE":
        if not operator_coverage:
            required("当前能力不能覆盖问句范围，请报告覆盖不足。", "answer_status", "coverage_region")
        coverage = {"status": "COMPLETE", "view_id": None, "region_ref": requested}
    if status == "INSUFFICIENT_COVERAGE":
        region = fields.get("coverage_region")
        if not region:
            if "左" in text and re.search(r"半桌|桌|台面", text):
                region = "TABLETOP_LEFT"
            elif "右" in text and re.search(r"半桌|桌|台面", text):
                region = "TABLETOP_RIGHT"
        if coverage["status"] == "COMPLETE" or region:
            unknown = not region or region == "unknown"
            view = coverage["view_id"]
            if operator_coverage and coverage["status"] == "INSUFFICIENT" and region != coverage["region_ref"]:
                view = None
            coverage = {"status": "INSUFFICIENT",
                        "view_id": None if unknown else view,
                        "region_ref": None if unknown else region}
        value = None
    elif status != "ANSWERED":
        value = None
    else:
        value = fields.get("value", text)
        typ = query["answer_type"]
        if typ == "TEXT" and re.fullmatch(r"没有字|无字|空白|空正文|没有文字", text) and "value" not in fields:
            value = ""
        if value == "" and "value" not in fields and not text:
            required("请回报观察到的值，空正文可在字段里提交。", "value")
        try:
            if typ == "BOOLEAN":
                value = _boolean(value)
            elif typ == "NUMBER":
                value = numeric(value, "答案")
            elif typ in {"LIST", "RECORD"} and isinstance(value, str):
                value = [] if typ == "LIST" and value.strip() in {"空列表", "没有项目"} else json.loads(value)
            answer = _typed(ir, value, status)
        except (TypeError, ValueError) as error:
            required(str(error) if isinstance(error, ManualReceiptError) else "答案格式与所需类型不符。", "value")
    answer = _typed(ir, value, status)
    if query["answer_type"] == "LIST" and fields.get("item_type"):
        answer["item_type"] = fields["item_type"]
    elif query["answer_type"] == "LIST" and value:
        answer["item_type"] = {str: "TEXT", int: "NUMBER", float: "NUMBER", bool: "BOOLEAN",
                               dict: "RECORD"}.get(type(value[0]), answer["item_type"])
    return {"coverage": coverage, "query": query, "subjects": args.get("subjects", []),
            "answer_status": status, "answer": answer, "bindings": [], "location_id": location,
            "sampled_at_seconds": elapsed_seconds(events),
            "summary": "实际观察范围不足，无法回答本次问题。" if status == "INSUFFICIENT_COVERAGE"
            else _summary(ir, value, status)}


def build_receipt(context, text, fields, shared, *, operator_coverage=False):
    from unified_runtime import last_confirmed_location

    if not isinstance(fields, (dict, type(None))) or not isinstance(text, (str, type(None))):
        raise ManualReceiptError("回报原文应为文字，补填字段应为对象。")
    fields = fields or {}
    text = (text or "").strip()
    form = {entry["name"]: entry for entry in report_form(context, shared)["fields"]}
    if set(fields) - set(form):
        raise ManualReceiptError("含有本次技能不接收的补填字段。")

    def required(message, *names):
        raise ManualReceiptError(message, *({**form[name], "required": True} for name in names))

    pending = context["_pending_decision"]
    skill, args = pending["skill"], pending["args"]
    robot = deepcopy(context["robot_state"])
    location = robot["current_location_id"]
    status = fields.get("status") or "SUCCESS"
    if not fields.get("status") and re.search(r"失败|中断|未能到达|没有到|没到|未到|到不了", text):
        status = "PARTIAL" if "中断" in text and elapsed_from_text(text) else "FAILED"
    if status not in {"SUCCESS", "FAILED", "PARTIAL"}:
        required("请选择合法的执行情况。", "status")
    actual = fields.get("location")
    if not actual and (status == "SUCCESS" or re.search(r"仍在|还在|停在|位于|留在|位置未知|位置不明", text)):
        actual = parse_location(text, shared)
    if actual and actual not in locations(shared):
        required("实际位置须选择地图地点或未知。", "location")
    elapsed = fields.get("elapsed_seconds")
    if skill in {"WAIT", "FOLLOW"}:
        try:
            elapsed = numeric(elapsed, "实际已执行秒数") if elapsed not in (None, "") else elapsed_from_text(text)
        except ManualReceiptError as exc:
            required(str(exc), "elapsed_seconds")
    if status != "SUCCESS":
        reason = fields.get("reason") or text
        if not reason:
            required("请填写失败或中断原因。", "reason")
        if skill in {"MOVE_TO", "MOVE_RELATIVE", "FOLLOW"} and not actual:
            required("请确认实际位置，无法定位时选择未知。", "location")
        final_location = actual or location
        effects = {}
        if status == "PARTIAL":
            if elapsed is not None:
                effects["elapsed_seconds"] = elapsed
            for name in ("distance_m", "angle_deg", "spoken_text"):
                if fields.get(name) not in (None, ""):
                    try:
                        effects[name] = fields[name] if name == "spoken_text" else numeric(fields[name], form[name]["label"])
                    except ManualReceiptError as exc:
                        required(str(exc), name)
        robot["current_location_id"] = final_location
        known = final_location != "UNLOCALIZED"
        data = {"reason": reason, "effects": effects, "location_status": "CONFIRMED" if known else "UNKNOWN",
                "last_confirmed_location_id": final_location if known else last_confirmed_location(
                    context["robot_state"], context["events"], context["task_context"]["start_location_id"])}
    elif skill == "OBSERVE":
        data = _observation(args, context, text, fields, shared, required, operator_coverage=operator_coverage)
    elif skill == "MOVE_TO":
        if actual in {None, "UNLOCALIZED"}:
            required("请回报实际到达地点。如果执行已确认失败，请选择失败并填写原因。", "location")
        robot["current_location_id"] = actual
        data = {"arrived_location_id": actual}
    elif skill == "WAIT":
        if elapsed is None and re.search(r"等完|等待完成|等够|等待结束", text):
            elapsed = args["duration_seconds"]
        if elapsed is None:
            required("请回报等待完成，或填写实际等待秒数。", "elapsed_seconds")
        data = {"elapsed_seconds": elapsed, "completion_reason": "DURATION_ELAPSED"}
    elif skill == "SAY":
        spoken = fields.get("spoken_text")
        if spoken is None and (text == args["text"] or re.search(r"已播报|说完了|已经说了|播报完成|已说", text)):
            spoken = args["text"]
        if spoken is None:
            required("请确认已播报，或填写实际播报文字。", "spoken_text")
        data = {"spoken_text": spoken}
    elif skill == "MOVE_RELATIVE":
        amount = "distance_m" if "distance_m" in args else "angle_deg"
        value = fields.get(amount)
        unit = "米" if amount == "distance_m" else "度"
        explicit = re.search(r"([零〇一二两三四五六七八九十百千0-9]+(?:\.\d+)?|半)\s*" + unit, text)
        if value in (None, "") and explicit:
            value = 0.5 if explicit[1] == "半" else explicit[1]
        if value in (None, "") and not re.search(r"完了|完成|到了", text):
            required("请确认动作完成或填写实际动作量。", amount)
        try:
            value = args[amount] if value in (None, "") else numeric(value, form[amount]["label"])
        except ManualReceiptError as exc:
            required(str(exc), amount)
        if amount == "distance_m":
            if not actual:
                required("请回报平移后的实际位置。", "location")
            robot["current_location_id"] = actual
        data = {"motion": args["motion"], amount: value, "completion_reason": "MOTION_COMPLETED"}
    else:
        conditions = stop_conditions(args)
        reason = fields.get("completion_reason")
        if not reason:
            reached = any(stop["kind"] == "REACH_LOCATION" and stop["location_id"] == actual for stop in conditions)
            reason = "REACHED_LOCATION" if reached and elapsed is None else "DURATION_ELAPSED" if elapsed is not None and not reached else None
        if reason not in {"REACHED_LOCATION", "DURATION_ELAPSED"}:
            required("请填写实际触发的跟随停止原因。", "completion_reason")
        kind = "REACH_LOCATION" if reason == "REACHED_LOCATION" else "DURATION"
        index = next((i for i, stop in enumerate(conditions) if stop["kind"] == kind), None)
        if index is None:
            required("停止原因与本次跟随条件不符。", "completion_reason")
        if not actual:
            required("请填写跟随结束时的位置，可选择未知。", "location")
        if kind == "DURATION" and elapsed is None:
            required("请填入实际跟随秒数。", "elapsed_seconds")
        robot["current_location_id"] = actual
        data = {"followed_target_ref": args["target_ref"], "completion_reason": reason,
                "triggered_condition_index": index,
                **({"arrived_location_id": actual} if kind == "REACH_LOCATION" else {"elapsed_seconds": elapsed})}
    return {"task_id": context["task_id"], "call_id": context["runtime"]["active_call_id"],
            "result": {"status": status, "data": data, "robot_state": robot}}
