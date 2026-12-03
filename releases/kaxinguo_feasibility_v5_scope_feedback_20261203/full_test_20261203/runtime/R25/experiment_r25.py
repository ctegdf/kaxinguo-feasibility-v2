"""Fixed eight-scene R25 experiment, with the frozen R20 baseline and native environment."""
from collections import Counter
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
R24 = ROOT / "R24"
sys.path.insert(0, str(R24))
from experiment_r24 import (
    HANDOFF, HANDOFF_SHA, MODELS, R21, R22, R23, PairedNativeExperiment, R20Experiment,
    SAMPLING, marker, normalized_request, runtime, verify_kit as verify_r24,
)
from baseline import canonical
from transport import digest, read, require, wire
from prompt_r25 import apply

VARIANTS = ("base", "delivery_r25")
VERSION = "R25-eight-scene-delivery-v1"
R24_LOCK = "a92745df7152636fda44fdfdcdf628b6e486300b6ad7923919f1693c3558b9ec"
REGISTRATION_SHA = "e884f42d830f7f2f04c2c3b1375b26e94f0239d330f53c697ef7a79ab1800bf0"
INPUTS = ("registration.json", "r24_response_ids.json", "r24_public_verdicts.csv")


def load_historical_ids():
    files = (R21 / "prior_response_ids.json", R22 / "r21_fresh_response_ids.json",
             R23 / "r22_response_ids.json", R24 / "r23_response_ids.json", HERE / "r24_response_ids.json")
    archives = [read(path) for path in files]
    ids = set().union(*archives)
    require([len(a) for a in archives] == [9226, 1724, 356, 208, 4543] and len(ids) == 16057,
            "Unexpected historical response inventory")
    return ids


def verify_kit(project):
    require(digest((R24 / "KIT_SHA256.json").read_bytes()) == R24_LOCK, "Unexpected R24 dependency")
    verify_r24(project)
    path = HERE / "KIT_SHA256.json"
    hashes = read(path)
    required = {"plan.py", "prompt_r25.py", "experiment_r25.py", "execute_r25.py", *INPUTS}
    require(required <= hashes.keys(), "R25 lock misses a required member")
    require(hashes["registration.json"] == REGISTRATION_SHA, "Changed eight-scene registration")
    for name, expected in hashes.items():
        require(digest((HERE / name).read_bytes()) == expected, f"Changed R25 source: {name}")
    return digest(path.read_bytes())


class Experiment(PairedNativeExperiment):
    def __init__(self, rt, endpoints=None, *, synthetic=False):
        kit = verify_kit(rt.project)
        self.stage, self.rt, self.synthetic = "mini", rt, synthetic
        self.parent = R20Experiment(rt, endpoints)
        self.models = self.parent.models
        registration = read(HERE / "registration.json")
        cases = registration["cases"]
        self.ids = [case["test_id"] for case in cases]
        catalogue = {p["test_id"]: p for p in self.parent.panel}
        require(len(self.ids) == len(set(self.ids)) == 8
                and Counter(c["role"] for c in cases) == {"target": 4, "control": 4}
                and all(catalogue[k]["split"] == "development" for k in self.ids),
                "Expected four development targets and four development controls")
        self.reg = {**registration, "strata": {
            role: [case["test_id"] for case in cases if case["role"] == role]
            for role in ("target", "control")
        }}
        self.panel = [catalogue[k] for k in self.ids]
        self.initial_state = {k: self.parent.initial_state[k] for k in self.ids}
        self.lanes = {f"{m}__{v}": {"model_key": m, "variant": v} for m in MODELS for v in VARIANTS}
        self.lane_ids = {lane: self.ids for lane in self.lanes}
        self.configs = {lane: {**self.parent.configs[arm["model_key"]], "run_id": VERSION}
                        for lane, arm in self.lanes.items()}
        self.schedule = []
        for i, key in enumerate(self.ids):
            variants = VARIANTS if i % 2 == 0 else VARIANTS[::-1]
            for j, variant in enumerate(variants):
                models = MODELS if (i // 2 + j) % 2 == 0 else MODELS[::-1]
                self.schedule.extend((key, f"{model}__{variant}") for model in models)
        require(len(self.schedule) == len(set(self.schedule)) == 32, "Unexpected episode count")
        self.prior_ids = load_historical_ids()
        frozen = read(R24 / "r20_full_initial_sha256.json")
        self.initial_hashes = {lane: {} for lane in self.lanes}
        self.changed = 0
        for key in self.ids:
            normalized = {}
            for lane, arm in self.lanes.items():
                model, variant = arm["model_key"], arm["variant"]
                request = self.request(self.initial_state[key], lane)
                first_hash = digest(wire(request))
                if variant == "base":
                    require(first_hash == frozen[key][model], f"R20 first request changed: {lane}/{key}")
                else:
                    self.changed += int(first_hash != frozen[key][model])
                norm = normalized_request(request)
                require(normalized.setdefault(variant, norm) == norm, f"Paired inputs differ for {key}")
                self.initial_hashes[lane][key] = first_hash
        self.manifest = {
            "round": 25, "experiment": VERSION + ("-SYNTHETIC-ONLY" if synthetic else ""),
            "purpose": "SYNTHETIC_INTEGRATION_ONLY" if synthetic else "FRESH_MODEL_EVALUATION",
            "synthetic": synthetic, "models": self.models, "sampling": SAMPLING, "max_decisions": 40,
            "stage": self.stage, "lanes": self.lanes, "panel": self.panel, "schedule": [list(x) for x in self.schedule],
            "kit_sha256": kit, "registration_sha256": REGISTRATION_SHA, "r24_kit_sha256": R24_LOCK,
            "handoff_sha256": HANDOFF_SHA, "shared_context_sha256": digest(canonical(rt.shared)),
            "fixture_sha256": {k: self.parent.manifest["fixture_sha256"][k] for k in self.ids},
            "initial_request_sha256": self.initial_hashes, "excluded_historical_response_ids": len(self.prior_ids),
        }

    def request(self, state, lane):
        arm = self.lanes[lane]
        request = self.parent.request(state, arm["model_key"])
        if arm["variant"] == "base":
            return request
        require(arm["variant"] == "delivery_r25", "Unregistered variant")
        first, *rest = request["messages"]
        result = apply(request, state)
        text = result["messages"][0]["content"]
        require(first["role"] == "system" and result == {**request, "messages": [{**first, "content": text}, *rest]},
                "Unexpected change outside the system text")
        return result

    def verification(self):
        return {"round": 25, "stage": self.stage, "cases": len(self.ids), "test_ids": self.ids,
                "per_model_per_variant": len(self.ids), "registered_episodes": len(self.schedule),
                "per_category": dict(Counter(p["category"] for p in self.panel)),
                "exact_r20_initial_requests": len(self.ids) * len(MODELS),
                "candidate_changed_initial_requests": self.changed,
                "excluded_historical_response_ids": len(self.prior_ids), "new_model_calls": 0}
