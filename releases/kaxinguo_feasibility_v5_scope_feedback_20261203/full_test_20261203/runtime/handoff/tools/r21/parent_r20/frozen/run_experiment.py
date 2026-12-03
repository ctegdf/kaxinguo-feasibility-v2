#!/usr/bin/env python3
"""Run and audit the fixed R18 planner over the full development split."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from baseline import canonical, evidence_view, runtime
from experiment import ARMS, Experiment
from header_schema import public_header, HEADER_FIELDS
from delivery import NOTE
from panel import BASE, CANDIDATE, arms_for, rank
from ask_gate import is_ask
from census import census_summary
from probes import evaluate as evaluate_probes
from review import FIELDS, exact_public_checks, packet, packet_id, validate
from run_files import collect, lock, write_csv
from transport import digest, read, require, save, utc_now, wire
from wire_store import MissingReply, WireStore

def open_stores(exp, root, live):
    stores={}
    for arm in ARMS:
        p=root/"arms"/arm
        if live:p.mkdir(parents=True,exist_ok=True)
        stores[arm]=WireStore(p,exp.store_config(arm),live=live)
    return stores

def marker(trace):
    turns=trace["turns"]
    return {"test_id":trace["test_id"],"arm":trace["arm"],"model_calls":len(turns),"usage":trace["usage"],
            "native_evidence_sha256":digest(canonical(evidence_view(trace))),
            "request_sha256":[t["request_sha256"] for t in turns],"response_sha256":[t["response_sha256"] for t in turns],
            "routing_sha256":digest(canonical([t["routing"] for t in turns]))}

def run(exp,root):
    with lock(root,exp.manifest,create=True):
        key=arm=None
        try:
            stores=open_stores(exp,root,True)
            for i,(key,arm) in enumerate(exp.schedule,1):
                st=stores[arm]
                tr=exp.episode(key,arm,st.fetch)
                st.require_no_suffix(key,len(tr["turns"]))
                dest=st.root/"cases"/(key+".json")
                item=marker(tr)
                if dest.exists():require(item==read(dest),"Saved terminal marker differs")
                else:save(dest,item)
                print(f"{i}/{len(exp.schedule)} {key} {arm}: {tr['model_calls']} calls",flush=True)
            for key,arm in exp.probe_schedule:
                store=stores[arm]
                store.fetch(key,1,wire(exp.probe_requests[key][arm]))
                store.require_no_suffix(key,1)
                print(f"probe {key} {arm}",flush=True)
        except Exception as exc:
            save(root/"status.json",{"status":"STOPPED","test_id":key,"arm":arm,"reason":f"{type(exc).__name__}: {exc}","at":utc_now()})
            raise
        save(root/"status.json",{"status":"COMPLETE","at":utc_now()})

def wire_metrics(exp, tr, st):
    matched = []
    rotations = []
    metrics = {"ask_removed_turns":[], "first_executed":None, "first_feedback_status":None, "first_proposal":None, "schema_violation_turns":[], "unknown_region_turns":[], "reminder_turns":[],
               "header_mismatches":[], "undecodable_turns":[], "successful_says":[], "eligible_terminal_count_turns":[], "eligible_answered_turns":[], "delivery_note_turns":[], "ask_proposals":[], "follow_proposals":[], "successful_follows":[], "eligible_turns":[], "slots_applied_turns":[]}
    for t in tr["turns"]:
        n = t["turn"]
        raw = (st.folder((tr["test_id"], n)) / "request.json").read_bytes()
        state = t["input"]
        base = exp.builder.build(state, mode=BASE)
        expected = exp.builder.build(state, mode=tr["arm"])
        route = t["routing"]
        require(raw == wire(expected) and route["baseline_request_sha256"] == digest(wire(base)) and
                route["transport_sha256"] == digest(canonical(expected["structured_outputs"]["json"])), "Transport and normal planner entry disagree")
        require(not route["delivery_note_applied"], "An unregistered delivery note reached the wire")
        if route["terminal_count_event"] is not None:
            metrics["eligible_terminal_count_turns"].append(n)
        if route["answered_event"] is not None:
            metrics["eligible_answered_turns"].append(n)
        if route["delivery_note_applied"]:
            metrics["delivery_note_turns"].append(n)
        drop = route["ask_removed"]
        require(drop == (tr["arm"] == CANDIDATE and route["ask_ready"] is not None), "Wrong ASK switch")
        if drop:
            require(n==1, "ASK masked after first decision")
            metrics["ask_removed_turns"].append(n)
        base_schema = base["structured_outputs"]["json"]
        expected_schema = expected["structured_outputs"]["json"]
        options = [b for b in base_schema["anyOf"] if not (drop and is_ask(b))]
        require(sum(map(is_ask,base_schema["anyOf"]))==1 and expected_schema=={**base_schema,"anyOf":options}
                and expected["structured_outputs"]=={**base["structured_outputs"],"json":expected_schema}
                and expected["messages"][0]=={**base["messages"][0],"content":base["messages"][0]["content"] +
                    (NOTE if route["delivery_note_applied"] else "")}
                and expected["messages"][1:]==base["messages"][1:]
                and {k:v for k,v in expected.items() if k not in ("messages","structured_outputs")} ==
                    {k:v for k,v in base.items() if k not in ("messages","structured_outputs")},
                "Unexpected change to messages, decoder contract, or service configuration")
        if n==1:
            metrics.update(first_executed=t.get("decision"),first_feedback_status=(t.get("feedback") or {}).get("status"),
                           first_proposal=t.get("output"))
        if route["eligible_public_slots"] is not None:
            metrics["eligible_turns"].append(n)
        if route["slots_applied"]:
            metrics["slots_applied_turns"].append(n)
        out = t.get("output")
        if isinstance(out,dict):
            wanted = public_header(state)
            bad = {field:{"expected":wanted[field],"observed":out.get(field)} for field in HEADER_FIELDS
                   if type(out.get(field)) != type(wanted[field]) or out.get(field) != wanted[field]}
            if bad:
                metrics["header_mismatches"].append({"turn":n,"fields":bad})
        else:
            metrics["undecodable_turns"].append(n)
        if out is not None and not exp.validator(expected).is_valid(out):
            metrics["schema_violation_turns"].append(n)
        if "UNKNOWN_REGION_REFERENCE" in (t.get("error") or {}).get("message",""):
            metrics["unknown_region_turns"].append(n)
        if route["reminder"] is not None:
            metrics["reminder_turns"].append(n)
        if isinstance(out, dict) and out.get("decision") == "ASK":
            metrics["ask_proposals"].append({"turn":n, "question":out.get("question"), "reply_spec":out.get("reply_spec"),
                                            "received_reply":(t.get("feedback") or {}).get("status") == "SUCCESS"})
        if isinstance(out, dict) and out.get("decision") == "CALL" and out.get("skill") == "FOLLOW":
            metrics["follow_proposals"].append({"turn":n,"args":out.get("args")})
        accepted, fb = t.get("decision") or {}, t.get("feedback") or {}
        if accepted.get("skill")=="MOVE_RELATIVE" and fb.get("status")=="SUCCESS":
            args=accepted.get("args",{});data=fb.get("data",{})
            if args.get("motion") in ("ROTATE_CW","ROTATE_CCW"):
                require(args["motion"]==data.get("motion") and args.get("angle_deg")==data.get("angle_deg") and
                        data.get("completion_reason")=="MOTION_COMPLETED","Unmatched successful rotation feedback")
                rotations.append({"turn":n,"motion":data["motion"],"angle_deg":data["angle_deg"]})
        if accepted.get("skill") == "SAY" and fb.get("status") == "SUCCESS":
            metrics["successful_says"].append({"turn":n, "text":fb["data"]["spoken_text"],
                                              "location":(fb.get("robot_state") or {}).get("current_location_id")})
        if accepted.get("skill") == "FOLLOW" and fb.get("status") == "SUCCESS":
            metrics["successful_follows"].append({"turn":n, "args":accepted.get("args"), "feedback":fb.get("data"),
                                                "position":(fb.get("robot_state") or {}).get("current_location_id")})
        raw_choice = ((t.get("raw_model_response") or {}).get("choices") or [{}])[0]
        visible = out if out is not None else (raw_choice.get("message") or {}).get("content")
        fault = {k:(t.get("error") or {}).get(k) for k in ("phase","type","message")} if t.get("error") else None
        matched.append({"turn":n, **route, "proposal":visible, "accepted":t.get("decision"),
                        "feedback_sha256":digest(canonical(t.get("feedback"))), "error":fault})
    return {**metrics, "routing":matched, "executed_rotations":rotations}

def read_reviews(path):
    if not path:return {}
    with path.open(encoding="utf-8-sig",newline="") as f:
        reader=csv.DictReader(f)
        require(reader.fieldnames and set(FIELDS)<=set(reader.fieldnames),"Review CSV header differs from the queue")
        rows=[row for row in reader if (row.get("classification") or "").strip()]
    keyed={row["evidence_sha256"]:row for row in rows}
    require(len(rows)==len(keyed),"Duplicate review of the same packet in input file")
    return keyed

def save_reviews(root,prior,submitted):
    change=False
    merged=dict(prior)
    for key,row in submitted.items():
        previous=prior.get(key)
        if previous==row:continue
        if previous:
            name=digest(canonical(previous))+".json"
            save(root/"review_history"/key/name,previous)
        merged[key]=row
        change=True
    if change:save(root/"reviews.json",merged)

def report(exp,root,review_path=None):
    stores=open_stores(exp,root,False)
    prior=read(root/"reviews.json") if (root/"reviews.json").exists() else {}
    submitted=read_reviews(review_path)
    manual={**prior,**submitted};auto={};evidence_by_hash={};keys_by_row={};rows=[]
    ids=set();old_ids=set(exp.anchor["prior_response_ids"])
    for s in stores.values():
        require(not ids.intersection(s.response_ids) and not old_ids.intersection(s.response_ids),"A response ID was reused")
        ids.update(s.response_ids)
        require(all(n==1 for k,n in s.all_keys if k in exp.probes), "A single-decision probe has an extra recorded request")
        require({p.stem for p in (s.root/"cases").glob("*.json")}<={k for k,a in exp.schedule if a==s.arm},"Unknown saved case marker")
    for meta in exp.panel:
        key=meta["test_id"]
        for arm in arms_for(meta):
            st=stores[arm];dest=st.root/"cases"/(key+".json")
            row={**meta,"arm":arm,"classification":"UNTESTED","model_calls":0,"total_tokens":0,"first_error_action":"",
                 "review_method":"NONE","error_family":"","first_error_turn":""}
            rows.append(row)
            if not dest.exists() and not any(k==key for k,n in st.all_keys):continue
            try:tr=exp.episode(key,arm,st.fetch)
            except MissingReply as exc:
                require(not dest.exists(),"A completed trace has no matching response")
                row.update(classification="INTERRUPTED" if any(k==key for k,n in st.intents) else "UNTESTED",reason=str(exc))
                continue
            n=len(tr["turns"]);st.require_no_suffix(key,n)
            item=marker(tr)
            if dest.exists():require(read(dest)==item,"Completed marker did not replay")
            e=evidence_view(tr);p=packet(e);h=packet_id(p)
            if h in evidence_by_hash:
                require(evidence_by_hash[h]==p,"Public evidence hash collision")
            else:
                evidence_by_hash[h]=p
                save(root/"report"/"packets"/(h+".json"),p)
            keys_by_row[key,arm]=h
            header=exact_public_checks(e)
            if header:
                auto[h]=validate({**header,"evidence_sha256":h},p,h)
            row.update(classification="PENDING_REVIEW",review_method="AWAITING_PUBLIC_REVIEW",model_calls=n,
                       total_tokens=tr["usage"]["total_tokens"],evidence_sha256=h,
                       native_evidence_sha256=item["native_evidence_sha256"],native_class=tr["classification"],
                       **wire_metrics(exp,tr,st))
    require(set(manual)<=set(evidence_by_hash),"Review is not bound to a completed packet in this run")
    validated={h:validate(v,evidence_by_hash[h],h) for h,v in manual.items()}
    # A matching packet includes its case, the exact initial state and all actual actions and receipts.
    # Only the public adjudication is reused; every R19 response comes from this run's wire ledger.
    inherited = {h:validate(exp.history_reviews[h],packet_data,h) for h,packet_data in evidence_by_hash.items()
                 if h in exp.history_reviews}
    for row in rows:
        h=row.get("evidence_sha256")
        review=validated.get(h) or inherited.get(h) or auto.get(h)
        if review:
            row.update(**{k:review[k] for k in ("classification","reason","first_error_turn","error_family")},
                       review_method=("PUBLIC_REVIEW" if h in validated else "IDENTICAL_AUDITED_PUBLIC_PACKET" if h in inherited else "EXACT_FIRST_HEADER"),
                       cited_turns=review["evidence_turns"])
            if review["classification"] in {"MODEL_ERROR","ENVIRONMENT_OR_PARSER"}:
                turn=review["first_error_turn"]
                if turn.isdigit():
                    t=evidence_by_hash[h]["turns"][int(turn)-1]
                    proposal=t["accepted"] or t["proposal"]
                    row["first_error_action"]=(proposal.get("skill") or proposal.get("decision") or "INVALID_OUTPUT") if isinstance(proposal,dict) else "INVALID_OUTPUT"
                else:row["first_error_action"]="UNLOCATED"
    pending=set(evidence_by_hash)-set(validated)-set(auto)-set(inherited)
    queue=sorted(pending,key=lambda h:rank("blind-order",h))
    dest=root/"report"
    save(dest/"common_public_contract.json", exp.public_contract())
    if submitted:save_reviews(root,prior,{k:validated[k] for k in submitted})
    write_csv(dest/"to_review.csv",FIELDS,[{"test_id":evidence_by_hash[h]["test_id"],"evidence_sha256":h} for h in queue])
    write_csv(dest/"cases.csv",["test_id","set","category","family","paired_control","known_unnecessary_ask","eligible","control","protected","arm",
              "classification","native_class","review_method","model_calls","total_tokens","error_family","first_error_turn","first_error_action","reason",
              "ask_removed_turns","executed_rotations","first_executed","first_feedback_status","delivery_note_turns","successful_says",
              "ask_proposals","unknown_region_turns","schema_violation_turns","evidence_sha256"],rows)
    save(dest/"results.json",rows)
    probes = evaluate_probes(exp,stores)
    save(dest/"new_instruction_probes.json",probes)
    probe_ids=set(exp.probes)
    counts={a:{"send_intents":len(s.intents),"receipts":len(s.receipts),
                "tokens":sum((v.get("usage") or {}).get("total_tokens",0) for v in s.receipts.values()),
               "development_responses":sum(k not in probe_ids for k,n in s.receipts),
               "probe_responses":sum(k in probe_ids for k,n in s.receipts),
               "development_tokens":sum((v.get("usage") or {}).get("total_tokens",0) for (k,n),v in s.receipts.items() if k not in probe_ids),
               "probe_tokens":sum((v.get("usage") or {}).get("total_tokens",0) for (k,n),v in s.receipts.items() if k in probe_ids),
               "unknown_regions":sum(len(r.get("unknown_region_turns",[])) for r in rows if r["arm"]==a),
               "schema_violations":sum(len(r.get("schema_violation_turns",[])) for r in rows if r["arm"]==a),
               "eligible_answered_turns":sum(len(r.get("eligible_answered_turns",[])) for r in rows if r["arm"]==a),
               "eligible_terminal_count_turns":sum(len(r.get("eligible_terminal_count_turns",[])) for r in rows if r["arm"]==a),
               "ask_removed_turns":sum(len(r.get("ask_removed_turns",[])) for r in rows if r["arm"]==a),
               "delivery_note_turns":sum(len(r.get("delivery_note_turns",[])) for r in rows if r["arm"]==a),
               "successful_says":sum(len(r.get("successful_says",[])) for r in rows if r["arm"]==a),
               "header_mismatches":sum(len(r.get("header_mismatches",[])) for r in rows if r["arm"]==a),
               "undecodable_turns":sum(len(r.get("undecodable_turns",[])) for r in rows if r["arm"]==a),
               "native_class_histogram":dict(Counter(r["native_class"] for r in rows if r["arm"]==a and "native_class" in r)),
               "public_class_histogram":dict(Counter(r["classification"] for r in rows if r["arm"]==a))}
            for a,s in stores.items()}
    summary={"experiment":exp.manifest["experiment"], "scope":"R18 x 152 development worlds, R14 x 28 contemporaneous controls, plus 10 independent one-decision probes x two arms.",
             "registered_episodes":len(exp.schedule), "completed_episodes":len(keys_by_row), "fresh_response_ids":len(ids),
             "unique_public_packets":len(evidence_by_hash),"exact_historical_review_available_packets":len(inherited),
             "distinct_packets_awaiting_review":len(queue),
             "unadjudicated_completed_rows":sum(r["classification"]=="PENDING_REVIEW" for r in rows),
             "arm_accounting":counts, **census_summary(exp,rows,probes),
             "common_public_contract_sha256":exp.manifest["common_contract_sha256"],
             "run_status":read(root/"status.json") if (root/"status.json").exists() else None}
    save(dest/"summary.json",summary)
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("verify","run","report","collect"))
    p.add_argument("--project",required=True,type=Path)
    p.add_argument("--run-dir",type=Path)
    p.add_argument("--endpoint")
    p.add_argument("--output",type=Path)
    p.add_argument("--reviews",type=Path)
    a=p.parse_args()
    if a.mode!="verify" and not a.run_dir:p.error("--run-dir is required")
    if a.mode=="collect" and not a.output:p.error("--output is required")
    if a.reviews and a.mode not in ("collect","report"):p.error("--reviews belongs to collect/report")
    with runtime(a.project,a.endpoint) as rt:
        exp=Experiment(rt)
        if a.mode=="verify":
            from verify_offline import verify
            print(json.dumps(verify(exp),ensure_ascii=False));return
        root=a.run_dir.resolve()
        if a.mode=="run":
            run(exp,root)
            return
        with lock(root,exp.manifest):
            stats=report(exp,root,a.reviews)
            if a.mode=="collect":collect(root,a.output)
        print(json.dumps({k:stats[k] for k in ("registered_episodes","completed_episodes","fresh_response_ids",
                                              "distinct_packets_awaiting_review","new_instructions","follow_up")},ensure_ascii=False))

if __name__=="__main__":
    main()
