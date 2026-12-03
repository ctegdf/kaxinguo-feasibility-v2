# 查看成绩或复算

日常接手只需 00_START_HERE.md 和相应的 AUDIT 表。以下命令用于复算，均在解压后的包根目录执行。本次核验使用 Python 3.12 和 jsonschema 4.26。R20 与 R21 的原始回传以分轮 tar.xz 存放，展开后保留原 ZIP 内每个文件的路径、内容以及 return_hashes.json。外层 ZIP 本身的历史 SHA256 记录在各轮完整性报告里。

## 1. 检查文件、从逐题表汇总 S/A/B

```bash
python3 check_handoff.py
```

脚本只需 Python 标准库。它核对包文件和两轮逐题表，分别打印 R20 全量、R20 开发集、R21 合并版开发集及 R21 同 24 题四组正确数。

## 2. 用原运行器回放全部闭环

选择新的工作目录，展开后约需半 GB 的运行文件空间。请在提取交接包后的目录运行下列命令。

```bash
work_dir=$(mktemp -d)
mkdir "$work_dir/R20" "$work_dir/R21"
tar -xJf evidence/R20_RETURN.tar.xz -C "$work_dir/R20"
tar -xJf evidence/R21_RETURN.tar.xz -C "$work_dir/R21"

python3 tools/r21/parent_r20/run_full.py report \
  --project project --run-dir "$work_dir/R20" \
  --reviews evidence/R20_AUDIT/R20_public_reviews.csv

python3 tools/r21/run_r21.py report \
  --project project --run-dir "$work_dir/R21" \
  --reviews evidence/R21_AUDIT/R21_public_reviews.csv
```

两轮各自在工作目录的 report/ 写出最终统计。预期 R20 为 588 条闭环、2,448 次已有响应，R21 为 448 条闭环、1,724 次已有响应，两轮任务判定待审数均为 0。report 模式使用已保存响应。真实推理另有 run 入口，调用的是模型服务。冻结工程包含这两轮所用的 417 个原始依赖文件；通用工程历史和其他批次输出需查原工程包。

## 3. 核对新改动的参照物

```bash
python3 tools/r21/run_r21.py verify --project project
```

verify 检查历史请求与四版的差异，准确率来自上面的真实轨迹回放。下一轮可从 tools/r21/planner_r21.py 的 base 变体新建候选，沿用原包内基线作为比较参照。
