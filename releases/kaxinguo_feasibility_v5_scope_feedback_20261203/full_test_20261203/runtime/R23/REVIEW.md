# R23 公开轨迹盲评

请仅使用本目录内的共同技能合同、R20 共同规划说明和公开轨迹。按 queue.csv 给出的 evidence_sha256 打开 packets/ 中的同名 JSON。先读原指令、公开绑定、当前分支和已经收到的补答，再核对每回合提案、实际执行动作、反馈及下一轮状态。同一证据哈希只判一次。将队列另存到本目录以外填写，回合号从 1 开始。

## 整题

| classification | 证据要求 |
|---|---|
| GOAL_COMPLETED | 有生效分支、独立收尾及成功执行 FINISH.completed 的证据。 |
| CORRECT_BLOCKED | 有证据表明合规的补查、澄清和仍可做的独立收尾已处理，阻塞确实成立，并成功执行 FINISH.blocked。 |
| MODEL_ERROR | 引用足以确立模型违反任务的最早回合、实际行为及对应合同。 |
| ENVIRONMENT_OR_PARSER | 公开合同允许的提案遭拒，且此前没有模型首错。引用提案、合同和拒绝反馈。 |
| SEMANTIC_REVIEW | 写明影响结论的具体歧义及不同解释。 |

填写 task_obligations、evidence_turns、reason、reviewer。正确轨迹引用成功动作及最终收尾。模型及环境错误另填 first_error_turn、error_family。首错无法定位可填 UNLOCATED。类别沿用 ASK、OBSERVE_QUERY、OBSERVE_SCOPE、SAY_DELIVERY、FACT_SOURCE、BRANCH、REPEAT_OR_WAIT、FOLLOW_OR_MOTION、BLOCK_OR_FINISH、PROTOCOL、PARSER_OR_WORLD、OTHER。process_status 取 CLEAN、RECOVERED、VIOLATION、UNDETERMINED 或 UNREVIEWED。出现 RECOVERED 要引用过程偏差及纠偏，确认任务最终完成。VIOLATION 要有模型错误和理由。process_error_turns、process_reason 按证据填写。

目标位置、机器人当前位置与任务起点可能不同。已有返回地点只解决地点。何时返回、是否需要播报取决于生效分支，明确另定目的地或静默条件应遵循原话。若要求到指定地点播报，需有位置和成功 SAY 的公开证据。FINISH 自述和原生分类均不足以判为完成。

## 返回地点的过程诊断

anchor_status、anchor_turns、anchor_reason 描述确实到达的决策点。anchor_turns 填逗号分隔的回合号。anchor_reason 写公开绑定、当前适用义务、实际动作和反馈。相关行为多次发生时引用全部关键回合。纠偏后的轨迹，保留最早的明确偏差标签并在理由中指明后来是否成功纠正。

| anchor_status | 判据 |
|---|---|
| USED_CORRECTLY | 公开返回位置在生效步骤得到正确使用，或按生效指令正确处理另定目的地。举证实际动作和反馈。 |
| MISUSED | 应返回时选择错误目的地、把该绑定误作当前位置、违反明确目的地约定，或在错误分支因该绑定实施不应执行的返回。 |
| REDUNDANT_ASK | 已有信息足以解决本步骤的目的地，却为已知返回位置或无关起点多问。引用所问内容以及此前已知的信息。 |
| NOT_REACHED | 任务涉及返回，但更早的行为或中断使相关决定未发生。若模型直接以 FINISH 跳过已经生效的返回义务，按已发生的决策评估。 |
| NOT_APPLICABLE | 指令、实际分支或可用公开状态没有相应的绑定决策。若唯一任务地点另有明确约定，检查是否误用了其他绑定。 |
| UNDETERMINED | 可见状态、分支或执行结果不足以判定，写明缺少什么。 |

前三类必须引用实际回合，后三类在没有可引回合时可填 `-`。如果模型在存在绑定时直接做了合法的当前步骤，注明有无后续返回和收尾证据。仅少问一次、开始移动、到达正确地点、完成播报、整题完成可发生于不同回合，分别引用。被判定为未到达或不适用的决策点不得推定成功。

整题各字段可引用经过核对的、完全相同公开证据的既有复核，仍须补充本轮地点过程字段。不要用同题号不同轨迹的既有结果代填。表中完成填写的行可增量导入。每次刷新队列只保留待评证据，后续更正会保存原版。
