"""Compare the public decisions and successful first actions in paired trajectories."""
from transport import require

def first_divergence(old,new):
    if "routing" not in old or "routing" not in new:
        return None
    keys=("proposal","accepted","feedback_sha256","error")
    for x,y in zip(old["routing"],new["routing"]):
        require(x["public_input_sha256"]==y["public_input_sha256"], "States diverged before observable actions or feedback")
        if any(x[k]!=y[k] for k in keys):
            return {"turn":x["turn"],"state_sha256":x["public_input_sha256"],
                    "same_wire":x["request_sha256"]==y["request_sha256"],"base_request_sha256":x["request_sha256"],
                    "variant_request_sha256":y["request_sha256"],"delivery_note":y["delivery_note_applied"],"ask_removed":y["ask_removed"],
                    "base_proposal":x["proposal"],"variant_proposal":y["proposal"],"same_feedback":x["feedback_sha256"]==y["feedback_sha256"],
                    "base_error":x["error"],"variant_error":y["error"]}
    require(len(old["routing"])==len(new["routing"]), "Different native lengths after identical observable history")
    return None


def right_action(proof, action, shared):
    if not proof or not action or action.get("decision")!="CALL" or action.get("skill")!=proof["skill"]:
        return False
    args=action["args"]
    if proof["skill"]!="FOLLOW":
        return args==proof["args"]
    expected=proof["args"]
    aliases=shared["Observation_Target_Binding"]["reference_aliases"]
    return (args.get("stop_condition")==expected["stop_condition"]
            and aliases.get(args["target_ref"],args["target_ref"])==aliases.get(expected["target_ref"],expected["target_ref"]))


