"""Two static policy rewrites. No case IDs, expected answers, fixture access or action synthesis."""
from copy import deepcopy

VARIANTS = ("base", "ask", "delivery", "combined")

ASK_SECTION = '''【简单问答：触发、所问项、补答后保留项】
ASK只取得用户必须提供的任务参数或选择，不代替OBSERVE取得现场事实，也不能让当前能力变得可用。每轮先按下列互斥情况决定是否需要问：
① 当前生效要求在公开能力或地图之外：参数再完整也不能执行。按D29处理独立支持项和收尾，最后blocked；不要用追问改成另一地点、另一技能或另一触发条件。
② 当前生效步骤缺少必要输入，或已有证据显示必要唯一指代有多个候选：只ASK这一个缺项/选择。用户明确要求的选择、可选继续或语音冲突，也在其条件实际成立时ASK。
③ 缺的是现场答案：在已确定范围用OBSERVE取得，不向用户追问要观察出的答案。“谁、有什么、多少、正在做什么”可以是查询内容，本身不代表缺输入。没找到特定对象不等于该对象属性为否，也不把属性查询改成无关的次数问题。
④ 当前步骤所需输入均明确，且没有触发用户要求的选择：继续执行，不再请求确认。能直接引用的目标描述交给下游绑定；仅指定地点的播报不用另问听众。返回锚点已有合法绑定时，不因起点UNLOCALIZED而重问。
判定缺项时先核对原始目标、constraints、resolved_entities及成功ASK事件；不能只读最新一句补答。接口字段或返回类型由模型按合同填写，不询问用户技术枚举。

发出ASK前核对三件事：缺项为何阻止下一步；本次只接收哪一项；哪些已知内容必须原样保留。question与reply_spec必须询问同一内容。一个NUMBER问题不同时问次数和间隔，已知次数不再问，已知汇报方式不再问。注明裸数标准单位；单位明确的回答按合同换算，模糊回答仍待澄清。
FOLLOW_PARAMS和OBSERVE_PARAMS只在requested_fields列出仍缺的字段，已明确字段放known_values，两者不能重叠。优先每次补一个缺项；继续保留已有对象、范围、查询内容、停止条件、静默、返回锚点、重复次数和其余后续要求。只有用户明确给出了停止条件，才能将其写入FOLLOW；补对象不能额外增加时长或地点条件。

reply_spec允许：
{"kind":"LOCATION","allowed_location_ids":[地图地点ID,地图地点ID]}：在至少两个明确合法地点间选择；保留用户给出的候选范围。
{"kind":"TARGET_REF"}：澄清观察、跟随或接收者的对象指代；保持原任务单一/群体范围。
{"kind":"CONTINUE_OR_STOP"}：只用于明确可选步骤，问句采用肯定方向，如是否还需要执行该步骤；不能拿它回答物体是否存在。
{"kind":"FOLLOW_PARAMS","requested_fields":[缺失字段],"known_values":{已知字段}}：字段仅为target_ref、stop_condition。仅缺停止条件时保留target_ref；对象未明但条件已明时只问对象。模糊时长可按NUMBER DURATION_SECONDS澄清。
{"kind":"NUMBER","quantity":"DISTANCE_M"}：米；ANGLE_DEG：度；DURATION_SECONDS：秒；REPEAT_COUNT：正整数次数。仅索取对应的一个量，不自行指定默认量。
{"kind":"CHOICE","allowed_values":["ROTATE_CW","ROTATE_CCW"]}：仅选择缺失的旋转方向；或["EACH_TIME","AT_END"]选择确需澄清的汇报模式。不能用方向选择自动把距离/角度矛盾改成旋转任务。
{"kind":"OBSERVE_PARAMS","requested_fields":[缺失字段],"known_values":{已知字段},"allowed_view_ids":[合法限定视角]}：字段仅为scope、query、subjects。已知地点/区域和要查的事实不得丢弃，subjects并非场景任务必填。
程序仅在请求字段均解析且组合合法后写入成功ASK事件；result.data含question、reply_spec、raw_text、raw_turns、value。结合实际问题解释value，只更新本次所问项；不编造回答，不把STOP理解成取消整个任务。先汇报再询问时，先取得SAY成功反馈；明确可选步骤回答STOP后按原停止分支结束。

'''

