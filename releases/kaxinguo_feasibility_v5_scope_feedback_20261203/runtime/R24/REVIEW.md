# R24 原始回传与公开轨迹复核

本地完成推理后即可 collect 并回传。盲审可以在接收端完成。复核固定的是本次候选在一次双模型闭环中的整题表现。逐题检查原指令、生效分支、绑定与补答、实际接受的动作、反馈和结束回合。

## 判定与证据

queue.csv 每行是一个尚缺判断的完整证据哈希。按哈希查看 packets/ 下的公开轨迹、shared_contract.json 和 frozen_assessment_guidance.txt。填写另一份 CSV，保留原队列。完全相同且既有任务结论、首错回合和类别一致的公开轨迹已自动复用；冲突进入盲审。汇总或标记版本的文件应在整题判定后打开。

沿用冻结评分。GOAL_COMPLETED 需证明实际完成生效义务并成功 FINISH.completed；CORRECT_BLOCKED 需说明无法完成的必要部分、已完成的独立收尾，并取得 FINISH.blocked 成功回执。需要播报时引用实际位置与成功 SAY。MODEL_ERROR 和 ENVIRONMENT_OR_PARSER 各自注明最早可定位的失误、错误家族、当步提案及其反馈。无法以公开证据裁定的歧义记 SEMANTIC_REVIEW。后两种非通过也保留在分母。

填写 task_obligations、evidence_turns、classification、reason、reviewer，回合从 1 开始，用英文逗号分隔，引用实际动作和反馈。正确类要引用终局；模型或环境错误另填 first_error_turn（数字或 UNLOCATED）、error_family。家族沿用 ASK、OBSERVE_QUERY、OBSERVE_SCOPE、SAY_DELIVERY、FACT_SOURCE、BRANCH、REPEAT_OR_WAIT、FOLLOW_OR_MOTION、BLOCK_OR_FINISH、PROTOCOL、PARSER_OR_WORLD、OTHER。process_status 可取 CLEAN、RECOVERED、VIOLATION、UNDETERMINED、UNREVIEWED，存在有证据的偏差时按情况给出 process_error_turns、process_reason。完成 CSV 后用 report 或 collect 命令传入 --reviews 路径。

## 读数

按模型分别阅读 analysis/cohorts.csv 的 ALL、开发／回归／历史留出、S/A/B 及 historically_repaired 行。每条整题只计一次。原模型错由 R20 独审归类，原未通过还包括当时的环境问题和语义未定。全量分母依次为 Qwen3.6 的 106、93 和 Qwen3.5 的 117、99（原未通过、原模型错）。

- gross_repair_rate_on_fixed_r20_nonpasses 的分子为 R20 未通过、同期 base 仍未通过、候选通过的场景数。另列同期 base 自行转正及同期反向回退。SEMANTIC_REVIEW 属于未确认通过；逐题分类保留在 paired_cases.csv。
- gross_repair_rate_on_fixed_r20_model_errors 使用原模型错作分母，在该子集上采用相同的同期对照。direct_model_repair_rate_on_fixed_r20_model_errors 进一步要求同期 base 明确为 MODEL_ERROR。
- fresh_gain / fresh_loss / fresh_net_rate 为同期全部配对的转正、回退、净变化占全部配对的比例。r20_pass_fresh_candidate_nonpass 是历史原通过题中本轮候选未通过数，其中同期 base 也通过而候选未通过的情况单列。
- historically_repaired 只看 R21–R23 已有至少一版转正的开发场景，分母 11/13。每个模型每个版本／场景只有一次闭环。只改善首错、最后仍失败的轨迹保留为非通过；比较新旧首错时必须回查实际回合。
- 推理或盲审尚未完成时，汇总暂缺正式比例。分项计数显示已核实的当前进度。解析器或能力边界归因需基于回执和合同，跨场景迁移与重复推理应另报。
