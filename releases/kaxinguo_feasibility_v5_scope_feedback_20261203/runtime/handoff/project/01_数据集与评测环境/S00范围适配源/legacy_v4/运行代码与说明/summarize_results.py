"""Summarize v3 evidence; completed transport is separate from policy/goal success."""
import argparse
from collections import defaultdict
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_VERSION = 'live_run_trajectory_v3'
CRITERIA = ('structure_and_arguments', 'required_observation_evidence', 'correct_branch',
            'all_required_actions', 'constraints_respected', 'completion_at_correct_time')
GROUP = ('schema_version', 'protocol_version', 'dataset_id', 'architecture', 'model_name', 'endpoint',
         'transport', 'is_mock_endpoint', 'settings_id', 'split')
COSTS = ('model_calls', 'prompt_tokens', 'completion_tokens', 'total_tokens',
         'usage_missing_calls', 'model_latency_seconds', 'elapsed_seconds')
COUNTS = ('ask_count', 'ask_completed_count', 'clarification_turn_count', 'wait_elapsed_seconds')
META = ('primary_group', 'bucket', 'family_id', 'contrast_group_id', 'architecture_support',
        'legacy_regression', 'is_extension', 'extension_kind', 'composition_signature', 'length_band')
METRICS = ('required_action_count', 'matched_required_action_count', 'extra_action_count',
           'necessary_ask_count', 'actual_ask_count', 'matched_ask_count', 'matched_actual_ask_count', 'missing_evidence_count',
           'premature_action_count', 'premature_finish_count', 'wait_refresh_error_count',
           'repeat_count_error_count', 'observe_target_error_count', 'observe_scope_error_count',
           'observe_query_error_count', 'constraint_preservation_error_count',
           'skill_selection_error_count', 'skill_parameter_error_count')
SKILLS = ('MOVE_TO', 'OBSERVE', 'FOLLOW', 'MOVE_RELATIVE', 'SAY', 'WAIT')
SKILL_FIELDS = tuple(f'{skill}_{key}' for skill in SKILLS
                     for key in ('calls', 'required', 'matched', 'selected', 'parameter_checked', 'parameter_errors'))
FIELDS = ('run_id', 'started_at', 'test_id', 'task_id', *GROUP, *META,
          'outcome', 'terminal_outcome', 'classification', 'evaluation_scope',
          'goal_feasible', 'policy_correct', 'goal_completed', 'review_status', 'violations',
          'bt_model_call_reused_from', 'selected_for_metrics', *CRITERIA,
          'notes', 'reviewer', 'reviewed_at', *COSTS, *COUNTS, *METRICS, *SKILL_FIELDS)


def review_value(value):
    if value is None or value == '':
        return ''
    if value is True or value == 'true':
        return 'true'
    if value is False or value == 'false':
        return 'false'
    raise ValueError(f'Review criteria must be boolean or null, got {value!r}')


def classify(row):
    if row['outcome'] == 'ARCHITECTURE_UNSUPPORTED':
        return 'ARCHITECTURE_EXCLUDED'
    if any(row.get(key) == 'false' for key in CRITERIA):
        return 'HUMAN_CONFIRMED_FAIL'
    if row.get('review_status') == 'PENDING_ENVIRONMENT':
        return 'ENVIRONMENT_COVERAGE_GAP'
    if row.get('review_status') == 'PENDING_HUMAN_REVIEW' and row['outcome'] != 'FINISHED':
        return 'PENDING_HUMAN_REVIEW'
    if row['outcome'] != 'FINISHED':
        return 'EXECUTION_OR_STRUCTURE_FAIL'
    if all(row.get(key) == 'true' for key in CRITERIA):
        return 'HUMAN_CONFIRMED_PASS'
    if row.get('policy_correct') == 'false':
        return 'CONSTRAINT_FAIL'
    if row.get('policy_correct') == 'true':
        return 'CONSTRAINT_PASS' if row.get('goal_completed') == 'true' else 'CORRECT_BLOCKED'
    return 'PENDING_HUMAN_REVIEW'


def apply_review(row):
    row['classification'] = classify(row)
    if row['classification'] == 'HUMAN_CONFIRMED_FAIL':
        row['policy_correct'] = row['goal_completed'] = 'false'
    elif row['classification'] == 'HUMAN_CONFIRMED_PASS':
        row['policy_correct'] = 'true'
        row['goal_completed'] = str(row['terminal_outcome'] == 'completed').lower()
    return row


