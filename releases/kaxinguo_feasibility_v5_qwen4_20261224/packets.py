"""Produce model-free evidence for a separate, supplemental review of terminal traces."""
from hashlib import sha256
import json
from pathlib import Path
import gzip
import argparse
from collections import defaultdict

ROOT = Path(__file__).resolve().parent
REVIEW = ROOT / "review"


def text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def read(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return json.load(stream)


def action(decision):
    kind = decision.get("skill") or decision["decision"]
    args = decision.get("args", {})
    if kind == "OBSERVE":
        return kind + " " + args["query"]["question"] + " " + ",".join(s["ref"] for s in args.get("subjects", []))
    if kind == "ASK":
        return kind + " " + decision["question"]
    if kind == "FINISH":
        return kind + "." + decision["outcome"] + " " + decision["message"]
    if kind == "MOVE_TO":
        return kind + " " + args["location_id"]
    if kind == "SAY":
        return kind + " " + args["text"]
    return kind + " " + text(args)


def event_line(ev):
    result = ev["result"]
    data = result.get("data") or {}
    desc = action(ev["decision"])
    location = result["robot_state"]["current_location_id"]
    status = result["status"]
    info: object
    if "answer_status" in data:
        info = (data["answer_status"], data.get("answer", {}).get("value"), data["coverage"]["status"],
                data["coverage"].get("region_ref"), data.get("sampled_at_seconds"))
    elif "raw_text" in data:
        info = data.get("raw_turns", data["raw_text"])
    elif "spoken_text" in data:
        info = data["spoken_text"] if data["spoken_text"] != ev["decision"]["args"]["text"] else ""
    elif "outcome" in data or "arrived_location_id" in data:
        info = ""
    else:
        info = data
    return f"{desc} → {status}@{location}" + (" " + text(info) if info else "")


def generate(mode):
    review = REVIEW / mode
    evidence: dict[str, dict] = {}
    mapping = defaultdict(list)
    review.mkdir(parents=True, exist_ok=True)
    traces = review / "traces"
    traces.mkdir(exist_ok=True)
    for model in ("qwen36", "qwen4"):
        if mode == "on":
            model += "_thinking"
        summary = json.loads((ROOT / model / "summary.json").read_text())
        assert summary["complete"]
        for case, row in summary["episodes"].items():
            if row["classification"] != "SEMANTIC_REVIEW" or not row["last_outcome"]:
                continue
            ep = read(ROOT / model / row["record"])
            state = ep["final_state"]
            assert state["runtime"]["state"] == "FINISHED"
            n_initial = len(state["events"]) - len(ep["turns"])
            packet = {"state": state, "initial_event_count": n_initial}
            token = sha256(text(packet).encode()).hexdigest()[:12]
            assert token not in evidence or evidence[token] == packet
            evidence[token] = packet
            mapping[token].append([model, case])
    queues: list[list[str]] = [[], []]
    for i, (token, packet) in enumerate(sorted(evidence.items())):
        (traces / f"{token}.json").write_text(text(packet) + "\n")
        state = packet["state"]
        head = f"{token} {state['current_goal']['initial_request']} {text(state['task_context'])}"
        desc = [head]
        for n, event in enumerate(state["events"], 1):
            j = n - packet["initial_event_count"]
            label = str(j) if j > 0 else f"初始{n}"
            desc.append(label + " " + event_line(event))
        queues[i % 2].append("\n".join(desc))
    for i, queue in enumerate(queues, 1):
        (review / f"queue{i}.txt").write_text("\n\n".join(queue) + "\n")
    (review / "mapping.json").write_text(text(mapping) + "\n")
    print(len(evidence), "distinct public traces", sum(map(len, mapping.values())), "episodes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["off", "on"])
    generate(parser.parse_args().mode)
