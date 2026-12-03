#!/usr/bin/env python3
"""Six paired, independently drafted fixed-state contrasts. No simulated continuations."""
import argparse
import csv
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from experiment_r24 import Experiment, HANDOFF, MODELS, runtime
from baseline import canonical
from run_full import lock, write_csv
from run_r22 import check_endpoint, collect, save_identical
from transport import digest, read, require, save, wire
from wire_store import WireStore

STATES = HERE / "public_states.json"
RUBRICS = HERE / "rubrics.json"
FIELDS = ["evidence_sha256", "verdict", "reason", "reviewer"]
LABELS = {"PASS", "FAIL", "UNDETERMINED"}


def registered(experiment):
    states, rubrics = read(STATES), read(RUBRICS)
    require(len(states) == 12 and states.keys() == rubrics.keys(), "Unexpected probe registration")
    pairs = {r["pair"] for r in rubrics.values()}
    require(len(pairs) == 6 and all(sum(r["pair"] == p for r in rubrics.values()) == 2 for p in pairs),
            "Expected six contrasting pairs")
    common = {entry["location_id"] for entry in experiment.rt.shared["Semantic_Map"]["locations"]}
    prior = {s["current_goal"]["initial_request"] for s in experiment.parent.initial_state.values()}
    requests = {}
    for key, state in states.items():
        require(state["current_goal"]["initial_request"] not in prior, "Probe repeats old verbatim instruction")
        require(state["context_revision"] == len(state["events"]) + 1 and
                state["robot_state"]["current_location_id"] in common and
                state["runtime"] == {"state": "DECIDING", "active_call_id": None}, "Bad fixed public state")
        for index, event in enumerate(state["events"], 1):
            require(event["context_revision"] == index and event["event_id"] == f"event_{index:03d}" and
                    event["result"]["status"] == "SUCCESS", "Invalid scripted public prefix")
        header = {k: state[k] for k in ("protocol_version", "task_id", "context_revision")}
        for lane in experiment.lanes:
            request = experiment.request(state, lane)
            require(json.loads(request["messages"][-1]["content"]) == state, "Unexpected model-visible probe content")
            witness = {**header, **rubrics[key]["legal_example"]}
            experiment.parent.validator(request).validate(witness)
            requests[key, lane] = request
    manifest = {"experiment": "R24-transfer-fixed-state-v1", "type": "SINGLE_DECISION_SYNTHETIC_PUBLIC_INPUTS",
                "models": experiment.models, "sampling": experiment.manifest["sampling"],
                "planner_kit_sha256": experiment.manifest["kit_sha256"],
                "states_sha256": digest(STATES.read_bytes()), "rubrics_sha256": digest(RUBRICS.read_bytes()),
                "request_sha256": {l: {k: digest(wire(requests[k, l])) for k in states} for l in experiment.lanes}}
    return states, rubrics, requests, manifest


def full_response_ids(root):
    if root.parent.name != "stages":
        return set()
    ids = set()
    for path in (root.parent.parent / "arms").glob("*/call_ledger.jsonl"):
        for line in path.read_bytes().splitlines():
            row = json.loads(line)
            if row["event"] == "RESPONSE_RECEIVED" and row.get("response_id"):
                ids.add(row["response_id"])
    return ids


def grade_records(path, previous, packets):
    entries = dict(previous)
    if path is None:
        return entries
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        require(reader.fieldnames == FIELDS, "Invalid transfer review header")
        seen = set()
        for row in reader:
            key = row["evidence_sha256"]
            require(key in packets and key not in seen, "Unknown or duplicated transfer review")
            seen.add(key)
            if not any(row[k].strip() for k in FIELDS[1:]):
                continue
            require(row["verdict"] in LABELS and row["reason"].strip() and row["reviewer"].strip(),
                    "Incomplete transfer review")
            entries[key] = row
    return entries


