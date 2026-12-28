"""Verify a scored fixed294 archive with frozen code and an offline HTTP transport."""

import argparse
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kaxinguo_feasibility_v5_scope_feedback_20261203" / "full_test_20261203"))
import run_full_scope as frozen
from live_model import wire


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


class RecordedTransport:
    """Feed archived server replies to the original LiveModel parser, in order."""

    def __init__(self, turns, model_id, seen):
        self.turns = iter(turns)
        self.model_id = model_id
        self.seen = seen

    def open(self, request, timeout):
        for turn in self.turns:
            step = turn["step"]
            require(wire(turn["request"]) == request.data, f"request differs at step {step}")
            if turn["stage"] in {"service", "request"}:
                require(turn.get("feedback") is None and "output" not in turn,
                        f"unexpected execution at interrupted step {step}")
                continue
            reply = turn["response"]
            require(reply["model"] == self.model_id and not reply.get("mock_notice"),
                    f"unexpected response model at step {step}")
            response_id = reply["id"]
            require(isinstance(response_id, str) and response_id and response_id not in self.seen,
                    f"missing or repeated response ID at step {step}")
            self.seen.add(response_id)
            return BytesIO(wire(reply))
        raise ValueError("missing response before termination")


def verify_case(path, scratch, case, row, shared, planner, model, seen):
    original = frozen.load(path)
    turns = original["turns"]
    model._opener = RecordedTransport(turns, model.model_id, seen)
    # Run the original capture and scoring paths entirely in a temporary directory.
    for score_only in (False, True):
        frozen.episode(case, row, shared, planner, model, scratch, score_only)
    require(next(model._opener.turns, None) is None, "extra turn after termination")
    replayed = frozen.load(scratch)
    for key in ("case", "final_state", "result"):
        require(original[key] == replayed[key], f"replayed {key} differs")
    executed = [t for t in turns if t["stage"] not in {"service", "request"}]
    for recorded, replay in zip(executed, replayed["turns"], strict=True):
        for turn in (recorded, replay):
            turn.pop("latency_seconds", None)
        require(recorded == replay, f"turn differs at step {recorded['step']}")
    return original


def verify(run):
    manifest = frozen.load(run / "manifest.json")
    # The published repeat runners use the repository layout and local endpoints.
    scripts = Path(__file__).resolve().parent
    if manifest["runner_sha256"] == digest(scripts / "capture/run.py"):
        scripts = scripts / "capture"
    require(manifest["runner_sha256"] == digest(scripts / "run.py"), "runner mismatch")
    migration = frozen.ROOT / "evidence/01"
    overlay_path = migration / "fixture_overlays.json"
    fixtures = frozen.load(frozen.FIXTURES)
    overlays = frozen.load(overlay_path)["cases"]
    rows = {row["new_id"]: row for row in frozen.load(migration / "case_migration.json")["cases"]}
    ids = sorted(overlays)
    require(len(ids) == 294 and set(ids) == set(rows) == set(fixtures), "invalid frozen data")
    require(all(row["replay"]["status"] == "PASS" for row in rows.values()), "migration failed")
    for key, value in {
        "case_ids": ids,
        "dataset": frozen.DATASET,
        "protocol_version": frozen.SCOPE_VERSION,
        "source_commit": frozen.load(frozen.ROOT / "run_full/manifest.json")["source_commit"],
        "fixture_sha256": digest(frozen.FIXTURES),
        "overlays_sha256": digest(overlay_path),
    }.items():
        require(manifest[key] == value, f"manifest mismatch for {key}")
    for name, expected in manifest.get("source_hashes", {}).items():
        require(digest(frozen.ROOT / name) == expected, f"frozen source changed: {name}")
    if "service" in manifest:
        require(any(model["id"] == manifest["model_id"] and model["root"] == manifest["checkpoint"]
                    for model in manifest["service"]["data"]), "model metadata mismatch")
    episodes = run / "episodes"
    require({p.name for p in episodes.glob("*.json.gz")} == {f"{i}.json.gz" for i in ids},
            "unexpected or missing episode files")
    if (run / "thinking.json").exists():
        import scope_prompt
        config = frozen.load(run / "thinking.json")
        expected = dict(scope_prompt.SAMPLING, chat_template_kwargs={"enable_thinking": True})
        require(config["sampling"] == expected, "unexpected thinking settings")
        require(config["adapter_sha256"] == digest(scripts / "thinking.py"), "adapter mismatch")
        scope_prompt.SAMPLING = expected
    planner = frozen.Planner(frozen.PROJECT)
    model = frozen.LiveModel("qwen36", endpoint="http://offline.invalid/v1")
    model.model_id = manifest["model_id"]
    planner.base.models["qwen36"]["model"] = model.model_id
    shared = frozen.scope_context(planner.base.builder.shared)
    seen: set[str] = set()
    hashes: dict[str, str] = {}
    verdicts: Counter[str] = Counter()
    stages: Counter[str] = Counter()
    retries: Counter[str] = Counter()
    coverage: Counter[str] = Counter()
    reviews: Counter[str] = Counter()
    requests = accepted = 0
    with TemporaryDirectory() as scratch:
        for case_id in ids:
            case = {**fixtures[case_id], **overlays[case_id]}
            case.pop("reference_trace_migrated", None)
            case.pop("migrated_bt_reference", None)
            path = episodes / f"{case_id}.json.gz"
            try:
                record = verify_case(path, Path(scratch) / f"{case_id}.json", case,
                                     rows[case_id], shared, planner, model, seen)
            except Exception as error:
                raise ValueError(f"{case_id}: {error}") from error
            hashes[path.name] = digest(path)
            result = record["result"]
            verdicts[result["classification"]] += 1
            reviews.update((result["scoring"] or {}).get("review_reasons", []))
            for turn in record["turns"]:
                requests += 1
                stage = turn["stage"]
                if stage in {"service", "request"}:
                    retries[stage] += 1
                elif stage != "accepted":
                    stages[stage] += 1
                else:
                    accepted += 1
                    if turn["output"].get("skill") == "OBSERVE":
                        data = turn["feedback"].get("data") or {}
                        coverage[data.get("coverage", {}).get("status", "UNKNOWN")] += 1
    return dict(model_id=model.model_id, verified_episodes=len(hashes), counts=verdicts,
                requests=requests, unique_model_responses=len(seen), interrupted_attempts=retries,
                replayed_accepted_turns=accepted, halt_stage_counts=stages,
                observation_coverage_counts=coverage, review_reasons_after_finish=reviews,
                episode_sha256=hashes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.run_dir), ensure_ascii=False, indent=2))
