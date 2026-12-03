"""Grade completed fixed294 runs with the archived rubrics and actual coverage."""

from unified_observe import _required_coverage
from unified_scoring import assess_trace, binding_features, supporting_observations


LEGACY_SCOPE_CHECKS = {
    "branch_evidence", "happens_before", "scoped_fact_source",
    "semantic_branch_evidence", "occurrence", "repeat_query", "observe_scope_error",
}
QUERY_FEATURES = (
    "operation", "property", "predicate", "relation", "negated", "threshold",
    "comparison", "comparison_regions", "direction", "operator",
)
ANSWER_STATES = {"RESOLVED": "ANSWERED", "NOT_FOUND": "REFERENT_NOT_FOUND",
                 "AMBIGUOUS": "AMBIGUOUS_REFERENT"}


def _observations(env, case):
    initial = case.get("initial_events", [])
    observations = []
    for index, event in enumerate(initial, -len(initial)):
        if event["decision"].get("skill") == "OBSERVE" and event["result"]["status"] == "SUCCESS":
            observations.append((index, {"decision": event["decision"], "feedback": event["result"]}))
    observations.extend((index, event) for index, event in enumerate(env.trace)
                        if event["decision"].get("skill") == "OBSERVE" and event["feedback"]["status"] == "SUCCESS")
    return observations


def _task_requirements(assertions):
    legacy = assertions.get("legacy_expected")
    if legacy is None:
        for requirement in assertions.get("required_observations", []):
            yield "required_fact", requirement
        return
    for action in legacy.get("required_actions", []):
        if action.get("skill") == "OBSERVE":
            args = action.get("args", {})
            if "coverage_requirement" in args:
                query = args["query"]
                yield "required_action", {**query, **args["coverage_requirement"],
                                          "subjects": args.get("subjects", [])}
    for fact in legacy.get("required_report_facts", []):
        args = fact.get("args", {})
        if "coverage_requirement" in args and "value" in fact:
            yield "required_fact", {**args["query"], **args["coverage_requirement"],
                                    "subjects": args.get("subjects", []),
                                    "answer_status": ANSWER_STATES[fact.get("resolution", "RESOLVED")],
                                    "value": fact["value"], "occurrence": fact.get("occurrence", 1)}


def _question_key(args, location, shared):
    try:
        _, _, ir = _required_coverage(args, shared, location, None)
    except (ValueError, KeyError, TypeError):
        return None
    features = tuple(ir.get(key) for key in QUERY_FEATURES)
    subjects = [{key: value for key, value in binding_features(binding).items() if key != "region"}
                for binding in ir.get("bindings", [])]
    return features, subjects


def _covered(data, requirement):
    coverage = data.get("coverage", {})
    return (data["location_id"] == requirement["location_id"]
            and coverage.get("status") == "COMPLETE"
            and coverage.get("region_ref") == requirement.get("coverage_region"))


def _scope_checks(observations, requirements, shared):
    actual = []
    for index, event in observations:
        data = event["feedback"]["data"]
        args = event["decision"]["args"]
        actual.append((index, data, _question_key(args, data["location_id"], shared)))

    checks = []
    for kind, requirement in requirements:
        args = {"query": {key: requirement[key] for key in ("question", "answer_type")}}
        if requirement.get("subjects"):
            args["subjects"] = requirement["subjects"]
        wanted = _question_key(args, requirement["location_id"], shared)
        matched = []
        misplaced = []
        has_complete_scope = False
        for index, data, semantic in actual:
            complete = _covered(data, requirement)
            has_complete_scope = has_complete_scope or complete
            if wanted is None or semantic != wanted:
                continue
            (matched if complete else misplaced).append(index)
        also_sufficient = supporting_observations(observations, requirement, shared) if "value" in requirement else []
        # A complete, correctly scoped alternative query may prove this goal.
        # Require a recognizable misplaced query and no such scope before
        # assigning failure from coverage alone.
        proven = bool(misplaced and not has_complete_scope and not also_sufficient)
        checks.append({"kind": kind, "requirement": requirement, "matching_coverage_indices": matched,
                       "sufficient_fact_indices": also_sufficient, "misplaced_query_indices": misplaced,
                       "proven_scope_failure": proven})
    return checks


def _legacy_only_failure(score, env):
    """Detect legacy observation and ASK criteria needing scoped review."""
    failed = [check for check in score.get("assertion_evidence", []) if not check["passed"]]
    migrated_ask = any(event["decision"]["decision"] == "ASK" and path == "NATIVE_UNIFIED"
                       for event, path in zip(env.trace, env.execution_paths))
    observations = any(event["decision"].get("skill") == "OBSERVE" for event in env.trace)

    compatible_names = set()
    for check in failed:
        name = check["assertion"]
        detail = check["detail"]
        if name == "selected_skill/argument_constraint" and isinstance(detail, dict):
            if not (detail.get("skill") == "OBSERVE" and observations
                    or detail.get("decision") == "ASK" and migrated_ask):
                return False
        elif not (name in LEGACY_SCOPE_CHECKS and observations
                  or name == "clarification_raw_turns" and migrated_ask):
            return False
        compatible_names.add(name)
    return bool(compatible_names) and set(score.get("violations", [])) <= compatible_names


def _first_error_index(score):
    first = score.get("first_proven_error_event")
    if first is not None:
        return first
    return min((index for check in score.get("assertion_evidence", []) if not check["passed"]
                for index in check["event_indices"] if index >= 0), default=None)


def evaluate(env, case, migration_row, shared):
    """Return the verdict and evidence for a replayed episode that reached FINISH."""
    observations = _observations(env, case)
    assertions = case["assertions"]
    legacy = env.score()
    native = assess_trace(env.trace, case, shared) if "legacy_expected" not in assertions else None
    task_checks = _scope_checks(observations, _task_requirements(assertions), shared)
    reference_matches = {
        step: supporting_observations(observations, check["requirement"], shared)
        for step, check in migration_row.get("executor_checks", {}).items()
    }
    evidence = {
        "legacy": legacy,
        "native": native,
        "coverage": {"task_checks": task_checks, "reference_observation_matches": reference_matches},
        "review_reasons": [],
        "first_proven_error_event": None,
        "first_proven_error_reason": None,
        "review_status": None,
    }
    proven = [index for check in task_checks if check["proven_scope_failure"]
              for index in check["misplaced_query_indices"] if index >= 0]
    if proven:
        evidence["first_proven_error_event"] = min(proven)
        evidence["first_proven_error_reason"] = "WRONG_OBSERVATION_SCOPE"
        evidence["review_status"] = "FAIL"
        return "MODEL_ERROR", evidence

    score = native if native is not None else legacy
    status = score.get("review_status")
    evidence["review_status"] = status
    if status == "PASS":
        last = env.trace[-1]["decision"]
        return ("CORRECT_BLOCKED" if last["outcome"] == "blocked" else "GOAL_COMPLETED"), evidence
    if status == "FAIL":
        if native is not None or not _legacy_only_failure(legacy, env):
            evidence["first_proven_error_event"] = _first_error_index(score)
            evidence["first_proven_error_reason"] = "UNMET_TASK_OBLIGATION"
            return "MODEL_ERROR", evidence
        evidence["review_status"] = "PENDING_SCOPE_OR_ASK_REVIEW"
        evidence["review_reasons"].append("LEGACY_SCOPE_OR_ASK_COMPATIBILITY")
    else:
        evidence["review_reasons"].append(status or "UNRECOGNIZED_RUBRIC_STATUS")
    return "SEMANTIC_REVIEW", evidence
