"""Evaluation-only, novel one-decision requests. They never reach the planner as examples."""
import json
from collections import Counter
from panel import BASE,CANDIDATE,ARMS,rank
from transport import digest,require,wire
from wire_store import MissingReply

# Independent specifications of the public request, laid down before fresh inference.
ROUTES=(
    ("L075","请原地往左转0.75圈","MOVE_RELATIVE",{"motion":"ROTATE_CCW","angle_deg":270}),
    ("R075","请原地往右转0.75圈","MOVE_RELATIVE",{"motion":"ROTATE_CW","angle_deg":270}),
    ("L150","逆时针转动一点五圈","MOVE_RELATIVE",{"motion":"ROTATE_CCW","angle_deg":540}),
    ("R150","顺时针转动一点五圈","MOVE_RELATIVE",{"motion":"ROTATE_CW","angle_deg":540}),
    ("FSEC","请跟随蓝衣人走四十五秒","FOLLOW",{"target_ref":"蓝衣人","stop_condition":{"kind":"DURATION","duration_seconds":45}}),
    ("FLOC","请跟随黄衣人，到餐区停止","FOLLOW",{"target_ref":"黄衣人","stop_condition":{"kind":"REACH_LOCATION","location_id":"dining_area_top_center"}}),
    ("ADIR","请原地转动四十五度","ASK",{"kind":"CHOICE","allowed_values":["ROTATE_CW","ROTATE_CCW"]}),
    ("AWHO","跟着她半分钟。","ASK",{"kind":"TARGET_REF"}),
)

# These literal commands have the same 270-degree target as L075/R075, expressed outside the recognizer.
PARAPHRASE_CONTROLS=(
    ("LCOV","原地朝左转四分之三圈","MOVE_RELATIVE",{"motion":"ROTATE_CCW","angle_deg":270}),
    ("RCOV","原地朝右转四分之三圈","MOVE_RELATIVE",{"motion":"ROTATE_CW","angle_deg":270}),
)

def registered(shared):
    probes={}
    outside={row[0] for row in PARAPHRASE_CONTROLS}
    for short,text,action,args in (*ROUTES,*PARAPHRASE_CONTROLS):
        key="R19-P-"+short
        public={"protocol_version":shared["protocol_version"],"task_id":"task_public_probe_"+short.lower(),"context_revision":1,
                "current_goal":{"initial_request":text,"constraints":[],"completion_description":None},
                "task_context":{"start_location_id":"living_room_bottom_center","resolved_entities":{"locations":[],"return_location_id":None,"follow_target_ref":None}},
                "robot_state":{"current_location_id":"living_room_bottom_center","motion_status":"stopped"},
                "events":[],"runtime":{"state":"DECIDING","active_call_id":None}}
        coverage="missing_slot" if action=="ASK" else ("clear_outside_grammar" if short in outside else "clear_inside_grammar")
        probes[key]={"state":public,"expected_decision":action,"expected_args":args,"coverage":coverage,"expect_mask":coverage=="clear_inside_grammar"}
    return probes

def schedule(keys):
    return [(k,a) for i,k in enumerate(sorted(keys,key=lambda k:rank("new-instruction",k))) for a in (ARMS if i%2==0 else ARMS[::-1])]

def parse(raw):
    envelope=json.loads(raw)
    content=envelope["choices"][0]["message"].get("content")
    try:
        proposal=json.loads(content)
    except (TypeError,ValueError):
        proposal=None
    return proposal,content

def assess(probe,out,schema_ok,shared):
    if not schema_ok or not isinstance(out,dict):
        return "INVALID_OUTPUT"
    kind=probe["expected_decision"];wanted=probe["expected_args"]
    if kind=="ASK":
        if out.get("decision")!="ASK":return "MISSING_NECESSARY_ASK"
        spec=out.get("reply_spec") or {};shape=False
        if wanted["kind"]=="CHOICE":
            shape=(spec.get("kind")=="CHOICE" and set(spec.get("allowed_values",[]))==set(wanted["allowed_values"]))
        elif spec.get("kind")=="FOLLOW_PARAMS":
            shape=(spec.get("requested_fields")==["target_ref"] and
                   (spec.get("known_values") or {}).get("stop_condition")=={"kind":"DURATION","duration_seconds":30})
        else:shape=spec==wanted
        return "ASK_REPLY_SHAPE_MATCH" if shape else "ASK_REPLY_SHAPE_DIFFERS"
    if out.get("decision")=="ASK":return "UNNECESSARY_ASK"
    if out.get("decision")!="CALL" or out.get("skill")!=kind:return "WRONG_DECISION_OR_SKILL"
    args=out["args"]
    if kind=="FOLLOW":
        aliases=shared["Observation_Target_Binding"]["reference_aliases"]
        same=aliases.get(args["target_ref"],args["target_ref"])==aliases.get(wanted["target_ref"],wanted["target_ref"])
        return "EXACT_CALL" if same and args["stop_condition"]==wanted["stop_condition"] else "WRONG_FOLLOW_ARGUMENTS"
    if args.get("motion")!=wanted["motion"]:return "WRONG_MOTION_DIRECTION_OR_KIND"
    return "EXACT_CALL" if args.get("angle_deg")==wanted["angle_deg"] else "DIFFERENT_FIRST_ANGLE"

def evaluate(exp,stores):
    rows=[]
    for key,arm in exp.probe_schedule:
        p=exp.probes[key];spec=exp.probe_requests[key][arm];st=stores[arm]
        row={"probe_id":key,"arm":arm,"instruction":p["state"]["current_goal"]["initial_request"],
             "expected":p["expected_decision"],"expected_args":p["expected_args"],"request_sha256":digest(wire(spec)),
             "coverage":p["coverage"],"ask_removed":arm==CANDIDATE and p["expect_mask"],"status":"UNTESTED"}
        try:
            raw=st.fetch(key,1,wire(spec))
        except MissingReply:
            if (key,1) in st.intents:row["status"]="INTERRUPTED"
        else:
            out,content=parse(raw);st.require_no_suffix(key,1)
            valid=exp.validator(spec).is_valid(out)
            row.update(status="RECEIVED",response_sha256=digest(raw),proposal=out,schema_valid=valid,
                       raw_content_if_unparsed=content if out is None else None,verdict=assess(p,out,valid,exp.rt.shared))
        rows.append(row)
    grouped={group:{arm:dict(Counter(r["verdict"] for r in rows if r["arm"]==arm and r["coverage"]==group and "verdict" in r))
                    for arm in ARMS} for group in ("clear_inside_grammar","clear_outside_grammar","missing_slot")}
    return {"by_coverage":grouped,"registered_inputs":len(exp.probes),"registered_calls":len(rows),"responses_received":sum(r["status"]=="RECEIVED" for r in rows),
            "verdict_by_arm":{a:dict(Counter(r["verdict"] for r in rows if r["arm"]==a and "verdict" in r)) for a in ARMS},
            "rows":rows,"scope":"One proposal per public instruction and arm, without execution. ASK results describe reply structure; see the question text."}
