# 流程、版本与本地 agent

每轮输入包含原指令、约束、任务起点、已确认绑定、当前位置及成功事件。规划器生成单步 JSON。CALL 调用 MOVE_TO、MOVE_RELATIVE、FOLLOW、OBSERVE、WAIT 或 SAY。ASK 在交互窗口取得用户提供的缺项或选择。下游执行后返回真实反馈，下一轮依此决策。FINISH 以 completed 或 blocked 结束，评测端随后检查整条轨迹。当前场景使用模拟语义世界。

**当前基线。** 用 tools/r21/planner_r21.py 的 Planner.build(..., variant="base") 构造请求。base 取自 tools/r21/parent_r20 的 R20 规划器。R20 已带有依公开状态构造输出约束的逻辑，不能只取出一份 system 文本当作完整基线。可阅读 parent_r20/full_experiment.py 和其 frozen/ 下的 ask_gate.py、region_schema.py 及跟随相关代码。planner_r21.py 的默认变体为 combined，要复现基线请显式选 base。

**R21 修改位置。** tools/r21/prompt_changes.py 只替换两段静态系统文本。ASK 区分能力外要求、缺输入、待观察事实、输入齐备，要求问句与 reply_spec 相符，补答时保留已知条件。delivery 先判静默、条件观察、延迟交付、立即交付，再确定地点和成功 SAY。四版实际文字与补丁位于 tools/r21/prompts/。registration.json 固定题目、分层和分组，review_policy.md 记录评分规则。planning 入口和评测入口分开，project/ 中含供执行器及复核程序使用的私有数据。

**执行配置。** 两个本地模型 ID 为 qwen3.6-35b-a3b 与 qwen3.5-35b-a3b，均为 35B-A3B FP8。原服务端口依次为 8003、8002，具体模型路径与地址见 tools/r21/parent_r20/model_config.json。历史运行固定 temperature=0、top_p=1、top_k=-1、min_p=0、repetition_penalty=1、presence/frequency penalty=0、max_tokens=2048、thinking=false，每个场景最多 40 次决策。新推理须在有相应模型服务的环境执行。包内提供冻结代码、评测所需工程文件与实测回执。回放无需模型权重或 GPU。

**协作约定。** 新会话负责诊断、准备下一轮改动与执行包。本地 agent 调用真实模型并回传原始请求、响应、执行反馈、注册表及运行记录。回传后，以公开轨迹检查模型错、环境错和语义未定，给出同题改善及回退。原生评分另列。用户希望保留原分母，每个版本分别报告开发集和全量，以及相应的 S/A/B。回归集和留出集都在 R20 已审阅过。

**证据定位示例。** 想知道“通知牌到底错在哪里”，先按模型及题号查 evidence/R21_AUDIT/notification_text_cases.csv，取该行 evidence_sha256，再读 packets/ 对应 JSON 的 original_instruction、初始 events 与 turns。想看 ASK 单独是否有效，读 ablation_summary.csv，再用 paired_cases.csv 选择同一模型的 base → ask，对修复题与回退题分别检查。原包中的未复核报告保留作溯源，最终分数以两个 AUDIT 目录为准。
