# 单任务规划器 01/02 整理包

本目录整理了观察范围优化和执行回执优化两个阶段的代码、验证材料及全量实测结果。代码基于阶段 02 提交 `a700269`。

## 版本范围

- 阶段 01 将观察范围判断交给执行层，提交 `0961d90`。
- 阶段 02 扩展执行回执处理，提交 `a700269`。
- 阶段 01 和阶段 02 的执行记录见 [执行记录.md](执行记录.md)，固定验证材料分别在 `evidence/01` 和 `evidence/02`。
- 人工命令行和网页联调台属于阶段 03，目前仍在调试。本整理范围截至阶段 02。

## 2026-12-03 全量实测

完整运行包保存在 [full_test_20261203](full_test_20261203/)。运行使用阶段 01 提交 `0961d906bac04caa8e7880d39aefa9e40770a108`、协议 `kaxinguo_feasibility_v5_scope_exec_r1`、数据集 `fixed294-scope-exec-r1` 和模型 `qwen3.6-35b-a3b`。记录覆盖 294/294 题，其中 247 题收到 FINISH。

| 判定 | 题数 | 固定分母占比 |
| --- | ---: | ---: |
| 目标达成 | 122 | 41.50% |
| 正确受阻 | 4 | 1.36% |
| 模型错误 | 105 | 35.71% |
| 待语义复核 | 63 | 21.43% |

目标达成与正确受阻合计 126/294，确认正确下界为 42.86%。待语义复核的 63 题保留在分母中。

逐题结果和分类见 `full_test_20261203/run_full/summary.md` 与 `summary.json`。原始请求、回复、回执和逐题判定保存在 `run_full/episodes/` 及 `episodes.zip`。`run_full/verification.json` 记录了 294 题离线复算校验和 1,289 个唯一模型响应。运行清单、捕获日志、评分日志和复算脚本一并保留。

这次全量实测对应阶段 01 的代码版本。阶段 02 的固定回执矩阵和真实模型联调结果单独保存在 `evidence/02`。

## 离线核验

在本目录执行以下命令可核验整理包中的阶段 01 迁移、固定示例和阶段 02 回执矩阵。输出写入 `/tmp`，不会覆盖随包保存的原始证据。

```bash
python3 -B verify_scope_migration.py --out /tmp/scope-migration-check
python3 -B verify_scope_examples.py --out /tmp/scope-examples-check.json
python3 -B verify_feedback.py --out /tmp/feedback-check
```

根目录的 `SHA256SUMS` 已按阶段 02 代码刷新，`full_test_20261203/SHA256SUMS` 对应全量实测使用的阶段 01 快照。旧 R25 预注册包校验仍校验历史冻结源码，执行 `run_r25.py verify` 会因阶段 01/02 更新过的历史源码文件报告 `Changed archived source`。阶段 01/02 的验收使用上述专项核验命令和各自保存的运行证据。
