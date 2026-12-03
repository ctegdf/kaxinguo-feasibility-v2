# 单步迁移复核

12 个预先固定的公开状态组成 6 组，每组改变一个决定下一步的条件。比较两模型的两个版本共需 48 次独立模型调用。输入沿用当前技能合同、地图、请求构造和采样配置。每条只询问一个真实模型决定，先前事件由独立编写者按当前公开协议设定。它们检验决策迁移；完整多步成功率由主实验衡量。

public_states.json 保存推理输入，rubrics.json 保存评审标准及一个可执行的合例。合例用于离线检查输出结构能否表达相应行动。实际答复按任务语义评审，允许等价表述和参数；不与合例逐字比对。六个对子分别考察汇报与静默、对象绑定、首轮采样后的汇报时机、区域存在性、观察文字的授权以及补答后保留角度。已对旧 294 题检查原话不重复；使用相同地图和合同，结论限定在这些新设任务上。

```bash
python3 -B R24/transfer/run_transfer.py verify
python3 -B R24/transfer/run_transfer.py run --run-dir R24_run/stages/transfer_wires
python3 -B R24/transfer/run_transfer.py report --run-dir R24_run/stages/transfer_wires
```

主入口负责调用迁移试验；主回传 ZIP 同时携带 stages/transfer_wires。可以按模型指定 --models qwen36 或 --models qwen35 并继续相同目录。主试验、迁移试验的端点设置保持一致。run 会复用完整回执。未确认提交保留原始现场。report 离线复核原始请求与回执，并对输出哈希去重。

独立复核方依据 report/blind/packets 评判每条下一步决定，复制 queue.csv，填写 verdict、reason、reviewer。PASS 要求动作结构有效且下一步满足该状态下的语义义务，FAIL 引用具体字段或遗漏，UNDETERMINED 写清争议。在 report 命令追加 --reviews <已填写csv> 归集结果。report/analysis/populations.csv 逐模型逐版给出 12 个单步和 6 个正反例对子中两端均通过的数量。原始响应与封存状态保留在本回传中；分母始终与 294 题主实验分列。
