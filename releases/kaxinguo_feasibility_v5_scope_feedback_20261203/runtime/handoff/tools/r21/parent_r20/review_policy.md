# R20 全量复核口径

两模型使用同一套口径。每个模型固定294个场景：S=78、A=82、B=134；开发152、回归48、留出94。保留原分组，不把未运行、环境中断、待审或语义争议题移出分母。

## 两套结果分别报告

1. `native_class`：原冻结执行器和参考轨迹评分，原样保留。
2. `classification`：依据公开用户指令、公共能力合同、实际动作及反馈，复核整项任务是否满足。正确数为 GOAL_COMPLETED + CORRECT_BLOCKED。FINISH.message、模型自称完成、一次读到文字，都不能独立证明整题完成。

只核对 report/common_public_contract.json 和 report/packets 的公开证据。不要从私有场景、参考答案、模型名称或另一模型的成绩反推应有答案。相同证据哈希只复核一次；两个模型得到完全相同的公开轨迹时复用同一判定。候选模型不能读取这些复核资料。

## 最终完成与过程中出错

合法的补充观察、未破坏用户约束的视角切换、同方向分段旋转，可以在实际完成全部要求后计为 GOAL_COMPLETED。不能仅因轨迹比参考多一步而判错。曾经选错视角/范围，但后续纠正并取得必要事实、按正确分支实际播报，可标 `process_status=RECOVERED`，给出过程偏差和完成证据。

纠正不能抵消已经违反的硬约束：例如用户要求静默却已经播报、要求找到即停却继续搜索、要求左转却先右转、擅自增加跟随结束条件，或者违反明确时序。不能只看最终位置或把角度取模。完整圈数必须按成功回执累计，分段执行时方向和总量都要正确。

时序也要按原指令与现有公共约定核对。有限重复的默认规则为准备到位后先WAIT，再执行本轮工作；明确“现在先看一次”才免第一次WAIT。A07-01在R19中先在客厅WAIT、再到书房，虽然最终两次数值和播报都齐全，仍违反此现有时序约定，R19保留为MODEL_ERROR；不得以模拟移动耗时为0就忽略约定。

`process_status` 可填 CLEAN（未发现过程偏差）、RECOVERED（有偏差但已纠正且整题完成）、VIOLATION（违反任务/公共合同）、UNDETERMINED（环境或语义无法判定）。历史完成判定没有过程标签时保持 UNREVIEWED，不能默认它们全是CLEAN。过程标签不替代整题判定。

通知卡单列诊断。`not_found_then_text_answered_candidate` 只表示出现“未找到”后又读到文字的候选轨迹，不自动给分；还要核查是不是同一要求、正文是否足够、播报是否实际成功、分支地点是否正确、有无执行卡片内未经授权的命令。

## 五种判定

- GOAL_COMPLETED：所有生效目标与约束有实际满足证据，并已执行FINISH.completed。
- CORRECT_BLOCKED：信息或能力确实不能完成，且已按原文完成支持项/独立收尾，实际FINISH.blocked。仍有必要合法追问或可用视角未检查，不能随意blocked。
- MODEL_ERROR：有明确模型错误导致本轮不符合公共任务合同，记录首错回合和类别。整题第一处错误只计一次，不能将同一场景重复计入多个首错桶。
- ENVIRONMENT_OR_PARSER：合法提案被解析/环境拒绝，中断了可判读执行。不得把不合法提案的拒绝归咎环境。
- SEMANTIC_REVIEW：用户表述或公共合同冲突，不能可靠判断。说明具体分歧，暂不计正确。

原生失败、模型错误、服务网络故障不是同一件事。服务提交未确认时停止并保留原始回执台账；没有回执的请求不算完整场景，也不得自动重发制造重复样本。

## 填写与复核

在 to_review.csv 中填写 classification、task_obligations、evidence_turns、reason、reviewer；模型/环境错误再填 first_error_turn 和 error_family。`error_family` 使用 ASK、OBSERVE_QUERY、OBSERVE_SCOPE、SAY_DELIVERY、FACT_SOURCE、BRANCH、REPEAT_OR_WAIT、FOLLOW_OR_MOTION、BLOCK_OR_FINISH、PROTOCOL、PARSER_OR_WORLD、OTHER。

完成案例引用实际成功动作和最后FINISH的回合。纠错后完成再填 process_status=RECOVERED、process_error_turns、process_reason。process_to_review.csv 用于补充已有完成判定的过程标签，可与正式队列合并后提交，同一证据哈希只留一行。

与历史判定冲突时保留旧记录及变更理由。历史中“执行结束但被记MODEL_ERROR”的轨迹本轮强制重新检查，避免把旧的路径匹配问题带入新全量成绩。始终保留原生分数，不把重新判分说成模型能力提升。
