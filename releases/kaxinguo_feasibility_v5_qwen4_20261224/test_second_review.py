"""Check the archived second-review workbook, its CSV views and the original runs."""
import csv
import unittest
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
CORRECT = {"达成", "正确受阻"}
LABELS = {"待复核": "待核", "输出截断": "截断", "环境或解析": "环境"}
Sheet = dict[int, dict[str, str]]


def sheet(book: ZipFile, index: int) -> Sheet:
    """Read the inline strings and cached formula results in this workbook."""
    xml = ElementTree.fromstring(book.read(f"xl/worksheets/sheet{index}.xml"))
    data = {}
    for row in xml.findall(".//{*}row"):
        cells = {}
        for cell in row.findall("{*}c"):
            value = cell.findtext("{*}v")
            if cell.get("t") == "inlineStr":
                value = "".join(t.text or "" for t in cell.iterfind(".//{*}t"))
            if value is not None:
                cells[cell.attrib["r"].rstrip("0123456789")] = value
        if cells:
            data[int(row.attrib["r"])] = cells
    return data


def records(name: str) -> list[dict[str, str]]:
    with (ROOT / name).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class SecondReviewTests(unittest.TestCase):
    summary: Sheet
    paired: Sheet
    details: Sheet
    cases: dict[str, dict[str, str]]
    groups: dict[str, str]

    @classmethod
    def setUpClass(cls) -> None:
        with ZipFile(ROOT / "Qwen_二审对比.xlsx") as book:
            cls.summary, cls.paired, cls.details = (sheet(book, i) for i in (1, 2, 3))
        cls.cases = {r["B"]: r for n, r in cls.paired.items() if n >= 7}
        cls.groups = {cls.paired[6][col]: col for col in "FGHI"}

    def test_csv_views(self) -> None:
        for name, rows, columns in [
            ("二审逐题对照.csv", self.paired, "BCDEFGHI"),
            ("二审复核明细.csv", self.details, "BCDEFGHIJKLMN"),
        ]:
            with (ROOT / name).open(encoding="utf-8-sig", newline="") as stream:
                expected = [[rows[n][k] for k in columns] for n in range(6, max(rows) + 1)]
                self.assertEqual(list(csv.reader(stream)), expected, name)

    def test_every_review_matches_one_episode(self) -> None:
        traces = {(r["题号"], r["模型与思考"]): r for r in records("轨迹明细.csv")}
        previous = {r["题号"]: r for r in records("逐题对照.csv")}
        self.assertEqual((len(self.cases), len(self.groups), len(traces)), (294, 4, 1176))
        for n, row in self.details.items():
            if n < 7:
                continue
            task, group = row["B"], row["C"]
            case, trace = self.cases[task], traces.pop((task, group))
            meta = (trace["类别"], trace["数据划分"], trace["用户指令"])
            self.assertEqual((case["C"], case["D"], case["E"]), meta)
            self.assertEqual((row["D"], row["E"], row["L"]), meta)
            self.assertEqual(row["N"], trace["存档"])
            self.assertTrue((ROOT / row["N"]).is_file())
            self.assertEqual(row["H"], case[self.groups[group]])
            self.assertTrue(row["K"].strip())
            auto, prior = trace["自动判定"], previous[task]["补充复核后 " + group]
            self.assertEqual(row["F"], LABELS.get(auto, auto))
            # The earlier supplemental CSV counted output truncations as model errors.
            if auto == "输出截断":
                self.assertEqual(prior, "模型错误")
                prior = "截断"
            self.assertEqual(row["G"], LABELS.get(prior, prior))
        self.assertFalse(traces)

    def test_totals_and_splits(self) -> None:
        for n in range(8, 12):
            row = self.summary[n]
            group = row["B"].removeprefix("Qwen")
            reviews = [v for i, v in self.details.items() if i >= 7 and v["C"] == group]
            self.assertEqual(len(reviews), int(row["C"]))
            totals = [sum(v[col] in CORRECT for v in reviews) for col in "FGH"]
            self.assertEqual(totals, [int(row[k]) for k in "DEF"])
            self.assertAlmostEqual(totals[2] / 294, float(row["G"]))
            self.assertEqual(totals[2] - totals[1], int(row["H"]))
            counts = Counter(v["H"] for v in reviews)
            self.assertEqual(counts, Counter({self.summary[7][k]: int(row[k]) for k in "IJKLMN"}))

        for n in range(16, 22):
            row = self.summary[n]
            cases = [r for r in self.cases.values() if row["B"] in (r["C"], r["D"])]
            self.assertEqual(len(cases), int(row["C"]))
            for number, rate in zip("DFHJ", "EGIK"):
                verdict = self.groups[self.summary[15][number]]
                correct = sum(r[verdict] in CORRECT for r in cases)
                self.assertEqual(correct, int(row[number]))
                self.assertAlmostEqual(correct / len(cases), float(row[rate]))

    def test_paired_differences(self) -> None:
        for n in range(25, 29):
            row = self.summary[n]
            a, b = (self.groups[row[k].removeprefix("Qwen")] for k in "BC")
            pairs = [(r[a] in CORRECT, r[b] in CORRECT) for r in self.cases.values()]
            gains, losses = pairs.count((False, True)), pairs.count((True, False))
            self.assertEqual([sum(side) for side in zip(*pairs)], [int(row[k]) for k in "DE"])
            self.assertEqual([gains, losses, gains - losses], [int(row[k]) for k in "FGH"])
            self.assertAlmostEqual(100 * (gains - losses) / len(pairs), float(row["I"]))


if __name__ == "__main__":
    unittest.main()
