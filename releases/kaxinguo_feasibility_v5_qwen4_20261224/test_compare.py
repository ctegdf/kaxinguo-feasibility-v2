"""Offline checks for paired counting and secondary-review separation."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import compare
from compare import compare_groups, first_difference, pair, reviewed

GOAL = "GOAL_COMPLETED"
BLOCKED = "CORRECT_BLOCKED"
REVIEW = "SEMANTIC_REVIEW"
ERROR = "MODEL_ERROR"
ENV = "ENVIRONMENT_OR_PARSER"


class ComparisonTests(unittest.TestCase):
    def test_transitions_are_paired(self):
        changes = pair([GOAL, BLOCKED, ERROR, REVIEW, ENV, GOAL],
                       [BLOCKED, REVIEW, GOAL, BLOCKED, ERROR, ERROR])
        self.assertEqual(changes["delta"], 0)
        self.assertEqual((changes["gains"], changes["losses"]), (2, 2))
        self.assertEqual((changes["direct_gains"], changes["direct_losses"]), (1, 1))
        self.assertEqual(sum(changes["transitions"].values()), 6)

    def test_partial_pair_rejected(self):
        with self.assertRaises(ValueError):
            pair([GOAL], [])

    def test_length_filter_uses_union(self):
        ok = {"status": GOAL, "truncated": False}
        lost = {"status": ERROR, "truncated": True}
        other = {"status": ERROR, "truncated": False}
        a = dict(enumerate([ok, ok, other, lost, lost]))
        b = dict(enumerate([ok, lost, ok, ok, lost]))
        changes = compare_groups(a, b, list(a))
        self.assertEqual(changes["n"], 5)
        self.assertEqual(changes["uncut_only"]["n"], 2)
        self.assertEqual(changes["uncut_only"]["delta"], 1)
        self.assertEqual(changes["losses_to_limit"], [1])
        self.assertEqual(changes["gains_from_limit"], [3])

    def test_supplement_does_not_overwrite_primary(self):
        verdict = {"verdict": "PASS"}
        row = {"status": REVIEW, "outcome": "blocked", "review": verdict}
        self.assertEqual(reviewed(row), BLOCKED)
        self.assertEqual(row["status"], REVIEW)
        verdict["verdict"] = "UNSURE"
        self.assertEqual(reviewed(row), REVIEW)
        verdict["verdict"] = "FAIL"
        self.assertEqual(reviewed(row), ERROR)
        self.assertEqual(reviewed({"status": ENV}), ENV)

    def test_archived_comparison_and_csvs(self):
        metrics, groups, ids = compare.build(compare.GROUPS)
        self.assertEqual((len(ids), metrics["matched_first_requests"], metrics["unique_response_ids"]),
                         (294, 294, 4866))
        with TemporaryDirectory() as tmp:
            with patch.object(compare, "ROOT", Path(tmp)):
                compare.export(metrics, groups, ids)
            for name in ("comparison.json", "逐题对照.csv", "逐题变化.csv", "轨迹明细.csv", "补充复核.csv"):
                self.assertEqual(compare.digest(Path(tmp) / name), compare.digest(compare.ROOT / name), name)

    def test_display_sequence_change(self):
        self.assertEqual(first_difference(["A", "B"], ["A", "C"]), 2)
        self.assertEqual(first_difference(["A"], ["A", "B"]), 2)
        self.assertIsNone(first_difference(["A"], ["A"]))


if __name__ == "__main__":
    unittest.main()
