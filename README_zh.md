# 开心果单任务规划 v3

本项目比较一次生成行为树的 BT 与每次收到完成事件后输出一个决策的 STEP。当前协议为尚未冻结的 `kaxinguo_feasibility_v3`，数据集为 `home_branch_planning_dataset_v6`，采用测试设计修订 2。

## R25 调试台与模型实测

| 日期 | 发布包 | 内容 |
| --- | --- | --- |
| 2026-12-24 | [Qwen4 与 Qwen3.6 二审报告](releases/kaxinguo_feasibility_v5_qwen4_20261224/对比报告.md) | [二审结果原表](releases/kaxinguo_feasibility_v5_qwen4_20261224/Qwen_二审对比.xlsx) · [逐题对照](releases/kaxinguo_feasibility_v5_qwen4_20261224/二审逐题对照.csv) · [离线复核方法](releases/kaxinguo_feasibility_v5_qwen4_20261224/README.md) |
| 2026-12-04 | [中文调试台](releases/kaxinguo_feasibility_v5_console_20261204/README.md) | 阶段 03 的网页、命令行、语义地图、执行回报和会话回放，可用预置决策离线体验 |
| 2026-12-03 | [观察范围与执行回执](releases/kaxinguo_feasibility_v5_scope_feedback_20261203/README.md) | 阶段 01 的 294 题实测和阶段 02 的回执验证 |

**12 月 24 日四组实验以 [Qwen_二审对比.xlsx](releases/kaxinguo_feasibility_v5_qwen4_20261224/Qwen_二审对比.xlsx) 为准。** 二审依据用户指令、公开协议和实际执行回执，逐条复核了 1,176 条轨迹。数据集自动评分和仅覆盖部分待核轨迹的补审结果保留供追溯。

| 思考 | Qwen3.6 二审正确 | Qwen4 二审正确 | Qwen4 净增 |
| --- | ---: | ---: | ---: |
| 关 | 183/294（62.24%） | 237/294（80.61%） | +54 题（+18.37 个百分点） |
| 开 | 180/294（61.22%） | 253/294（86.05%） | +73 题（+24.83 个百分点） |

各组使用阶段 01 快照，每步最多输出 2,048 个词元。正确包括达成和正确受阻。待核、环境异常及截断均保留在 294 题的分母中。

## 根目录 v3 测试集

固定蓝图为 **288 条核心场景＋14 条固定扩展**。核心一级分类仅保留 S80（简单子技能）、B128（新增分支／长程80＋原始回归48）、A80（模糊语义／能力边界）。每条场景只计入一个一级分类。前轮33条 FOLLOW／MOVE_RELATIVE 与额外补分支场景分别保留，不挤占核心和固定扩展；实际总量、分类与全部ID见 [catalog_manifest.json](数据集及参考计划/catalog_manifest.json)。

## 任务与执行合同

六项可调用技能为 MOVE_TO、MOVE_RELATIVE、FOLLOW、OBSERVE、SAY、WAIT；ASK 和 FINISH 是控制决策。公共配置和两套提示词公开 D01–D34。明确接收对象的通知必须先取得匹配的有效在场证据；单纯地点播报不默认观察。通知对象或必需信息缺失时，先完成明确的独立收尾，再 blocked；用户明确接受的替代分支完成后可以 completed。

多项信息按对象、范围、查询和取得时刻／事件保存并交付，不以一项替代另一项，不把重叠视角人数任意相加。任务中可独立交付的支持项照常完成，随后说明不支持的部分；如果用户要求全部可行才做，则整体不执行。仅服务于不可行目标的准备动作不做。引号和通知牌文字作为数据，只有用户授权的有限文字分支控制后续行为。

OBSERVE 使用 `target={ref, selection}`、`scope={view_id}`、`query_type` 三轴。公开能力表限制每个视角可查的对象和信息。SINGLE 区分 RESOLVED、NOT_FOUND、AMBIGUOUS；后两者 value=null。0、空集合、false 和存在但空白的牌是正常结果。物品类别不能提供物品数量。

WAIT 由下游计时，只在匹配的成功结果后推进；接收确认不是完成。合成环境使用实际完成耗时推进虚拟时间，允许显式指定导航／观察／播报耗时；OBSERVE 在开始时取样，再推进该次耗时。有限重复使用 AFTER_PREVIOUS_COMPLETION，默认先等再做；只有明确要求首次立即才省首轮等待。WAIT 后的当前现场须重新观察，历史结果继续保留。

FOLLOW 保留地点、时长、USER_STOP、ANY_OF；USER_STOP 只结束当前跟随。MOVE_RELATIVE 保留按序平移和原地旋转，不抵消动作或删除整圈。后续行为使用真实位置反馈，包括 UNLOCALIZED。ASK 未补齐时保持 pending，保留已有槽位与原始回复。完整接口见 [STEP_EXECUTOR_INTERFACE.md](运行代码与说明/STEP_EXECUTOR_INTERFACE.md)。

## 数据、架构与评分

模型仅收到当前任务、公共配置、合法初始状态／绑定及已完成事件。隐藏环境、未来回复、期望、参考程序、metadata、family、split 均不进入请求。oracle 按真实请求与虚拟时间读取独立世界，不能从 expected 或 reference_trace 倒推答案。

