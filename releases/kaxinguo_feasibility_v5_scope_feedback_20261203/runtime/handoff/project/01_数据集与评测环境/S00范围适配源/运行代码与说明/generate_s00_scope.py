"""Generate the independent S00 evaluation scope from fixed302 task semantics."""
import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT.parent / 'configs' / 'fixed302_manifest.json'
CASES = ROOT / '数据集及参考计划' / 'expanded_legacy_cases.json'
PRIOR_REVIEW = ROOT / 'reports' / 'E01.01_case_review.csv'
OUT_CSV = ROOT / 'reports' / 's00_fixed302_scope_r1.csv'
OUT_JSON = ROOT / 'reports' / 's00_fixed302_scope_manifest.json'
VERSION = '20261108-step-v5-fixed302-A-s00-r1'
LIST_NAME = 'step_v5_fixed302_in_scope_s00_r1'

HUMAN_STOP = re.compile(
    r'(?:直到|直至)\s*(?:我|用户)\s*(?:(?:说|叫|喊)(?:你)?\s*)?(?:停|停止|停下|叫停)'
    r'|(?:或者|或)?\s*(?:我|用户)\s*(?:(?:说|叫|喊)(?:你)?\s*)?(?:停|停止|停下|叫停)'
    r'(?:任一先(?:发生|到)(?:为准|者)?|以先(?:发生|到)(?:为准|者)?|先(?:发生|到)|任一|时|后|就)?')
IN_EXECUTION_INTERVENTION = re.compile(
    r'(?:执行中|执行期间|执行过程中|执行时|开始后|开始执行后|跟随过程中|动作过程中|动作期间)'
    r'.{0,12}(?:暂停|中断|取消|改为|改成|更改|更换|调整)'
    r'|(?:暂停|中断|取消|更改|更换|调整|临时修改).{0,12}'
    r'(?:执行中|执行期间|执行过程中|执行时|开始后|开始执行后|跟随过程中|动作过程中|动作期间)')
QUOTED_TEXT = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|‘[^’]*’|"[^"]*"|\'[^\']*\'')
FOLLOW_MENTION = re.compile(r'跟(?:着|随|到|我|他|她|它|用户|人|猫|狗|孩子)')


def stop_kinds(action):
    stop = action.get('args', {}).get('stop_condition', {})
    if stop.get('kind') == 'ANY_OF':
        return [part.get('kind') for part in stop.get('conditions', [])]
    return [stop.get('kind')]


def prior_markers():
    if not PRIOR_REVIEW.exists():
        return {}
    with PRIOR_REVIEW.open(newline='', encoding='utf-8') as handle:
        return {row['test_id']: row.get('full_task_review', '')
                for row in csv.DictReader(handle)}


def classify_scope(task, follow_actions):
    semantic_task = QUOTED_TEXT.sub('', task)
    task_has_follow = bool(FOLLOW_MENTION.search(semantic_task))
    task_requires_human_stop = task_has_follow and bool(HUMAN_STOP.search(semantic_task))
    reference_has_human_stop = any(
        'USER_STOP' in stop_kinds(action) for action in follow_actions)
    intervention = bool(IN_EXECUTION_INTERVENTION.search(semantic_task))

    if task_requires_human_stop:
        composite = any('USER_STOP' in stop_kinds(action)
                        and action.get('args', {}).get('stop_condition', {}).get('kind') == 'ANY_OF'
                        for action in follow_actions)
        status = 'OUT_OF_SCOPE'
        reason_category = ('HUMAN_STOP_IN_COMPOSITE_CONDITION' if composite
                           else 'HUMAN_STOP_REQUIRED')
        reason = ('原任务要求的 FOLLOW 结束条件包含人为停止；整条任务排除，不删分支继续计分。'
                  if composite else '原任务要求跟随直至用户发出停止信号。')
    elif intervention:
        status = 'OUT_OF_SCOPE'
        reason_category = 'IN_EXECUTION_INTERVENTION_REQUIRED'
        reason = '任务依赖动作执行期间的暂停、中断、取消或临时修改。'
    else:
        status = 'IN_SCOPE'
        reason_category = ''
        if follow_actions:
            reason = '原任务仅要求非人为FOLLOW条件；动作开始前的ASK仍属正常澄清。'
        else:
            reason = '原任务无需本阶段排除的执行中人为停止或任务修改能力。'

    if task_requires_human_stop and reference_has_human_stop:
        crosscheck = 'MATCH'
    elif task_requires_human_stop:
        crosscheck = 'REFERENCE_MISSING_HUMAN_STOP'
    elif reference_has_human_stop:
        crosscheck = 'REFERENCE_ADDS_HUMAN_STOP'
    else:
        crosscheck = 'NO_HUMAN_STOP'
    return {
        'scope_status': status,
        'exclusion_category': reason_category,
        'decision_reason': reason,
        'task_semantics_requires_human_stop': task_requires_human_stop,
        'reference_condition_crosscheck': crosscheck,
    }


