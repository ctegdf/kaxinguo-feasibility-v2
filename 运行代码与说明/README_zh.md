# 运行工具

当前协议 v3 尚未冻结，数据集 v6 对应测试设计修订2，轨迹格式仍为 v3。项目范围与完整命令见 [仓库 README](../README_zh.md)。核心288、固定扩展14；历史扩展及补分支分别计数，实际目录见 [catalog_manifest.json](../数据集及参考计划/catalog_manifest.json)。

- [STEP 执行接口](STEP_EXECUTOR_INTERFACE.md)：六技能、三轴观察、正常空结果、WAIT、ASK 和事件归属。
- `verify_release.py`：独立世界、参考回放、STEP、可比 BT、公开请求隔离与任务约束。
- `verify_full_mock.py --smoke`：交接指定24条烟雾子集，真实本地 HTTP。
- `verify_full_mock.py --all`：全目录 STEP 和支持的 BT，自动评分并保留压缩轨迹及哈希。
- `summarize_results.py --runs-dir <目录> --include-mock`：读取 JSON／JSON.gz，分别汇总核心、扩展、回归、长度、分支、对照、家族与技能。

重跑 mock 使用新输出目录，避免混入旧目录版本或不同设置。full_mock_verification_report.json 只在真实执行后生成，FINISHED 不等于语义正确，mock 不等于模型推理。真实模型、部署端 Schema 与实机测试须另行报告。
