"""Two fresh model runs over the unchanged 294-world catalogue."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "frozen"))
sys.dont_write_bytecode = True

from jsonschema import Draft202012Validator
from baseline import NativeBridge, canonical, evidence_view, runtime
from render_request import PublicRequestBuilder
from ask_gate import ready_action
from transport import digest, read, require, wire

VERSION = "R20-R18-planner-Qwen36-Qwen35-fixed294-v1"
MODELS = ("qwen36", "qwen35")
# Explicit neutral greedy decoding prevents different server generation defaults.
# R19 sent only temperature/max_tokens/thinking; comparisons to R19 remain historical.
SAMPLING = {"temperature": 0, "top_p": 1.0, "top_k": -1, "min_p": 0.0,
            "presence_penalty": 0.0, "frequency_penalty": 0.0, "repetition_penalty": 1.0,
            "max_tokens": 2048, "stream": False,
            "chat_template_kwargs": {"enable_thinking": False}}


def normalized_request(request):
    return {k: v for k, v in request.items() if k != "model"}


def marker(trace):
    return {"test_id": trace["test_id"], "arm": trace["arm"],
            "model_calls": len(trace["turns"]), "usage": trace["usage"],
            "native_evidence_sha256": digest(canonical(evidence_view(trace))),
            "request_sha256": [t["request_sha256"] for t in trace["turns"]],
            "response_sha256": [t["response_sha256"] for t in trace["turns"]]}


class FullExperiment:
    def __init__(self, rt, endpoints=None):
        self.rt = rt
        self.models = read(HERE / "model_config.json")
        for name, endpoint in (endpoints or {}).items():
            require(name in MODELS, "Unknown model endpoint")
            if endpoint:
                self.models[name]["endpoint"] = endpoint.rstrip("/")
        self.panel = read(HERE / "panel_registry.json")
        self.ids = [p["test_id"] for p in self.panel]
        require(self.ids == rt.reg["schedule"] and len(set(self.ids)) == 294, "Full scope drift")
        for p in self.panel:
            m = rt.metadata[p["test_id"]]
            require((p["category"], p["split"], p["family"]) ==
                    (m["main_category"], m["split"], m["family"]), "Catalogue metadata changed")
        self.builder = PublicRequestBuilder(rt.project)
        self.native_request = rt.h.make_request
        self.system = self.builder.system
        self.cases = {k: rt.fixtures[k] for k in self.ids}
        self.configs = {m: {**rt.cfg, "run_id": VERSION, "model": self.models[m]["model"],
                           "model_checkpoint": self.models[m]["checkpoint"],
                           "endpoint": self.models[m]["endpoint"], "temperature": 0,
                           "thinking": False, "max_tokens": 2048, "max_decisions": 40}
                        for m in MODELS}
        self.schedule = [(k, m) for i, k in enumerate(self.ids)
                         for m in (MODELS if i % 2 == 0 else MODELS[::-1])]
        self.initial = {}; self.initial_state = {}; self.eligible = []
        for k in self.ids:
            state, shared, _ = rt.h.context_for(self.cases[k])
            require(shared == rt.shared, "Per-world public profile differs")
            self.initial_state[k] = state
            self.initial[k] = {m: self.request(state, m) for m in MODELS}
            require(normalized_request(self.initial[k][MODELS[0]]) ==
                    normalized_request(self.initial[k][MODELS[1]]), "Paired first requests differ")
            if ready_action(state, rt.shared) is not None:
                self.eligible.append(k)
        self.history = read(HERE / "reference_reviews.json")
        self.prior_ids = set(read(HERE / "prior_response_ids.json"))
        self.validators = {}
        self.manifest = {"experiment": VERSION, "planner": "R18/R19 ask_guard; frozen source bytes",
                         "model_configs": self.models, "sampling": SAMPLING, "max_decisions": 40,
                         "kit_sha256": digest((HERE / "KIT_SHA256.json").read_bytes()),
                         "review_policy_sha256": digest((HERE / "review_policy.md").read_bytes()),
                         "r19_return_sha256": read(HERE / "r19_audit.json")["r19_return_sha256"],
                         "common_contract_sha256": digest(canonical(self.public_contract())),
                         "base_system_sha256": digest(self.system.encode()),
                         "panel": self.panel, "schedule": [list(p) for p in self.schedule],
                         "fixture_sha256": {k: digest(canonical(self.cases[k])) for k in self.ids},
                         "first_request_sha256": {k: {m: digest(wire(v)) for m, v in requests.items()}
                                                  for k, requests in self.initial.items()},
                         "eligible_first_worlds": self.eligible,
                         "historical_reference_only": "R19 used server-default unspecified sampling fields; not a paired control."}

    def request(self, state, model):
        require(model in MODELS, "Unknown model")
        parent = self.builder.build(state, mode="ask_guard")
        req = {**deepcopy(parent), **deepcopy(SAMPLING), "model": self.models[model]["model"]}
        require(req["messages"] == parent["messages"] and
                req["structured_outputs"] == parent["structured_outputs"], "Planner changed")
        return req

    def public_contract(self):
        return {"shared_context": self.rt.shared,
                "common_planner_guidance": self.system.partition("\nShared_Context=")[0].strip()}

    def validator(self, request):
        schema = request["structured_outputs"]["json"]
        key = digest(canonical(schema))
        if key not in self.validators:
            Draft202012Validator.check_schema(schema)
            self.validators[key] = Draft202012Validator(schema)
        return self.validators[key]

    def store_config(self, model):
        return SimpleNamespace(manifest={**self.manifest, **self.models[model], "arm": model},
                               cfg=self.configs[model], reg={"schedule": self.ids})

    def episode(self, key, model, exchange):
        h = self.rt.h
        bridge = NativeBridge(key, exchange)
        prior_request, prior_first = h.make_request, h.expected_first_request
        h.make_request = lambda context, shared, cfg, system: self.request(context, model)
        h.expected_first_request = lambda cfg, arm, cid: self.initial[cid][model]
        try:
            with TemporaryDirectory(prefix="r20-native-") as tmp:
                h.RUN = Path(tmp); h.STOP_REQUESTS.clear()
                try:
                    trace = h.run_arm(model, key, self.cases[key], self.configs[model],
                                      self.rt.shared, self.system, bridge)
                except h.SystemicPause:
                    if bridge.failure is not None:
                        raise bridge.failure
                    raise
        finally:
            h.make_request, h.expected_first_request = prior_request, prior_first
            h.STOP_REQUESTS.clear()
        require(bridge.turn == trace["model_calls"] == len(trace["turns"]) and not trace["is_mock"]
                and trace["unexecuted_suffix_scored"] is False, "Invalid episode accounting")
        return trace
