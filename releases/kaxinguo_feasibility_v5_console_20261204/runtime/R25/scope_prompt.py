"""Render the R25 single-step policy for execution-owned observation coverage."""
from copy import deepcopy
import json
import re

from full_experiment import SAMPLING
from prompt_r25 import apply
from unified_runtime import make_request
from unified_schema import FEEDBACK_VERSION, VERSION, feedback_context, scope_context


def build(base, state, model, variant):
    feedback = state["protocol_version"] == FEEDBACK_VERSION
    shared = (feedback_context if feedback else scope_context)(base.builder.shared)
    request = {**make_request(state, shared, base.models[model]["model"]), **deepcopy(SAMPLING)}
    request["messages"][0]["content"] = base.builder.system
    if variant == "delivery_r25":
        request = apply(request, state)
    system, _separator, _old_context = request["messages"][0]["content"].partition("\nShared_Context=")
    system = system.replace(VERSION, shared["protocol_version"])
    system = system.replace("Observation_Capabilities、Default_Policies、Default_Observation_Views",
                            "Observation_Query_Contract、Default_Policies")
    system = system.replace("args={scope,query,可选subjects}", "args={query,可选subjects}")
    system = system.replace("。默认视角由Default_Observation_Views和Observation_Scope_Aliases公开指定。", "。")
    system = system.replace(
        "OBSERVE用于取得一个当前视角内的可见事实，不负责移动、等待、播报或整个任务规划。",
        "OBSERVE用于取得当前位置的可见事实。用户明确指定其他房间时，先MOVE_TO并等待成功。")
    system = system.replace(
        "args包含scope={view_id,可选region_ref}、query={question,answer_type}，以及可选subjects数组。",
        "args包含query={question,answer_type}，以及可选subjects数组。")
    system = re.sub(r"(?m)^view_id 选当前地点可用的视角。.*$", "", system)
    system = system.replace("观察能力以当前公开profile及视角为准。", "观察能力以公开的查询合同为准。")
    system = system.replace("一个OBSERVE使用一个当前视角，回答一个局部语义问题", "一个OBSERVE回答一个局部语义问题")
    system = system.replace(
        "如果当前位置不能使用所需视角，先移动到该视角所属地点。区域限定不能扩大可见范围，室内视角不自动等于室外视角。",
        "执行器用当前位置及公开能力选择采样。“这里”和明确命名的整个房间都是完整范围。"
        "用户指定餐桌左侧、餐区全区或厨房操作台时，在question中写明，无需重问。地点澄清用LOCATION，观察内容澄清用OBSERVE_PARAMS。")
    system = system.replace(
        "以下一例只列OBSERVE.args中的query和subjects。scope按实际地点、视角和用户范围另填。",
        "以下为完整的OBSERVE.args示例。")
    system = system.replace("bindings、scope和采样时刻", "bindings、实际coverage和采样时刻")
    system = system.replace(
        "ANSWERED才有可按类型解释的value。",
        "ANSWERED才有可按类型解释的value。INSUFFICIENT_COVERAGE表示没有获得所问范围的事实，不能用于否定或空结果分支。")
    old_subject_rule = "场景问题可使用空subjects；关系问题可以涉及多个对象。"
    new_subject_rule = (
        "天气、亮度、积水等场景状态查询必须省略subjects或传空数组。"
        "不得把“雨”“天气”“亮度”“积水”等状态词填入subjects。"
        "subjects只标记查询中的具体人物或物品；关系问题可以涉及多个对象。"
        "例如“这里有没有下雨？”直接调用BOOLEAN类型的OBSERVE，subjects省略。"
        "问题已明确时直接调用OBSERVE，不得因subjects为空而ASK。")
    if old_subject_rule not in system:
        raise ValueError("OBSERVE_SUBJECT_RULE_ANCHOR_NOT_FOUND")
    system = system.replace(old_subject_rule, new_subject_rule, 1)
    system = system.replace('["scope","query","subjects"]', '["query","subjects"]')
    system = system.replace(',"allowed_view_ids":[合法限定视角]', '')
    system = re.sub(r'"args":\{"scope":\{[^{}]*\},', '"args":{', system)
    system = re.sub(
        r'"data":\{"scope":\{"view_id":"([^"]+)","region_ref":"操作台上"\},',
        r'"data":{"coverage":{"view_id":"\1","region_ref":"TABLETOP","status":"COMPLETE"},', system)
    if feedback:
        system = system.replace("成功结果和ASK", "已确认的执行结果和ASK")
        system = system.replace("合法技能正常成功，不规划后台定时日程、联网、重试或执行失败恢复。",
                                "执行结果可能失败或只有部分效果。")
        system += (
            "\n【已确认的失败与部分效果】\n"
            "只有SUCCESS证明请求完成。FAILED/PARTIAL已结束当前调用，data包含失败原因、已确认部分效果"
            "（如实际等待秒数）和位置可信度。当前位置未知时以UNLOCALIZED处理，last_confirmed_location_id仅表示上次确认位置。"
            "到达失败后不能执行以到达为条件的播报。若用户指定去不了就在原地说，则按该分支和确认位置处理。"
            "未满要求的等待不能触发依赖足时的后续动作。能按原要求继续时选择合法下一步，"
            "否则在独立义务处理后FINISH blocked。未确认的调用由程序保留，不会在未确认时开启下一轮。\n"
        )

    visible = deepcopy(shared)
    for field in ("Observation_Capabilities", "Default_Observation_Views", "Observation_Scope_Aliases"):
        visible.pop(field, None)
    for location in visible["Semantic_Map"]["locations"]:
        location.pop("views", None)
    visible["Semantic_Map"].get("constraints", {}).pop("photo_actions_use_view_id", None)
    request["messages"][0]["content"] = system + "\nShared_Context=" + json.dumps(visible, ensure_ascii=False)
    return request
