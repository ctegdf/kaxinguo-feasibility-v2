"""Check the preserved stage 03 sessions without opening a model connection."""
import json
import unittest
from collections import Counter
from pathlib import Path

from interactive_session import replay_record

EVIDENCE = Path(__file__).resolve().parent / "evidence/03"


class SessionReplayTests(unittest.TestCase):
    def test_browser_reports(self) -> None:
        counts: Counter[str] = Counter()
        deviations = []
        seen: set[str] = set()
        for report in sorted(EVIDENCE.rglob("browser-acceptance-*.json")):
            data = json.loads(report.read_text(encoding="utf-8"))
            for case in data["cases"]:
                with self.subTest(report=report, case=case["name"]):
                    path = report.parent / case["record_path"]
                    saved = json.loads(path.read_text(encoding="utf-8"))
                    self.assertEqual(saved["id"], case["session_id"])
                    self.assertNotIn(saved["id"], seen)
                    seen.add(saved["id"])
                    self.assertEqual(saved["mode"], case["mode"])
                    counts[saved["model"] if saved["mode"] == "live" else "fixed"] += 1
                    for image in case.get("screenshots", []):
                        self.assertTrue((report.parent / image).is_file(), image)
                    replay = replay_record(path)
                    self.assertTrue(replay["ok"], replay["differences"])
                    original = data["offline_replays"][case["name"]]
                    self.assertTrue(original["ok"])
                    for key, value in original["result"].items():
                        self.assertEqual(replay[key], value, key)
                    if case["first_deviation"]:
                        deviations.append((case["name"], case["first_deviation"]["step"], replay["status"]))
        self.assertEqual(counts, {"fixed": 29, "qwen36": 12, "qwen35": 3})
        # A faithful replay can also reproduce an unfinished task.
        self.assertEqual(deviations, [("live_cups_no", 4, "EXECUTING")])

    def test_cli_and_six_skills(self) -> None:
        cli = list(EVIDENCE.glob("**/cli-sessions/*/session.json"))
        self.assertEqual(len(cli), 2)
        for path in cli:
            replay = replay_record(path)
            self.assertTrue(replay["ok"], replay["differences"])
            self.assertEqual(replay["effect_counts"], {"MOVE_TO": 1, "OBSERVE": 1, "SAY": 1})
        replay = replay_record(EVIDENCE / "history/02_bench/six-skills-session.json")
        self.assertTrue(replay["ok"], replay["differences"])
        skills = ("MOVE_TO", "FOLLOW", "MOVE_RELATIVE", "WAIT", "OBSERVE", "SAY")
        self.assertEqual(replay["effect_counts"], dict.fromkeys(skills, 1))


if __name__ == "__main__":
    unittest.main()
