# 复算本轮结果

使用原交付R20工具包与原工程，解压用户回传的R20_RETURN.zip到新的运行目录，然后执行：

```bash
python3 r20/run_full.py report --project /path/to/project --run-dir /path/to/R20_RETURN_extracted --reviews /path/to/R20_AUDIT/R20_public_reviews.csv
```

report模式重放已有模型响应并导入复核，不调用模型。需保留原始arms、manifest和R20冻结工具包。不得运行run模式来代替复核。原报告目录将重建，原ZIP应保留。

轻量复算：R20_case_verdicts.csv中每模型294行，classification为GOAL_COMPLETED或CORRECT_BLOCKED的行计正确，其余保留在分母。按category、split分组即可重算R20_SAB_metrics.csv。每题首错桶仅统计MODEL_ERROR的error_family。