def row_from_run(run):
    config = json.dumps(run['config_snapshot'], sort_keys=True, ensure_ascii=False)
    row = {key: run.get(key, '') for key in FIELDS}
    row['settings_id'] = hashlib.sha256(config.encode('utf-8')).hexdigest()
    row['dataset_id'] = run.get('dataset_id', run['config_snapshot'].get('dataset_id', ''))
    row['is_mock_endpoint'] = str(run['is_mock_endpoint']).lower()
    row['evaluation_scope'] = 'MOCK_FIXTURE' if run['is_mock_endpoint'] else 'MODEL_TRAJECTORY'
    row['bt_model_call_reused_from'] = run.get('bt_model_call_reused_from') or ''
    row['selected_for_metrics'] = 'false'
    row['terminal_outcome'] = (run.get('terminal_decision') or {}).get('outcome', '')
    for key in (*META, 'split'):
        row[key] = run.get('metadata', {}).get(key, '')
    for key in ('legacy_regression', 'is_extension'):
        row[key] = str(bool(run.get('metadata', {}).get(key, False))).lower()
    evaluation = run.get('evaluation') or {}
    for key in ('policy_correct', 'goal_completed', 'goal_feasible'):
        row[key] = review_value(evaluation.get(key))
    row['review_status'] = evaluation.get('review_status', 'PENDING_HUMAN_REVIEW')
    row['violations'] = json.dumps(evaluation.get('violations', []), ensure_ascii=False)
    review = run.get('human_review') or {}
    criteria = review.get('criteria') or {}
    for key in CRITERIA:
        row[key] = review_value(criteria.get(key))
    for key in ('notes', 'reviewer', 'reviewed_at'):
        row[key] = review.get(key) or ''
    for key in (*COSTS, *COUNTS):
        row[key] = run['counters'].get(key, 0)
    metrics = evaluation.get('metrics', {})
    for key in METRICS:
        row[key] = metrics.get(key, '')
    for skill in SKILLS:
        row[f'{skill}_calls'] = run['counters']['skill_calls'].get(skill, 0)
        for key in ('required', 'matched', 'selected', 'parameter_checked', 'parameter_errors'):
            row[f'{skill}_{key}'] = metrics.get('skills', {}).get(skill, {}).get(key, '')
    return apply_review(row)


def merge_review(row, old):
    if old is None:
        return row
    if any(str(row[key]) != str(old.get(key, '')) for key in ('run_id', 'test_id', 'task_id', *GROUP)):
        raise ValueError('run_id was reused for different trajectory metadata')
    for key in CRITERIA:
        if row[key] == '':
            row[key] = review_value(old.get(key))
    for key in ('notes', 'reviewer', 'reviewed_at'):
        if not row[key]:
            row[key] = old.get(key, '')
    return apply_review(row)


def write_csv(path, fields, rows):
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def ratio(numerator, denominator):
    return numerator / denominator if denominator else ''


def outcome_counts(rows):
    applicable = [row for row in rows if row['classification'] != 'ARCHITECTURE_EXCLUDED']
    judged = [row for row in applicable if row['policy_correct'] != '']
    feasible = [row for row in applicable if row['goal_feasible'] == 'true']
    feasible_judged = [row for row in feasible if row['goal_completed'] != '']
    completed = sum(row['goal_completed'] == 'true' for row in feasible_judged)
    policy = sum(row['policy_correct'] == 'true' for row in judged)
    return {'scenarios_run': len(applicable), 'excluded_run_count': len(rows) - len(applicable),
            'policy_judged_count': len(judged), 'policy_correct_count': policy,
            'policy_correct_rate': ratio(policy, len(judged)),
            'pending_review_count': sum(row['policy_correct'] == '' for row in applicable),
            'feasible_run_count': len(feasible), 'feasible_judged_count': len(feasible_judged),
            'goal_completed_count': completed,
            'goal_completion_rate': ratio(completed, len(feasible_judged)),
            'blocked_count': sum(row['terminal_outcome'] == 'blocked' for row in applicable),
            'unsupported_count': sum(row['bucket'] == 'A10' and row['terminal_outcome'] == 'blocked'
                                     for row in applicable),
            'policy_correct_lower_bound_all_applicable': ratio(policy, len(applicable)),
            'goal_completion_lower_bound_all_feasible': ratio(completed, len(feasible)),
            'feasible_pending_review_count': len(feasible)-len(feasible_judged)}


OUTCOMES = tuple(outcome_counts([]))


