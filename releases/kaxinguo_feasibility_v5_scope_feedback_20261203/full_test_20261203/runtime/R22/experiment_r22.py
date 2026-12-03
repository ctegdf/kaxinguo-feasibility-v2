"""R22's registered paired experiment, using the frozen R20 simulator and wire format."""
from collections import Counter
from copy import copy
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
_candidates = ([Path(os.environ["R22_HANDOFF"])] if os.environ.get("R22_HANDOFF")
               else [HERE.parent / "handoff", HERE.parent])
HANDOFF = next((p.resolve() for p in _candidates if (p / "tools/r21").is_dir()), None)
if HANDOFF is None:
    raise FileNotFoundError("Pass --handoff or set R22_HANDOFF to the extracted R21 handoff root")
R21 = HANDOFF / "tools/r21"
sys.path.insert(0, str(R21))
from experiment_r21 import R20Experiment, MODELS, SAMPLING, marker, runtime
from full_experiment import normalized_request
from planner_r22 import Planner, VARIANTS, rewrite_system
from baseline import NativeBridge, canonical
from transport import digest, read, require, wire

R21_KIT_SHA = "1b9182aaf2b9d1d873ba10914d35672d0853fa9d7efc2b603fbeaee79028e30d"
VERSION = "R22-R20-ASK-paired-development-v1"


def check_sources():
    frozen = R21 / "KIT_SHA256.json"
    require(digest(frozen.read_bytes()) == R21_KIT_SHA, "Unexpected R21 baseline manifest")
    for name, sha in read(frozen).items():
        require(digest((R21 / name).read_bytes()) == sha, f"Frozen R21/R20 dependency changed: {name}")
    # A distributed kit can carry an independently verified lock. The run manifest
    # always captures the actual source bytes so a changed checkout cannot resume.
    lockfile = HERE / "KIT_SHA256.json"
    if lockfile.is_file():
        for name, sha in read(lockfile).items():
            require(digest((HERE / name).read_bytes()) == sha, f"R22 kit file changed: {name}")