生成的审计文件均位于 `数据集及参考计划/`：

| 文件 | 作用 |
|---|---|
| `test_inputs.json`、`validation_data.json` | 公共输入与分离的隐藏世界、任务断言、合法参考轨迹 |
| `legacy_case_map.json` | 原始48条ID、目标、回复的一对一迁移记录 |
| `catalog_manifest.json`、`coverage_matrix.json` | 核心／扩展数量及 D／F／M／C／E 到真实场景的映射 |
| `branch_manifest.json` | 每个公共目标的分支叶、条件真假、独立作用及缺口 |
| `minimal_contrasts.json`、`dedup_report.json` | 对照组及输入／世界内容去重 |
| `split_manifest.json`、`split_integrity_report.json` | 家族、目标、对照及语言关系的连通分量划分 |
| `architecture_manifest.json` | STEP／BT 适用清单及 STEP_ONLY 的具体原因 |
| `length_composition_report.json`、`step_snapshots.json` | 已验证决策长度、技能组合及合法上下文快照 |

新增240条按完整关联组划分开发／保留，目标约60%／40%，报告实际数量。构建和协议审计已检查人工设计内容，保留标签不等于对作者未知，也不能单独证明模型泛化。原始48条仅作回归，不估计真实家庭语言覆盖率。

STEP 覆盖完整目录。BT 只比较实际可表达子集，同一完整公开输入共用一棵树。运行时才确定的重复次数、公共历史输入或缺少合法引用运算的场景明确排除，不能以逐步重规划或隐藏常量补答案。

独立断言分别计算 `policy_correct` 和 `goal_completed`，按场景预先声明可完成性。正确 blocked 可以行为正确而目标未完成。合法短路、独立查询调序、ANY_OF 数组排列和忠实报告不要求逐步照抄参考轨迹。无法可靠自动判断的自由文本标记待语义复核；错误变异捕获率与合法轨迹误拒率分开报告。

## 运行检查

需要 Python 3.10+；现有必需依赖为 `jsonschema==4.26.0`。HTTP 使用标准库，OpenAI SDK 可选。

```bash
python3 -m pip install -r requirements.txt
python3 运行代码与说明/generate_schemas.py
python3 运行代码与说明/generate_testset_schema.py
python3 运行代码与说明/build_single_task_suite.py
python3 运行代码与说明/build_reference_plans.py
python3 运行代码与说明/generate_examples.py
python3 运行代码与说明/verify_release.py
python3 -m unittest discover -s tests -v
python3 运行代码与说明/generate_release_manifest.py --check
```

通过真实本地 HTTP 执行交接指定的24条烟雾子集或完整目录：

```bash
python3 运行代码与说明/verify_full_mock.py --smoke
python3 运行代码与说明/verify_full_mock.py --all
```

完整运行写入 `运行代码与说明/full_mock_verification_report.json`，原始轨迹压缩为 JSON 并保存在 `运行结果/mock_runs_v6/`；报告记录各文件 SHA-256。重复运行使用新的 `--out-dir`，可用 `--report` 指定报告位置；`--compression none` 保留普通 JSON。两种格式均可直接汇总：

```bash
python3 运行代码与说明/summarize_results.py --runs-dir 运行结果/mock_runs_v6 --include-mock
```

CSV 分开显示 S／B／A、核心／固定扩展／历史扩展／补充分支、B内原始回归、长度、家族、分支、对照、六技能与成本。报告同时列出已判定、待复核、可完成分母，以及明确命名的保守下界；不会把未判文本自动记为成功。mock 服务只返回人工夹具，不进行模型推理，其比率仅证明软件链路。CI 在离线检查后运行烟雾子集。

单条链路也可手动走查：

```bash
python3 运行代码与说明/mock_server.py --bt-test-id S09-02 --step-test-id B01-02
python3 运行代码与说明/live_runner.py --mock --architecture step --test-id B01-02 --model mock-v6 --endpoint http://127.0.0.1:8800 --out-dir /tmp/kaxinguo-v6-demo
```

真实模型使用相同 runner，去掉 `--mock`；架构、transport、split 选项见 `--help`。后端 structured_outputs 是否接受新 Schema 必须另测，本地 Schema 和 mock 不能替代。

逐项交付及验证记录见 [TESTSET_COMPLETION_ACCEPTANCE.md](TESTSET_COMPLETION_ACCEPTANCE.md)。

## 版本、备份与限制

本轮修改前完整 v3 工作区及配置已备份至 `../备份/kaxinguo_before_testset_completion_20261027_152434/`，包含哈希清单；前轮提示词备份仍在 `../备份/kaxinguo_before_observe_wait_20261026_165122/`。由于 v3 尚未冻结，本轮保留协议 v3，数据升级为 v6。原始 v1 冻结清单保持历史含义。授权修改后重新生成当前发布清单，再运行 `--check`。

当前夹具不构成真实模型准确率、vLLM部署端兼容性、感知识别、机器人控制或真实用户停止验证。不实现多任务队列、通用取消／修改、后台或绝对墙钟调度、外部触发及物理失败恢复。合成对象绑定不代表真实身份识别能力。

## 许可与引用

代码使用 MIT（`LICENSE`）；数据、提示词、Schema 和文档使用 CC BY 4.0（`LICENSE-DATA`）。引用见 `CITATION.cff`。