def diagnostic_rates(rows):
    measured = [row for row in rows if row['required_action_count'] != '']
    def total(key, subset=measured):
        return sum(float(row[key]) for row in subset if row[key] != '')
    necessary = total('necessary_ask_count')
    matched = total('matched_ask_count')
    actual = total('actual_ask_count')
    matched_actual = sum(float(row.get('matched_actual_ask_count')
                        if row.get('matched_actual_ask_count') not in (None,'')
                        else row.get('matched_ask_count') or 0) for row in measured)
    yields = [('necessary_clarification_recall', matched, necessary),
              ('unnecessary_question_rate', max(0, actual - matched_actual), actual)]
    checks = [
        ('missing_evidence_rate', 'missing_evidence_count', measured),
        ('premature_action_rate', 'premature_action_count', measured),
        ('premature_finish_rate', 'premature_finish_count', measured),
        ('clarified_constraint_preservation_rate', 'constraint_preservation_error_count',
         [row for row in measured if float(row['actual_ask_count'] or 0) > 0]),
        ('wait_refresh_correct_rate', 'wait_refresh_error_count',
         [row for row in measured if float(row['WAIT_calls'] or 0) > 0 and float(row['OBSERVE_calls'] or 0) > 0]),
        ('repeat_correct_rate', 'repeat_count_error_count',
         [row for row in measured if row['bucket'] in {'B10', 'A07'}]),
    ]
    for name, key, subset in checks:
        errors = sum(float(row[key] or 0) > 0 for row in subset)
        numerator = len(subset) - errors if 'correct' in name or 'preservation' in name else errors
        yields.append((name, numerator, len(subset)))
    return [{'metric': name, 'numerator': numerator, 'denominator': denominator,
             'rate': ratio(numerator, denominator)} for name, numerator, denominator in yields]


