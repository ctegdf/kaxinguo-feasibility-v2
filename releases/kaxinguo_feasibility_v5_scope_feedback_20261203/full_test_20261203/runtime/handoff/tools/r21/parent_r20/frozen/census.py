"""Fixed denominators for the census, contemporaneous controls and separate one-step diagnostics."""
from math import fsum,isclose
from baseline import canonical
from comparison import first_divergence,right_action
from panel import BASE,CANDIDATE,ARMS
from review import CLASSES,GOOD,aggregate_cases,paired_metrics,population
from transport import digest,require


def matched(old,new):
    if "routing" not in old or "routing" not in new:
        return []
    before={q["public_input_sha256"]:q for q in old["routing"]}
    pairs=[]
    for q in new["routing"]:
        orig=before.get(q["public_input_sha256"])
        if orig is None:continue
        changed=q["ask_removed"]
        require(not orig["ask_removed"] and not orig["delivery_note_applied"] and not q["delivery_note_applied"] and
                orig["ask_ready"]==q["ask_ready"] and orig["baseline_request_sha256"]==q["baseline_request_sha256"] and
                orig["system_sha256"]==q["system_sha256"] and (orig["request_sha256"]!=q["request_sha256"])==changed and
                (orig["transport_sha256"]!=q["transport_sha256"])==changed,
                "Paired R14 and R18 inputs differ beyond the registered first-turn schema")
        pairs.append({"old_turn":orig["turn"],"new_turn":q["turn"],"public_state_sha256":q["public_input_sha256"],
                      "same_wire":not changed})
    require(pairs and pairs[0]["old_turn"]==pairs[0]["new_turn"]==1,"Missing shared initial state")
    return pairs


def rotation_result(row):
    if "routing" not in row:return None
    proof=row["routing"][0]["ask_ready"]
    if not proof or proof["skill"]!="MOVE_RELATIVE":return None
    want=proof["args"];hits=row["executed_rotations"]
    by_dir={d:fsum(e["angle_deg"] for e in hits if e["motion"]==d) for d in ("ROTATE_CW","ROTATE_CCW")}
    if not hits:label="NO_SUCCESSFUL_ROTATION"
    elif any(e["motion"]!=want["motion"] for e in hits):label="WRONG_DIRECTION_PRESENT"
    elif not isclose(by_dir[want["motion"]],want["angle_deg"],rel_tol=1e-12,abs_tol=1e-9):label="WRONG_TOTAL_ANGLE"
    elif len(hits)==1:label="SINGLE_EXACT_ROTATION"
    else:label="SAME_DIRECTION_SEGMENTS_TOTAL_CORRECT"
    return {"expected":want,"actual_successful_rotations":hits,"degrees_by_direction":by_dir,"rotation_evidence":label,
            "whole_task":row["classification"]}


def history_divergence(old,row):
    for n,(before,after) in enumerate(zip(old["steps"],row["routing"]),1):
        require(before["state_sha256"]==after["public_input_sha256"],"A historical public state diverged before a proposal or receipt")
        if (before["proposal"]!=after["proposal"] or (before["feedback_sha256"] or digest(canonical(None)))!=after["feedback_sha256"]
                or before["error"]!=(after["error"] or {}).get("message")):
            return {"turn":n,"state_sha256":before["state_sha256"],"same_wire":before["request_sha256"]==after["request_sha256"],
                    "r14_proposal":before["proposal"],"current_proposal":after["proposal"],"ask_removed":after["ask_removed"]}
    # Different score with identical actions is an evidence or review issue, recorded separately by the caller.
    return None


