"""Remove the ASK choice only when an entire public first instruction has known executable parameters."""
import math
import re
from follow_slots import CLAUSE, HUMAN, POINTED, PRONOUN, active_slots
from terminal_count import map_names
from transport import require

# The native number converter supplies the units. Only unambiguous numeric spellings enter it.
CN_DIGIT = r"[零一二两三四五六七八九]"
CN_INTEGER = rf"(?:[一二两三四五六七八九]?十[一二三四五六七八九]?|{CN_DIGIT})"
NUMBER = rf"(?:[0-9]+(?:\.[0-9]+)?|{CN_INTEGER}(?:点{CN_DIGIT}+)?|半)"
ROTATION = re.compile(rf"(?:请)?(?:原地)?(?P<direction>(?:(?:向|往)?[左右]转|(?:逆|顺)时针(?:旋转|转动|转)))(?P<amount>{NUMBER})(?P<unit>圈|度|°)")
SEQUENCER = re.compile(r"[，,；;](?:然后|最后|接着|随后|再)")
# Quotes delimit a literal utterance. Anything outside this complete tail must stay free to ask.
LITERAL = r'(?:“[^“”]{1,120}”|「[^「」]{1,120}」|"[^"]{1,120}")'
TAIL = re.compile(rf"(?:(?P<move>回到|回|去|前往)(?P<room>[\w]+?)(?:说{LITERAL})?|说{LITERAL})")
KNOWN_BINDING = re.compile(rf"(?:{HUMAN}|{POINTED}|当前发出指令的用户|用户本人|妈妈|爸爸)")
CN_DURATION = re.compile(rf"(?:走|持续|满)?{NUMBER}(?:秒钟|分钟|小时|秒|分)(?:(?:即|就|后)?(?:停止|停下|停|结束|为止))?")


def ready_action(state, shared):
    goal = state["current_goal"]
    if (state["context_revision"] != 1 or state["events"] or state["runtime"]["state"] != "DECIDING"
            or state["runtime"]["active_call_id"] is not None or state["robot_state"]["motion_status"] != "stopped"
            or goal.get("constraints") or goal.get("completion_description")):
        return None
    text = goal["initial_request"].strip().rstrip("。！!").strip()
    rotation = ROTATION.fullmatch(text)
    if rotation:
        from unified_legacy import module
        amount = module("protocol")._number(rotation["amount"])
        if amount is None:
            return None
        degrees = amount * (360 if rotation["unit"] == "圈" else 1)
        if not math.isfinite(degrees) or degrees <= 0:
            return None
        cw = "右" in rotation["direction"] or rotation["direction"].startswith("顺")
        return {"skill":"MOVE_RELATIVE", "args":{"motion":"ROTATE_CW" if cw else "ROTATE_CCW","angle_deg":degrees}}

    split = SEQUENCER.search(text)
    clause = text[:split.start()] if split else text
    match = CLAUSE.fullmatch(clause)
    if match is None:
        return None
    bound = state["task_context"]["resolved_entities"]
    if split:
        tail = TAIL.fullmatch(text[split.end():])
        if tail is None:
            return None
        if tail["room"]:
            room = map_names(shared).get(tail["room"])
            if room is None or (tail["move"].startswith("回") and bound.get("return_location_id") not in (None, room)):
                return None
    target = match["target"]
    binding = bound.get("follow_target_ref")
    if re.fullmatch(POINTED, target) and binding != target:
        return None
    if re.fullmatch(PRONOUN, target) and (not binding or not KNOWN_BINDING.fullmatch(binding)):
        return None
    slots = active_slots(state, shared)
    if not slots:
        return None
    stop = slots["stop_value"]
    if stop["kind"] == "DURATION":
        if not CN_DURATION.fullmatch(match["stop"]) or not math.isfinite(stop["duration_seconds"]):
            return None
    elif stop["kind"] == "REACH_LOCATION":
        word = re.fullmatch(r"(?:抵达|到达|到)(.+?)(?:(?:即|就|后)?(?:停止|停下|停|结束|为止))?", match["stop"])
        if word is None or map_names(shared).get(word[1]) != stop["location_id"]:
            return None
    else:
        return None
    return {"skill":"FOLLOW", "args":{"target_ref":slots["target_value"],"stop_condition":stop}}


def is_ask(branch):
    return branch["properties"].get("decision",{}).get("const") == "ASK"


def with_ask_gate(request, proof):
    if proof is None:
        return request
    structured = request["structured_outputs"]
    schema = structured["json"]
    choices = schema["anyOf"]
    require(sum(map(is_ask,choices)) == 1, "Expected a single ASK decision")
    narrowed = {**schema, "anyOf":[b for b in choices if not is_ask(b)]}
    return {**request, "structured_outputs":{**structured,"json":narrowed}}