def main():
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    dataset = json.loads(CASES.read_text(encoding='utf-8'))
    cases = {case['test_id']: case for case in dataset['cases']}
    markers = prior_markers()
    ids = manifest['test_ids']
    if len(ids) != 302 or len(set(ids)) != 302 or set(ids) - set(cases):
        raise ValueError('FIXED302_SOURCE_SET_MISMATCH')

    rows = []
    excluded_ids = []
    retained_ids = []
    for test_id in ids:
        case = cases[test_id]
        task = case['legacy_source']['public']['payload']['Task']['instruction']
        expected = case['legacy_source']['private']['expected']
        category = case['main_category']
        follow_actions = [action for action in expected.get('required_actions', [])
                          if action.get('skill') == 'FOLLOW']
        classification = classify_scope(task, follow_actions)
        status = classification['scope_status']
        if status == 'OUT_OF_SCOPE':
            excluded_ids.append(test_id)
        else:
            retained_ids.append(test_id)

        stops = sorted({kind for action in follow_actions for kind in stop_kinds(action) if kind})
        rows.append({
            'test_id': test_id,
            'main_category': category,
            'original_task': task,
            'reference_plan_follow_stop_types': '|'.join(stops),
            'scope_status': status,
            'exclusion_category': classification['exclusion_category'],
            'decision_reason': classification['decision_reason'],
            'task_semantics_requires_human_stop': str(
                classification['task_semantics_requires_human_stop']).lower(),
            'reference_condition_crosscheck': classification['reference_condition_crosscheck'],
            'prior_review_marker': markers.get(test_id, '')
        })

    if len(retained_ids) + len(excluded_ids) != 302 or set(retained_ids) & set(excluded_ids):
        raise ValueError('S00_CASE_DISPOSITION_NOT_EXHAUSTIVE')
    if Counter(row['main_category'] for row in rows if row['scope_status'] == 'IN_SCOPE') != Counter(
            {category: sum(cases[test_id]['main_category'] == category for test_id in retained_ids)
             for category in ('S', 'B', 'A')}):
        raise ValueError('S00_CATEGORY_COUNT_MISMATCH')

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    groups = {category: sum(cases[test_id]['main_category'] == category for test_id in retained_ids)
              for category in ('S', 'B', 'A')}
    exclusions = Counter(row['exclusion_category'] for row in rows if row['scope_status'] == 'OUT_OF_SCOPE')
    payload = {
        'version': VERSION,
        'evaluation_list_name': LIST_NAME,
        'source_fixed302_run_id': manifest['run_id'],
        'source_selection': manifest['selection'],
        'source_manifest_sha256': hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
        'case_source_sha256': hashlib.sha256(CASES.read_bytes()).hexdigest(),
        'original_case_count': 302,
        'excluded_count': len(excluded_ids),
        'excluded_ids': excluded_ids,
        'excluded_by_reason': dict(sorted(exclusions.items())),
        'retained_count': len(retained_ids),
        'retained_ids': retained_ids,
        'retained_by_main_category': groups,
        'a02_02_marker': markers.get('A02-02', ''),
        'scope_csv': OUT_CSV.name,
        'scope_csv_sha256': hashlib.sha256(OUT_CSV.read_bytes()).hexdigest(),
        'historical_scores_note': 'Historical 121/302 remains on its original batch and denominator; retained-subset model success has not been measured.'
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: payload[key] for key in (
        'version', 'evaluation_list_name', 'original_case_count', 'excluded_count',
        'excluded_ids', 'excluded_by_reason', 'retained_count', 'retained_by_main_category',
        'a02_02_marker')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