def report(exp, root, states, rubrics, requests, stores, submitted_reviews=None):
    blind = root / "report/blind"
    packets, rows = {}, []
    for k,state in states.items():
        for lane, store in stores.items():
            model = exp.lanes[lane]["model_key"]
            row = {"probe": k, "pair": rubrics[k]["pair"], "model": model, "variant": exp.lanes[lane]["variant"],
                   "evidence_sha256": "", "verdict": ""}
            if (k, 1) in store.receipts and (k, 1) not in store.unresolved:
                envelope = json.loads(store.fetch(k, 1, wire(requests[k, lane])))
                content = envelope["choices"][0]["message"].get("content")
                try:
                    proposal = json.loads(content)
                except (TypeError, ValueError):
                    proposal = None
                valid = exp.parent.validator(requests[k, lane]).is_valid(proposal)
                data = {"state": state, "criterion": rubrics[k]["criterion"], "content": content,
                        "proposal": proposal, "schema_valid": valid}
                h = digest(canonical(data))
                save_identical(blind / "packets" / (h + ".json"), data)
                packets[h] = data
                row["evidence_sha256"] = h
            rows.append(row)
    grades_path = root / "reviews.json"
    previous = read(grades_path) if grades_path.exists() else {}
    grades = grade_records(submitted_reviews, previous, packets)
    require(grades.keys() <= packets.keys(), "Stored review lacks confirmed matching receipt")
    for h,r in grades.items():
        require(r["verdict"] != "PASS" or packets[h]["schema_valid"], "Invalid structure cannot pass")
    if submitted_reviews:
        if previous and previous != grades:
            save_identical(root/"review_history"/(digest(canonical(previous))+".json"),previous)
        save(grades_path, grades)
    write_csv(blind/"queue.csv", FIELDS, [{"evidence_sha256": h} for h in sorted(packets.keys()-grades.keys())])
    for row in rows:
        if row["evidence_sha256"] in grades:
            row["verdict"] = grades[row["evidence_sha256"]]["verdict"]
    write_csv(root / "report" / "analysis" / "cases.csv", list(rows[0]), rows)
    stats = []
    for spec in exp.lanes.values():
        selected = [r for r in rows if r["model"] == spec["model_key"] and r["variant"] == spec["variant"]]
        completed = sum(bool(r["evidence_sha256"]) for r in selected)
        reviewed = sum(bool(r["verdict"]) for r in selected)
        all_reviewed = reviewed == len(selected)
        stats.append({"model":spec["model_key"],"variant":spec["variant"],"registered":len(selected),"completed":completed,
                      "reviewed":reviewed,"confirmed_correct":sum(r["verdict"]=="PASS" for r in selected) if all_reviewed else "",
                      "both_members_passed":sum(all(r["verdict"]=="PASS" for r in selected if r["pair"]==p)
                                                for p in set(r["pair"] for r in selected)) if all_reviewed else ""})
    write_csv(root / "report" / "analysis" / "populations.csv", list(stats[0]), stats)
    completed = sum(bool(r["evidence_sha256"]) for r in rows)
    status = {"scope":"SINGLE_DECISION_ONLY", "status":"COMPLETE" if completed==len(rows) else "PARTIAL",
              "completed":completed, "registered":len(rows), "unique_packets":len(packets),
              "unresolved_submissions":sum(len(s.unresolved) for s in stores.values()),
              "reviews_pending":len(packets.keys()-grades.keys()),"new_scores_part_of_294":False}
    save(root / "status.json", status)
    return status


def execute(mode, exp, registered_data, output_dir, models, reviews=None, output=None):
    states, rubrics, requests, manifest = registered_data
    root = output_dir.resolve()
    with lock(root, manifest, create=(mode=="run")):
        def stores(live):
            result={}
            for lane in exp.lanes:
                rt=SimpleNamespace(manifest={**exp.models[exp.lanes[lane]["model_key"]],"arm":lane},
                                   cfg={"max_decisions":1}, reg={"schedule":list(states)})
                path=root/"arms"/lane
                if live: path.mkdir(parents=True,exist_ok=True)
                result[lane]=WireStore(path,rt,live=live)
            return result
        try:
            existing=stores(mode=="run")
            prior=exp.prior_ids|full_response_ids(root)
            owners={}
            def unique(rid, owner):
                require(rid not in prior and not rid.startswith("synthetic-"),"Reused or synthetic transfer response")
                require(owners.setdefault(rid,owner)==owner,"Transfer response ID reused")
            for lane,store in existing.items():
                for rid,(key,turn) in store.response_ids.items():unique(rid,(lane,key,turn))
            if mode=="run":
                for name in ("public_states.json","rubrics.json"):
                    save_identical(root/"inputs"/name,read(HERE/name))
                for lane, store in existing.items():
                    if exp.lanes[lane]["model_key"] in models and any((k,1) not in store.receipts for k in states):
                        check_endpoint(store)
                for i,key in enumerate(states):
                    lanes=list(exp.lanes)
                    for lane in (lanes if i%2==0 else lanes[::-1]):
                        if exp.lanes[lane]["model_key"] not in models: continue
                        raw=existing[lane].fetch(key,1,wire(requests[key,lane]))
                        unique(json.loads(raw)["id"],(lane,key,1))
                existing=stores(False)
            status=report(exp,root,states,rubrics,requests,existing,reviews)
        except (Exception,KeyboardInterrupt) as e:
            recorded = sum(len(list(path.glob("wire/*/01/response_meta.json"))) for path in (root/"arms").glob("*"))
            save(root/"status.json",{"status":"STOPPED","registered":len(requests),"completed":None,
                                     "raw_metadata_files":recorded,"reason":f"{type(e).__name__}: {e}"})
            raise
        if mode=="collect":collect(root,output)
        return status


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("verify","run","report","collect"))
    parser.add_argument("--run-dir",type=Path)
    parser.add_argument("--models",choices=("both",*MODELS),default="both")
    parser.add_argument("--reviews",type=Path)
    parser.add_argument("--output",type=Path)
    for m in MODELS:parser.add_argument("--endpoint-"+m,default=os.environ.get("R24_ENDPOINT_"+m.upper()))
    args=parser.parse_args()
    if args.mode!="verify" and args.run_dir is None:parser.error("--run-dir is required")
    if args.mode=="collect" and args.output is None:parser.error("--output is required for collect")
    if args.reviews and args.mode not in {"report","collect"}:parser.error("--reviews is for report/collect")
    with runtime(HANDOFF/"project") as rt:
        exp=Experiment(rt,{m:getattr(args,"endpoint_"+m) for m in MODELS})
        data=registered(exp)
        if args.mode=="verify":
            result={"status":"PASS","new_model_calls":0,"states":len(data[0]),"validated_legal_examples":len(data[2]),
                    "purpose":"SINGLE_DECISION_ONLY"}
        else:
            selected=MODELS if args.models=="both" else (args.models,)
            result=execute(args.mode,exp,data,args.run_dir,selected,args.reviews,args.output)
        print(json.dumps(result,ensure_ascii=False))

if __name__=="__main__":
    main()
