"""Separate completed-task scoring from model rejection and environment gaps.

Only completed, unmodified trajectories receive task scores. An interrupted
environment must not turn the unexecuted suffix into model omissions.
"""
from copy import deepcopy


def prefix_findings(trace, case, shared):
    """Only positive evidence of a violation; never require an unexecuted suffix."""
    from clarification_contract import check_question
    from protocol import PlanError
    from verify_release import SemanticOracle
    violations=[];review=[]
    expected=case['expected']
    if case.get('metadata',{}).get('legacy_regression'):
        from legacy_task_evaluation import authored_constraints
        expected=authored_constraints(case,shared)
    for i,item in enumerate(trace):
        d=item['decision'];skill=d.get('skill',d['decision'])
        if skill in expected.get('forbidden_skills',[]):
            violations.append('forbidden_action:'+skill)
        if d.get('skill')=='MOVE_TO' and d['args']['location_id'] in expected.get('forbidden_move_destinations',[]):
            violations.append('forbidden_destination:'+d['args']['location_id'])
        if d['decision']=='ASK':
            try:
                if not check_question(d['question'],d['reply_spec'],shared):
                    review.append({'reason':'ASK_QUESTION_PARAPHRASE_REQUIRES_TEXT_REVIEW','event_index':i})
            except PlanError as exc:
                violations.append('MODEL_REQUEST_REJECTED:'+str(exc))
    oracle=SemanticOracle(case,{'Robot_State':case['initial_robot_state']},shared)
    for item in trace:
        try:
            generated=oracle.step(item['decision'])
            if generated!=item['feedback']:break
        except PlanError as exc:
            if str(exc).startswith(('QUESTION_TEXT_REVIEW_REQUIRED', 'TARGET_TEXT_REVIEW_REQUIRED', 'SEMANTIC_QUERY_REVIEW_REQUIRED')):
                review.append({'reason': str(exc)})
            else:
                violations.append('MODEL_REQUEST_REJECTED:'+str(exc))
            break
        except (ValueError,KeyError):
            break
    review.extend({'reason':reason} for reason in set(oracle.pending_review)
                  if not any(r['reason']==reason for r in review))
    return sorted(set(violations)),review


def assess_run(run, case, shared):
    from single_task_evaluation import assess_trace
    feasible = case['expected'].get('goal_feasible_in_scenario', case['expected'].get('goal_feasible'))
    trace = [{'decision': t['environment_call']['decision'],
              'feedback': t['environment_call']['actual_result']}
             for t in run['turns'] if (t.get('environment_call') or {}).get('completed')]
    if run['outcome'] == 'FINISHED':
        result = assess_trace(trace, case, shared)
        result['goal_feasible'] = feasible
        return result
    error = deepcopy(run.get('error_detail') or {})
    code = error.get('code', '')
    environment = (error.get('responsibility') == 'SIMULATOR_COVERAGE_ISSUE'
                   or code.startswith(('ORACLE_COVERAGE_GAP', 'SIMULATOR_DATA_ERROR', 'MISSING_OBSERVATION_FACT')))
    review = (error.get('responsibility') == 'INSUFFICIENT_EVIDENCE'
              or code.startswith(('QUESTION_TEXT_REVIEW_REQUIRED', 'TARGET_TEXT_REVIEW_REQUIRED', 'SEMANTIC_QUERY_REVIEW_REQUIRED')))
    prefix_violations,prefix_review=prefix_findings(trace,case,shared)
    model = (not environment and not review and run['outcome'] in
             {'STRUCTURAL_FAILURE', 'ENVIRONMENT_REJECTED', 'DECISION_LIMIT_EXCEEDED'})
    definite=model or bool(prefix_violations)
    status = 'FAIL' if definite else 'PENDING_ENVIRONMENT' if environment else 'PENDING_HUMAN_REVIEW'
    return {'policy_correct': False if definite else None,
            'goal_completed': False if definite else None, 'goal_feasible': feasible,
            'review_status': status, 'semantic_review_required': review or bool(prefix_review),
            'review_reasons': [{'reason': code or run['outcome'], 'evidence': error},*prefix_review],
            'violations': sorted(set(prefix_violations + (['MODEL_REQUEST_REJECTED:' + code] if model else []))),
            'metrics': {}, 'assertion_evidence': [],
            'environment_coverage_gap': environment,
            'completed_event_count': len(trace),
            'unexecuted_suffix_scored': False,
            'evaluation_scope': 'INTERRUPTED_RUN_CAUSE_ONLY'}
