"""Offline verification against actual R20 request bytes. No model connection or predictions."""
import argparse
import csv
import hashlib
import json
import sys
import tarfile
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
START, END = "【简单问答】", "【每轮选择】"
MODELS = ("qwen36", "qwen35")
sys.dont_write_bytecode = True


def read(path):
    return json.loads(path.read_bytes())


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def wire(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def snapshot_checks(req, state, shared):
    """Check transport-vs-semantic constraints on a single ASK-enabled public state."""
    from jsonschema import Draft202012Validator
    from unified_schema import validate

    schema = req["structured_outputs"]["json"]
    validator = Draft202012Validator(schema)
    header = {k: state[k] for k in ("protocol_version", "task_id", "context_revision")}
    proposal = {**header, "decision": "ASK", "question": "请补充这一项。"}
    def allowed(spec):
        return validator.is_valid({**proposal, "reply_spec": spec})

    require(allowed({"kind": "NUMBER", "quantity": "DISTANCE_M"}), "Expected distance spec")
    require(allowed({"kind": "CHOICE", "allowed_values": ["ROTATE_CW", "ROTATE_CCW"]}),
            "Expected direction choice")
    require(not allowed({"kind": "CHOICE", "allowed_values": ["FORWARD", "ROTATE_CW"]}),
            "Unexpected translate/rotate motion-type choice")
    overlap = {"kind": "FOLLOW_PARAMS", "known_values": {"target_ref": "访客"},
               "requested_fields": ["target_ref"]}
    require(allowed(overlap), "Transport shape unexpectedly disallows overlapping fields")
    try:
        validate("step_output", {**proposal, "reply_spec": overlap}, shared)
    except ValueError as error:
        require("ASK_KNOWN_REQUESTED_OVERLAP" in str(error), "Unexpected semantic rejection")
    else:
        raise ValueError("Native semantic validator admitted an overlapping requested field")
    variants = {x["properties"]["kind"]["const"]: x["properties"]
                for x in schema["$defs"]["reply_spec"]["anyOf"]}
    return {"kinds": sorted(variants),
            "choice_lists": [v["const"] for v in variants["CHOICE"]["allowed_values"]["anyOf"]],
            "number_quantities": variants["NUMBER"]["quantity"]["enum"],
            "location_min_candidates": variants["LOCATION"]["allowed_location_ids"]["minItems"],
            "follow_requested_fields": variants["FOLLOW_PARAMS"]["requested_fields"]["items"]["enum"],
            "observe_requested_fields": variants["OBSERVE_PARAMS"]["requested_fields"]["items"]["enum"],
            "generic_translate_or_rotate_choice_in_schema": False,
            "requested_known_overlap_passes_wire_shape_but_rejected_by_runtime": True}


def verify(handoff, registration):
    source = handoff / "tools" / "r21"
    sys.path.insert(0, str(source))
    from planner_r22 import Planner
    from ask_policy import ASK_SECTION
    from ask_gate import ready_action

    reg = read(registration)
    frozen_reg = read(source / "registration.json")
    require(reg["development"] == frozen_reg["development"], "Development registration drift")
    require(reg["models"] == list(MODELS) and reg["variants"] == ["base", "ask_r22"],
            "Unexpected models or arms")
    category = {r["test_id"]: r["category"] for r in reg["development"]}
    require(Counter(category.values()) == {"S": 49, "A": 45, "B": 58}, "S/A/B mismatch")
    pilots = reg["pilot_ids"]
    require(pilots == reg["ablation_ids"] and len(pilots) == len(set(pilots)) and
            0 < len(pilots) <= len(category) and set(pilots) <= set(category), "Pilot scope drift")
    all_ids = [r["test_id"] for r in read(source / "parent_r20" / "panel_registry.json")]
    require(not any(k in ASK_SECTION for k in all_ids), "Registered test ID in candidate ASK text")

    # Only actual R20 development requests are fed into the public-state renderer.
    # Keep evaluator IDs and adjudication labels outside that call.
    history = handoff / "evidence" / "R20_AUDIT" / "R20_case_verdicts.csv"
    with history.open(encoding="utf-8-sig", newline="") as stream:
        ask_errors = {(r["model"], r["test_id"], int(r["first_error_turn"])) for r in csv.DictReader(stream)
                      if r["split"] == "development" and r["classification"] == "MODEL_ERROR"
                      and r["error_family"] == "ASK"}
    archive = handoff / "evidence" / "R20_RETURN.tar.xz"
    require(sha(archive.read_bytes()) == read(handoff / "SHA256.json")["evidence/R20_RETURN.tar.xz"],
            "R20 receipt archive differs from handoff")
    first_hashes = read(source / "r20_actual_initial_hashes.json")
    model_info = read(source / "parent_r20" / "model_config.json")
    # Use the frozen public builder for the gate predicate, independently of the candidate.
    from full_experiment import PublicRequestBuilder
    builder = PublicRequestBuilder(handoff / "project")
    planner = Planner(handoff / "project")
    seen = defaultdict(set)
    matched_initial = set()
    ask_first_errors = set()
    masked_errors = []
    gated_cases = {m: [] for m in MODELS}
    counts = {m: Counter() for m in MODELS}
    evidence = {}
    first_states_checked = set()
    diagnostics = None

    with tarfile.open(archive, "r|xz") as entries:
        for entry in entries:
            parts = PurePosixPath(entry.name).parts
            if len(parts) != 6 or parts[0] != "arms" or parts[2] != "wire" or parts[-1] != "request.json":
                continue
            _, model, _, key, turn_label, _ = parts
            if key not in category:
                continue
            turn = int(turn_label)
            require(model in MODELS and turn not in seen[model, key], f"Duplicate or unknown R20 row {entry.name}")
            seen[model, key].add(turn)
            payload = entries.extractfile(entry).read()
            actual = json.loads(payload)
            state = json.loads(actual["messages"][-1]["content"])
            state_before = wire(state)
            base = planner.build(state, model=model, variant="base")
            require(wire(base) == payload, f"R22 baseline differs from historical wire: {entry.name}")
            proposed = planner.build(state, model=model, variant="ask_r22")
            require(state_before == wire(state), f"Mutable public input: {entry.name}")
            system = actual["messages"][0]["content"]
            require(system.count(START) == system.count(END) == 1, f"Unexpected R20 delimiters: {entry.name}")
            a, b = system.index(START), system.index(END)
            require(0 <= a < b and system[a:b] != ASK_SECTION, "Empty or invalid intervention")
            # Build the expected wire using the archived R20 bytes, not the candidate wrapper.
            expected = json.loads(payload)
            expected["messages"][0]["content"] = system[:a] + ASK_SECTION + system[b:]
            require(wire(expected) == wire(proposed), f"Difference outside ASK section: {entry.name}")
            require(actual["model"] == model_info[model]["model"], f"R20 model identity mismatch: {entry.name}")

            if turn == 1:
                require(sha(payload) == first_hashes[key][model], f"Historical digest mismatch: {entry.name}")
                matched_initial.add((model, key))
                other = MODELS[1] if model == MODELS[0] else MODELS[0]
                for variant, obj in (("base", base), ("ask_r22", proposed)):
                    normalized = sha(wire({k: v for k, v in obj.items() if k != "model"}))
                    if (other, key, variant) in evidence:
                        require(normalized == evidence[other, key, variant], f"Unpaired initial request: {key}")
                        first_states_checked.add((key, variant))
                    evidence[model, key, variant] = normalized
                if len(state["current_goal"]["initial_request"]) >= 12:
                    require(state["current_goal"]["initial_request"] not in ASK_SECTION, f"Full development prompt copied: {key}")

            available = any(b["properties"]["decision"].get("const") == "ASK"
                            for b in actual["structured_outputs"]["json"]["anyOf"])
            proof = ready_action(state, builder.shared)
            require(available == (proof is None), f"Unexplained ASK availability: {entry.name}")
            n = counts[model]
            n["actual_dev_requests"] += 1
            n["requests_after_successful_ask"] += any(e["decision"].get("decision") == "ASK"
                   and e["result"].get("status") == "SUCCESS" for e in state["events"])
            n["initial_requests"] += turn == 1
            n["ask_allowed"] += available
            n["pilot_requests"] += key in pilots
            if not available:
                require(turn == 1 and not state["events"], f"ASK hard gate masks a later state: {entry.name}")
                gated_cases[model].append(key)
            if (model, key, turn) in ask_errors:
                ask_first_errors.add((model, key, turn))
                n["ask_first_errors_with_decision_available"] += available
                if not available:
                    masked_errors.append({"model": model, "test_id": key, "turn": turn})
            if available and diagnostics is None:
                diagnostics = snapshot_checks(proposed, state, builder.shared)
    require(matched_initial == {(model, k) for model in MODELS for k in category}, "Missing development episodes")
    require(len(first_states_checked) == 2 * len(category), "Missing cross-model wire comparisons")
    require(ask_errors == ask_first_errors, "Missing adjudicated ASK turn")
    require(all(t == set(range(1, max(t) + 1)) for t in seen.values()), "Gaps in R20 turn numbers")
    counts = {m: dict(c) for m, c in counts.items()}
    return {"status": "PASS", "mode": "OFFLINE_ARCHIVED_R20_DEVELOPMENT_PUBLIC_INPUTS",
            "fresh_model_calls": 0, "r22_task_accuracy": None, "registered_pilot_worlds": len(pilots),
            "pilot_category": dict(Counter(category[k] for k in pilots)), "development_worlds": len(category),
            "r22_registration_sha256": sha(registration.read_bytes()),
            "candidate_ask_section_sha256": sha(ASK_SECTION.encode()),
            "exact_baseline_and_ask_only_candidate_wire_checks_by_model": counts,
            "common_initial_requests_compared_across_models_per_variant": len(category),
            "hard_ask_gate_initial_ids": {m: sorted(keys) for m, keys in gated_cases.items()},
            "pilot_initial_ids_with_hard_gate": sorted(set(gated_cases[MODELS[0]]) & set(pilots)),
            "masked_R20_development_ASK_first_errors": masked_errors, "reply_spec": diagnostics}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--handoff", type=Path, default=HERE.parent / "handoff")
    p.add_argument("--registration", type=Path, default=HERE / "registration.json")
    p.add_argument("--out", "--output", dest="output", type=Path)
    args = p.parse_args()
    report = verify(args.handoff.resolve(), args.registration)
    data = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(data, encoding="utf-8")
    print(data, end="")


if __name__ == "__main__":
    main()
