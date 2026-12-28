"""Route a delivery reminder for a single unconditional room-wide headcount requested at the end."""
from functools import lru_cache
import math
import re

from delivery import answered_event

CURRENT = ("这里", "此处", "现场", "当前视野", "视野", "眼前", "当前房间", "这个房间")
NUMBER = r"(?:[零一二两三四五六七八九十半点]+|[0-9]+(?:\.[0-9]+)?)"
DIRECTION = {"左转": "ROTATE_CCW", "右转": "ROTATE_CW", "向左转": "ROTATE_CCW", "向右转": "ROTATE_CW",
             "前进": "FORWARD", "后退": "BACKWARD", "向前走": "FORWARD", "向后走": "BACKWARD"}
COUNT = r"(?:人数|有(?:几|多少)(?:个|位|名)?人|(?:几|多少)(?:个|位|名)?人|一共有(?:几|多少)(?:个|位|名)?人)"
LOOK = r"(?:数一数|数数|清点|查一查|查看|查询|查查|查|看一下|看一看|看看|看|统计)"
SEQUENCE = re.compile(r"\s*(?:[，,、]\s*(?:然后|接着|随后|再|最后)?|然后|接着|随后|再|最后)\s*")


def map_names(shared):
    known = {}
    ambiguous = {v["alias"] for v in shared["Semantic_Map"]["ambiguous_aliases"]}
    for loc in shared["Semantic_Map"]["locations"]:
        for word in (loc["location_id"], loc["name"], *loc["aliases"]):
            if word in known and known[word] != loc["location_id"]:
                ambiguous.add(word)
            known[word] = loc["location_id"]
    return {word: ident for word, ident in known.items() if word not in ambiguous}


@lru_cache(maxsize=8)
def grammar(names):
    room = "(?:" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + ")"
    local = "(?:" + "|".join(CURRENT) + ")"
    scope = rf"(?:{room}|{local})"
    target = rf"(?:(?P<place>{scope})(?:里|内|中)?(?:面)?(?:的)?)?(?:现在|目前)?{COUNT}"
    query = re.compile(target)
    final = re.compile(rf"(?:(?:去|到|在)(?P<dest>{scope})(?:里|内)?)?(?:{LOOK}(?:一下)?)?{target}")
    duration = r"(?:等|等待)"
    motion = "(?P<direction>" + "|".join(DIRECTION) + ")"
    person = r"(?:(?:穿)?(?:红|蓝|灰|黑|黄|白|绿|紫)(?:色)?(?:衣服|衣)?的?)?(?:人|孩子|妈妈|爸爸|老人|同伴)"
    follow = rf"(?:跟着|跟随)(?P<person>{person})"
    prep = re.compile(rf"(?:(?:去|到|前往)(?P<move>{room})|(?:在(?P<at>{room})(?:里|内)?)?(?:{duration}|{motion}|{follow})(?P<amount>{NUMBER})(?P<unit>分钟|秒钟|秒|厘米|米|度))")
    return final, query, prep


def plain(text):
    # Only trim normal sentence endings. Internal quotes, punctuation and unparsed clauses remain visible.
    return text.strip().rstrip("。？?！!").strip()


def prep_action(match):
    # Use the frozen runtime's numeric vocabulary; the same conversion is used for public follow slots.
    from unified_legacy import module
    number = module("protocol")._number(match["amount"])
    if number is None or not math.isfinite(number) or number <= 0:
        return None
    unit = match["unit"]
    if match["direction"]:
        motion = DIRECTION[match["direction"]]
        if motion.startswith("ROTATE") and unit == "度":
            return "MOVE_RELATIVE", {"motion": motion, "angle_deg": number}
        if motion in {"FORWARD", "BACKWARD"} and unit in ("米", "厘米"):
            return "MOVE_RELATIVE", {"motion": motion, "distance_m": number / (100 if unit == "厘米" else 1)}
        return None
    if unit not in ("秒", "秒钟", "分钟"):
        return None
    seconds = number * (60 if unit == "分钟" else 1)
    if match["person"]:
        return "FOLLOW", {"target_ref": match["person"], "stop_condition": {"kind": "DURATION", "duration_seconds": seconds}}
    return "WAIT", {"duration_seconds": seconds}


def requested_here(state, location, names, final, prep):
    goal = state["current_goal"]
    if goal.get("constraints") or goal.get("completion_description"):
        return False
    text = re.sub(r"^(?:请(?:帮我)?|帮我)?(?:先)?", "", plain(goal["initial_request"]), count=1)
    clauses = SEQUENCE.split(text)
    last = final.fullmatch(clauses[-1])
    if last is None:
        return False
    events = iter(state["events"][:-1])
    position = state["task_context"]["start_location_id"]

    def consume(skill, args):
        nonlocal position
        entry = next(events, None)
        if (entry is None or entry["decision"].get("skill") != skill or entry["decision"].get("args") != args
                or entry["result"]["status"] != "SUCCESS"):
            return False
        position = entry["result"]["robot_state"]["current_location_id"]
        return True

    def at_room(room):
        return position == room or (consume("MOVE_TO", {"location_id": room}) and position == room)

    for clause in clauses[:-1]:
        match = prep.fullmatch(clause)
        if match is None:
            return False
        room = match["move"] or match["at"]
        if room and not at_room(names[room]):
            return False
        if not match["move"]:
            action = prep_action(match)
            if action is None or not consume(*action):
                return False
    named = {names[n] for n in (last["dest"], last["place"]) if n in names}
    if named and (named != {location} or not at_room(location)):
        return False
    return position == location and next(events, None) is None


def terminal_count_event(state, shared):
    event_id = answered_event(state)
    if event_id is None:
        return None
    history = state["events"]
    event = history[-1]
    args, data = event["decision"]["args"], event["result"]["data"]
    answer = data.get("answer") or {}
    value = answer.get("value")
    if (args["query"]["answer_type"] != "NUMBER" or answer.get("type") != "NUMBER"
            or not (type(value) is int or type(value) is float and value.is_integer()) or value < 0):
        return None
    location = data.get("location_id")
    default_view = shared["Default_Observation_Views"].get(location)
    if (default_view is None or location != state["robot_state"]["current_location_id"]
            or args["scope"] != {"view_id": default_view} or data.get("scope") != args["scope"]
            or data.get("query") != args["query"] or data.get("subjects", []) != args.get("subjects", [])):
        return None
    names = map_names(shared)
    final, query, prep = grammar(tuple(names))
    if not requested_here(state, location, names, final, prep):
        return None
    observed = query.fullmatch(plain(args["query"]["question"]))
    if observed is None or observed["place"] in names and names[observed["place"]] != location:
        return None
    # The original public observation compiler distinguishes a count from a comparison or filtered projection.
    from unified_observe import check_request
    try:
        parsed = check_request(args, shared, location)
    except (ValueError, RuntimeError):
        return None
    bindings = parsed["bindings"]
    if (parsed["operation"] != "count" or parsed["region"] or parsed["negated"] or len(bindings) != 1
            or bindings[0]["binding"] != "SET"):
        return None
    aliases = shared["Observation_Target_Binding"]["reference_aliases"]
    everyone = aliases["人"]
    refs = [bindings[0]["ref"], bindings[0].get("question_ref", bindings[0]["ref"])]
    if any(aliases.get(ref, ref) != everyone for ref in refs):
        return None
    return event_id
