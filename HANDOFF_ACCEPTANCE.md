# OBSERVE / WAIT 交接任务验收清单

> 本文件记录 2026-10-26 的 dataset v5 历史交付。2026-10-27 测试设计修订 2 的当前目录、数量、评分和验证请以 [TESTSET_COMPLETION_ACCEPTANCE.md](TESTSET_COMPLETION_ACCEPTANCE.md) 为准；历史备份保留原产物。

依据：[KAXINGUO_SINGLE_TASK_OBSERVE_WAIT_HANDOFF.md](../一体式和交互式/KAXINGUO_SINGLE_TASK_OBSERVE_WAIT_HANDOFF.md)，2026-10-26，版本 1.0。

交付状态：本轮代码、公共合同、提示词、数据集、离线验证与 mock 请求链已完成。以下通过结果证明协议和人工场景可以运行，不是模型规划准确率或实机能力结论。工作分支为 `feature/single-task-observe-wait-v3`；改动保留为可审查工作区 diff。

## 备份、基线与版本

- [x] 修改前备份原两套提示词及接口配置，共 18 个文件；包含未提交 v2 工作的完整归档共 60 个文件。[备份清单](../备份/kaxinguo_before_observe_wait_20261026_165122/backup_manifest.json)记录路径及 SHA-256。
- [x] 归档 `v2_workspace.tar.gz` 的 SHA-256 为 `baed452eb9615c518b00edf4bdd19ee2f05403b30d10005bf4c620957f32ae52`；备份文件已核验。
- [x] 修改前基线：81 条 STEP/BT 场景、12 项单元测试通过；保留原 81 个场景的 ID 和指令，以及 FOLLOW、MOVE_RELATIVE 功能。
- [x] 原 v2 配置明确冻结，因此使用 `kaxinguo_feasibility_v3`、`home_branch_planning_dataset_v5`、`live_run_trajectory_v3`，不在冻结协议号下更换 OBSERVE 结构。原 v1 冻结清单保持不变。

## 按交接文档核对

