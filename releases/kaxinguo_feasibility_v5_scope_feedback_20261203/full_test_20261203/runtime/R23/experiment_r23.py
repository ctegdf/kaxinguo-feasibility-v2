"""Registered R23 pilot on the frozen R20 simulator and transport."""
from collections import Counter
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
BASE = Path(os.environ.get("R23_BASE_ROOT", HERE.parent)).resolve()
R22 = BASE / "R22"
HANDOFF = BASE / "handoff"
os.environ["R22_HANDOFF"] = str(HANDOFF)
sys.path.insert(0, str(R22))

from experiment_r22 import MODELS, R21, R20Experiment, SAMPLING, check_sources, marker, runtime
from full_experiment import normalized_request
from baseline import NativeBridge, canonical
from transport import digest, read, require, wire
from planner_r23 import Planner, VARIANTS
from anchor_policy import public_note

VERSION = "R23-R20-bound-return-anchor-paired-pilot-v1"
R22_KIT_SHA = "a0f49a46983bbaca92a0afe0f15775d1902c359c32c18a1179e4d3ff54b9e3ad"
INPUTS = ("registration.json", "r22_response_ids.json", "REVIEW.md", "selection_evidence.csv")


class Experiment:
    def __init__(self, rt, endpoints=None, *, synthetic=False):
        require(digest((R22 / "KIT_SHA256.json").read_bytes()) == R22_KIT_SHA, "Unexpected R22 kit")
        check_sources()
        kit = HERE / "KIT_SHA256.json"
        if kit.is_file():
            for name, sha in read(kit).items():
                require(digest((HERE / name).read_bytes()) == sha, f"Changed R23 kit member: {name}")
        self.stage, self.rt, self.synthetic = "pilot", rt, synthetic
        self.parent = R20Experiment(rt, endpoints)
        self.models = self.parent.models
        self.planner = Planner(rt.project, builder=self.parent.builder, models=self.models)
        self.reg = read(HERE / "registration.json")
        census = [row for row in self.parent.panel if row["split"] == "development"]
        self.pilot = self.reg["pilot_ids"]
        self.ids = self.pilot
        self.panel = [row for row in census if row["test_id"] in self.ids]
        require(self.reg["development"] == census and self.ids == self.reg["ablation_ids"]
                and self.reg["models"] == list(MODELS) and self.reg["variants"] == list(VARIANTS)
                and len(self.ids) == len(set(self.ids)) == len(self.panel) == 12
                and Counter(r["category"] for r in self.panel) == {"S": 2, "A": 3, "B": 7}
                and set(self.reg["primary_ids"]) <= set(self.reg["affected_initial_ids"]) <= set(self.ids),
                "Pilot registration differs from the frozen development catalogue")
        self.lanes = {f"{m}__{v}": {"model_key": m, "variant": v} for m in MODELS for v in VARIANTS}
        self.lane_ids = {lane: self.ids for lane in self.lanes}
        self.configs = {lane: {**self.parent.configs[spec["model_key"]], "run_id": VERSION}
                        for lane, spec in self.lanes.items()}
        self.schedule = []
        for i, key in enumerate(self.ids):
            for j, variant in enumerate(VARIANTS if i % 2 == 0 else VARIANTS[::-1]):
                for model in (MODELS if (i // 2 + j) % 2 == 0 else MODELS[::-1]):
                    self.schedule.append((key, f"{model}__{variant}"))
        require(len(set(self.schedule)) == len(self.schedule) == 48, "Invalid 2 × 2 schedule")
        ids = [read(R21 / "prior_response_ids.json"), read(R22 / "r21_fresh_response_ids.json"),
               read(HERE / "r22_response_ids.json")]
        self.prior_ids = set().union(*ids)
        require([len(i) for i in ids] == [9226, 1724, 356] and len(self.prior_ids) == 11306,
                "Historical response inventory mismatch")
        self.initial_state = {key: self.parent.initial_state[key] for key in self.ids}
        actual = read(R21 / "r20_actual_initial_hashes.json")
        self.initial_hashes = {lane: {} for lane in self.lanes}
        for key, state in self.initial_state.items():
            normalized = {}
            for lane, spec in self.lanes.items():
                model, variant = spec["model_key"], spec["variant"]
                request = self.request(state, lane)
                sha = digest(wire(request))
                if variant == "base":
                    require(sha == actual[key][model], f"R20 first request differs: {model}/{key}")
                else:
                    require((sha != actual[key][model]) == (key in self.reg["affected_initial_ids"]),
                            f"Candidate initial activation mismatch: {model}/{key}")
                require(normalized.setdefault(variant, normalized_request(request)) == normalized_request(request),
                        f"Paired inputs differ across models: {variant}/{key}")
                self.initial_hashes[lane][key] = sha
        sources = sorted({*HERE.glob("*.py"), *(HERE / name for name in INPUTS)})
        self.manifest = {
            "experiment": VERSION + ("-SYNTHETIC-ONLY" if synthetic else ""),
            "purpose": "SYNTHETIC_INTEGRATION_ONLY" if synthetic else "FRESH_MODEL_EVALUATION",
            "synthetic": synthetic, "models": self.models, "sampling": SAMPLING, "max_decisions": 40,
            "lanes": self.lanes, "pilot_ids": self.ids, "pilot_schedule": [list(x) for x in self.schedule],
            "development_panel": self.panel, "source_sha256": {p.name: digest(p.read_bytes()) for p in sources},
            "frozen_r22_kit_sha256": R22_KIT_SHA,
            "r23_kit_sha256": digest(kit.read_bytes()) if kit.exists() else None,
            "shared_context_sha256": digest(canonical(rt.shared)),
            "base_system_sha256": digest(self.parent.system.encode()),
            "fixture_sha256": {k: self.parent.manifest["fixture_sha256"][k] for k in self.ids},
            "initial_request_sha256": self.initial_hashes, "excluded_historical_response_ids": len(self.prior_ids),
        }

    def request(self, state, lane):
        spec = self.lanes[lane]
        model, variant = spec["model_key"], spec["variant"]
        base = self.parent.request(state, model)
        request = self.planner.build(state, model=model, variant=variant)
        suffix = public_note(state, self.planner.valid_locations) if variant != "base" else ""
        first, *rest = base["messages"]
        expected = {**base, "messages": [{**first, "content": first["content"] + suffix}, *rest]}
        require(request == expected, f"Request drift beyond the registered anchor suffix: {lane}")
        return request

    def store_config(self, lane):
        return SimpleNamespace(manifest={**self.manifest, **self.models[self.lanes[lane]["model_key"]], "arm": lane},
                               cfg=self.configs[lane], reg={"schedule": self.lane_ids[lane]})

    def episode(self, key, lane, exchange, *, on_interrupted=None):
        require(key in self.lane_ids[lane], "Unregistered episode")
        harness = self.rt.h
        bridge = NativeBridge(key, exchange)
        previous_request, previous_first, previous_run = harness.make_request, harness.expected_first_request, harness.RUN

        def first(cfg, arm, cid):
            initial = self.request(self.initial_state[cid], lane)
            require(digest(wire(initial)) == self.initial_hashes[lane][cid], "Frozen first request changed")
            return initial

        harness.make_request = lambda state, shared, cfg, system: self.request(state, lane)
        harness.expected_first_request = first
        try:
            with TemporaryDirectory(prefix="r23-native-") as tmp:
                harness.RUN = Path(tmp)
                harness.STOP_REQUESTS.clear()
                try:
                    trace = harness.run_arm(lane, key, self.parent.cases[key], self.configs[lane], self.rt.shared,
                                            self.parent.system, bridge)
                except harness.SystemicPause:
                    path = harness.RUN / "trajectories" / lane / key / "in_progress.json"
                    if on_interrupted and path.is_file():
                        on_interrupted(read(path))
                    if bridge.failure is not None:
                        raise bridge.failure
                    raise
        finally:
            harness.make_request, harness.expected_first_request, harness.RUN = previous_request, previous_first, previous_run
            harness.STOP_REQUESTS.clear()
        require(bridge.turn == trace["model_calls"] == len(trace["turns"]) and not trace["is_mock"]
                and trace["unexecuted_suffix_scored"] is False, "Invalid native episode accounting")
        return trace

    def verification(self):
        return {"kind": "OFFLINE_REQUEST_INVARIANTS", "stage": self.stage, "pilot_episodes": len(self.schedule),
                "pilot_per_model_per_variant": len(self.ids), "pilot_SAB": dict(Counter(p["category"] for p in self.panel)),
                "exact_r20_initial_requests": len(self.ids) * len(MODELS),
                "candidate_initial_requests_checked": len(self.ids) * len(MODELS),
                "candidate_changed_initial_worlds": self.reg["affected_initial_ids"],
                "excluded_historical_response_ids": len(self.prior_ids), "new_model_calls": 0, "model_accuracy": None}
