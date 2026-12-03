# 测试集补齐交接验收（设计修订 2）

依据：[KAXINGUO_TESTSET_COMPLETION_AGENT_HANDOFF.md](../一体式和交互式/KAXINGUO_TESTSET_COMPLETION_AGENT_HANDOFF.md)。日期：2026-10-27。当前协议仍为未冻结的 `kaxinguo_feasibility_v3`，数据修订为 `home_branch_planning_dataset_v6`；轨迹格式仍为 `live_run_trajectory_v3`。工作分支：`feature/testset-completion-v3`。

本轮已完成规定目录、公开规则、独立断言、协议检查、错误变异、全目录 HTTP mock 与文档。以下数据是人工场景与实现的验证证据，不是模型准确率。改动保留为工作区 diff。

## 基线与备份

修改前 69 项测试通过。上一轮 v3 完整工作区（95 个文件，含未提交改动）已备份到 [备份清单](../备份/kaxinguo_before_testset_completion_20261027_152434/backup_manifest.json)；归档 `v3_workspace.tar.gz` 的 SHA-256 为 `58f9aa1f70b104b1dbb187258d3c6bdeabd031d8815237da6d13682028634d0e`。原提示词备份仍保留在前轮备份目录。

[legacy_baseline_v5.json](数据集及参考计划/legacy_baseline_v5.json)冻结前轮 81 个场景，供可重复生成使用；[legacy_case_map.json](数据集及参考计划/legacy_case_map.json)一对一记录原始 48 条的旧／新 ID、原始断言、迁移原因和新断言。原指令、隐藏场景和用户原始回复均保持；原 10 个公共目标及 episode_014–017 的跟随义务保留。原 v1 冻结清单未修改。

## 配额与交付

| 范围 | S | B | A | 合计 |
|---|---:|---:|---:|---:|
| 核心 | 80 | 128 | 80 | 288 |
| 固定扩展 | 4 | 8 | 2 | 14 |
| 文件规定的固定蓝图 | 84 | 136 | 82 | 302 |
| 全目录（含历史及补充分支） | 102 | 163 | 98 | 363 |

总数 363 = 核心 288 + 固定扩展 14 + 前轮历史扩展 33 + 本轮补充分支／蓝图 28。原 R48 已纳入 B00、`legacy_regression=true`，不重复计数。X 只是扩展 ID，不是第四个一级分类。完整 ID 与实际分组见 [catalog_manifest.json](数据集及参考计划/catalog_manifest.json)。

| 交接要求 | 状态与产物 |
|---|---|
| §1、§4–6、§10.1 分类与逐条场景 | 完成 S80/B80/A80、48 条原始迁移、14 条固定扩展；分别由 [S](运行代码与说明/testset_s_cases.py)、[B](运行代码与说明/testset_b_cases.py)、[A](运行代码与说明/testset_a_cases.py)规格构建，核心配额独立验证。 |
| §2 公共规则先行 | [shared_context.json](提示词与接口配置/shared_context.json)和 [STEP](提示词与接口配置/prompts/step_system.txt)／[BT](提示词与接口配置/prompts/bt_system.txt)提示词公开 D01–D34，包含多项信息、来源绑定、成功依赖、独立可行部分、部分信息、执行前纠正、引文数据边界及澄清约束。 |
| §3、§8 独立环境与反馈 | [SemanticOracle](运行代码与说明/verify_release.py)按实际请求、隐藏事实及真实虚拟时间给结果；WAIT 使用实际 elapsed，FOLLOW 到达地点使用作者脚本，OBSERVE 开始时取样后推进耗时。oracle 不读取 expected 或参考轨迹生成事实。 |
| §7 分支、对照与去重 | [branch_manifest.json](数据集及参考计划/branch_manifest.json)逐公共目标记录实际事件路径、声明业务叶、条件值及独立作用证据；[minimal_contrasts.json](数据集及参考计划/minimal_contrasts.json)有 21 对具体单因素对照及实际差异路径；[dedup_report.json](数据集及参考计划/dedup_report.json)完全重复为 0。 |
| §7、§10 旧义务映射 | [coverage_matrix.json](数据集及参考计划/coverage_matrix.json)映射 D01–D34、F01–F18、M01–M13、C01–C02、E01–E14；[coverage_validation_report.json](运行代码与说明/coverage_validation_report.json)将全部 81 项逐一连到实际通过的独立断言／协议测试，未找到缺少执行证据的声明。F12 是生命周期检查，不计任务场景。 |
| §8 数据与 Schema | [test_inputs.json](数据集及参考计划/test_inputs.json)、[validation_data.json](数据集及参考计划/validation_data.json)、[reference_plans.json](数据集及参考计划/reference_plans.json)分离公开输入、私有世界、期望和参考；[fixture.schema.json](数据集及参考计划/fixture.schema.json)独立校验评测数据结构。六份执行协议 Schema 保持生成器单一来源。 |
| §8–9 独立断言与评分 | [testset_evaluation.py](运行代码与说明/testset_evaluation.py)核对实际完成、参数、前置证据、顺序、来源事实、交付、依赖、重复、澄清及终态；[legacy_task_evaluation.py](运行代码与说明/legacy_task_evaluation.py)为原 48 条建立独立目标断言，不读旧 expected／reference 来构造判断。 |
| §9 分母及切片 | 汇总区分 S/B/A、B 内回归、核心、固定扩展、历史扩展、补充分支、可完成性、待复核、长度、家族、分支、对照和六技能；正确 blocked 的 policy_correct 可为 true，但 goal_completed 为 false。 |
| §9.3 分组与保留集 | [split_manifest.json](数据集及参考计划/split_manifest.json)：新增核心开发 144／保留 96；家族、对照、同公共目标和相关模板以连通分量保持同 split。两个与历史扩展同句的场景及关联分量放入开发集。含全部新扩展后为开发 179／保留 103；原 48 和历史 33 单列。 |
| §7.3 长度与组合 | [length_composition_report.json](数据集及参考计划/length_composition_report.json)记录实际参考决策数、合同上限、长度段和去除简单重复后的组合签名；B12 全在保留集。报告区分“已验证参考长度”与已证明下界，不把参考轨迹宣称为全局最优。 |
| §11 架构范围 | [architecture_manifest.json](数据集及参考计划/architecture_manifest.json)：355 条 BOTH、8 条 STEP_ONLY；237 棵 BT 对同一完整公共输入只保留一棵，实际在不同隐藏环境回放。 |
| §12 工具与文档 | runner、mock、汇总、双语 README、接口文档、CI、静态校验和 [发布清单](运行代码与说明/release_manifest.json)同步当前版本；新快照共 995 个，继承来源 family/split。 |

