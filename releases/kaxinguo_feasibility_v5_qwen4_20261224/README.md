# Qwen4 与 Qwen3.6 的 294 题配对实验

2026 年 12 月 24 日，同一套 294 题在两个模型上分别关闭、开启思考，共保存 **1,176 条轨迹和 4,866 个唯一响应**。全部轨迹使用真实模型服务与仿真执行器，已离线重放。

[对比报告](对比报告.md) · [Excel 总览](Qwen4与Qwen3.6_四组对比.xlsx) · [逐题对照](逐题对照.csv) · [逐题变化](逐题变化.csv) · [轨迹明细](轨迹明细.csv) · [补充复核](补充复核.csv) · [机器可读结果](comparison.json)

| 模型 | 思考 | 自动确认正确 | 确认率 | 发生截断的题数 | 原始汇总 |
| --- | --- | ---: | ---: | ---: | --- |
| Qwen3.6 | 关 | 127/294 | 43.20% | 0 | [汇总](qwen36/summary.md) |
| Qwen4 | 关 | 146/294 | 49.66% | 1 | [汇总](qwen4/summary.md) |
| Qwen3.6 | 开 | 125/294 | 42.52% | 65 | [汇总](qwen36_thinking/summary.md) |
| Qwen4 | 开 | 151/294 | 51.36% | 15 | [汇总](qwen4_thinking/summary.md) |

每步最多输出 2,048 个词元。开启思考时，Qwen4 多确认 26 题。只看双方均未截断的 222 题时，Qwen3.6 确认 124 题，Qwen4 确认 122 题。这个子集受筛选影响，详见[截断分析](对比报告.md#截断对结果的影响)。

## 设计与边界

| 目录 | 服务 | 请求模型 ID | enable_thinking |
| --- | --- | --- | --- |
| qwen36 | 8003 | qwen3.6-35b-a3b | false |
| qwen4 | 8005 | qwen4-35b-a3b-fp8 | false |
| qwen36_thinking | 8003 | qwen3.6-35b-a3b | true |
| qwen4_thinking | 8005 | qwen4-35b-a3b-fp8 | true |

- 复用[阶段 01 快照](../kaxinguo_feasibility_v5_scope_feedback_20261203/full_test_20261203/)的 R25 规划器、任务、环境、单题循环、评分器和汇总程序。源提交为 `0961d906bac04caa8e7880d39aefa9e40770a108`，数据为 `fixed294-scope-exec-r1`。四组均重新采集，12 月 3 日历史成绩仅用于比较重跑波动。[阶段 03 调试台](../kaxinguo_feasibility_v5_console_20261204/README.md)独立发布。
- 每组 294 题，开发集 152、留出集 94、回归集 48。每服务 12 并发，按题号提交。同一服务器的两个服务分别先关后开。先前的单请求连通性检查不计入实验。
- 固定结构化 JSON、temperature 0、top_p 1、top_k -1、min_p 0、重复惩罚 1、频率和存在惩罚 0、每步最多 2,048 个输出词元（含推理）、上下文 32,768。两套部署的 vLLM 版本不同，服务元数据见 services.json。单轮结果描述当前部署，耗时受并发和硬件负载影响。
- 首轮请求去掉 model 和 chat_template_kwargs 后核对所有字段。后续每步从各自的真实回执生成。verify_runs.py 用原始回包离线重建每个请求、校验回执和最终判定。存档中的时间戳为 UTC，采集时长取 manifest 启动时间到 capture.log 最后一题完成。finished_at 可能包含离线重新评分时间。
- 主指标为（目标达成 + 正确受阻）/ 294。收到 FINISH 只说明流程走到结束。输出截断沿用评分器的 MODEL_ERROR 分类，并在明细表拆出。待复核、环境或解析中断保留在分母，均不计作已确认正确。仅比较双方均未截断的子集有选择偏差，只用于诊断。
- 对达到 FINISH 且自动评分为待复核的题，按公开任务、初始事件、实际决策与执行反馈生成不含模型名的轨迹。相同开关下相同轨迹只审一次，编号取规范化 JSON 的 SHA-256 前 12 位。两名 AI 审阅者分组审阅，复核结果另列。该步骤没有人工金标准。未走到 FINISH 的语义中断仍保留为待复核。
- 审阅要求遵循生效的用户指令。独立结果须按要求在正确地点成功 SAY，FINISH.message 不代替播报。条件成立后可短路，只作为条件的观察无需另报。重复任务按上轮完成后再等待计时。判断正确受阻须有真实限制且完成独立收尾。证据不足保持待复核。证据步骤从 1 起，排除已有初始事件。
- 每个组的 manifest.json、capture.log、scoring.log、summary.json、verification.json 和 episodes/*.json.gz 分别保存配置、采集日志、评分日志、逐题汇总、离线校验和完整请求回执。thinking.json 记录开启组的开关覆盖。完整存档可能含模型服务返回的推理字段，表格只统计推理词元。

## 离线复核

使用 Linux、Python 3.10+ 和[仓库依赖](../../requirements.txt)。保留仓库中相邻的 12 月 3 日发布包即可，无需原实验的 Git 工作树。在本目录执行以下命令，不访问模型服务。

```bash
sha256sum --check --quiet SHA256SUMS
python3 -B -m unittest -v test_compare
out=$(mktemp -d)
for d in qwen36 qwen4 qwen36_thinking qwen4_thinking; do
  python3 -B verify_runs.py "$d" > "$out/$d.json" &&
    cmp "$out/$d.json" "$d/verification.json" || exit 1
done
```

测试会校验存档摘要、模型回包、首轮输入、思考开关、匿名复核覆盖和分母，在临时目录重建 `comparison.json` 及四份 CSV 并逐字节比对。`verify_runs.py` 逐题复原请求、回执和自动判定。若需原地重新生成表格，可用 `python3 -B compare.py`。`python3 -B packets.py off` 和 `python3 -B packets.py on` 会重建匿名队列，审阅记录 `verdict1.tsv` 和 `verdict2.tsv` 需单独保存。

## 发布包与采集现场

- [采集时的两个入口文件](capture/)按原字节保留，供 `runner_sha256` 和 `adapter_sha256` 复核。原始压缩轨迹、自动判定、表格和补充复核保持不变。开启思考的部分原始响应含模型服务返回的推理文本。
- [模型配置](models.json)和四组 `manifest.json` 中的服务地址已替换为本机回环地址，端口保留。`SHA256SUMS` 对应公开文件。完整记录按题存放，无需另解压整包。
- 本目录的 `run.py` 和 `thinking.py` 适配公开目录，运行时核对阶段 01 源文件摘要，默认把新实验写入 `repeat/`。`capture/` 中的历史文件仅用于核验。

## 另开一轮实测

以下命令会产生真实调用。服务需提供匹配的模型 ID、检查点和上下文上限。可通过 `R25_ENDPOINT_QWEN36` 和 `R25_ENDPOINT_QWEN4` 指定各自的 `/v1` 地址。每个输出目录只对应一组配置，同目录重复调用会续跑。新实验需在独立目录保存新的复核记录。

```bash
for m in qwen36 qwen4; do
  for script in run thinking; do
    d="repeat/${m}_${script}"
    python3 -B -u "$script.py" "$m" --out "$d" || exit 1
    python3 -B -u "$script.py" "$m" --out "$d" --score-only || exit 1
    python3 -B verify_runs.py "$d" > "$d/verification.json" || exit 1
  done
done
```
