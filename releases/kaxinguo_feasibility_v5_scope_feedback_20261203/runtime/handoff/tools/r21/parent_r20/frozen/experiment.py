"""Run the unchanged R18 planner on all development worlds and preregistered R14 controls."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from jsonschema import Draft202012Validator

from baseline import HERE, NativeBridge, canonical
from follow_slots import active_slots, with_slots
from ask_gate import ready_action, with_ask_gate
from delivery import answered_event
from observation_recovery import recovery_details, with_recovery_note
from panel import VERSION, ARMS, BASE, CANDIDATE, select, arms_for, schedule_for
from probes import registered, schedule as schedule_probes
from header_schema import public_header, with_public_header
from render_request import PublicRequestBuilder
from terminal_count import terminal_count_event
from transport import digest, read, require, wire



class Experiment:
    def __init__(self, rt):
        self.rt = rt
        self.native_request = rt.h.make_request
        self.cfg = {**rt.cfg, "run_id": VERSION}
        self.anchor = read(HERE / "anchor.json")
        require((self.cfg["model"], self.cfg["model_checkpoint"]) ==
                (self.anchor["model"], self.anchor["checkpoint"]), "Wrong checkpoint")
        for name, expected in self.anchor["frozen_planner_sources"].items():
            require(digest((HERE/name).read_bytes()) == expected, f"Frozen parent planner source changed: {name}")
        self.history = self.anchor["history"]
        self.history_reviews = read(HERE / "historical_reviews.json")
        self.pilot = self.anchor["pilot"]
        self.panel = select(rt.metadata,self.history,self.pilot)
        require(self.panel == read(HERE/"panel_registry.json"), "Registered development panel changed")
        self.cases = {m["test_id"]: rt.fixtures[m["test_id"]] for m in self.panel}
        self.builder = PublicRequestBuilder(rt.project)
        self.system = self.builder.system
        require(digest(canonical(self.public_contract())) == self.anchor["common_contract_sha256"],
                "R14 public review contract drift")
        self.validators = {digest(canonical(self.builder.schema)): Draft202012Validator(self.builder.schema)}
        self.schema_hash = digest(canonical(self.builder.schema))
        require(self.schema_hash == self.anchor["restricted_schema_sha256"] and
                digest(self.system.encode()) == self.anchor["base_system_sha256"], "R14 static parent drift")
        self.initial = {}
        first_hashes = {}
        for meta in self.panel:
            key = meta["test_id"]
            context, shared, _ = rt.h.context_for(self.cases[key])
            self.initial[key] = {}
            first_hashes[key] = {}
            for arm in arms_for(meta):
                req, route = self.request(context, shared, self.cfg, self.system, arm)
                public = self.builder.build(context, mode=arm)
                require(wire(req) == wire(public), "Public planner and native harness differ")
                self.initial[key][arm] = req
                first_hashes[key][arm] = route["request_sha256"]
            base_hash = digest(wire(self.builder.build(context,mode=BASE)))
            require(base_hash==self.history[key]["steps"][0]["request_sha256"], "First R14 wire drift")
            if BASE in first_hashes[key]:
                require(first_hashes[key][BASE]==base_hash, "Control first request changed")
            require((first_hashes[key][CANDIDATE]!=base_hash)==bool(meta["eligible"]),
                    "ASK eligibility on the development census changed")
            if key in self.pilot:
                require(first_hashes[key][CANDIDATE]==self.pilot[key]["steps"][0]["request_sha256"], "R18 study wire drift")
        self.schedule = schedule_for(self.panel)
        require(len(self.schedule)==len(set(self.schedule))==180, "Development schedule drift")
        self.probes=registered(rt.shared)
        self.probe_schedule=schedule_probes(self.probes)
        self.probe_requests={}
        original_instructions={case["instruction"].strip() for case in self.cases.values()}
        for key,p in self.probes.items():
            state=p["state"]
            require(key not in rt.metadata and state["current_goal"]["initial_request"].strip() not in original_instructions,
                    "New public probe collides with development data")
            reqs={a:self.builder.build(state,mode=a) for a in ARMS}
            self.probe_requests[key]=reqs
            proof=ready_action(state,rt.shared)
            expected={"skill":p["expected_decision"],"args":p["expected_args"]} if p["expect_mask"] else None
            require(proof==expected and (wire(reqs[BASE])!=wire(reqs[CANDIDATE]))==(proof is not None),
                    "New probe does not express the preregistered public condition")
            for arm in ARMS:
                req,_=self.request(state,rt.shared,self.cfg,self.system,arm)
                require(wire(req)==wire(reqs[arm]), "Probe and native public requests disagree")
        self.manifest = {
            **{k: rt.manifest[k] for k in ("model","checkpoint","endpoint","temperature","thinking",
                                          "max_tokens","max_decisions","kit_sha256")},
            "experiment": VERSION, "r14_return_sha256": self.anchor["r14_zip_sha256"],
            "r18_return_sha256": self.anchor["r18_zip_sha256"], "r17_return_sha256": self.anchor["r17_zip_sha256"],
            "baseline_transport_sha256": self.schema_hash, "common_contract_sha256": digest(canonical(self.public_contract())),
            "base_system_sha256": digest(self.system.encode()),
            "panel": self.panel, "schedule": [list(x) for x in self.schedule],
            "first_request_sha256": first_hashes, "probe_schedule":[list(x) for x in self.probe_schedule],
            "probe_first_request_sha256":{k:{a:digest(wire(v)) for a,v in ab.items()} for k,ab in self.probe_requests.items()},
            "fixture_sha256": {k: digest(canonical(v)) for k, v in self.cases.items()},
        }

    def public_contract(self):
        return {"shared_context": self.rt.shared,
                "common_planner_guidance": self.system.partition("\nShared_Context=")[0].strip()}

    def request(self, context, shared, config, system, arm):
        require(arm in ARMS, "Unknown arm")
        native = self.native_request(context, shared, config, system)
        require(native["structured_outputs"] == {"json": self.builder.original}, "Native schema changed")
        reminder = recovery_details(context, shared)
        base = with_recovery_note(native, reminder)
        base["structured_outputs"] = {"json": self.builder.schema}
        facts = active_slots(context, shared)
        parent = with_public_header(with_slots(base, facts),context)
        event = answered_event(context)
        narrow_event = terminal_count_event(context, shared)
        require(narrow_event is None or narrow_event == event, "Narrow trigger exceeded public answered observations")
        proof = ready_action(context,shared)
        drop = arm == CANDIDATE and proof is not None
        req = with_ask_gate(parent,proof) if drop else parent
        return req, {
            "public_input_sha256": digest(canonical(context)), "baseline_request_sha256": digest(wire(parent)),
            "request_sha256": digest(wire(req)), "system_sha256": digest(req["messages"][0]["content"].encode()),
            "transport_sha256": digest(canonical(req["structured_outputs"]["json"])), "reminder":reminder,
            "eligible_public_slots":facts, "slots_applied":facts is not None,
            "expected_header":public_header(context), "header_bound":True,
            "ask_ready":proof, "ask_removed":drop, "answered_event":event, "terminal_count_event":narrow_event, "delivery_note_applied":False,
        }

    def validator(self, req):
        schema = req["structured_outputs"]["json"]
        key = digest(canonical(schema))
        if key not in self.validators:
            Draft202012Validator.check_schema(schema)
            self.validators[key] = Draft202012Validator(schema)
        return self.validators[key]

    def store_config(self, arm):
        return SimpleNamespace(manifest={**self.manifest, "arm": arm}, cfg=self.cfg, reg={"schedule": [k for k,a in self.schedule+self.probe_schedule if a == arm]})

    def episode(self, key, arm, exchange):
        h = self.rt.h
        bridge = NativeBridge(key, exchange)
        routes = {}
        def make_request(context, shared, cfg, system):
            req, route = self.request(context, shared, cfg, system, arm)
            routes[context["context_revision"]] = route
            return req
        prev = h.expected_first_request
        h.expected_first_request = lambda cfg, a, k: self.initial[k][a]
        h.make_request = make_request
        try:
            with TemporaryDirectory(prefix="r19-native-episode-") as tmp:
                h.RUN = Path(tmp)
                h.STOP_REQUESTS.clear()
                try:
                    tr = h.run_arm(arm, key, self.cases[key], self.cfg, self.rt.shared, self.system, bridge)
                except h.SystemicPause:
                    if bridge.failure is not None:
                        raise bridge.failure
                    raise
        finally:
            h.make_request = self.native_request
            h.expected_first_request = prev
            h.STOP_REQUESTS.clear()
        require(bridge.turn == tr["model_calls"] == len(tr["turns"]) and not tr["is_mock"]
                and not tr["unexecuted_suffix_scored"], "Native accounting differs")
        for t in tr["turns"]:
            route = routes[t["input"]["context_revision"]]
            require(route["request_sha256"] == t["request_sha256"] and route["transport_sha256"] == t["schema_sha256"]
                    and (route["request_sha256"] != route["baseline_request_sha256"]) == (route["delivery_note_applied"] or route["ask_removed"]),
                    "Wire hashes differ from registered arm")
            t["system_sha256"] = route["system_sha256"]
            t["routing"] = route
        return tr
