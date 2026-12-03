"""Replay actual R22 ASK text on fixed public evidence. No endpoint is used."""
import argparse
from collections import Counter
from copy import deepcopy
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from zipfile import ZipFile

sys.dont_write_bytecode = True
from target_choice import check_question, UNRECOGNIZED

HERE = Path(__file__).resolve().parent
FOCUS_IDS = {"A08-06", "B01-05"}
HEADERS = {"protocol_version", "task_id", "context_revision"}


def archive_rows(path):
    rows = []
    with ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if "/public_packets/" not in name or not name.endswith(".json"):
                continue
            packet = json.loads(archive.read(name))
            for turn in packet["turns"]:
                proposal = turn["proposal"]
                if not isinstance(proposal, dict) or proposal.get("decision") != "ASK":
                    continue
                state = turn["public_state"]
                rows.append(dict(lane=name.split("/")[1], case=packet["test_id"], turn=turn["turn"],
                                 proposal={k: v for k, v in proposal.items() if k not in HEADERS},
                                 state={k: state[k] for k in ("current_goal", "task_context", "robot_state", "events")}))
    return rows


def outcome(fn, *args):
    try:
        fn(*args)
    except ValueError as error:
        return str(error)
    return "accepted"


def controls(examples, shared):
    follow, notify = [examples[k] for k in ("A08-06", "B01-05")]
    follow_q = follow["proposal"]["question"]
    notify_q = notify["proposal"]["question"]
    kitchen = next(loc for loc in shared["Semantic_Map"]["locations"] if "厨房" in loc["aliases"])

    def build(sample, question=None, spec=None, variants=()):
        state = deepcopy(sample["state"])
        for path, value in variants:
            target = state
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
        return dict(decision="ASK", question=question or sample["proposal"]["question"],
                    reply_spec=spec or {"kind": "TARGET_REF"}), state

    request = ("current_goal", "initial_request")
    constraints = ("current_goal", "constraints")
    resolved = ("task_context", "resolved_entities", "follow_target_ref")
    robot_room = ("robot_state", "current_location_id")
    event = ("events", -1)
    data = event + ("result", "data")
    bindings = data + ("bindings",)
    binding = bindings + (0,)
    matches = binding + ("matches",)
    prior = notify["state"]["events"]
    pair = ["穿红衣服的孩子", "穿灰衣服的孩子"]
    # Keep the entire synthetic kitchen example internally consistent, including the public view and movement event.
    kitchen_source = json.dumps(notify, ensure_ascii=False)
    for original, replacement in [
        ("view_study_top_right_overview", shared["Default_Observation_Views"][kitchen["location_id"]]),
        ("study_top_right", kitchen["location_id"]), ("书房", "厨房"), ("红衣", "白衣"), ("灰衣", "黄衣"),
    ]:
        kitchen_source = kitchen_source.replace(original, replacement)
    kitchen_notify = json.loads(kitchen_source)
    for label, sample, question, variants in [
        ("follow_reversed", follow, "请问要跟随的是蓝衣人还是红衣人？", []),
        ("follow_new_colors", follow, "要跟着黑衣人还是绿衣人？", [(request, "请跟随她十秒。"), (constraints, ["候选对象为绿衣、黑衣。"])]),
        ("notify_reversed", notify, "请问应该通知的是灰衣孩子还是红衣孩子？", []),
        ("notify_new_room_and_colors", kitchen_notify, "要转告白衣孩子还是黄衣孩子？", [(request, "通知厨房里的那个孩子吃饭。")]),
        ("notify_ambiguous_unique", notify, notify_q,
         [(data + ("answer_status",), "AMBIGUOUS_REFERENT"), (binding + ("binding",), "UNIQUE"),
          (binding + ("match_status",), "AMBIGUOUS")]),
    ]:
        yield label, True, *build(sample, question, variants=variants)
    for label, sample, question, variants in [
        ("quantity_alternatives", follow, "要跟随五秒还是十秒？", []),
        ("location_alternatives", follow, "要跟随到书房还是厨房？", []),
        ("different_actions", follow, "要跟随红衣人还是通知蓝衣人？", []),
        ("appended_duration", follow, follow_q + "还要多久？", []),
        ("appended_location", follow, follow_q + "去哪里？", []),
        ("negation", follow, "请确认不跟随的是红衣人还是蓝衣人？", []),
        ("same_option", follow, "请明确要跟随的是红衣人还是穿红衣服的人？", []),
        ("garments_without_people", follow, "请明确要跟随的是红衣还是蓝衣？", []),
        ("unsupported_option", follow, "请明确要跟随的是红衣人还是他？", []),
        ("unseen_color", follow, "请明确要跟随的是红衣人还是绿衣人？", []),
        ("unseen_person_class", follow, "请明确要跟随的是红衣孩子还是蓝衣孩子？", []),
        ("undeclared_follow_candidates", follow, follow_q, [(constraints, [])]),
        ("three_follow_candidates", follow, follow_q, [(constraints, ["当前任务中有蓝衣、红衣、黑衣三个候选对象。"])]),
        ("known_follow_target", follow, follow_q, [(resolved, "蓝衣人")]),
        ("goal_names_target", follow, follow_q, [(request, "跟着蓝衣人一分钟。")]),
        ("goal_requests_observation", follow, follow_q, [(request, "看看他穿什么衣服。")]),
        ("notify_for_follow_goal", follow, notify_q, []),
        ("unsupported_notification_class", notify, "要通知红衣成人还是灰衣成人？", []),
        ("wrong_notification_group", notify, notify_q, [(binding + ("ref",), "成人")]),
        ("stale_room", notify, notify_q, [(robot_room, kitchen["location_id"])]),
        ("mismatched_view", notify, notify_q, [(data + ("scope", "view_id"), shared["Default_Observation_Views"][kitchen["location_id"]])]),
        ("goal_room_mismatch", notify, notify_q, [(request, "告诉厨房里的那个孩子开饭。")]),
        ("failed_observation", notify, notify_q, [(event + ("result", "status"), "FAILED")]),
        ("stale_after_moving", notify, notify_q, [(("events",), [*prior, prior[0]])]),
        ("missing_observation", notify, notify_q, [(("events",), [])]),
        ("one_observed_person", notify, notify_q, [(matches, pair[:1])]),
        ("three_observed_people", notify, notify_q, [(matches, [*pair, "白衣孩子"])]),
        ("conflicting_bindings", notify, notify_q, [(bindings, [*prior[-1]["result"]["data"]["bindings"]] * 2)]),
        ("inferred_binding", notify, notify_q, [(binding + ("origin",), "INFERRED")]),
        ("wrong_origin_goal", notify, notify_q, [(request, "跟着他一分钟。")]),
        ("already_asked", notify, notify_q, [(("events",), [dict(decision=notify["proposal"]), *prior])]),
    ]:
        yield label, False, *build(sample, question, variants=variants)
    yield "wrong_reply_spec", False, *build(follow, spec={"kind": "NUMBER", "quantity": "DURATION_SECONDS"})
    decision, state = build(follow)
    decision["extra_field"] = 1
    yield "invalid_wire_schema", False, decision, state