## 真实运行结果

| 验证 | 结果 | 证据 |
|---|---|---|
| 参考轨迹／STEP 适配器 | 各 363／363 通过 | [verification_report.json](运行代码与说明/verification_report.json) |
| BT | 237 棵树，355／355 可比场景通过，8 条明确排除 | 同上 |
| 独立任务检查 | 本轮及原始回归 330 条通过；另 33 条历史扩展专门约束通过 | 同上 |
| SDK／HTTP 请求与负向协议 | 718 对请求、16 项内置负向检查通过；隐藏信息隔离已检查 | 同上 |
| 单元／生命周期／数据／变异回归 | 93 项通过，0 失败、0 错误、0 跳过 | [contract_test_report.json](运行代码与说明/contract_test_report.json) |
| 文件要求的 16 类错误变异 | 26／26 捕获；8 条合法对照中 6 通过、2 待语义复核，0 误拒 | [testset_mutation_report.json](运行代码与说明/testset_mutation_report.json)，保留各变异轨迹和断言证据 |
| 全目录本地 HTTP mock | 363 条 STEP + 355 条 BT = 718 条轨迹通过，1776 次实际 mock HTTP 请求，118 次 BT 计划复用 | [full_mock_verification_report.json](运行代码与说明/full_mock_verification_report.json) |
| 最终评分器重新核验 | 718 条已记录 HTTP 轨迹逐事件匹配当前 oracle，并通过补强后的任务断言；无新增 HTTP 调用 | 上述报告的 revalidation 字段；[复核脚本](运行代码与说明/revalidate_mock_artifacts.py) |
| 重生成与静态校验 | 生成产物逐字节重生成、7 份独立 Schema 校验、Python 编译、diff 检查 | [static_validation_report.json](运行代码与说明/static_validation_report.json) |

原始 HTTP 请求、响应、完成事件及独立评分保存在 [mock_runs_v6](运行结果/mock_runs_v6/) 的 gzip JSON 中，每条有 SHA-256；同目录 CSV 可查看切片、分支、成本、六技能和待复核分母。本次所有运行均 `model_called=false`。

额外审查发现并修复：允许地点间多余往返未计数；长任务首个通知被移动到跟随之后；条件播报在证据之前；FOLLOW 后播报提前；原始回归的分支通知提前。相应测试保存在 [test_testset_integrity.py](tests/test_testset_integrity.py) 和 [test_legacy_task_evaluation.py](tests/test_legacy_task_evaluation.py)。

## 明确列出的架构与验证边界

- `A07-02`、`A07-04`、`A07-07`：次数由执行中的 ASK 决定，BT 无动态 REPEAT。
- `B01-06`、`A08-01`、`A08-02`、`X-BR20`：公开历史事件目前只接入 STEP。
- `B04-05`：BT 现有表达式不支持人数求和后转文本；STEP 按真实两次结果计算。没有将 4 写死进树来绕过限制。
- 声明可达业务叶的缺口为 0；范围澄清路由还有 38 条其他合法回复取值路径未逐一枚举。另 28 条静态路径因公开回复合同或已有证据不可达。这些分类在 branch_manifest 中分开记录，不宣称穷举所有地图回复组合。
- 2 条合法自由文字改写保留待复核；未知文字不会自动记通过。历史扩展 33 条虽通过专门离线约束，其 live 语义评分仍保留人工复核；不混同原始 48 条已增加的独立语义断言。
- 保留集模板和环境已被实现人员用于构建与审计，未依据保留集模型结果调提示词；不宣称严格未知泛化或真实家庭语言覆盖率。
- 真实模型、vLLM structured_outputs 后端接受性、视觉识别／身份绑定和机器人实机尚未运行；未实现多任务、后台调度、绝对墙钟、通用中途取消／修改及执行失败恢复。

## 复现与修改范围

入口命令见 [README_zh.md](README_zh.md)；全量验证使用 `verify_release.py`、`python3 -m unittest discover -s tests -v`、`verify_testset_mutations.py`、`verify_full_mock.py --all`。mock 输出目录包含旧轨迹时须指定新 `--out-dir`，避免混算不同运行。修改生成源后先重生成，再更新并用 `generate_release_manifest.py --check` 校验当前清单。

本轮主要新增三类逐条规格、独立断言、审计和 mock 验证工具；修改公共规则、解析器、虚拟时间、生成器、汇总及文档。沿用现有 CALL/ASK/FINISH、BT 执行器和依赖；没有增加执行器万能字段或新依赖。原工程未配置专门 lint/typecheck 工具，使用编译、Schema、测试及 diff 校验。
