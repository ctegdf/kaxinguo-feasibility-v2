#!/usr/bin/env python3
"""Compare public request bytes offline, on archived development states and synthetic contrasts."""
import argparse
import hashlib
import json
import sys
import tarfile
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
MODELS = ("qwen36", "qwen35")
# Independent expected system-text edit. Changing the candidate requires an explicit review here.
NOTE = (
    "\n\n【当前任务的返回地点】公开状态 task_context.resolved_entities.return_location_id "
    "已绑定为 {anchor}。当生效步骤需要解析返回地点时，可直接使用此绑定，无需为此询问任务起点。"
    "若原指令或已确认的补答为本步骤另定目的地，遵循该约定。"
    "是否需要返回及返回时机由当前分支决定。机器人当前位置仍取 robot_state.current_location_id。"
)


def need(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_bytes())


def wire(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def anchor_class(state, locations):
    context = state["task_context"]
    start = context["start_location_id"]
    anchor = context["resolved_entities"].get("return_location_id")
    if not isinstance(anchor, str) or anchor not in locations:
        return "unbound_start_unlocalized" if start == "UNLOCALIZED" else "unbound_known_start", ""
    if anchor == start:
        return "bound_equals_known_start", ""
    group = "bound_start_unlocalized" if start == "UNLOCALIZED" else "bound_differs_known_start"
    return group, NOTE.format(anchor=anchor)


def compare(state, model, planner, reference_bytes, locations, label):
    before = wire(state)
    base = planner.build(state, model=model, variant="base")
    need(wire(base) == reference_bytes, f"Base differs from R20 {label}")
    candidate = planner.build(state, model=model, variant="anchor_r23")
    need(before == wire(state), f"Changed input state {label}")
    expected = json.loads(reference_bytes)
    group, suffix = anchor_class(state, locations)
    need(expected["messages"][0]["role"] == "system", f"Unexpected R20 role {label}")
    expected["messages"][0]["content"] += suffix
    need(wire(expected) == wire(candidate), f"Unexpected request delta {label}")
    return group, bool(suffix), candidate


def synthetic_states():
    follow = "跟着拿着文件夹的人，停下来之后再回去。"
    home, study, kitchen = "home_entry_right", "study_top_right", "kitchen_left_upper"
    def state(request="去厨房看看，之后回来。", anchor=study, start=home, current=home):
        return {"protocol_version": "kaxinguo_feasibility_v5", "task_id": "task_public_probe",
                "context_revision": 1,
                "current_goal": {"initial_request": request, "constraints": [], "completion_description": None},
                "task_context": {"start_location_id": start, "resolved_entities": {
                    "locations": [], "return_location_id": anchor, "follow_target_ref": None}},
                "robot_state": {"current_location_id": current, "motion_status": "stopped"},
                "events": [], "runtime": {"state": "DECIDING", "active_call_id": None}}

    fixtures = [
        ("known_start_distinct_binding", state(), True),
        ("second_distinct_binding", state(anchor="bedroom_bottom_left"), True),
        ("unknown_start_unknown_current", state(start="UNLOCALIZED", current="UNLOCALIZED"), True),
        ("unknown_start_known_current", state(start="UNLOCALIZED", current=kitchen), True),
        ("already_at_bound_return", state(current=study), True),
        ("missing_binding_unknown_start", state(anchor=None, start="UNLOCALIZED", current="UNLOCALIZED"), False),
        ("missing_binding_known_start", state(anchor=None), False),
        ("binding_equals_start_current_elsewhere", state(start=study, current=kitchen), False),
        ("silent_branch", state(request="到厨房以后安静等待，不要播报。"), True),
        ("conditional_return", state(request="只在厨房没人的时候回来，有人就留在那里。"), True),
        ("explicit_different_destination", state(request="去厨房，最后回到客厅等我。"), True),
        ("quoted_return_speech_only", state(request="说‘回去’，然后留在原地。"), True),
        ("different_slot_still_open", state(request=follow), True),
    ]
    other = state(request=follow, anchor=None)
    entities = other["task_context"]["resolved_entities"]
    entities["follow_target_ref"] = "拿着文件夹的人"
    entities["locations"] = [{"mention": "厨房", "location_id": kitchen}]
    fixtures.append(("other_resolved_entities_without_return", other, False))

    # A real typed LOCATION answer shape in an invented public trace. The original goal
    # retains a different unsupplied slot (follow stopping rule).
    prior_ask = state(request=follow)
    prior_ask["context_revision"] = 2
    question = "结束跟随后要回到哪个地点？"
    spec = {"kind": "LOCATION", "allowed_location_ids": [home, study]}
    prior_ask["events"] = [{"event_id": "event_1", "context_revision": 1,
        "decision": {"decision": "ASK", "question": question, "reply_spec": deepcopy(spec)},
        "result": {"status": "SUCCESS", "robot_state": deepcopy(prior_ask["robot_state"]),
                   "data": {"question": question, "reply_spec": deepcopy(spec),
                   "raw_text": "书房", "raw_turns": ["书房"], "value": study}}}]
    fixtures.append(("previous_return_answer_and_different_slot_open", prior_ask, True))

    bad = []
    for name, value in [("unmapped", "unknown_map_place"), ("unlocalized", "UNLOCALIZED"),
                        ("wrong_type", [home]), ("omitted", None)]:
        invalid = state()
        entities = invalid["task_context"]["resolved_entities"]
        if name == "omitted":
            del entities["return_location_id"]
        else:
            entities["return_location_id"] = value
        bad.append((name, invalid))
    return fixtures, bad


def synthetic_checks(planner, frozen, locations):
    from anchor_policy import public_note
    from jsonschema import Draft202012Validator

    fixtures, invalid = synthetic_states()
    evidence = {}
    for name, state, expected_on in fixtures:
        evidence[name] = {"models_checked": list(MODELS), "system_note_appended": expected_on}
        for model in MODELS:
            reference = frozen.build(state, model=model, variant="base")
            _, active, proposed = compare(state, model, planner, wire(reference), locations, name)
            need(expected_on == active, f"Wrong fixture activation {name}")
            if name in {"different_slot_still_open", "previous_return_answer_and_different_slot_open"}:
                header = {key: state[key] for key in ("protocol_version", "task_id", "context_revision")}
                ask = {**header, "decision": "ASK", "question": "跟随到什么条件时停止？",
                       "reply_spec": {"kind": "FOLLOW_PARAMS", "known_values": {"target_ref": "拿着文件夹的人"},
                                      "requested_fields": ["stop_condition"]}}
                Draft202012Validator(proposed["structured_outputs"]["json"]).validate(ask)
                frozen.builder.validate("step_output", ask, frozen.builder.shared)
                evidence[name]["different_slot_typed_ASK_valid"] = True
    invalid_results = {}
    for name, state in invalid:
        need(public_note(state, locations) == "", f"Illegal value entered note {name}")
        # Record the native input outcome separately from the note projection.
        outcomes = []
        for model in MODELS:
            for adapter, variant in ((frozen, "base"), (planner, "base"), (planner, "anchor_r23")):
                try:
                    request = adapter.build(state, model=model, variant=variant)
                except (ValueError, KeyError, TypeError) as exc:
                    outcomes.append((type(exc).__name__, str(exc)))
                else:
                    outcomes.append(("accepted", digest(wire(request))))
            need(outcomes[-1] == outcomes[-2] == outcomes[-3], f"Malformed input parity {name}")
        invalid_results[name] = {"note_empty": True, "matches_native_input_handling": True,
                                 "native_input_outcome": outcomes[0][0]}
    return {"valid_public_scenarios": evidence, "invalid_public_input_parity": invalid_results}


def verify(handoff, registration):
    from planner_r23 import Planner
    sys.path.insert(0, str(handoff / "tools" / "r21"))
    from planner_r21 import Planner as FrozenPlanner
    source = handoff / "tools" / "r21"
    reg = load(registration)
    need(reg["development"] == load(source / "registration.json")["development"], "Development list differs")
    need(reg["models"] == list(MODELS) and reg["variants"] == ["base", "anchor_r23"], "Arm mismatch")
    category = {row["test_id"]: row["category"] for row in reg["development"]}
    need(Counter(category.values()) == {"S": 49, "A": 45, "B": 58}, "Wrong development categories")
    pilots = set(reg["pilot_ids"])
    need(len(pilots) == 12 and pilots <= category.keys() and reg["ablation_ids"] == reg["pilot_ids"],
         "Wrong pilot scope")
    archive = handoff / "evidence" / "R20_RETURN.tar.xz"
    archive_digest = digest(archive.read_bytes())
    need(archive_digest == load(handoff / "SHA256.json")["evidence/R20_RETURN.tar.xz"], "Archive hash mismatch")
    initial_hashes = load(source / "r20_actual_initial_hashes.json")
    shared = load(handoff / "evidence" / "R20_AUDIT" / "common_public_contract.json")["shared_context"]
    locations = {entry["location_id"] for entry in shared["Semantic_Map"]["locations"]}
    planner = Planner(handoff / "project")
    frozen = FrozenPlanner(handoff / "project")
    fixtures = synthetic_checks(planner, frozen, locations)
    seen = defaultdict(set)
    counts = {m: Counter() for m in MODELS}
    changed = {m: defaultdict(list) for m in MODELS}
    initial_digests = {}
    initial_classes = {m: Counter() for m in MODELS}

    with tarfile.open(archive, "r|xz") as entries:
        for entry in entries:
            p = PurePosixPath(entry.name).parts
            if len(p) != 6 or p[0] != "arms" or p[2] != "wire" or p[-1] != "request.json":
                continue
            _, model, _, key, turn_text, _ = p
            if key not in category:
                continue
            turn = int(turn_text)
            need(model in MODELS and turn not in seen[model, key], f"Unexpected/duplicate {entry.name}")
            seen[model, key].add(turn)
            payload = entries.extractfile(entry).read()
            archived = json.loads(payload)
            state = json.loads(archived["messages"][-1]["content"])
            group, active, proposed = compare(state, model, planner, payload, locations, entry.name)
            tally = counts[model]
            tally["archived_dev_requests"] += 1
            tally["appended_system_note"] += active
            tally["byte_identical_candidate"] += not active
            if key in pilots:
                tally["pilot_archived_requests"] += 1
                tally["pilot_appended_system_note"] += active
            if active:
                changed[model][key].append(turn)
            if turn == 1:
                need(digest(payload) == initial_hashes[key][model], f"Initial hash mismatch {entry.name}")
                initial_classes[model][group] += 1
                for variant, obj in [("base", archived), ("anchor_r23", proposed)]:
                    initial_digests[model, key, variant] = digest(wire({k: v for k, v in obj.items() if k != "model"}))

    need(all(seen[m, k] and seen[m, k] == set(range(1, max(seen[m, k]) + 1))
             for m in MODELS for k in category), "Missing episode or turn")
    for model, expected in zip(MODELS, (595, 556)):
        need(counts[model]["archived_dev_requests"] == expected, f"Incomplete R20 archive {model}")
        need(initial_classes[model] == reg["initial_state_inventory"], f"Initial state counts differ {model}")
        affected = sorted(key for key, turns in changed[model].items() if 1 in turns)
        need(affected == reg["affected_initial_ids"], f"Initial activation differs {model}")
    for key in category:
        for variant in ("base", "anchor_r23"):
            need(initial_digests[MODELS[0], key, variant] == initial_digests[MODELS[1], key, variant],
                 f"Unpaired cross-model initial packet {key}")
    return {"status": "PASS", "scope": "OFFLINE_R20_DEVELOPMENT_PUBLIC_REQUESTS_AND_SYNTHETIC_PUBLIC_INPUTS",
            "new_model_calls": 0, "r23_goal_completion": None,
            "historical_archive_sha256": archive_digest, "registration_sha256": digest(registration.read_bytes()),
            "development_worlds": len(category), "pilot_worlds": len(pilots),
            "request_byte_checks_by_model": counts, "activated_historical_turns_by_model_and_world": changed,
            "initial_state_counts_per_model": initial_classes, "initial_cross_model_pairs_per_variant": len(category),
            "public_request_contrasts": fixtures,
            "interpretation": "Only request rendering, input validation and ASK availability were checked. Navigation, silence, ASK choice and goal completion require fresh outputs."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--handoff", type=Path, default=HERE.parent / "handoff")
    parser.add_argument("--registration", type=Path, default=HERE / "registration.json")
    parser.add_argument("--out", "--output", dest="output", type=Path)
    args = parser.parse_args()
    result = json.dumps(verify(args.handoff.resolve(), args.registration), ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(result, encoding="utf-8")
    else:
        sys.stdout.write(result)


if __name__ == "__main__":
    main()
