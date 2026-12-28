# 开心果单任务调试台 · 阶段 03

网页和命令行共用同一份会话。你可以从语义地图选择起点，逐步查看规划器的决定，填写模拟执行回报，暂停后继续，或用已保存的会话离线复盘。调试台使用仿真或人工反馈，不控制实体机器人。

## 先跑一个离线场景

在 Linux 上使用 Python 3.10+ 和[仓库依赖](../../requirements.txt)。以下命令从仓库根目录执行。

```bash
python3 -m pip install -r requirements.txt
cd releases/kaxinguo_feasibility_v5_console_20261204
python3 -B web_console.py --port 8765
```

打开 [本地调试台](http://127.0.0.1:8765/)，把「规划模式」切换到 **预置决策**，选择「下部客厅」和「厨房杯子分支」，点击「开始规划」。按页面提示确认到达厨房，再填写观察结果。选择有杯或无杯，会分别进入播报“找到了”或“没找到”的分支。这个模式不访问模型服务。

![预置决策模式下的厨房杯子分支和起点地图](evidence/03/browser-map-start.png)

## 命令行与会话恢复

以下命令均在本目录执行。命令行提示「模拟执行器回报」时，按回车逐项填写字段。输入 `/退出` 可以保留进度。会话默认存放在 `sessions/<会话ID>/session.json`，网页可通过原网址恢复。这个目录已被 Git 忽略。

```bash
python3 -B interactive_cli.py start --mode fixed --scenario cups \
  --location living_room_bottom_center \
  --instruction '去厨房看看有没有杯子，有就在厨房说“找到了”，没有就说“没找到”。'
```

续接时，使用 `python3 -B interactive_cli.py resume 会话ID`，将最后一个参数换成退出时显示的会话目录名。也可以直接回放随包保存的 Qwen3.6 有杯分支，无需启动网页或模型。

```bash
python3 -B interactive_cli.py replay evidence/03/sessions/7fc6da92c571439d964a498359cd8ced/session.json
```

## 真实模型

切换到「真实模型」后，任务和会话上下文会发往所选服务。此版本提供 Qwen3.6 和 Qwen3.5，默认指向本机 `8003` 和 `8002` 端口。分别通过 `R25_ENDPOINT_QWEN36`、`R25_ENDPOINT_QWEN35` 设置实际的 `/v1` 地址。网页或命令行的 `--endpoint` 参数会覆盖本次运行的服务地址。模型 ID 见[配置文件](runtime/handoff/tools/r21/parent_r20/model_config.json)。

[Qwen4 与 Qwen3.6 四组实验](../kaxinguo_feasibility_v5_qwen4_20261224/对比报告.md)使用独立的阶段 01 评测程序。调试台的自由会话不计入 294 题实验。

## 离线核验

```bash
sha256sum --check --quiet SHA256SUMS
python3 -B -m unittest -v test_replay
out=$(mktemp -d)
python3 -B verify_manual_receipts.py > "$out/manual-receipts.json"
cmp "$out/manual-receipts.json" evidence/03/manual-receipts.json
python3 -B verify_scope_examples.py --out "$out/examples-fixed.json"
python3 -B verify_feedback.py --out "$out/feedback"
python3 -B verify_scope_migration.py --out "$out/migration"
```

已安装 Firefox 和 geckodriver 时，可在同一终端复跑 9 个预置场景。保留 `--mode fixed` 可避免发起真实模型调用，`--out` 将新证据写入临时目录。

```bash
python3 -B verify_interactive_browser.py --mode fixed --out "$out/browser"
```

[执行记录](执行记录.md)列出 12 月 3 日的五轮浏览器实测、12 月 4 日的代码变化和发布时的离线复验。47 份会话都能复原，包括一次无杯分支播报后仍在等待移动回执的记录。
