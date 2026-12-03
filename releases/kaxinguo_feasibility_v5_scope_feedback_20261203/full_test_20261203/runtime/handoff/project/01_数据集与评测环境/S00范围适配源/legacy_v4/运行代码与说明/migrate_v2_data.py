"""One-time, idempotent migration of the original 48 fixtures to the v2 contract.

The v1 frozen bytes remain available in Git history and in the original manifest.
This script changes only protocol fields; new v2 scenarios are added separately.
"""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / '数据集及参考计划'
SHARED = ROOT / '提示词与接口配置' / 'shared_context.json'
from protocol import VERSION
from observation_fixtures import observation_args
from observation_render import observation_question, observation_summary
DATASET = 'home_branch_planning_dataset_v5'


def migrate(value):
    if isinstance(value, list):
        return [migrate(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: migrate(item) for key, item in value.items()}
    if result.get('protocol_version') in {'kaxinguo_feasibility_v1', 'kaxinguo_feasibility_v2'}:
        result['protocol_version'] = VERSION
    if result.get('dataset_id') in {'home_branch_planning_dataset_v3', 'home_branch_planning_dataset_v4'}:
        result['dataset_id'] = DATASET
    if result.get('skill') == 'OBSERVE' and 'field' in result.get('args', {}):
        result['args'] = observation_args(result['args']['view_id'], result['args']['field'])
    if 'field' in result and 'view_id' in result and 'value' in result and 'summary' in result:
        args = observation_args(result.pop('view_id'), result.pop('field'))
        result.update(args, resolution='RESOLVED')
        if args['query_type'] == 'READ_TEXT' and result['value'] == '':
            result.update(resolution='NOT_FOUND', value=None)
        elif args['query_type'] == 'APPEARANCE_DESCRIPTION':
            result['value'] = [{'target_ref':item, 'description':item} for item in result['value']]
        elif args['query_type'] == 'OBJECT_CATEGORIES':
            result['value'] = list(dict.fromkeys(result['value']))
        shared = json.loads(SHARED.read_text(encoding='utf-8'))
        result['question'] = observation_question(args, shared)
        result['summary'] = observation_summary(result, shared)
    if result.get('skill') == 'FOLLOW' and 'until_location_id' in result.get('args', {}):
        location = result['args'].pop('until_location_id')
        result['args']['stop_condition'] = {'kind': 'REACH_LOCATION', 'location_id': location}
    if result.get('completion_reason') == 'REACHED_UNTIL_LOCATION':
        result['completion_reason'] = 'REACHED_LOCATION'
        result['triggered_condition_index'] = 0
    if 'follow_assumption' in result:
        result['follow_assumption'] = result['follow_assumption'].replace(
            'until_location_id', 'stop_condition.REACH_LOCATION.location_id')
    if 'reply_spec' in result and 'raw_text' in result and 'raw_turns' not in result:
        result['raw_turns'] = [result['raw_text']]
    return result


def main():
    shared = json.loads(SHARED.read_text(encoding='utf-8'))
    for name in ('test_inputs.json', 'validation_data.json',
                 'coverage_summary.json', 'model_results_template.json'):
        path = DATA / name
        data = migrate(json.loads(path.read_text(encoding='utf-8')))
        if name == 'test_inputs.json':
            data['shared_context'] = shared
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