class Experiment:
    def __init__(self, rt, endpoints=None, *, stage="pilot", synthetic=False):
        check_sources()
        self.rt, self.synthetic = rt, synthetic
        self.parent = R20Experiment(rt, endpoints)
        self.models = self.parent.models
        self.planner = Planner(rt.project, builder=self.parent.builder, models=self.models)
        self.reg = read(HERE / "registration.json")
        self.panel = self.reg["development"]
        self.ids = [p["test_id"] for p in self.panel]
        self.pilot = self.reg["pilot_ids"]
        require(self.panel == [p for p in self.parent.panel if p["split"] == "development"]
                and len(set(self.ids)) == len(self.ids) == 152, "Development catalogue mismatch")
        require(self.reg["models"] == list(MODELS) and self.reg["variants"] == list(VARIANTS)
                and self.pilot == self.reg["ablation_ids"]
                and 0 < len(set(self.pilot)) == len(self.pilot) < len(self.ids)
                and set(self.pilot) <= set(self.ids), "Invalid R22 paired registration")
        self.initial_state = {k: self.parent.initial_state[k] for k in self.ids}
        self.lanes = {f"{m}__{v}": {"model_key": m, "variant": v} for m in MODELS for v in VARIANTS}
        self.configs = {l: {**self.parent.configs[a["model_key"]], "run_id": VERSION}
                        for l, a in self.lanes.items()}
        self.full_lane_ids = {l: (self.pilot if spec["variant"] == "base" else self.ids)
                              for l, spec in self.lanes.items()}
        self.pilot_schedule = []
        for i, key in enumerate(self.pilot):
            variants = VARIANTS if i % 2 == 0 else VARIANTS[::-1]
            for j, variant in enumerate(variants):
                for model in MODELS if (i // 2 + j) % 2 == 0 else MODELS[::-1]:
                    self.pilot_schedule.append((key, f"{model}__{variant}"))
        # Over each four-world block, cross variant-first and model-first order.
        if len(self.pilot) % 4 == 0:
            for v in VARIANTS:
                first = [self.lanes[l]["model_key"] for _, l in self.pilot_schedule[::2]
                         if self.lanes[l]["variant"] == v]
                require(Counter(first) == {m: len(self.pilot) // 2 for m in MODELS}, "Model order imbalance")
            require(Counter(self.lanes[l]["variant"] for _, l in self.pilot_schedule[::4])
                    == {v: len(self.pilot) // 2 for v in VARIANTS}, "Variant order imbalance")
        self.complement_schedule = [(key, f"{model}__ask_r22")
                                    for i, key in enumerate(k for k in self.ids if k not in self.pilot)
                                    for model in (MODELS if i % 2 == 0 else MODELS[::-1])]
        self.set_stage(stage)
        r21_ids = read(HERE / "r21_fresh_response_ids.json")
        older = read(R21 / "prior_response_ids.json")
        self.prior_ids = set(older) | set(r21_ids)
        require(len(set(older)) == 9226 and len(set(r21_ids)) == 1724
                and len(self.prior_ids) == 10950, "Historical response inventory mismatch")
        self.initial_hashes = self.check_requests()
        source_files = [*HERE.glob("*.py"), HERE / "registration.json", HERE / "r21_fresh_response_ids.json"]
        for p in ("KIT_SHA256.json", "REVIEW.md", "SELECTION.md", "selection_evidence.csv"):
            if (HERE / p).is_file():
                source_files.append(HERE / p)
        self.manifest = {
            "experiment": VERSION + ("-SYNTHETIC-ONLY" if synthetic else ""),
            "purpose": "SYNTHETIC_INTEGRATION_ONLY" if synthetic else "FRESH_MODEL_EVALUATION",
            "models": self.models, "sampling": SAMPLING, "max_decisions": 40,
            "lanes": self.lanes, "development_panel": self.panel, "pilot_ids": self.pilot,
            "pilot_schedule": [list(x) for x in self.pilot_schedule],
            "candidate_complement_schedule": [list(x) for x in self.complement_schedule],
            "source_sha256": {p.name: digest(p.read_bytes()) for p in sorted(source_files)},
            "frozen_r21_kit_sha256": R21_KIT_SHA,
            "shared_context_sha256": digest(canonical(rt.shared)),
            "fixture_sha256": {k: self.parent.manifest["fixture_sha256"][k] for k in self.ids},
            "system_sha256": {v: digest(rewrite_system(self.parent.system, v).encode()) for v in VARIANTS},
            "initial_request_sha256": self.initial_hashes, "excluded_historical_response_ids": len(self.prior_ids),
        }

    def set_stage(self, stage):
        require(stage in ("pilot", "development"), "Unknown experiment stage")
        self.stage = stage
        self.lane_ids = ({l: self.pilot for l in self.lanes} if stage == "pilot" else self.full_lane_ids)
        self.schedule = list(self.pilot_schedule)
        if stage == "development":
            self.schedule.extend(self.complement_schedule)
        expected = {(k, l) for l, ids in self.lane_ids.items() for k in ids}
        require(len(self.schedule) == len(expected) and set(self.schedule) == expected, "Stage coverage mismatch")

    def for_stage(self, stage):
        other = copy(self)
        other.set_stage(stage)
        return other

    def request(self, state, lane):
        spec = self.lanes[lane]
        return self.planner.build(state, model=spec["model_key"], variant=spec["variant"])

    def check_requests(self):
        actual = read(R21 / "r20_actual_initial_hashes.json")
        require(set(actual) == set(self.ids), "Missing actual R20 initial requests")
        out = {l: {} for l in self.lanes}
        for key, state in self.initial_state.items():
            previous = {}
            for model in MODELS:
                base = self.request(state, f"{model}__base")
                candidate = self.request(state, f"{model}__ask_r22")
                base_sha = digest(wire(base))
                require(base_sha == actual[key][model]
                        and base_sha == digest(wire(self.parent.initial[key][model])),
                        f"R20 first request differs: {model}/{key}")
                source = base["messages"][0]["content"]
                expected = {**base, "messages": [
                    {**base["messages"][0], "content": rewrite_system(source, "ask_r22")}, *base["messages"][1:]]}
                require(candidate == expected and candidate != base, f"ASK-only request invariant failed: {model}/{key}")
                for variant, req in zip(VARIANTS, (base, candidate)):
                    if model == MODELS[0]:
                        previous[variant] = normalized_request(req)
                    else:
                        require(previous[variant] == normalized_request(req), f"Model input drift: {key}/{variant}")
                    out[f"{model}__{variant}"][key] = digest(wire(req))
        return out

    def public_contract(self, variant):
        return {"shared_context": self.rt.shared,
                "common_planner_guidance": rewrite_system(self.parent.system, variant).partition("\nShared_Context=")[0].strip()}

    def validator(self, request):
        return self.parent.validator(request)

    def store_config(self, lane):
        return SimpleNamespace(manifest={**self.manifest, **self.models[self.lanes[lane]["model_key"]], "arm": lane},
                               cfg=self.configs[lane], reg={"schedule": self.full_lane_ids[lane]})

    def episode(self, key, lane, exchange, *, on_interrupted=None):
        require(key in self.lane_ids[lane], "Unregistered episode")
        h = self.rt.h
        bridge = NativeBridge(key, exchange)
        prior_request, prior_first = h.make_request, h.expected_first_request
        h.make_request = lambda state, shared, cfg, system: self.request(state, lane)
        def expected_first(cfg, arm, cid):
            initial = self.request(self.initial_state[cid], lane)
            require(digest(wire(initial)) == self.initial_hashes[lane][cid], "Frozen first request changed")
            return initial
        h.expected_first_request = expected_first
        try:
            with TemporaryDirectory(prefix="r22-native-") as tmp:
                h.RUN = Path(tmp)
                h.STOP_REQUESTS.clear()
                try:
                    trace = h.run_arm(lane, key, self.parent.cases[key], self.configs[lane], self.rt.shared,
                                      rewrite_system(self.parent.system, self.lanes[lane]["variant"]), bridge)
                except h.SystemicPause:
                    path = h.RUN / "trajectories" / lane / key / "in_progress.json"
                    if on_interrupted and path.is_file():
                        on_interrupted(read(path))
                    if bridge.failure is not None:
                        raise bridge.failure
                    raise
        finally:
            h.make_request, h.expected_first_request = prior_request, prior_first
            h.STOP_REQUESTS.clear()
        require(bridge.turn == trace["model_calls"] == len(trace["turns"]) and not trace["is_mock"]
                and trace["unexecuted_suffix_scored"] is False, "Invalid episode accounting")
        return trace

    def verification(self):
        return {"kind": "OFFLINE_REQUEST_INVARIANTS", "stage": self.stage,
                "exact_r20_initial_requests": len(self.ids) * len(MODELS),
                "candidate_initial_requests_checked": len(self.ids) * len(MODELS),
                "pilot_per_model_per_variant": len(self.pilot), "pilot_episodes": len(self.pilot_schedule),
                "development_candidate_complement_episodes": len(self.complement_schedule),
                "pilot_SAB": dict(Counter(p["category"] for p in self.panel if p["test_id"] in self.pilot)),
                "new_model_calls": 0, "model_accuracy": None}