| 需求章节 | 状态 | 交付及可核查证据 |
|---|---|---|
| §3 单任务默认规则 | 完成 | [shared_context.json](提示词与接口配置/shared_context.json)公开 D01–D24、视角能力和默认视角；场景记录 rule_ids。对象型通知先取证、无人默认 blocked、显式分支与独立收尾、静默、返回锚点、历史证据均有场景覆盖。 |
| §4 OBSERVE 三轴与结果 | 完成 | [protocol.py](运行代码与说明/protocol.py)、[Schema 生成器](运行代码与说明/generate_schemas.py)、[观察渲染](运行代码与说明/observation_render.py)实现 target/scope/query_type、selection 合法组合、RESOLVED/NOT_FOUND/AMBIGUOUS 和严格值类型。正常空结果与未知输入分开。 |
| §5 ASK 与 BT 引用 | 完成 | [adapters.py](运行代码与说明/adapters.py)实现 OBSERVE_PARAMS、DURATION_SECONDS、REPEAT_COUNT、受限汇报方式 CHOICE、多轮槽位与原始回复；未补齐不推进。BT 支持新字段引用与 resolution 分支，拒绝未来及跨分支引用。 |
| §6 WAIT 与串行重复 | 完成 | WAIT 使用现有 CALL 通道；ActiveWait 校验任务、调用、revision、时长和位置，ACK 不完成，成功只消费一次。合成 oracle 使用虚拟时间，有限重复遵守 AFTER_PREVIOUS_COMPLETION，WAIT 后当前查询重新观察。 |
| §7–8 提示词与接口迁移 | 完成 | [BT 提示词](提示词与接口配置/prompts/bt_system.txt)、[STEP 提示词](提示词与接口配置/prompts/step_system.txt)已整合规则；六份 Schema、请求及技能结果示例同步更新。[接口文档](运行代码与说明/STEP_EXECUTOR_INTERFACE.md)记录六技能、新合同和旧字段映射；无卡与空白卡分开。 |
| §9 场景配额与审计标签 | 完成 | [coverage_summary.json](数据集及参考计划/coverage_summary.json)：R48/S80/L80/A80 共 288 条主集；另列前轮 EXTENSION33。每桶数量、家族、规则、架构及 split 由独立审计测试检查。 |
| §10 E01–E14 蓝图 | 完成 | [blueprint_map.json](数据集及参考计划/blueprint_map.json)将全部 14 项映射到可执行场景；涵盖活动歧义后重查、物品类别去重、等待前后比较、有限重复、已绑定与未绑定卧室等。 |
| §11 隐藏信息边界 | 完成 | [observation_fixtures.py](运行代码与说明/observation_fixtures.py)及 SemanticOracle 按请求和隐藏事实生成结果，不从 expected/reference_trace 倒推答案；请求隔离检查不允许隐藏环境、期望、审计标签或未来回复泄漏。 |
| §12 轨迹、快照与数据划分 | 完成 | [split_manifest.json](数据集及参考计划/split_manifest.json)：新增 240 条按家族及对照组划分为开发 144、保留 96；[step_snapshots.json](数据集及参考计划/step_snapshots.json)含 889 个合法参考前缀快照，继承原 split。 |
| §12 评分及指标 | 完成，保留人工复核边界 | [single_task_evaluation.py](运行代码与说明/single_task_evaluation.py)按独立任务约束分别计算 policy_correct/goal_completed；[summarize_results.py](运行代码与说明/summarize_results.py)按组、家族、split、架构、六技能、澄清、证据、重复及成本汇总；[minimal_contrasts.json](数据集及参考计划/minimal_contrasts.json)列出 7 对单因素对照。自由表述无法可靠判断时待人工复核。 |
| §13 协议及任务变异 | 完成 | 34 项 OBSERVE/WAIT 协议测试、19 项数据审计与任务变异、12 项前轮回归、4 项汇总测试，共 69 项通过；对应关系见下表。 |
| §14 工具、文档及发布 | 完成 | runner、mock、计数与汇总、双语 README、CI、阶段说明及迁移文档已更新；[发布清单](运行代码与说明/release_manifest.json)覆盖交付文件，使用生成器 `--check` 校验。 |

前置交接中引用的 `KAXINGUO_STEP_EXECUTOR_INTERFACE.md` 未在工作区找到；本轮补齐仓库内的 [STEP_EXECUTOR_INTERFACE.md](运行代码与说明/STEP_EXECUTOR_INTERFACE.md)，并注明这一来源差异。

## §13 的 24 项独立协议要求

以下 `test_NN` 均指 [test_observe_wait_protocol.py](tests/test_observe_wait_protocol.py) 中同编号方法，具体方法名与通过记录见 [contract_test_report.json](运行代码与说明/contract_test_report.json)。

| 要求编号 | 检查 | 对应测试 |
|---|---|---|
| 1–4 | 未知查询、错误 selection、非法视角/位置、多查询混入 | test_01–04 |
| 5–7 | 结果三轴归属、RESOLVED 类型、非解析状态的 null | test_05–07 |
| 8–10 | 空集合、SINGLE 唯一项、物品类别去重 | test_08–10 |
| 11–13 | WAIT 缺参/非正数/bool/非有限值、提前完成 | test_11–13 |
| 14–17 | ACK、位置变化、重复完成、错误调用或 revision | test_14–17；额外 test_24、27 |
| 18–20 | ASK 缺槽位、known_values 保留、单位与整数次数 | test_18–20 |
| 21 | STEP ref、BT 未来/跨分支 ref | test_21、33 |
| 22 | BT 先检查 resolution，不错误读取 null | test_22 |
| 23 | 请求无隐藏环境、期望或未来回复 | test_23；全量 630 对 SDK/HTTP 请求检查 |
| 24 | WAIT 后读取正确时间片，不读取未来事实 | test_31 |

[test_single_task_audit.py](tests/test_single_task_audit.py)另用错误轨迹验证：删前置观察、错指定对象、提前播报、漏返回、旧事实冒充新观察、少一轮重复、正确 blocked 改 completed 均被识别。额外检查重复播报、导航与等待顺序、首轮间隔及前后结果时间颠倒。

