# 单任务 OBSERVE / WAIT 实现说明

> 本文件记录 2026-10-26 的 dataset v5 历史交付。2026-10-27 测试设计修订 2 的当前目录、数量、评分和验证请以 [TESTSET_COMPLETION_ACCEPTANCE.md](TESTSET_COMPLETION_ACCEPTANCE.md) 为准；历史备份保留原产物。

本轮依据 `KAXINGUO_SINGLE_TASK_OBSERVE_WAIT_HANDOFF.md`，交付 `kaxinguo_feasibility_v3` 协议、`home_branch_planning_dataset_v5` 数据集、`live_run_trajectory_v3` 轨迹。上一轮 v2 的 release_config 已明确标记冻结，因此使用新版本号，不在相同版本下替换 OBSERVE 合同。

## 备份与基线

修改前已备份到 `../备份/kaxinguo_before_observe_wait_20261026_165122/`：

- `提示词与接口配置/` 保留两套提示词、共享配置、六份 Schema 和请求示例，共 18 个文件，逐一核对 SHA-256。
- `v2_workspace.tar.gz` 保留包括未提交改动在内的 60 个版本文件，SHA-256 为 `baed452eb9615c518b00edf4bdd19ee2f05403b30d10005bf4c620957f32ae52`。
- `backup_manifest.json` 记录原分支、HEAD 与文件哈希；原 Git HEAD 为 `092d5fc6a7c12bf91e106e8245c39197df0b17bd`，该提交本身不包含上一轮未提交的 v2 实现。

修改前重新运行 v2：81 条 STEP/BT 回放和 12 项单元测试通过。当前工作分支为 `feature/single-task-observe-wait-v3`。原 v1 冻结清单仍保持历史含义。

## 接口与简化

沿用已有 CALL、ASK、FINISH 和 BT 解释器，增加 WAIT，不引入任务调度器或新依赖。OBSERVE 统一使用 target、scope、query_type，替换旧 view_id/field 接口；迁移映射集中在 `observation_fixtures.py`。生成器仍是六份 Schema 的唯一来源。

OBSERVE 的 SINGLE 结果区分 RESOLVED、NOT_FOUND、AMBIGUOUS；后两者 value=null，集合查询的 0、[]、false 是正常已解析结果。通知卡不存在与存在但空白分别返回 NOT_FOUND/null 和 RESOLVED/空字符串。公开问题、摘要只渲染本次事实。

共享配置公开 D01–D24、各视角能力、默认视角与受限回复词法。两套提示词统一规定接收对象型通知的证据前提、普通地点播报、信息交付、返回锚点、静默、当前与历史观察的区别。跟随与相对运动的正确功能保留；新增交互修复了负时长误取正数、先补跟随停止条件时误造目标的问题。

`ActiveWait` 接收与任务、调用、revision 匹配的下游事件；ACK 不完成，成功只消费一次 pending。WAIT 不改变位置，模拟器仅推进虚拟时间。按时间生效的事实表不会读取未来阶段。重复任务采用 AFTER_PREVIOUS_COMPLETION，准备到位后才开始首个间隔，逐轮真实观察。

`OBSERVE_PARAMS` 复用同一次 ASK 的多轮槽位收集，NUMBER 增加时长和正整数次数。BT 支持新的对象引用和 resolution 分支；动态询问后才确定次数的重复，以及本轮带公开历史事件的对照样本，明确为 STEP_ONLY。没有添加动态 BT REPEAT 或逐步重规划。

接口细节与 JSON 示例见 [STEP_EXECUTOR_INTERFACE.md](运行代码与说明/STEP_EXECUTOR_INTERFACE.md)。原工作目录未找到前置交接引用的 `KAXINGUO_STEP_EXECUTOR_INTERFACE.md`，因此在仓库内建立了这份版本化接口文档。

## 数据与复现

主集严格为 R48 + S80 + L80 + A80 = 288。上一轮 episode_049–081 单独保留为 EXTENSION33，物理文件共 321 条，不把它们混入 288 的配额。

新增场景每桶至少两个实质家族／上下文；原场景 ID 保留。覆盖矩阵、蓝图 E01–E14、架构标记、分组和单步快照分别位于 `coverage_summary.json`、`blueprint_map.json`、`split_manifest.json`、`step_snapshots.json`；可逐对核验的单因素对照位于 `minimal_contrasts.json`。快照来自合法的人工参考流程，继承来源家族和 split，不依赖模型偶然成功轨迹。

新增 240 条按完整家族与对照组分成开发 144、保留 96。原 R48 为 regression，前轮 33 为 extension。保留集用于冻结后的模型评测；本次生成与协议审计访问了其人工设计内容，不能把它描述为对实现作者未知的样本。没有运行模型或依据保留集模型结果调提示词。runner 的 `--all` 默认仅开发集，按架构支持范围比较。

公开输入只含任务、约束、已确认实体、合法初始状态及允许的已完成历史。metadata、hidden_environment、expected、reference_trace、未来用户回复和时间表均不进入请求。oracle 仅从隐藏事实／脚本与当前虚拟时间获取执行结果；expected 用于评测，不能决定观察返回值。

## 验证与评分

`verify_release.py` 检查参考轨迹、STEP 适配、BOTH 子集的 BT、请求隔离和 SDK/HTTP Schema 一致性，并执行新 240 条独立任务约束。旧 33 条保留专门的行为约束；原回归仍有夹具一致性检查，不当作未知任务泛化证据。

`single_task_evaluation.py` 不比较 reference_trace。按独立声明核对参数、必要动作及顺序、目标证据、时长和导航准备、真实观察次数、收尾地点、逐轮／最终汇报和终态。它区分 policy_correct 与 goal_completed：正确 blocked 可以行为正确但目标未完成。额外指定播报、漏观察、错对象、先播报后取证、漏返回、少重复、等待后的旧事实和颠倒时间含义均有变异检查。

自由文字只能在公开标准事实渲染及明确逐字内容范围内自动判断；忠实改写或不能可靠解析的表述进入人工复核，不因为缺少 summary 子串阻断 ASK。原 81 条使用旧语义评审规则，实际模型轨迹不会仅凭 FINISHED 自动标通过。汇总分别报告架构排除、待复核、行为正确、可完成子集的目标完成、家族宏平均及六技能诊断；mock 指标单独标为 MOCK_FIXTURE。

当前实际运行证据见 `运行代码与说明/verification_report.json`、`contract_test_report.json` 和 `mock_verification_report.json`；静态及逐字节重生成检查见 `static_validation_report.json`。完整命令见 README 与 CI。

## 限制

未测试真实模型规划准确率、vLLM 后端接受新版 structured_outputs Schema、视觉目标绑定、机器人控制、真实用户停止或跨进程持久化事件传输。不实现任务队列、固定墙钟调度、外部触发、通用取消／修改及执行失败恢复。合成对象匹配与事实表通过不等于实机感知能力。

原工程没有 lint/typecheck 工具配置；本轮使用 Python 编译、独立 Schema 校验、单元／变异测试、全量回放、mock HTTP 链路和 diff 检查，没有安装额外依赖。
