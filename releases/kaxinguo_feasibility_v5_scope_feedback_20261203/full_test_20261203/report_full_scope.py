"""Summarize the full scope evaluation from its saved episode records."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


CLASSIFICATIONS = {
    "GOAL_COMPLETED": "目标达成",
    "CORRECT_BLOCKED": "正确受阻",
    "MODEL_ERROR": "模型错误",
    "ENVIRONMENT_OR_PARSER": "环境或解析",
    "SEMANTIC_REVIEW": "待语义复核",
    "SERVICE_ERROR": "服务错误",
    "HARNESS_ERROR": "测评程序错误",
}


def atomic_text(path, content):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as target:
        target.write(content)
    Path(target.name).replace(path)


def token_count(usage, name):
    value = usage.get(name)
    return value if type(value) is int and value >= 0 else 0


def summarize(run_dir):
    manifest = json.loads((run_dir / "manifest.json").read_text())
    expected = manifest["case_ids"]
    if len(expected) != len(set(expected)):
        raise ValueError("manifest.case_ids contains repeated IDs")
    classifications = Counter()
    outcomes = Counter()
    error_counts = Counter()
    split_counts = defaultdict(Counter)
    category_counts = defaultdict(Counter)
    tokens = Counter()
    episodes = {}
    unreadable = {}

    for case_id in expected:
        path = run_dir / "episodes" / f"{case_id}.json.gz"
        if not path.is_file():
            continue
        try:
            with gzip.open(path, "rt", encoding="utf-8") as source:
                episode = json.load(source)
            case = episode["case"]
            result = episode["result"]
            if case["test_id"] != case_id:
                raise ValueError("Episode ID differs from manifest")
            if not result or not result.get("classification"):
                continue
            turns = episode["turns"]
        except (EOFError, OSError, KeyError, TypeError, ValueError) as error:
            unreadable[case_id] = str(error)
            continue
        classification = result["classification"]
        outcome = result.get("last_outcome")
        error = result.get("next_error")
        split = case.get("split", "unknown")
        category = case.get("main_category", "unknown")
        classifications[classification] += 1
        outcomes[outcome or "NO_FINISH"] += 1
        split_counts[split][classification] += 1
        category_counts[category][classification] += 1
        if error:
            error_counts[(error.get("stage", "unknown"), error.get("reason", "unknown"))] += 1

        for turn in turns:
            if turn.get("request") is not None:
                tokens["model_calls"] += 1
            response = turn.get("response")
            usage = response.get("usage") if isinstance(response, dict) else None
            if isinstance(usage, dict):
                prompt = token_count(usage, "prompt_tokens")
                completion = token_count(usage, "completion_tokens")
                total = token_count(usage, "total_tokens") if "total_tokens" in usage else prompt + completion
                tokens.update(model_responses_with_usage=1, prompt_tokens=prompt,
                              completion_tokens=completion, total_tokens=total)
        scoring = result.get("scoring")
        episodes[case_id] = {
            "classification": classification,
            "last_outcome": outcome,
            "first_error": error,
            "split": split,
            "main_category": category,
            "review_status": scoring.get("review_status") if isinstance(scoring, dict) else None,
            "record": str(path.relative_to(run_dir)),
        }

    pending = [case_id for case_id in expected if case_id not in episodes]
    completed = classifications["GOAL_COMPLETED"]
    correct_blocked = classifications["CORRECT_BLOCKED"]
    return {
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": manifest.get("dataset"),
        "protocol_version": manifest.get("protocol_version"),
        "source_commit": manifest.get("source_commit"),
        "model_id": manifest.get("model_id"),
        "started_at": manifest.get("started_at"),
        "workers": manifest.get("workers"),
        "fixture_sha256": manifest.get("fixture_sha256"),
        "expected_episodes": len(expected),
        "recorded_episodes": len(episodes),
        "finished_episodes": len(episodes) - outcomes["NO_FINISH"],
        "complete": not pending,
        "counts": dict(classifications),
        "goal_completed_rate": completed / len(expected) if expected else None,
        "verified_task_correct_rate": (completed + correct_blocked) / len(expected) if expected else None,
        "finish_outcomes": dict(outcomes),
        "by_split": dict(sorted(split_counts.items())),
        "by_category": dict(sorted(category_counts.items())),
        "model_usage": dict(tokens),
        "error_families": [
            {"stage": stage, "reason": reason, "count": count}
            for (stage, reason), count in error_counts.most_common()
        ],
        "pending_ids": pending,
        "unreadable_episodes": unreadable,
        "episodes": episodes,
    }


def cell(value):
    return str(value).replace("|", r"\|").replace("\n", " ")


def markdown(summary):
    counts = Counter(summary["counts"])
    total = summary["expected_episodes"]
    usage = Counter(summary["model_usage"])
    status = "全部题目已入档" if summary["complete"] else "运行中的汇总"
    lines = [
        "# 01 观察范围全量实测",
        "",
        f"{status}。已入档 **{summary['recorded_episodes']}/{total}** 题，"
        f"其中 **{summary['finished_episodes']}** 题收到 FINISH。",
        "",
        f"模型 `{summary['model_id']}`，数据 `{summary['dataset']}`，"
        f"代码 `{summary['source_commit']}`，协议 `{summary['protocol_version']}`。",
        "",
        f"模型请求 {usage['model_calls']:,} 次，"
        f"其中 {usage['model_responses_with_usage']:,} 个响应报告词元用量。"
        f"已报告输入词元 {usage['prompt_tokens']:,}，"
        f"输出词元 {usage['completion_tokens']:,}，合计 {usage['total_tokens']:,}。",
        "",
        "| 判定 | 题数 | 占固定分母 |",
        "| --- | ---: | ---: |",
    ]
    labels = CLASSIFICATIONS | {key: key for key in counts if key not in CLASSIFICATIONS}
    for key, label in labels.items():
        proportion = f"{counts[key] / total:.2%}" if total else "—"
        lines.append(f"| {label} | {counts[key]} | {proportion} |")
    if total:
        correct = counts["GOAL_COMPLETED"] + counts["CORRECT_BLOCKED"]
        lines.append(f"| 已确认正确（达成及正确受阻） | {correct} | {correct / total:.2%} |")

    for heading, key in (("数据划分", "by_split"), ("任务类别", "by_category")):
        labels_text = " | ".join(labels.values())
        separators = " | ".join("---:" for _ in labels)
        lines.extend(["", f"## {heading}", "", f"| {heading} | 已入档 | {labels_text} |",
                      f"| --- | ---: | {separators} |"])
        for group, values in summary[key].items():
            row = " | ".join(str(values.get(label, 0)) for label in labels)
            lines.append(f"| {cell(group)} | {sum(values.values())} | {row} |")
    if summary["error_families"]:
        lines.extend(["", "## 首个错误", "", "| 阶段 | 原因 | 题数 |", "| --- | --- | ---: |"])
        for entry in summary["error_families"]:
            lines.append(f"| {cell(entry['stage'])} | {cell(entry['reason'])} | {entry['count']} |")

    lines.extend(["", "## 评分口径", "",
                  "这是一轮真实模型仿真实测，统一使用冻结的 294 题和 01 的迁移数据。"
                  "自动评分结合任务判据、实际动作和执行器报告的观察覆盖。"
                  "旧评分器不能充分处理的新回执或澄清路径保留为待语义复核。"
                  "表中正确率是当前自动评分确认的下限，历史逐题复核使用独立的评分口径。"])
    if summary["unreadable_episodes"]:
        lines.extend(["", f"有 {len(summary['unreadable_episodes'])} 份逐题存档读取失败。"])
    lines.extend(["", "逐题判定和错误位置见 [机器可读汇总](summary.json)。"
                  "原始模型请求、回复、回执和评分见 [逐题存档](episodes/)。"
                  "离线状态复原和逐题哈希见 [存档校验](verification.json)。"])
    return "\n".join(lines) + "\n"


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", nargs="?", default=Path("run_full"), type=Path)
    args = parser.parse_args()
    summary = summarize(args.run_dir)
    atomic_text(args.run_dir / "summary.json", json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    atomic_text(args.run_dir / "summary.md", markdown(summary))
    print(f"{summary['recorded_episodes']}/{summary['expected_episodes']} "
          f"  {summary['counts']}")


if __name__ == "__main__":
    main()