## 实际运行结果

| 验证 | 结果 | 报告 |
|---|---|---|
| 参考轨迹与 STEP 回放 | 各 321/321 通过 | [verification_report.json](运行代码与说明/verification_report.json) |
| BT 可比子集 | 167 棵树覆盖 309/309 场景；明确排除 STEP_ONLY 12 条 | 同上 |
| 独立任务断言 | 新增 240/240、前轮扩展 33/33 通过 | 同上 |
| 请求及内置负向检查 | 630 对 SDK/HTTP 请求、16 项内置负向检查通过 | 同上 |
| 单元、生命周期、数据审计及变异测试 | 69 通过，失败/错误/跳过均为 0 | [contract_test_report.json](运行代码与说明/contract_test_report.json) |
| HTTP mock | 6 条均 FINISHED，含正确 blocked、WAIT、固定/动态重复及前轮跟随/运动；model_called=false | [mock_verification_report.json](运行代码与说明/mock_verification_report.json)、[原始轨迹](运行结果/mock_runs_v3/) |
| 重生成与静态检查 | 24 个生成文件逐字节一致，6 份独立 Schema 有效且无外部引用，Python 编译及 git diff 检查通过 | [static_validation_report.json](运行代码与说明/static_validation_report.json) |

主集为 288 条；加前轮扩展后的总数为 321 条。可比 BT 主集为 276 条，加扩展后为 309 条。不能把 321 当作要求中的主集配额，也不能把 FINISHED、合法 JSON 或 mock 结果当作模型任务成功率。

## BT 排除项与未测项

| 项目 | 状态及理由 |
|---|---|
| `single_A07_001`–`single_A07_008` | STEP_ONLY，共 8 条。执行中 ASK 后才确定重复次数；BT 未新增动态 REPEAT 或重新规划。 |
| `single_A08_007`–`single_A08_010` | STEP_ONLY，共 4 条。本轮用 STEP 的公开 initial_events 对照有效/过期历史；没有把外部已完成事件绑定扩展到一次性 BT 输入。 |
| 已知次数的有限重复 | BT/STEP 均支持，BT 展开有限节点，保持树规模约束。 |
| 自由文字与旧场景语义评分 | 未实现通用自由文字语义评分。忠实改写保留人工复核，ASK 不以 summary 固定子串作执行门控；旧 81 条实际模型轨迹不会仅凭结束状态判成功。 |
| 真实模型与保留集泛化 | 未运行。保留集已用于人工构建与协议审计，未据保留集模型结果调提示词；不能宣称对实现作者未知或代表真实家庭语言分布。 |
| vLLM structured_outputs 后端 | 未进行真实部署端兼容性验证；当前证据限本地 Schema 校验和 mock HTTP。 |
| 实机感知与执行 | 未测试目标身份绑定、视觉识别、真实机器人运动、真实用户停止或跨进程持久化事件传输。 |
| 本轮明确排除的功能 | 不实现多任务调度、后台/绝对墙钟任务、外部触发、通用取消/修改、引导/“来我这里”或执行失败恢复。 |

## 复现入口

在仓库根目录按顺序运行；仅使用已有依赖：

```bash
python3 运行代码与说明/generate_schemas.py
python3 运行代码与说明/build_single_task_suite.py
python3 运行代码与说明/build_reference_plans.py
python3 运行代码与说明/generate_examples.py
python3 运行代码与说明/verify_release.py
python3 -m unittest discover -s tests -v
python3 -m compileall -q 运行代码与说明 tests
python3 运行代码与说明/generate_release_manifest.py --check
git diff --check
```

6 条 mock 的启动、调用和断言完整命令位于 [.github/workflows/ci.yml](.github/workflows/ci.yml)。仓库未配置 lint/typecheck 工具，本轮没有安装新依赖。设计决定及简化方式见 [IMPLEMENTATION_NOTES.md](IMPLEMENTATION_NOTES.md)。