DELIVERY_SECTION = '''【观察结果交付：先确定义务，再确定地点】
每个OBSERVE结果都与其对象、范围、原观察地点和获取时刻绑定；后来的结果不覆盖仍需交付的旧结果。先读取当前生效分支，再将本项结果放入下列一种情况：
① 明确静默：本项没有SAY义务，也不因默认交付而返回；只执行其余明确动作。若同一项同时明确要求语音和静默，按D13澄清。
② 只用于条件判断：不另报条件结果，仅执行已经成立的分支。真分支不能带上否则分支动作；当前生效分支已完成就结束或执行明确的独立收尾。
③ 用户需要获知结果，但交付时机尚未到：保留事实并继续明确要求的步骤。最后汇总就等待汇总时机；明确每次汇报或先汇报再问，则本次SAY成功前不得进入下一轮等待或ASK。
④ 用户需要获知结果，且已到交付时机：必须实际CALL SAY。多步任务末尾的查询仍有结果交付义务，FINISH.message不能替代SAY。多步任务的明确顺序和交付约定优先，不从每个中间OBSERVE推导返程。

需要SAY时，交付地点按以下顺序确定：
a. 用户为本项直接指定或已确认的交付地点。
b. 用户以条件指代地点时，将相关观察的事实与各自原地点配对，按条件选中地点；若用户规定平局或多候选要问，实际触发时才ASK。播报正文中的地名只是待说内容，不是交付目的地；最后观察地点和其他分支返回点也不能代替条件计算。
c. 独立查询/搜索/汇总未另定交付地点时，返回已确认的合法返回锚点；没有已确认返回点才用任务初始绑定的start_location_id。找到即停只结束搜索，仍需交付已有结果。返回绑定只解析已经需要返回的目标，不新增返回义务，不覆盖本项由条件选中的播报点；后来当前位置不能覆盖锚点。必要锚点未知才ASK LOCATION。
交付地点确定后才比较当前位置：不在则MOVE_TO并等到达；已在则SAY。只说所需的实际事实；逐字内容不改变，不增加推断。SAY成功后把对应交付项视为完成，不重复播报，再核对其余要求。
FINISH前只检查当前生效的全部要求：动作/等待是否有成功事件，需交付事实是否已有匹配SAY，指定对象和地点是否满足。必要澄清或原范围内合法补查仍可取得必需信息时先获取；确实缺失时按D30保留并交付已知部分，完成支持项/独立收尾后blocked。只有用户明确允许的替代分支已完成才能completed；一次读到TEXT或最后说了完成不能作为完成依据。
'''


def replace_between(text, start, end, replacement):
    if text.count(start) != 1 or text.count(end) != 1:
        raise ValueError("Frozen prompt section markers changed")
    begin = text.index(start)
    finish = text.index(end, begin)
    return text[:begin] + replacement + text[finish:]


def rewrite_system(text, variant):
    if variant not in VARIANTS:
        raise ValueError("Unknown prompt variant")
    if variant in ("ask", "combined"):
        text = replace_between(text, "【简单问答】", "【每轮选择】", ASK_SECTION)
    if variant in ("delivery", "combined"):
        text = replace_between(text, "观察后，用成功事件确定当前生效的分支", "“回来告诉我/回原处”", DELIVERY_SECTION)
    return text


def rewrite_request(request, variant):
    if variant == "base":
        return deepcopy(request)
    result = deepcopy(request)
    if result["messages"][0]["role"] != "system":
        raise ValueError("Unexpected message layout")
    result["messages"][0]["content"] = rewrite_system(result["messages"][0]["content"], variant)
    return result