def summarize(runs_dir, out_dir, include_mock=False):
    dataset = json.loads((ROOT / '数据集及参考计划' / 'test_inputs.json').read_text(encoding='utf-8'))
    catalog = {case['test_id']: case for case in dataset['cases']}
    length_path = ROOT / '数据集及参考计划' / 'length_composition_report.json'
    lengths = {row['case_id']: row['length_band'] for row in
               json.loads(length_path.read_text(encoding='utf-8')).get('cases', [])} if length_path.exists() else {}
    branch_path = ROOT / '数据集及参考计划' / 'branch_manifest.json'
    branch_tasks = json.loads(branch_path.read_text(encoding='utf-8')).get('tasks', []) if branch_path.exists() else []
    out_dir.mkdir(parents=True, exist_ok=True)
    scenarios_path = out_dir / 'scenarios.csv'
    rows = {}
    if scenarios_path.exists():
        with scenarios_path.open(encoding='utf-8-sig', newline='') as handle:
            for old in csv.DictReader(handle):
                if old.get('schema_version') != SCHEMA_VERSION or old.get('protocol_version') != dataset['protocol_version']:
                    raise ValueError('Existing scenarios.csv uses an unsupported trajectory/protocol version')
                if old.get('is_mock_endpoint') == 'true' and not include_mock:
                    continue
                old['selected_for_metrics'] = 'false'
                rows[old['run_id']] = old
    scanned = set()
    for path in sorted([*runs_dir.glob('*.json'), *runs_dir.glob('*.json.gz')]):
        try:
            raw = gzip.decompress(path.read_bytes()).decode('utf-8') if path.suffix == '.gz' else path.read_text(encoding='utf-8')
            run = json.loads(raw)
        except (ValueError, OSError) as exc:
            print(f'Skipping unreadable JSON {path.name}: {exc}', file=sys.stderr)
            continue
        if not isinstance(run, dict) or run.get('schema_version') != SCHEMA_VERSION:
            raise ValueError(f'{path}: unsupported trajectory version')
        if run.get('protocol_version') != dataset['protocol_version']:
            raise ValueError(f'{path}: protocol_version does not match current dataset')
        if type(run.get('is_mock_endpoint')) is not bool:
            raise ValueError(f'{path}: missing/invalid is_mock_endpoint')
        if run['is_mock_endpoint'] and not include_mock:
            continue
        case = catalog.get(run['test_id'], {})
        if case.get('task_id') != run['task_id'] or run['architecture'] not in {'bt', 'step'}:
            raise ValueError(f'{path}: unknown or mismatched scenario/architecture')
        row = row_from_run(run)
        if row['dataset_id'] and row['dataset_id'] != dataset['dataset_id']:
            raise ValueError(f'{path}: dataset_id does not match current catalog')
        row['dataset_id'] = dataset['dataset_id']
        row['length_band'] = lengths.get(run['test_id'], row['length_band'])
        run_id = row['run_id']
        if run_id in scanned and any(str(rows[run_id][key]) != str(row[key])
                                    for key in ('outcome', 'bt_model_call_reused_from', *COSTS)):
            raise ValueError(f'Conflicting copies of run {run_id}')
        rows[run_id] = merge_review(row, rows.get(run_id))
        scanned.add(run_id)
    latest, groups = {}, defaultdict(list)
    for run_id in sorted(scanned):
        row = rows[run_id]
        group = tuple(row[key] for key in GROUP)
        groups[group].append(row)
        key = group, row['test_id']
        if key not in latest or (row['started_at'], run_id) > (latest[key]['started_at'], latest[key]['run_id']):
            latest[key] = row
    for row in latest.values():
        row['selected_for_metrics'] = 'true'

    family_rows, group_rows, cost_rows, skill_rows, diagnostic_rows, contrast_rows, rate_rows = [], [], [], [], [], [], []
    slice_rows, branch_rows = [], []
    for group, runs in sorted(groups.items()):
        meta = dict(zip(GROUP, group))
        selected = [row for (key, _), row in latest.items() if key == group]
        same_split = [case for case in catalog.values()
                      if case.get('metadata', {}).get('split', '') == meta['split']]
        allowed = [case for case in same_split if meta['architecture'] != 'bt'
                   or case.get('metadata', {}).get('architecture_support') != 'STEP_ONLY']
        for primary in ('S', 'B', 'A'):
            subset = [row for row in selected if row['primary_group'] == primary]
            expected = [case for case in allowed if case.get('metadata', {}).get('primary_group') == primary]
            families = sorted({case.get('metadata', {}).get('family_id') for case in expected})
            measured_rates, goal_rates = [], []
            for family in families:
                family_run = [row for row in subset if row['family_id'] == family]
                counts = outcome_counts(family_run)
                family_expected = sum(case['metadata']['family_id'] == family for case in expected)
                family_rows.append({**meta, 'primary_group': primary, 'family_id': family,
                                    'scenario_count': family_expected, **counts})
                if counts['policy_correct_rate'] != '':
                    measured_rates.append(counts['policy_correct_rate'])
                if counts['goal_completion_rate'] != '':
                    goal_rates.append(counts['goal_completion_rate'])
            excluded = sum(case.get('metadata', {}).get('primary_group') == primary and
                           case.get('metadata', {}).get('architecture_support') == 'STEP_ONLY'
                           for case in same_split) if meta['architecture'] == 'bt' else 0
            group_rows.append({**meta, 'primary_group': primary, 'scenario_count': len(expected),
                               'architecture_excluded_count': excluded, **outcome_counts(subset),
                               'family_count': len(families), 'families_judged': len(measured_rates),
                               'macro_policy_correct_rate': ratio(sum(measured_rates), len(measured_rates)),
                               'macro_goal_completion_rate': ratio(sum(goal_rates), len(goal_rates))})
        slices = {
            'core': lambda c: not c['metadata'].get('is_extension', False),
            'fixed_extension': lambda c: c['metadata'].get('extension_kind') == 'fixed',
            'prior_extension': lambda c: c['metadata'].get('extension_kind') == 'prior',
            'additional_extension': lambda c: c['metadata'].get('is_extension', False) and c['metadata'].get('extension_kind') not in {'fixed', 'prior'},
            'legacy_regression': lambda c: c['metadata'].get('legacy_regression', False),
            'new_branch_core': lambda c: c['metadata'].get('primary_group') == 'B' and not c['metadata'].get('legacy_regression', False) and not c['metadata'].get('is_extension', False),
            **{f'length_{band}': (lambda c, band=band: lengths.get(c['test_id']) == band)
               for band in ('short', 'medium', 'long', 'extended')},
        }
        for name, predicate in slices.items():
            expected = [case for case in allowed if predicate(case)]
            ids = {case['test_id'] for case in expected}
            slice_rows.append({**meta, 'slice': name, 'scenario_count': len(expected),
                               **outcome_counts([row for row in selected if row['test_id'] in ids])})
        for skill in SKILLS:
            judged = [row for row in selected if all(row[f'{skill}_{key}'] != ''
                      for key in ('required', 'selected', 'parameter_checked', 'parameter_errors', 'matched'))]
            required = sum(int(row[f'{skill}_required']) for row in judged)
            matched = sum(int(row[f'{skill}_matched']) for row in judged)
            selected_count = sum(int(row[f'{skill}_selected']) for row in judged)
            checked = sum(int(row[f'{skill}_parameter_checked']) for row in judged)
            errors = sum(int(row[f'{skill}_parameter_errors']) for row in judged)
            skill_rows.append({**meta, 'skill': skill, 'required_count': required,
                               'matched_count': matched, 'selected_count': selected_count,
                               'parameter_checked': checked, 'parameter_errors': errors,
                               'selection_recall': ratio(selected_count, required),
                               'parameter_correct_rate': ratio(max(0, checked - errors), checked),
                               'actual_calls': sum(int(row[f'{skill}_calls']) for row in selected)})
        for metric in METRICS:
            values = [float(row[metric]) for row in selected if row[metric] != '']
            diagnostic_rows.append({**meta, 'metric': metric, 'total': sum(values),
                                    'measured_scenarios': len(values), 'per_scenario': ratio(sum(values), len(values))})
        rate_rows.extend({**meta, **row} for row in diagnostic_rates(selected))
        minimal_pairs = json.loads((ROOT / '数据集及参考计划' / 'minimal_contrasts.json').read_text(encoding='utf-8'))['pairs']
        allowed_ids = {case['test_id'] for case in allowed}
        judged_pairs = []
        for pair in minimal_pairs:
            members = {pair['left'], pair['right']}
            if not members <= allowed_ids:
                continue
            observed = [row for row in selected if row['test_id'] in members]
            complete = len(observed) == 2 and all(row['policy_correct'] != '' for row in observed)
            correct = all(row['policy_correct'] == 'true' for row in observed)
            if complete:
                judged_pairs.append((pair['changed_factor'], correct))
            contrast_rows.append({**meta, 'contrast_group_id': pair['contrast_id'],
                                  'scope': 'MINIMAL_PAIR', 'changed_factor': pair['changed_factor'], 'expected_count': 2,
                                  'run_count': len(observed), 'fully_judged': str(complete).lower(),
                                  'all_policy_correct': str(correct).lower() if complete else '',
                                  'member_judged_count': sum(row['policy_correct'] != '' for row in observed),
                                  'member_correct_count': sum(row['policy_correct'] == 'true' for row in observed),
                                  'member_correct_rate': ratio(sum(row['policy_correct'] == 'true' for row in observed), sum(row['policy_correct'] != '' for row in observed))})
        contrast_groups = defaultdict(set)
        for case in allowed:
            contrast_groups[case['metadata']['contrast_group_id']].add(case['test_id'])
        for key, members in sorted(contrast_groups.items()):
            if len(members) < 2:
                continue
            observed = [row for row in selected if row['test_id'] in members]
            judged = sum(row['policy_correct'] != '' for row in observed)
            correct = sum(row['policy_correct'] == 'true' for row in observed)
            complete = len(observed) == len(members) and judged == len(members)
            contrast_rows.append({**meta, 'contrast_group_id': key, 'scope': 'DECLARED_GROUP',
                'changed_factor': 'see per-case metadata', 'expected_count': len(members), 'run_count': len(observed),
                'fully_judged': str(complete).lower(), 'all_policy_correct': str(correct == len(members)).lower() if complete else '',
                'member_judged_count': judged, 'member_correct_count': correct, 'member_correct_rate': ratio(correct, judged)})
        selected_by_id = {row['test_id']: row for row in selected}
        for task in branch_tasks:
            relevant = set(task.get('case_ids', [])) & allowed_ids
            if not relevant or 'declared_leaves' not in task:
                continue
            cases = [case for case in task.get('cases', []) if case['case_id'] in relevant]
            declared = {leaf['id'] for leaf in task['declared_leaves'] if leaf.get('reachable', True)}
            designed = {case.get('author_declared_leaf') for case in cases} & declared
            passed = {case.get('author_declared_leaf') for case in cases
                      if selected_by_id.get(case['case_id'], {}).get('policy_correct') == 'true'} & declared
            independent = task.get('condition_independent_effect', {})
            designed_effect = sum(any(set(pair) <= relevant for pair in info.get('pairs', [])) for info in independent.values())
            passed_effect = sum(any(set(pair) <= relevant and all(selected_by_id.get(cid, {}).get('policy_correct') == 'true' for cid in pair)
                                    for pair in info.get('pairs', [])) for info in independent.values())
            branch_rows.append({**meta, 'task_id': task['task_id'], 'applicable_case_count': len(relevant),
                'reachable_declared_leaf_count': len(declared), 'designed_leaf_count': len(designed),
                'policy_correct_leaf_count': len(passed), 'leaf_correct_coverage': ratio(len(passed), len(declared)),
                'declared_condition_count': len(independent), 'designed_independent_effect_count': designed_effect,
                'policy_correct_independent_effect_count': passed_effect,
                'pending_case_count': sum(cid in selected_by_id and selected_by_id[cid]['policy_correct'] == '' for cid in relevant),
                'unrun_case_count': len(relevant-set(selected_by_id)),
                'scope_note': 'Leaf assignment is authored; a solved leaf requires the independent per-case policy judgment.'})
        recipient_pairs = [correct for factor, correct in judged_pairs if factor == 'explicit_recipient']
        rate_rows.append({**meta, 'metric': 'recipient_location_contrast_consistency_rate',
                          'numerator': sum(recipient_pairs), 'denominator': len(recipient_pairs),
                          'rate': ratio(sum(recipient_pairs), len(recipient_pairs))})
        logical = {row['bt_model_call_reused_from'] or row['run_id'] for row in runs}
        missing = {row['bt_model_call_reused_from'] for row in runs if row['bt_model_call_reused_from']
                   and row['bt_model_call_reused_from'] not in scanned}
        totals = {key: sum(float(row[key]) if key.endswith('seconds') else int(row[key]) for row in runs)
                  for key in (*COSTS, *COUNTS)}
        cost_rows.append({**meta, 'trajectory_count': len(runs), 'actual_api_calls': totals.pop('model_calls'),
                          'logical_planning_episodes': len(logical), 'missing_cached_source_runs': len(missing), **totals})
    write_csv(scenarios_path, FIELDS, [{key: row.get(key, '') for key in FIELDS}
              for row in sorted(rows.values(), key=lambda row: (tuple(row[k] for k in GROUP), row['test_id'], row['started_at'], row['run_id']))])
    write_csv(out_dir / 'families.csv', (*GROUP, 'primary_group', 'family_id', 'scenario_count', *OUTCOMES), family_rows)
    write_csv(out_dir / 'groups.csv', (*GROUP, 'primary_group', 'scenario_count', 'architecture_excluded_count', *OUTCOMES,
              'family_count', 'families_judged', 'macro_policy_correct_rate', 'macro_goal_completion_rate'), group_rows)
    write_csv(out_dir / 'skills.csv', (*GROUP, 'skill', 'required_count', 'matched_count', 'selected_count', 'parameter_checked', 'parameter_errors',
              'selection_recall', 'parameter_correct_rate', 'actual_calls'), skill_rows)
    write_csv(out_dir / 'diagnostics.csv', (*GROUP, 'metric', 'total', 'measured_scenarios', 'per_scenario'), diagnostic_rows)
    write_csv(out_dir / 'behavior_rates.csv', (*GROUP, 'metric', 'numerator', 'denominator', 'rate'), rate_rows)
    write_csv(out_dir / 'contrasts.csv', (*GROUP, 'contrast_group_id', 'scope', 'changed_factor', 'expected_count', 'run_count', 'fully_judged', 'all_policy_correct',
              'member_judged_count', 'member_correct_count', 'member_correct_rate'), contrast_rows)
    write_csv(out_dir / 'slices.csv', (*GROUP, 'slice', 'scenario_count', *OUTCOMES), slice_rows)
    write_csv(out_dir / 'branches.csv', (*GROUP, 'task_id', 'applicable_case_count', 'reachable_declared_leaf_count', 'designed_leaf_count',
              'policy_correct_leaf_count', 'leaf_correct_coverage', 'declared_condition_count', 'designed_independent_effect_count',
              'policy_correct_independent_effect_count', 'pending_case_count', 'unrun_case_count', 'scope_note'), branch_rows)
    write_csv(out_dir / 'costs.csv', (*GROUP, 'trajectory_count', 'actual_api_calls', 'logical_planning_episodes',
              'missing_cached_source_runs', *COSTS[1:], *COUNTS), cost_rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runs-dir', type=Path, required=True)
    parser.add_argument('--out-dir', type=Path)
    parser.add_argument('--include-mock', action='store_true')
    args = parser.parse_args()
    if not args.runs_dir.is_dir():
        parser.error('--runs-dir must be an existing directory')
    summarize(args.runs_dir, args.out_dir or args.runs_dir, args.include_mock)


if __name__ == '__main__':
    main()
