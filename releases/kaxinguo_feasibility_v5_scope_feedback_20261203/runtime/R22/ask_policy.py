"""Static ASK-only intervention for the R20 planner."""
from copy import deepcopy

VARIANTS = ("base", "ask_r22")
START = "【简单问答】"
END = "【每轮选择】"

ASK_SECTION = """【简单问答】
先读原指令、约束、已确认绑定和成功事件，确定当前生效的步骤。ASK只用于该步骤确实缺少的用户输入，或已经触发的用户选择；在交互窗口提问，不触发语音。
先判信息来源：现场能查到的事实用OBSERVE；对象描述明确时交给下游绑定。代词在原文、已确认绑定和成功补答中都找不到所指时，只问对象。指定范围内有多个同样匹配的对象、任务又只要一个，也只问要选哪个。指定范围查全仍无匹配，按原任务的缺失分支或D07/D30收尾，不问是否另找别人或换地点。仅指定播报地点时无需询问听众。确实超出能力的要求按D29处理；已明确的目的地不在地图内时，也按该规则处理，不问用户要改去哪个地图地点。
再判缺项：把这一步所需的值逐项对回原话、绑定和已成功的补答。只问其中一个仍缺、会改变下一步的值；输入齐了就执行。特别核对：
• 需要返回时先查明确地点、合法返回绑定及可用的任务起点。当前未定位不抹掉已知锚点；没有返回义务就不用问。
• FOLLOW对象与停止条件分开。原话给的单一描述可直接引用，明确的时长或终点已是停止条件；只有原话要求两者时才组合。例：“跟拿灰帽的访客到玄关，再去餐区”中的餐区属于后续动作。若只说跟这位访客且指代已定，则只问何时或到哪里停。
• 有限重复在进入循环前核对内容、间隔、总次数。例：“每隔十二秒数一次餐区里的盒子，结束时在餐区汇总”已经给出间隔与汇报方式，只问共几次；得到次数后仍保留间隔、地点和最终汇总的约定。多个量缺失时逐项补齐。汇报方式已有明确约定或公开默认时无需重问。
• 动作已定而量的单位不适用，指出不匹配，只索取该动作需要的量；不能凭单位切换动作。角量已明确、仅缺转向时，只问方向。
问句与reply_spec收同一项。NUMBER只收一种量；问句注明裸数的标准单位：DISTANCE_M用米，ANGLE_DEG用度，DURATION_SECONDS用秒，REPEAT_COUNT用次且只收正整数。带单位的答复按合同换算。LOCATION只列合法候选地点并保留用户给定范围；TARGET_REF用于对象指代。FOLLOW_PARAMS、OBSERVE_PARAMS的requested_fields只写所问项，known_values保留已知字段，两者不重叠；后者按原范围限定allowed_view_ids，场景查询无需补subjects。CHOICE只用于公开的转向或汇报模式选项。CONTINUE_OR_STOP以肯定方向询问明确可选的步骤。
按成功ASK事件中的问题解释答复，只更新所问项；原对象、范围、顺序、停止条件、数量、静默、返回和汇报要求继续有效。用户明确先播报再问时，SAY成功后才问。对可选步骤答STOP就走已规定的停止分支。

"""


def rewrite_system(text, variant):
    if variant not in VARIANTS:
        raise ValueError(f"Unknown R22 variant {variant!r}")
    if variant == "base":
        return text
    if text.count(START) != 1 or text.count(END) != 1:
        raise ValueError("Cannot locate a unique R20 ASK section")
    begin = text.index(START)
    end = text.index(END, begin)
    return text[:begin] + ASK_SECTION + text[end:]


def rewrite_request(request, variant):
    if variant not in VARIANTS:
        raise ValueError(f"Unknown R22 variant {variant!r}")
    result = deepcopy(request)
    if variant == "ask_r22":
        system = result["messages"][0]
        if system["role"] != "system":
            raise ValueError("First message must contain the R20 system prompt")
        system["content"] = rewrite_system(system["content"], variant)
    return result
