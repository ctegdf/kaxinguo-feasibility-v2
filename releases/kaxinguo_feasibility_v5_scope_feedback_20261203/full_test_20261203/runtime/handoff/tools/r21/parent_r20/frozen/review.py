"""Classify by observable obligations; separate paired transport metrics from whole-task review."""

from collections import Counter
from baseline import canonical
from panel import BASE, CANDIDATE
from transport import digest, require

GOOD = {"GOAL_COMPLETED","CORRECT_BLOCKED"}
CLASSES = GOOD | {"MODEL_ERROR","ENVIRONMENT_OR_PARSER","SEMANTIC_REVIEW"}
ERROR_FAMILIES = (
    "ASK","OBSERVE_QUERY","OBSERVE_SCOPE","SAY_DELIVERY","FACT_SOURCE","BRANCH",
    "REPEAT_OR_WAIT","FOLLOW_OR_MOTION","BLOCK_OR_FINISH","PROTOCOL","PARSER_OR_WORLD","OTHER"
)
FIELDS = ["test_id","evidence_sha256","classification","task_obligations","evidence_turns",
          "first_error_turn","error_family","reason","reviewer"]

def packet(e):
    turns=[]
    for t in e["turns"]:
        turns.append({
            "turn":t["turn"],"public_state":t["input"],"proposal":t.get("output"),
            "unparsed_content":t.get("unparsed_content"),"accepted":t.get("decision"),"feedback":t.get("feedback"),
            "next_public_state":t.get("next_input"),"error":t.get("error"),"timing":t.get("timing"),
        })
    return {"test_id":e["test_id"], "original_instruction":e["instruction"],"initial_public_state":e["initial_context"],
            "turns":turns,"final_state":e["final_state"],"execution_outcome":e["outcome"],
            "scoring_error":e.get("scoring_error")}
    
def packet_id(data):
    return digest(canonical(data))

def essential_present(tr):
    if not tr: return False
    return any(t["accepted"] and t["accepted"].get("decision") in {"CALL","ASK"} and
               (t["feedback"] or {}).get("status")=="SUCCESS" for t in tr)

def validate(row, data, key):
    require(row["evidence_sha256"]==key==packet_id(data) and row["test_id"]==data["test_id"],"Review evidence mismatch")
    label=row["classification"]
    require(label in CLASSES and all(str(row[c]).strip() for c in ("task_obligations","reason","reviewer")),
            "Review needs a classification, obligations, reason and reviewer")
    try:
        turns=[int(s.strip()) for s in row["evidence_turns"].split(",")]
    except (AttributeError,ValueError) as exc:
        raise ValueError("Evidence turns must be comma-separated integers") from exc
    n=len(data["turns"])
    require(turns and len(turns)==len(set(turns)) and all(1<=t<=n for t in turns),"Review cites a nonexistent or duplicate turn")
    first=row["first_error_turn"].strip()
    group=row["error_family"].strip()
    if label in GOOD:
        terminal=data["turns"][-1];dec=terminal["accepted"] or {};fb=terminal["feedback"] or {}
        expected="completed" if label=="GOAL_COMPLETED" else "blocked"
        require(data["execution_outcome"]=="FINISHED" and dec.get("decision")=="FINISH"
                and dec.get("outcome")==expected==(fb.get("data") or {}).get("outcome")
                and fb.get("status")=="SUCCESS" and n in turns and not first and not group,
                "Credit requires the executed corresponding FINISH, citation and no failure tag")
        if label=="GOAL_COMPLETED" and n>1:
            require(essential_present(data["turns"][:-1]),"Completion requires an evidenced prior action")
        if essential_present(data["turns"][:-1]):
            require(any(t<n and (data["turns"][t-1]["feedback"] or {}).get("status")=="SUCCESS" for t in turns),
                    "Cite executed task evidence as well as the terminal event")
    elif label=="SEMANTIC_REVIEW":
        require(first in ("","UNLOCATED") and group in ("","OTHER"),"Unresolved semantics cannot certify a first error")
    else:
        require(first=="UNLOCATED" or (first.isdigit() and int(first) in turns),"Cite the evidenced first error")
        require(group in ERROR_FAMILIES,"Missing or unknown first-error family")
    return {f:row[f] for f in FIELDS}

def exact_public_checks(e):
    """Only prior-to-execution, unambiguous protocol faults can be adjudicated automatically."""
    for t in e["turns"]:
        err=t.get("error") or {}
        raw=t.get("output")
        if err.get("phase")=="model_validation" and err.get("message")=="STALE_OR_WRONG_TASK_OUTPUT" and isinstance(raw,dict):
            visible = t["input"]
            if any(raw.get(k)!=visible[k] for k in ("protocol_version","task_id","context_revision")) and t["turn"]==1:
                return {
                    "test_id":e["test_id"],"classification":"MODEL_ERROR","task_obligations":e["instruction"],
                    "evidence_turns":"1","first_error_turn":"1","error_family":"PROTOCOL",
                    "reason":"首步提案的协议、任务或修订标识与公开输入不一致，执行器拒绝了动作。","reviewer":"exact-public-header",
                }
    return None

def paired_metrics(rows, ids, arms):
    lookup={(r["test_id"],r["arm"]):r for r in rows}
    correct={a:0 for a in arms}
    gains=[];losses=[];pending=[];unresolved=[]
    for cid in ids:
        old,new=(lookup[cid,a]["classification"] for a in arms)
        if old not in CLASSES or new not in CLASSES:
            pending.append(cid);continue
        if old=="SEMANTIC_REVIEW" or new=="SEMANTIC_REVIEW":unresolved.append(cid)
        left,right=old in GOOD,new in GOOD
        correct[arms[0]]+=left
        correct[arms[1]]+=right
        if left and not right:losses.append(cid)
        if right and not left:gains.append(cid)
    return {"worlds":len(ids),"adjudicated_pairs":len(ids)-len(pending),"confirmed_correct_in_adjudicated_pairs":correct,
            "confirmed_correct_rate":{a:n/len(ids) for a,n in correct.items()} if ids and not pending else None,
            "net_confirmed":len(gains)-len(losses) if not pending else None,
            "gains":gains,"losses":losses,"unreviewed_pairs":pending,"semantically_unresolved_pairs":unresolved}

def population(rows):
    counts = Counter(r["classification"] for r in rows)
    correct = sum(counts[k] for k in GOOD)
    pending = sum(v for k,v in counts.items() if k not in CLASSES)
    uncertain = counts["ENVIRONMENT_OR_PARSER"] + counts["SEMANTIC_REVIEW"]
    return {"registered":len(rows), "completed_episodes":sum("evidence_sha256" in r for r in rows),
            "reviewed":len(rows)-pending, "ungraded":pending, "classification_counts":dict(sorted(counts.items())),
            "confirmed_correct":correct, "model_errors":counts["MODEL_ERROR"], "environment_or_parser":counts["ENVIRONMENT_OR_PARSER"],
            "semantic_review":counts["SEMANTIC_REVIEW"], "confirmed_correct_rate":correct/len(rows) if rows and not pending else None,
            "possible_correct_counts":[correct, correct+uncertain+pending]}


def aggregate_cases(rows):
    failed = [r for r in rows if r["classification"] == "MODEL_ERROR"]
    families = Counter(r["error_family"] for r in failed)
    return [{"error_family":family, "worlds":count, "test_ids":sorted(r["test_id"] for r in failed if r["error_family"]==family)}
            for family,count in sorted(families.items(),key=lambda x:(-x[1],x[0]))]


