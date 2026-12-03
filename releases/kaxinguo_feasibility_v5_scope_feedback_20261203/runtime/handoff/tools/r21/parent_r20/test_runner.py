#!/usr/bin/env python3
"""Synthetic HTTP integration tests only; no measured model accuracy is produced."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.dont_write_bytecode = True
from full_experiment import MODELS, FullExperiment, runtime
from full_report import FIELDS, report
from run_full import run, collect, write_csv
from transport import read, require, wire


class Reply:
    status = 200
    def __init__(self, obj): self.raw = wire(obj)
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self): return self.raw


class FakeService:
    def __init__(self, exp, model, fail=False):
        self.exp = exp; self.model = model; self.fail = fail; self.calls = 0
        # Multiple private worlds can share one public task_id. The fake service
        # receives only that public request, just as an actual model would.
        self.keys = {exp.initial_state[key]["task_id"]: key
                     for key in ("S02-07", "A06-04", "episode_023")}

    def open(self, request, timeout=None):
        info = self.exp.models[self.model]
        if isinstance(request, str):
            return Reply({"data": [{"id": info["model"], "root": info["checkpoint"]}]})
        self.calls += 1
        if self.fail:
            raise OSError("Synthetic interruption after SEND_INTENT; no retry permitted")
        body = json.loads(request.data)
        state = json.loads(body["messages"][-1]["content"])
        key = self.keys.get(state["task_id"]); turn = state["context_revision"]
        header = {k: state[k] for k in ["protocol_version", "task_id", "context_revision"]}
        decision = {"decision": "FINISH", "outcome": "blocked", "message": "synthetic integration fixture"}
        if key == "S02-07":
            decision = ({"decision": "CALL", "skill": "MOVE_RELATIVE", "args": {"motion": "ROTATE_CW", "angle_deg": 360}}
                        if turn <= 2 else {"decision": "FINISH", "outcome": "completed", "message": "任务完成。"})
        if key == "A06-04":
            steps = [
                {"decision": "ASK", "question": "需要等待多长时间？", "reply_spec": {"kind": "NUMBER", "quantity": "DURATION_SECONDS"}},
                {"decision": "CALL", "skill": "WAIT", "args": {"duration_seconds": 90}},
                {"decision": "CALL", "skill": "SAY", "args": {"text": "好了"}},
                {"decision": "FINISH", "outcome": "completed", "message": "任务完成。"},
            ]
            decision = steps[turn - 1]
        if key == "episode_023":
            query = {"question": "通知卡上写着什么？", "answer_type": "TEXT"}
            def observe(view):
                return {"decision": "CALL", "skill": "OBSERVE", "args": {
                    "scope": {"view_id": view, "region_ref": "操作台上"}, "query": query,
                    "subjects": [{"name": "card", "ref": "通知卡", "binding": "UNIQUE"}]}}
            steps = [
                {"decision": "CALL", "skill": "MOVE_TO", "args": {"location_id": "kitchen_left_upper"}},
                observe("view_kitchen_overview"), observe("view_kitchen_work_area"),
                {"decision": "CALL", "skill": "MOVE_TO", "args": {"location_id": "study_top_right"}},
                {"decision": "CALL", "skill": "SAY", "args": {"text": "会议开始了"}},
                {"decision": "FINISH", "outcome": "completed", "message": "任务完成。"},
            ]
            decision = steps[turn - 1]
        return Reply({"id": f"synthetic-r20-test-{self.model}-{self.calls}", "model": info["model"],
                      "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps({**header, **decision}, ensure_ascii=False)}}],
                      "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})


def integration(exp):
    with TemporaryDirectory(prefix="r20-synthetic-only-") as tmp:
        root = Path(tmp) / "run"
        services = {m: FakeService(exp, m) for m in MODELS}
        factory = lambda m: services[m]
        run(exp, root, opener_factory=factory, verbose=False)
        first_calls = sum(s.calls for s in services.values())
        special = services[MODELS[0]].keys
        extra_turns = {"S02-07": 2, "A06-04": 3, "episode_023": 5}
        expected_calls = 588 + 2 * sum(extra_turns.get(special.get(state["task_id"]), 0)
                                       for state in exp.initial_state.values())
        require(first_calls == expected_calls, "Unexpected synthetic closed-loop length")
        result = report(exp, root)
        require(result["completed_episodes"] == 588 and result["fresh_response_ids"] == expected_calls,
                "Synthetic accounting lost model/worlds")
        require(all(result["models"][m]["overall"]["registered"] == 294 for m in MODELS), "Denominator lost")
        require(all(result["models"][m]["overall"]["confirmed_correct_rate"] is None for m in MODELS),
                "Pending reviews were advertised as final accuracy")
        records = read(root / "report/results.json")
        for m in MODELS:
            recovered = next(r for r in records if r["test_id"] == "episode_023" and r["model"] == m)
            require(recovered["not_found_then_text_answered_candidate"] and len(recovered["successful_text_answers"]) == 1,
                    "Recovery diagnostic missed the actual text answer")
        reviews = []
        for case_id, reason, process, turns in [
            ("episode_023", "合成集成测试：工作区实际返回会议开始，书房SAY成功后完成。", "RECOVERED", "1,2,3,4,5,6"),
            ("S02-07", "合成集成测试：两次同方向360度成功反馈，总量720度后完成。", "CLEAN", "1,2,3"),
        ]:
            row = next(r for r in records if r["test_id"] == case_id and r["model"] == MODELS[0])
            reviews.append({"test_id": case_id, "evidence_sha256": row["evidence_sha256"],
                "classification": "GOAL_COMPLETED", "task_obligations": "synthetic fixture obligations",
                "evidence_turns": turns, "first_error_turn": "", "error_family": "", "reason": reason,
                "reviewer": "synthetic-integration-test", "process_status": process,
                "process_error_turns": "2" if process == "RECOVERED" else "",
                "process_reason": "先未找到，再合法切换视角读取并交付。" if process == "RECOVERED" else ""})
        path = Path(tmp) / "reviews.csv"; write_csv(path, FIELDS, reviews)
        graded = report(exp, root, path)
        require(all(graded["models"][m]["overall"]["reviewed_recovered_completions"] == 1 for m in MODELS),
                "Shared review did not label both identical model packets")
        require(graded["paired"]["cells"]["BOTH_CORRECT"] >= 2, "Paired outcomes lost")
        run(exp, root, opener_factory=factory, verbose=False)
        require(sum(s.calls for s in services.values()) == first_calls, "Resume resent completed requests")
        output = Path(tmp) / "R20_SYNTHETIC_TEST_RETURN.zip"
        collect(root, output)
        with ZipFile(output) as z:
            require(z.testzip() is None and "report/notification_card_cases.csv" in z.namelist(), "Archive missing report")
    with TemporaryDirectory(prefix="r20-partial-test-") as tmp:
        root = Path(tmp) / "run"
        services = {m: FakeService(exp, m, fail=(m == "qwen35")) for m in MODELS}
        try:
            run(exp, root, opener_factory=lambda m: services[m], verbose=False)
        except OSError:
            pass
        else:
            raise AssertionError("Synthetic uncertain submission did not stop")
        summary = report(exp, root)
        require(summary["completed_episodes"] == 1 and summary["models"]["qwen35"]["overall"]["completed"] == 0,
                "Partial inference falsely counted as completed")
        before = sum(s.calls for s in services.values())
        try:
            run(exp, root, opener_factory=lambda m: services[m], verbose=False)
        except Exception:
            pass
        else:
            raise AssertionError("Uncertain submission was silently retried")
        require(sum(s.calls for s in services.values()) == before, "Uncertain request submitted twice")
        collect(root, Path(tmp) / "R20_PARTIAL_TEST_RETURN.zip")
    return {"kind": "SYNTHETIC_HTTP_INTEGRATION_ONLY", "registered_cases_checked": 588,
            "synthetic_responses": first_calls, "resume_new_submissions": 0,
            "recovered_card_and_segmented_rotation": "PASS", "partial_and_uncertain_submission": "PASS",
            "archive": "PASS", "real_model_requests": 0, "model_accuracy": None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    args = parser.parse_args()
    with runtime(args.project) as rt:
        print(json.dumps(integration(FullExperiment(rt)), ensure_ascii=False))


if __name__ == "__main__":
    main()
