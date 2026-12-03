"""Offline invariants; never contacts model services."""
from collections import Counter
from full_experiment import HERE, MODELS, normalized_request
from baseline import canonical
from transport import digest, read, require, wire


def verify(exp):
    require(Counter(p["category"] for p in exp.panel) == {"S": 78, "A": 82, "B": 134}, "S/A/B denominator changed")
    require(Counter(p["split"] for p in exp.panel) == {"development": 152, "regression": 48, "heldout": 94}, "Split changed")
    require(len(exp.schedule) == len(set(exp.schedule)) == 588, "Duplicate or omitted model/world")
    first = Counter(exp.schedule[n][1] for n in range(0, 588, 2))
    require(first == {"qwen36": 147, "qwen35": 147}, "Unbalanced paired order")
    reference = read(HERE / "r19_request_reference.json")["first_request_sha256"]
    matched = 0
    for key in exp.ids:
        a, b = [exp.initial[key][m] for m in MODELS]
        require(normalized_request(a) == normalized_request(b), "Non-model request difference")
        for req in (a, b):
            exp.validator(req)
        if key in reference:
            require(digest(wire(exp.builder.build(exp.initial_state[key], mode="ask_guard"))) == reference[key],
                    "Planner differs from actual R19 initial request")
            matched += 1
    require(matched == 152, "Missing R19 reference states")
    # Reuse the previously validated 684-turn native replay and 56 boundary checks.
    from experiment import Experiment as ParentExperiment
    from verify_offline import verify as verify_parent
    parent = verify_parent(ParentExperiment(exp.rt))
    return {"scope_per_model": 294, "paired_episodes": 588, "same_first_request_except_model": 294,
            "first_model_order": dict(first), "unchanged_R19_initial_planner_requests": matched,
            "ask_rule_eligible_first_worlds": len(exp.eligible), "parent_checks": parent,
            "fresh_model_calls": 0}
