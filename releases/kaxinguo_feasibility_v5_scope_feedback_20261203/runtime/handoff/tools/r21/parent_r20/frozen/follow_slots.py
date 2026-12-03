"""Derive literal argument provenance for one simple, unconditional public FOLLOW clause."""
from copy import deepcopy
import re

from transport import require

# The recognizer is deliberately partial. A nonmatch leaves the entire native schema available.
COLORS = "红橙黄绿青蓝紫白黑灰棕粉"
COLOR = f"[{COLORS}](?:色)?"
HUMAN = rf"(?:穿(?:着)?{COLOR}(?:(?:衣服|衣|外套|上衣)(?:的)?|的)|{COLOR}(?:衣服的|衣))(?:人|孩子|老人)"
POINTED = r"(?:这|那)(?:只(?:小)?(?:猫|狗)|(?:台|个)(?:移动)?机器人|(?:位|个)(?:老人|孩子|成人|人))"
PRONOUN = r"(?:我|他|她|它)"
TARGET = rf"(?P<target>{HUMAN}|{POINTED}|{PRONOUN})"
NUMBER = r"(?:[0-9]+(?:\.[0-9]+)?|[零一二两三四五六七八九十百半点]+)"
DURATION = rf"(?:走|持续|满)?{NUMBER}(?:秒钟|分钟|小时|秒|分)"
REACH = r"(?:抵达|到达|到)(?:[\u4e00-\u9fffA-Za-z0-9_]+?)"
ATOM = rf"(?:{DURATION}|{REACH})"
STOP = rf"(?:{ATOM}(?:(?:或者|或){ATOM})?(?:任一先到|任一先满足|以先到者为准)?(?:即|就|后)?(?:停止|停下|停|结束|为止)?)"
CLAUSE = re.compile(rf"(?:请)?(?:跟着|跟随){TARGET}(?:[，,、]?)(?P<stop>{STOP})")
QUOTE = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|‘[^’]*’|"[^"]*"|\'[^\']*\'')
QUOTES = set('“”「」『』‘’"\'')
CONDITIONAL = re.compile(r"如果|假如|若|除非|当.+时|只有|有请|就请|不要|别跟|不用跟|不跟|无需|取消|改为|改成|不对|不是|哦不|先别|不能|至少|至多|超过|不超过|大约|大概|三选|任选|改跟|换成|实际上|条件改|最多|最少")
FOLLOW_WORD = re.compile(r"跟着|跟随")
BEFORE = re.compile(r"(?:请)?(?:(?:先)?(?:前进|后退|左转|右转)(?:[0-9.零一二两三四五六七八九十百半点]+)(?:厘米|毫米|米|度|圈)[，,](?:然后|再)?|先)?")
AFTER = re.compile(r"(?:[，,；;](?:然后|最后|随后|接着|再|因).+)?[。！？.!]?")

def follow_clause(state, shared):
    goal = state["current_goal"]
    if goal.get("constraints") or goal.get("completion_description"):
        return None
    request = goal["initial_request"]
    # A placeholder stays in the clause to prevent matching across quoted material.
    masked = QUOTE.sub("□", request)
    if any(c in QUOTES for c in masked) or CONDITIONAL.search(masked):
        return None
    verbs = list(FOLLOW_WORD.finditer(masked))
    if len(verbs) != 1:
        return None
    start = verbs[0].start()
    if not BEFORE.fullmatch(masked[:start]):
        return None
    # Retain the quoted span as evidence while stripping optional reference qualifiers.
    tail = re.sub(r"^(跟随|跟着)(?:明确|指定)的", r"\1", masked[start:], count=1)
    boundary = re.search(r"[，,；;](?=(?:然后|最后|随后|接着|再|因))", tail)
    clause = (tail[:boundary.start()] if boundary else tail).rstrip("。.!！？")
    if boundary:
        suffix = tail[boundary.start():]
        if not AFTER.fullmatch(suffix) or re.search(r"只跟|改跟|换|实际|停止条件|才停|跟到|跟满|纠正", suffix):
            return None
    match = CLAUSE.fullmatch(clause)
    if match is None:
        return None
    target = match["target"]
    binding = state["task_context"]["resolved_entities"].get("follow_target_ref")
    if re.fullmatch(PRONOUN, target):
        if not binding:
            return None
        target_value, target_source = binding, "public_binding"
    else:
        if binding is not None and binding != target:
            return None
        target_value, target_source = target, "original_instruction"
    # Parse only the captured stop expression, never the following clause or feedback text.
    stop_text = match["stop"]
    normalized = re.sub(r"(?:任一先到|任一先满足|以先到者为准)?(?:即|就|后)?(?:停止|停下|停|结束|为止)?$", "", stop_text)
    normalized = re.sub(r"(?:走|满|持续)(?=[0-9零一二两三四五六七八九十百半点])", "", normalized)
    normalized = normalized.replace("秒钟", "秒")
    from unified_legacy import module
    protocol = module("protocol")
    try:
        stop = protocol._stop_condition(normalized, shared)
    except protocol.OutOfScopeInput:
        return None
    return {"target_quote":match["target"], "target_value":target_value, "target_source":target_source,
            "stop_quote":stop_text, "stop_value":stop, "stop_source":"original_instruction"}

def active_slots(state, shared):
    # A completed follow, waiting, clarification, or observation can change the referent or phase.
    for event in state["events"]:
        dec = event["decision"]
        if dec.get("decision") != "CALL" or dec.get("skill") != "MOVE_RELATIVE" or event["result"]["status"] != "SUCCESS":
            return None
    return follow_clause(state, shared)

def guarded_schema(base, slots):
    """Restrict FOLLOW only. All other CALL, ASK, and FINISH branches remain available."""
    if slots is None:
        return base
    result = deepcopy(base)
    matches = [b for b in result["anyOf"] if b["properties"].get("skill", {}).get("const") == "FOLLOW"]
    require(len(matches) == 1, "Expected a single native FOLLOW branch")
    args = matches[0]["properties"]["args"]["properties"]
    require(args["stop_condition"] == {"$ref":"#/$defs/stop_condition"}, "FOLLOW contract changed")
    def fields(value):
        return {"type":"object", "properties":{k:{"const":v} for k,v in value.items()},
                "required":list(value), "additionalProperties":False}

    stop = slots["stop_value"]
    if stop["kind"] == "ANY_OF":
        parts = [fields(c) for c in stop["conditions"]]
        # Use the native two-item mixed-kind check to enforce one of each.
        # items.anyOf leaves the native ordering and trigger-index semantics intact.
        condition = {"type":"object","properties":{
            "kind":{"const":"ANY_OF"},
            "conditions":{"type":"array","items":{"anyOf":parts},"minItems":2,"maxItems":2}},
            "required":["kind","conditions"],"additionalProperties":False}
    else:
        condition = fields(stop)
    args["stop_condition"] = condition
    return result

def public_note(slots):
    target = slots["target_value"]
    source = "原话中的单个对象" if slots["target_source"] == "original_instruction" else "本任务公开绑定的对象"
    return ("\n\n【当前指令中的跟随参数】" + source + "是“" + target + "”，停止要求来自原话“" +
            slots["stop_quote"] + "”。这两项已有来源。依据原任务顺序和已完成事件决定当前动作。")

def with_slots(base, slots):
    if slots is None:
        return base
    first = {**base["messages"][0], "content":base["messages"][0]["content"] + public_note(slots)}
    return {**base, "messages":[first, *base["messages"][1:]],
            "structured_outputs":{"json":guarded_schema(base["structured_outputs"]["json"],slots)}}