def run(args):
    kit = args.kit.resolve()
    os.environ["R22_HANDOFF"] = str(kit / "handoff")
    sys.path.insert(0, str(kit / "R22"))
    from experiment_r22 import HANDOFF, runtime
    with gzip.open(HERE / "public_asks.json.gz", "rt", encoding="utf8") as file:
        fixture = json.load(file)
    rows = fixture["rows"]
    if args.return_zip:
        if sha256(args.return_zip.read_bytes()).hexdigest() != fixture["r22_return_sha256"] or archive_rows(args.return_zip) != rows:
            raise ValueError("Mismatched original R22 archive or rows")
    with runtime(HANDOFF / "project") as rt:
        from unified_ask import check_question as frozen_check
        counts = Counter()
        focus = []
        changes = []
        examples = {}
        for row in rows:
            proposal, state = row["proposal"], row["state"]
            old = outcome(frozen_check, proposal, state["events"], rt.shared)
            new = outcome(check_question, proposal, state, rt.shared)
            counts[old, new] += 1
            if row["case"] in FOCUS_IDS and row["lane"] != "qwen35__base":
                record = {k:row[k] for k in ("case", "lane", "turn")}
                record.update(question=proposal["question"], frozen=old, prototype=new)
                focus.append(record)
            if new != old:
                if row["case"] not in FOCUS_IDS or row["lane"] != "qwen35__ask_r22" or (old, new) != (UNRECOGNIZED, "accepted"):
                    raise AssertionError(f"Unexpected change: {row['lane']}/{row['case']}")
                changes.append((row["case"], row["turn"]))
                examples[row["case"]] = row
        if sorted(changes) != [("A08-06", 1), ("B01-05", 3)] or len(rows) != 53 or len(focus) != 6:
            raise AssertionError("Unexpected corpus or focused replay")
        if any(v["prototype"] != "accepted" for v in focus):
            raise AssertionError("Focus not fully recognized")
        synthetic = []
        for label, expect_new_accept, proposal, state in controls(examples, rt.shared):
            old = outcome(frozen_check, proposal, state["events"], rt.shared)
            new = outcome(check_question, proposal, state, rt.shared)
            if (expect_new_accept and (old, new) != (UNRECOGNIZED, "accepted")) or (not expect_new_accept and (new != old or new == "accepted")):
                raise AssertionError(f"{label}: old={old}, new={new}, expected new accept={expect_new_accept}")
            synthetic.append(dict(name=label, expected="new_accept" if expect_new_accept else "preserve_rejection", frozen=old, prototype=new))
        return dict(scope="ASK wording only, fixed inputs", model_calls=0, recorded_asks=len(rows),
                    archive_sha256=fixture["r22_return_sha256"], recorded_transitions=[
                        dict(frozen=old, prototype=new, count=count) for (old, new), count in sorted(counts.items())],
                    recorded_focus=focus, control_summary=dict(Counter(item["expected"] for item in synthetic)), controls=synthetic)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", type=Path, default=HERE.parent.parent, help="directory with frozen R22/ and handoff/")
    parser.add_argument("--return-zip", type=Path, help="also regenerate and compare all embedded records from R22_RETURN.zip")
    print(json.dumps(run(parser.parse_args()), ensure_ascii=False, indent=2))
