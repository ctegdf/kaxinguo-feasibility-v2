# R25 八题整题盲审

只使用本目录的 queue.csv、packets/、shared_contract.json 和 frozen_assessment_guidance.txt。哈希对应一份完整公开轨迹。逐份填写新的 CSV，再打开带模型和版本的配对结果。整题需要的每次实际决定须结合初始 events、已接受的动作和相应反馈核对。程序会复用证据哈希相同且符合冻结条件的历史判定。

保留 queue.csv 的列名，填写 task_obligations、evidence_turns、classification、reason 和 reviewer。evidence_turns 从 1 起，用英文逗号分隔。GOAL_COMPLETED 要求所有生效义务均已履行，并有成功的 FINISH.completed。CORRECT_BLOCKED 要说明无法完成哪项、独立收尾是否完成，并引用成功的 FINISH.blocked。需要播报的任务须引用正确地点及成功的 SAY。

MODEL_ERROR 和 ENVIRONMENT_OR_PARSER 另填 first_error_turn 与 error_family。回合填最早可确认的数字，无法定位可填 UNLOCATED。说明该步提案、动作反馈和归因。错误家族可用 ASK、OBSERVE_QUERY、OBSERVE_SCOPE、SAY_DELIVERY、FACT_SOURCE、BRANCH、REPEAT_OR_WAIT、FOLLOW_OR_MOTION、BLOCK_OR_FINISH、PROTOCOL、PARSER_OR_WORLD、OTHER。语义证据不足时用 SEMANTIC_REVIEW；该题保留在分母。过程标签可用 CLEAN、RECOVERED、VIOLATION、UNDETERMINED、UNREVIEWED。完成后用根目录 run_r25.py 的 review 或 finish 指令导入该 CSV。

历史勘误已保留在 R24 的精确轨迹裁决中。Qwen3.5 基线 A08-01 的既有成功观察已在初始事件中证明书房有两人。该轨迹正确通知开饭并结束，勘误后归为 GOAL_COMPLETED；该题在此次八题清单以外。本轮若需更正人工裁决，重新提交含同一证据哈希的新判定，之前的版本将保存在 review_history/。
