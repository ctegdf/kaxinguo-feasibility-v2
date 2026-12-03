"""Paired comparison of two frozen prompt versions on the 294 registered R20 worlds."""
from collections import Counter
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
R23 = ROOT / "R23"
os.environ["R23_BASE_ROOT"] = str(ROOT)
sys.path.insert(0, str(R23))

from experiment_r23 import (
    Experiment as PairedNativeExperiment, HANDOFF, MODELS, R20Experiment, R21, R22,
    R22_KIT_SHA, SAMPLING, check_sources, marker, runtime,
)
from baseline import canonical
from full_experiment import normalized_request
from transport import digest, read, require, wire
from prompt_r24 import apply

VERSION = "R24-R20-fixed294-paired-semantic-prompt-v1"
VARIANTS = ("base", "semantic_r24")
R23_KIT_SHA = "823d6ba8d2d5d7ead0b511a494068414d0e60b955c159caaa1e9d6de32a0fcdc"
HANDOFF_SHA = "9367f2927af3a5bb10f6988a8ccea78b7bfedf8bd791211f4351630626d73655"
INPUTS = ("registration.json", "reference.json", "r20_full_initial_sha256.json", "r23_response_ids.json")


def verify_kit(project):
    """Lock the official tasks/simulator as well as the prompt/transport source."""
    for directory, name, expected in (
        (R22, "KIT_SHA256.json", R22_KIT_SHA),
        (R23, "KIT_SHA256.json", R23_KIT_SHA),
        (HANDOFF, "SHA256.json", HANDOFF_SHA),
    ):
        require(digest((directory / name).read_bytes()) == expected, f"Published baseline lock differs: {directory.name}")
    check_sources()
    for name, expected in read(R23 / "KIT_SHA256.json").items():
        require(digest((R23 / name).read_bytes()) == expected, f"Changed R23 member: {name}")
    for name, expected in read(HANDOFF / "SHA256.json").items():
        if name.startswith("project/"):
            path = project / name.removeprefix("project/")
            require(digest(path.read_bytes()) == expected, f"Changed project member: {name}")
    lock = HERE / "KIT_SHA256.json"
    members = read(lock)
    required = set(INPUTS) | {"prompt_r24.py", "experiment_r24.py", "run_r24.py", "review_r24.py"}
    require(required <= members.keys(), "R24 lock omits a required input")
    for name, expected in members.items():
        require(digest((HERE / name).read_bytes()) == expected, f"Changed R24 member: {name}")
    return digest(lock.read_bytes())


class Experiment(PairedNativeExperiment):
    """Reuse the frozen per-turn native harness and per-lane checkpoint protocol."""

    def __init__(self, rt, endpoints=None, *, synthetic=False):
        kit_sha = verify_kit(rt.project)
        self.rt, self.synthetic, self.stage = rt, synthetic, "full"
        self.parent = R20Experiment(rt, endpoints)
        self.models = self.parent.models
        self.panel, self.ids, self.initial_state = self.parent.panel, self.parent.ids, self.parent.initial_state
        self.reg = read(HERE / "registration.json")
        require(self.reg["panel"] == self.panel and self.reg["registered_ids"] == self.ids
                and self.reg["models"] == list(MODELS) and self.reg["variants"] == list(VARIANTS),
                "R24 preregistration differs from the frozen catalogue")
        expected_strata = {split: [r["test_id"] for r in self.panel if r["split"] == split]
                           for split in {r["split"] for r in self.panel}}
        require(self.reg["strata"] == expected_strata and len(set(self.ids)) == 294, "Incorrect split registration")
        self.lanes = {f"{m}__{v}": {"model_key": m, "variant": v} for m in MODELS for v in VARIANTS}
        self.lane_ids = {lane: self.ids for lane in self.lanes}
        self.configs = {lane: {**self.parent.configs[spec["model_key"]], "run_id": VERSION}
                        for lane, spec in self.lanes.items()}
        self.schedule = []
        for i, key in enumerate(self.ids):
            for j, variant in enumerate(VARIANTS if i % 2 == 0 else VARIANTS[::-1]):
                for model in (MODELS if (i // 2 + j) % 2 == 0 else MODELS[::-1]):
                    self.schedule.append((key, f"{model}__{variant}"))
        require(len(set(self.schedule)) == len(self.schedule) == 1176, "Invalid full schedule")
        archives = [
            read(R21 / "prior_response_ids.json"), read(R22 / "r21_fresh_response_ids.json"),
            read(R23 / "r22_response_ids.json"), read(HERE / "r23_response_ids.json"),
        ]
        self.prior_ids = set().union(*archives)
        require([len(a) for a in archives] == [9226, 1724, 356, 208] and len(self.prior_ids) == 11514,
                "Historical response inventory differs")

        actual = read(HERE / "r20_full_initial_sha256.json")
        require(set(actual) == set(self.ids), "R20 initial request registry differs")
        self.initial_hashes = {lane: {} for lane in self.lanes}
        for key in self.ids:
            paired = {}
            for lane, spec in self.lanes.items():
                model, variant = spec["model_key"], spec["variant"]
                native = self.parent.initial[key][model]
                request = self.variant_request(native, variant)
                sha = digest(wire(request))
                require((sha == actual[key][model]) == (variant == "base"), f"Unexpected first request: {lane}/{key}")
                norm = normalized_request(request)
                require(paired.setdefault(variant, norm) == norm, f"Model inputs differ on first turn: {key}")
                self.initial_hashes[lane][key] = sha
        self.manifest = {
            "experiment": VERSION + ("-SYNTHETIC-ONLY" if synthetic else ""),
            "purpose": "SYNTHETIC_INTEGRATION_ONLY" if synthetic else "FRESH_MODEL_EVALUATION",
            "synthetic": synthetic, "sampling": SAMPLING, "max_decisions": 40, "models": self.models,
            "stage": self.stage, "lanes": self.lanes, "panel": self.panel, "schedule": [list(x) for x in self.schedule],
            "kit_sha256": kit_sha, "handoff_sha256": HANDOFF_SHA, "r23_kit_sha256": R23_KIT_SHA,
            "shared_context_sha256": digest(canonical(rt.shared)),
            "fixture_sha256": self.parent.manifest["fixture_sha256"],
            "initial_request_sha256": self.initial_hashes, "excluded_historical_response_ids": len(self.prior_ids),
        }

    @staticmethod
    def variant_request(native, variant):
        if variant == "base":
            return native
        require(variant == "semantic_r24", "Unknown R24 variant")
        first, *rest = native["messages"]
        candidate = apply(native)
        content = candidate["messages"][0]["content"]
        require(first["role"] == "system" and content != first["content"]
                and candidate == {**native, "messages": [{**first, "content": content}, *rest]},
                "R24 candidate must change only the leading system text")
        return candidate

    def request(self, state, lane):
        spec = self.lanes[lane]
        return self.variant_request(self.parent.request(state, spec["model_key"]), spec["variant"])

    def verification(self):
        return {"kind": "OFFLINE_REQUEST_INVARIANTS", "stage": self.stage, "registered_episodes": len(self.schedule),
                "per_model_per_variant": len(self.ids), "per_split": dict(Counter(p["split"] for p in self.panel)),
                "per_category": dict(Counter(p["category"] for p in self.panel)),
                "exact_r20_initial_requests": 2 * len(self.ids), "candidate_initial_requests_checked": 2 * len(self.ids),
                "excluded_historical_response_ids": len(self.prior_ids), "new_model_calls": 0, "model_accuracy": None}
