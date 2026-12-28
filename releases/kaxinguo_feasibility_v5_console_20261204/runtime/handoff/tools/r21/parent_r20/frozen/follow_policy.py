"""One public clarification rule for FOLLOW. It changes only the system text."""
from transport import require

ASK_ANCHOR = "缺少完成任务所必需的参数时输出ASK，包含question和reply_spec。ASK是共同窗口控制操作，不是物理技能，不自动触发语音。"
FOLLOW_RULE = (
    "跟随时分别核对对象和停止条件。原指令已给出可直接引用的单个目标描述，即使"
    "resolved_entities.follow_target_ref为空，也用该描述调用FOLLOW，交给下游绑定。"
    "指代依赖上下文时，结合已有绑定和已成功的澄清事件；仍指不出对象，或已有证据显示多个候选同样匹配，才问对象。"
    "仅缺停止条件就只问停止条件。补答只更新所问项，保留已知对象、原有停止条件和后续动作。"
)

def with_follow_rule(system):
    require(system.count(ASK_ANCHOR) == 1 and FOLLOW_RULE not in system, "Unexpected ASK section")
    return system.replace(ASK_ANCHOR, ASK_ANCHOR + "\n" + FOLLOW_RULE, 1)
