"""Verify the transferred files and reproduce task-level counts from adjudications."""
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GOOD = {"GOAL_COMPLETED", "CORRECT_BLOCKED"}
MODELS = ("qwen36", "qwen35")


def read_rows(relative):
    with (ROOT / relative).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def by_category(title, rows, expected):
    for model, totals in zip(MODELS, expected, strict=True):
        group = [row for row in rows if row["model"] == model]
        assert len({row["test_id"] for row in group}) == len(group)
        cells = []
        for category in "SAB":
            subset = [row for row in group if row["category"] == category]
            cells.append((sum(row["classification"] in GOOD for row in subset), len(subset)))
        assert cells == totals, (title, model, cells)
        print(title, model, *[f"{c}={n}/{d}" for c, (n, d) in zip("SAB", cells)],
              f"合计={sum(n for n, _ in cells)}/{len(group)}")


def main():
    hashes = json.loads((ROOT / "SHA256.json").read_text(encoding="utf-8"))
    for name, expected in hashes.items():
        with (ROOT / name).open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == expected, name
    print(f"文件校验通过，共 {len(hashes)} 项")
    r20 = read_rows("evidence/R20_AUDIT/R20_case_verdicts.csv")
    r21 = read_rows("evidence/R21_AUDIT/cases.csv")
    assert len(r20) == 588 and len(r21) == 448
    by_category("R20全量", r20, [[(65, 78), (37, 82), (86, 134)], [(67, 78), (34, 82), (76, 134)]])
    by_category("R20开发", [r for r in r20 if r["split"] == "development"],
                [[(42, 49), (23, 45), (37, 58)], [(41, 49), (18, 45), (32, 58)]])
    by_category("R21开发", [r for r in r21 if r["variant"] == "combined"],
                [[(42, 49), (24, 45), (36, 58)], [(43, 49), (18, 45), (30, 58)]])
    pilot = set(json.loads((ROOT / "tools/r21/registration.json").read_text())["ablation_ids"])
    for model, expected in zip(MODELS, [[8, 9, 9, 11], [6, 5, 8, 9]], strict=True):
        scores = []
        for variant in ("base", "ask", "delivery", "combined"):
            rows = [r for r in r21 if r["model"] == model and r["variant"] == variant and r["test_id"] in pilot]
            assert len(rows) == 24 and {r["test_id"] for r in rows} == pilot
            scores.append(sum(r["classification"] in GOOD for r in rows))
        assert scores == expected
        print("R21同24题", model, "base / ask / delivery / combined", scores)


if __name__ == "__main__":
    main()
