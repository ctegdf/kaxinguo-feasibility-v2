"""Offline extension of the frozen Chinese ASK wording check, using public evidence only."""
import re

UNRECOGNIZED = "SEMANTIC_REVIEW_REQUIRED: ASK_QUESTION"
HUMAN = r"人|孩子|儿童|成人|访客|男孩|女孩|男性|女性"
CLOTHING = re.compile(rf"(?:身穿|穿着|穿)?([红蓝白黑黄绿紫橙灰])色?(?:上衣|衣服|衣)(?:的?({HUMAN}))?")
QUESTION = re.compile(
    r"(?:请(?:问|明确|确认|选择))?(?:要|应当|应该|需要)?"
    r"(跟随|跟着|跟|告诉|通知|转告)(?:的是|的|是)?([^，。？?、；;]{1,16})还是([^，。？?、；;]{1,16})[？?]?"
)
FOLLOW = re.compile(r"(?:请)?(?:跟随|跟着|跟)[他她](?:(?:[一二两三四五六七八九十百零半\d]+)(?:秒钟?|分钟|小时))?[。！]?")
CANDIDATE_DECLARATIONS = (
    re.compile(r"(?:当前(?:任务|视野)中)?(?:有|存在)(.+?)[、和与](.+?)两(?:位|个|名)候选(?:对象|人)"
               r"(?:[，,](?:没有唯一代词指向|指代不明|尚未确定指代))?[。]?"),
    re.compile(r"(?:跟随)?候选(?:对象|人)(?:是|为)(.+?)[、和与](.+?)[。]?"),
)
NOTIFY = re.compile(rf"(?:请)?(?:告诉|通知|转告)(.{{1,15}}?)(?:里面|里|内)?的(?:那|这)(?:个|位|名)({HUMAN})[^，,。；;！？?！]+[。！]?")


def garment_description(text):
    """Keep the referent class. An explicit public shorthand such as 蓝衣 denotes 蓝衣人."""
    if isinstance(text, str) and (match := CLOTHING.fullmatch(text)):
        return match[1], match[2] or "人"
    return None


def grounded_target_choice(decision, state, shared):
    """Only admit an unresolved, explicit choice between two recorded people."""
    if decision.get("reply_spec") != {"kind": "TARGET_REF"}:
        return False
    match = QUESTION.fullmatch(re.sub(r"\s+", "", decision["question"]))
    if not match:
        return False
    options = {garment_description(match[2]), garment_description(match[3])}
    if (None in options or len(options) != 2
            or any(not re.search(rf"(?:{HUMAN})$", choice) for choice in (match[2], match[3]))):
        return False
    goal, events = state["current_goal"], state["events"]
    if match[1] in {"跟", "跟随", "跟着"}:
        if (not FOLLOW.fullmatch(goal["initial_request"]) or events or len(goal["constraints"]) != 1
                or state["task_context"]["resolved_entities"]["follow_target_ref"] is not None):
            return False
        for declaration in CANDIDATE_DECLARATIONS:
            if declared := declaration.fullmatch(goal["constraints"][0]):
                return options == {garment_description(text) for text in declared.groups()}
        return False

    goal_match = NOTIFY.fullmatch(goal["initial_request"])
    if (not goal_match or not events or goal["constraints"]
            or any(e["decision"].get("reply_spec", {}).get("kind") == "TARGET_REF" for e in events)):
        return False
    # Presence evidence is used only on the very next step, in its recorded room.
    event = events[-1]
    data = event["result"].get("data", {})
    room = state["robot_state"]["current_location_id"]
    if (event["decision"].get("skill") != "OBSERVE" or event["result"]["status"] != "SUCCESS"
            or data.get("location_id") != room or data.get("answer_status") not in {"ANSWERED", "AMBIGUOUS_REFERENT"}):
        return False
    scope = data.get("scope", {})
    if (event["decision"].get("args", {}).get("scope") != scope
            or shared["Observation_Capabilities"].get(scope.get("view_id"), {}).get("location_id") != room):
        return False
    locations = shared["Semantic_Map"]["locations"]
    named_rooms = {loc["location_id"] for loc in locations if goal_match[1] in {loc["name"], *loc["aliases"]}}
    if named_rooms != {room} or any(ref_type != goal_match[2] for _, ref_type in options):
        return False
    bindings = [binding for binding in data.get("bindings", []) if binding.get("ref") == goal_match[2]]
    if len(bindings) != 1:
        return False
    binding = bindings[0]
    people = binding.get("matches", [])
    return (binding.get("origin") == "EXPLICIT"
            and (binding.get("binding"), binding.get("match_status")) in {("SET", "RESOLVED"), ("UNIQUE", "AMBIGUOUS")}
            and len(people) == 2 and {garment_description(person) for person in people} == options)


def check_question(decision, public_state, shared):
    """Use the extra rule only after the frozen checker defers an unrecognized question."""
    from unified_ask import check_question as frozen_check

    try:
        return frozen_check(decision, public_state["events"], shared)
    except ValueError as error:
        if str(error) != UNRECOGNIZED:
            raise
        try:
            recognized = grounded_target_choice(decision, public_state, shared)
        except (KeyError, TypeError, AttributeError):
            recognized = False
        if not recognized:
            raise
        return None