def census_summary(exp,rows,probes):
    all_keys=sorted(exp.history)
    candidates={r["test_id"]:r for r in rows if r["arm"]==CANDIDATE}
    controls={r["test_id"]:r for r in rows if r["arm"]==BASE}
    pair_keys=sorted(controls)
    active=sorted(k for k,r in candidates.items() if r["eligible"])
    dormant_controls=sorted(set(pair_keys)-set(active))
    targets=sorted(k for k,r in candidates.items() if r["known_unnecessary_ask"])
    protected=sorted(k for k,r in candidates.items() if r["protected"])
    require(set(candidates)==set(all_keys) and set(pair_keys)==set(exp.pilot) and len(rows)==180 and
            active==exp.anchor["eligible_ids"] and len(active)==15 and len(protected)==18 and len(targets)==6,
            "Census or paired denominator changed")
    now=list(candidates.values())
    overall=population(now)
    historical=[{"test_id":k,"arm":BASE,"classification":exp.history[k]["classification"]} for k in all_keys]
    delta=paired_metrics(historical+now,all_keys,ARMS)
    paired=paired_metrics(rows,pair_keys,ARMS)
    common={k:matched(controls[k],candidates[k]) for k in pair_keys}
    details=[];direct=[];opps=[];rotations={}
    for k in pair_keys:
        old,new=controls[k],candidates[k]
        first=first_divergence(old,new)
        rotations_here={a:rotation_result(r) for a,r in ((BASE,old),(CANDIDATE,new))}
        if any(rotations_here.values()):rotations[k]=rotations_here
        details.append({"test_id":k,"r14":old["classification"],"r18":new["classification"],"first_difference":first,
                        "same_complete_public_packet":old.get("evidence_sha256")==new.get("evidence_sha256") if common[k] else None})
        if (k not in targets or not common[k] or common[k][0]["same_wire"] or old["classification"]!="MODEL_ERROR"
                or old["error_family"]!="ASK" or old["first_error_turn"]!="1" or (old.get("first_proposal") or {}).get("decision")!="ASK"):
            continue
        opps.append(k)
        proof=new["routing"][0]["ask_ready"]
        if (new["classification"]=="GOAL_COMPLETED" and new["first_feedback_status"]=="SUCCESS"
                and right_action(proof,new["first_executed"],exp.rt.shared)):
            direct.append({"test_id":k,"skill":proof["skill"],"state_sha256":common[k][0]["public_state_sha256"]})
    prev_gains=set(exp.anchor["prior_whole_gains"])
    previous=population([candidates[k] for k in pair_keys])
    history_changes={k:history_divergence(exp.history[k],candidates[k]) for k in delta["gains"]+delta["losses"]}
    no_mask_historical_flips=[k for k in sorted(history_changes) if not candidates[k]["ask_removed_turns"]]
    protection_fail=[k for k in protected if candidates[k]["classification"] in CLASSES-GOOD]
    pilot_lost=[k for k in pair_keys if exp.pilot[k]["classification"] in GOOD and candidates[k]["classification"] in CLASSES-GOOD]
    conflicts=[];wire_issues=[]
    for r in rows:
        if r.get("schema_violation_turns") or r.get("header_mismatches") or r.get("undecodable_turns"):
            wire_issues.append([r["test_id"],r["arm"]])
        if "routing" in r:
            expect=[1] if r["eligible"] and r["arm"]==CANDIDATE else []
            if r["ask_removed_turns"]!=expect or r["delivery_note_turns"]:wire_issues.append([r["test_id"],r["arm"]])
        earlier=exp.history_reviews.get(r.get("evidence_sha256"))
        if earlier and any(earlier[f]!=r[f] for f in ("classification","first_error_turn","error_family")):
            conflicts.append([r["test_id"],r["arm"]])
    pending=any(r["classification"] not in CLASSES for r in rows)
    uncertain=sorted({r["test_id"] for r in rows if r["classification"]=="SEMANTIC_REVIEW"})
    groups={r["state_sha256"] for r in direct};skills={r["skill"] for r in direct}
    if conflicts or wire_issues:status="REVIEW_EVIDENCE_OR_SCHEMA"
    elif pending or uncertain:status="AWAIT_CENSUS_OR_PUBLIC_REVIEWS"
    elif paired["losses"] or protection_fail or pilot_lost:status="LOCALIZE_NEW_DEVELOPMENT_LOSSES"
    elif len(direct)<3 or len(groups)<2 or skills!={"FOLLOW","MOVE_RELATIVE"}:status="REVIEW_REPEATABILITY_OF_ASK_GAIN"
    elif delta["net_confirmed"]<=0:status="LOCAL_GAIN_WITHOUT_WHOLE_DEVELOPMENT_GAIN"
    else:status="RETAIN_R18_AS_DEVELOPMENT_CANDIDATE"
    errors=aggregate_cases(now)
    complete=overall["ungraded"]==0
    return {"development":overall,"groups":{"r18_prior_28":previous,"additional_124":population([r for r in now if not r["paired_control"]]),
                "eligible_15":population([candidates[k] for k in active]),"ineligible_137":population([r for r in now if not r["eligible"]]),
                "category":{g:population([r for r in now if r["category"]==g]) for g in sorted({r["category"] for r in now})}},
            "historical_r14_to_current_r18":{"r14_reference_correct":95,"r14_denominator":152,"comparison":delta,
                "flips_without_active_ask_rule":no_mask_historical_flips,"first_difference_for_score_flips":history_changes,
                "other_archived_configuration":{"r17_r16_correct":94,"denominator":152}},
            "fresh_paired":{"all_28":paired,"active_15":paired_metrics(rows,active,ARMS),"inactive_13":paired_metrics(rows,dormant_controls,ARMS),
                "initial_unnecessary_ask_reproduced":opps,"strict_first_action_and_whole_gains":direct,"distinct_direct_states":len(groups),
                "first_action_gain_families":sorted(skills),"whole_gains_outside_strict":sorted(set(paired["gains"])-{x["test_id"] for x in direct}),
                "previous_five_gains_again_whole_correct":sorted(k for k in prev_gains if candidates[k]["classification"] in GOOD),
                "same_public_turns":common,"replications":details},
            "pilot_repeat":{"confirmed_correct_previous":23,"new_confirmed_correct":previous["confirmed_correct"],
                "same_complete_packets":sorted(k for k in pair_keys if candidates[k].get("evidence_sha256")==exp.pilot[k]["packet_sha256"]),
                "previously_correct_lost":pilot_lost,"protected_18":population([candidates[k] for k in protected]),"protected_losses":protection_fail},
            "executed_rotations":rotations,"first_model_error_families":errors,
            "environment_or_parser_worlds":sorted(k for k,r in candidates.items() if r["classification"]=="ENVIRONMENT_OR_PARSER"),
            "unresolved_semantics":uncertain,"wire_issues":wire_issues,"identical_history_review_conflicts":conflicts,
            "fixed_target":{"total":294,"correct_required":265,"other_split_worlds_unrun":142,"full_set_accuracy":None,
                "minimum_development_correct_if_remaining_all_correct":123,"current_confirmed_shortfall_to_123":max(0,123-overall["confirmed_correct"]) if complete else None,
                "minimum_model_rescues_even_if_all_uncertain_and_remaining_pass":max(0,overall["model_errors"]-29) if complete else None},
            "new_instructions":{"completed_one_step_responses":probes["responses_received"],"planned":probes["registered_calls"],
                "status":"COMPLETE" if probes["responses_received"]==probes["registered_calls"] else "PENDING",
                "first_proposal_verdicts":probes["verdict_by_arm"],"counted_in_development":False},
            "follow_up":{"decision":status,"leading_development_model_error":errors[0]["error_family"] if complete and errors else None,
                         "production_promotion":False}}
