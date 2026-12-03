"""Deterministic binding and a resumable interpreter for the fixed BT subset.

This module never reads hidden_environment, expected, or reference_trace.
The caller supplies only actual completed results to the generator.
"""
from copy import deepcopy
from pathlib import Path
import json
import math
import re
from jsonschema import Draft202012Validator
from observation_targets import (canonical_reference, object_class,
                                 outside_declared_object_region)

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / '提示词与接口配置'
VERSION = 'kaxinguo_feasibility_v4'
_VALIDATORS = {}


class PlanError(ValueError):
    """Invalid structure, dependency, argument, branch, or completion control."""


class OutOfScopeInput(ValueError):
    """An input outside the frozen normal-execution/simple-reply contract."""


class PendingEvent(Exception):
    """An active normal-execution call has not yet reached its end condition."""


def validate(name, value):
    if name not in _VALIDATORS:
        schema = json.loads((CONFIG_DIR / 'schemas' / (name + '.schema.json')).read_text())
        Draft202012Validator.check_schema(schema)
        _VALIDATORS[name] = Draft202012Validator(schema)
    errors = list(_VALIDATORS[name].iter_errors(value))
    if errors:
        raise PlanError(f'SCHEMA_{name}: ' + errors[0].message[:400])


def resolve(value, results):
    if isinstance(value, dict) and set(value) == {'ref'} and isinstance(value['ref'], dict):
        ref = value['ref']
        node_id = ref['node_id']
        if node_id not in results or results[node_id].get('status') != 'SUCCESS':
            raise PlanError('RESULT_NOT_AVAILABLE: ' + node_id)
        result = results[node_id]
        for key in ref['path']:
            if not isinstance(result, dict) or key not in result:
                raise PlanError('RESULT_PATH_NOT_AVAILABLE')
            result = result[key]
        if result is None:
            raise OutOfScopeInput('UNKNOWN_RESULT')
        return deepcopy(result)
    if isinstance(value, dict) and set(value) == {'concat'}:
        parts = [resolve(part, results) for part in value['concat']]
        if not all(type(part) is str for part in parts):
            raise PlanError('TEXT_PART_MUST_BE_STRING')
        return ''.join(parts)
    if isinstance(value, dict):
        return {k: resolve(v, results) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, results) for v in value]
    return value


def evaluate(condition, results):
    op = condition['op']
    if op in {'AND', 'OR'}:
        # All referenced evidence must exist, even in a logically short-circuited term.
        values = [evaluate(c, results) for c in condition['conditions']]
        return all(values) if op == 'AND' else any(values)
    if op == 'NOT':
        return not evaluate(condition['condition'], results)
    left, right = resolve(condition['left'], results), resolve(condition['right'], results)
    if type(left) is not type(right):
        raise PlanError('CONDITION_TYPE_MISMATCH')
    if op == 'EQ':
        if type(left) not in (str, int, bool):
            raise PlanError('SCALAR_COMPARISON_REQUIRED')
        return left == right
    if type(left) is not int or op not in {'GT', 'LT'}:
        raise PlanError('INTEGER_COMPARISON_REQUIRED')
    return left > right if op == 'GT' else left < right


def _number(text):
    words = {'零': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4,
             '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}
    if '分之' in text:
        parts = text.split('分之')
        if len(parts) != 2:
            return None
        denominator, numerator = (_number(part) for part in parts)
        return numerator / denominator if denominator and numerator is not None else None
    if '/' in text:
        parts = text.split('/')
        if len(parts) != 2:
            return None
        numerator, denominator = (_number(part) for part in parts)
        return numerator / denominator if denominator and numerator is not None else None
    if text == '半':
        return 0.5
    if '点' in text:
        parts = text.split('点')
        if len(parts) == 2 and parts[1] and all(c in words and words[c] < 10 for c in parts[1]):
            whole = _number(parts[0])
            if whole is not None:
                return whole + float('0.' + ''.join(str(words[c]) for c in parts[1]))
    if text in words:
        return float(words[text])
    if '十' in text:
        parts = text.split('十')
        if len(parts) == 2 and parts[0] in ('', *words) and parts[1] in ('', *words):
            tens = 1 if not parts[0] else words[parts[0]]
            ones = 0 if not parts[1] else words[parts[1]]
            return float(tens * 10 + ones)
    match = re.fullmatch(r'(\d+(?:\.\d+)?)', text)
    return float(match.group(1)) if match else None


def _quantity(text, quantity):
    compact = re.sub(r'\s+', '', text).strip('。.!！?？')
    prefixes = {'DISTANCE_M': ('前进', '后退'), 'ANGLE_DEG': ('左转', '右转', '旋转'),
                'DURATION_SECONDS': ('每隔', '等待', '等'), 'REPEAT_COUNT': ('共', '重复')}
    for prefix in prefixes[quantity]:
        if compact.startswith(prefix):
            compact = compact[len(prefix):]
            break
    unit_maps = {
        'DISTANCE_M': {'米': 1, 'm': 1, '厘米': .01, 'cm': .01},
        'ANGLE_DEG': {'度': 1, '°': 1, '圈': 360},
        'DURATION_SECONDS': {'秒': 1, '秒钟': 1, '分钟': 60, '分': 60, '小时': 3600},
        'REPEAT_COUNT': {'次': 1},
    }
    units = unit_maps[quantity]
    for unit, factor in sorted(units.items(), key=lambda item: -len(item[0])):
        if compact.endswith(unit):
            value = _number(compact[:-len(unit)])
            break
    else:
        value, factor = _number(compact), 1
    if value is None or not math.isfinite(value) or value <= 0:
        raise OutOfScopeInput('REPLY_NEEDS_CLARIFICATION')
    value *= factor
    if not math.isfinite(value):
        raise OutOfScopeInput('REPLY_NEEDS_CLARIFICATION')
    if quantity == 'REPEAT_COUNT':
        if not value.is_integer():
            raise OutOfScopeInput('INTEGER_REPEAT_COUNT_REQUIRED')
        return int(value)
    return value


def _stop_condition(text, shared):
    compact = re.sub(r'\s+', '', text).strip('。.!！?？')
    if any(token in compact for token in ('至少', '至多', '之后再', '然后再', '再到', '并且', '同时', '负', '-')):
        raise OutOfScopeInput('REPLY_NEEDS_CLARIFICATION')
    if re.match(r'^跟(?:着|随)?[^，,]+[，,]', compact):
        compact = re.split(r'[，,]', compact, maxsplit=1)[1]
    parts = re.split(r'或者|或', compact)
    if not 1 <= len(parts) <= 3:
        raise OutOfScopeInput('REPLY_NEEDS_CLARIFICATION')
    conditions = []
    for part in parts:
        duration = re.fullmatch(r'(?:等|持续|跟)?(\d+(?:\.\d+)?|[零一二两三四五六七八九十半点]+)(秒|分钟|分|小时)(?:后|就)?(?:停止|停|结束)?', part)
        if duration:
            value = _number(duration.group(1))
            if value is None or not math.isfinite(value) or value <= 0:
                raise OutOfScopeInput('REPLY_NEEDS_CLARIFICATION')
            factor = {'秒': 1, '分钟': 60, '分': 60, '小时': 3600}[duration.group(2)]
            conditions.append({'kind': 'DURATION', 'duration_seconds': value * factor})
            continue
        matches = set()
        for loc in shared['Semantic_Map']['locations']:
            for name in (loc['location_id'], loc['name'], *loc['aliases']):
                if re.fullmatch(r'(?:机器人)?(?:到|抵达|达到)' + re.escape(name) + r'(?:就|后)?(?:停止|停下|停|为止)?', part):
                    matches.add(loc['location_id'])
        if len(matches) == 1:
            conditions.append({'kind': 'REACH_LOCATION', 'location_id': matches.pop()})
            continue
        raise OutOfScopeInput('REPLY_NEEDS_CLARIFICATION')
    if len(conditions) > 1 and (len(conditions) != 2
                                or {part['kind'] for part in conditions}
                                != {'DURATION', 'REACH_LOCATION'}):
        raise OutOfScopeInput('REPLY_NEEDS_CLARIFICATION')
    return conditions[0] if len(conditions) == 1 else {'kind': 'ANY_OF', 'conditions': conditions}


def normalize_reply(text, spec, shared):
    """Public lexical rules; they do not select a branch or look up an answer."""
    if not isinstance(text, str):
        raise OutOfScopeInput('TEXT_REPLY_REQUIRED')
    clean = re.sub(r'\s+', '', text).strip('。.!！?？')
    kind = spec['kind']
    if kind == 'CONTINUE_OR_STOP':
        if clean in {'需要', '继续', '需要，继续看看厨房', '继续看看厨房', '是', '是的', '要'}:
            return 'CONTINUE'
        if clean in {'不用', '不用了', '停止', '不用了，就到这里', '就到这里', '不需要', '不要'}:
            return 'STOP'
        raise OutOfScopeInput('REPLY_NEEDS_CLARIFICATION')
    if kind == 'LOCATION':
        for prefix in ('回到', '回', '去'):
            if clean.startswith(prefix):
                clean = clean[len(prefix):]
                break
        allowed = spec['allowed_location_ids']
        found = {loc['location_id'] for loc in shared['Semantic_Map']['locations']
                 if loc['location_id'] in allowed and clean in {loc['location_id'], loc['name'], *loc['aliases']}}
        if len(found) != 1:
            raise OutOfScopeInput('REPLY_NEEDS_CLARIFICATION')
        return found.pop()
    if kind == 'TARGET_REF':
        for prefix in ('只跟着', '只跟随', '只跟', '跟着', '跟随', '跟'):
            if clean.startswith(prefix):
                clean = clean[len(prefix):]
                break
        if not clean:
            raise OutOfScopeInput('EMPTY_TARGET_REFERENCE')
        return clean
    if kind == 'NUMBER':
        return _quantity(clean, spec['quantity'])
    if kind == 'CHOICE':
        aliases = {
            'ROTATE_CW': {'顺时针', '右转', '向右转', '顺时针旋转'},
            'ROTATE_CCW': {'逆时针', '左转', '向左转', '逆时针旋转'},
            'EACH_TIME': {'每次汇报', '每次告诉我', '每次', '每轮汇报'},
            'AT_END': {'最后统一汇报', '最后告诉我', '最后', '结束后汇报'},
        }
        found = [value for value in spec['allowed_values'] if clean in aliases[value] | {value}]
        if len(found) != 1:
            raise OutOfScopeInput('REPLY_NEEDS_CLARIFICATION')
        return found[0]
    if kind == 'OBSERVE_PARAMS':
        partial = _observation_reply(clean, shared, spec.get('known_values'))
        return {key: value for key, value in partial.items() if key in spec['requested_fields']}
    if kind == 'FOLLOW_PARAMS':
        values = {}
        requested = set(spec['requested_fields'])
        if 'stop_condition' in requested:
            try:
                values['stop_condition'] = _stop_condition(clean, shared)
            except OutOfScopeInput:
                pass
        if 'target_ref' in requested:
            candidate = re.split(r'[，,]|到[^，,]*|或[^，,]*', clean, maxsplit=1)[0]
            for prefix in ('跟着', '跟随', '跟'):
                if candidate.startswith(prefix):
                    candidate = candidate[len(prefix):]
                    break
            is_target = bool(re.search(r'人|孩子|妈妈|爸爸|老人|猫|狗|机器人', candidate)) or candidate in {'我', '当前发出指令的用户'}
            if candidate and is_target and not any(word in candidate for word in ('多久', '何时', '什么时候', '停止', '停下', '后停', '说停')):
                if candidate in {'他们', '她们', '它们', '那个人', '一个人', '某个人'}:
                    raise OutOfScopeInput('REPLY_NEEDS_CLARIFICATION')
                values['target_ref'] = '当前发出指令的用户' if candidate == '我' else candidate
        if not values:
            raise OutOfScopeInput('REPLY_NEEDS_CLARIFICATION')
        return values
    raise PlanError('UNSUPPORTED_REPLY_KIND')


def _observation_reply(text, shared, known=None):
    from observation_reply import parse_observation_reply
    return parse_observation_reply(text, shared, known)


def _check_observation_args(args, shared, state=None, events=None):
    from semantic_query import compile_query
    compile_query(args, shared, events)
    capability = shared['Observation_Capabilities'][args['scope']['view_id']]
    if state is not None and capability['location_id'] != state['current_location_id']:
        raise PlanError('VIEW_LOCATION_MISMATCH')


def accumulate_reply(raw_turns, spec, shared):
    """Return complete value or None while a single ASK is still collecting slots."""
    if not raw_turns:
        return None
    if spec['kind'] == 'OBSERVE_PARAMS':
        values = {}
        known = spec['known_values']
        for raw in raw_turns:
            try:
                partial = _observation_reply(re.sub(r'\s+', '', raw).strip('。.!！?？'), shared, {**known, **values})
            except OutOfScopeInput:
                continue
            if 'query' in partial and 'target' in values and 'target' not in known:
                inferred = _observation_reply('目标：' + values['target']['ref'], shared, {**known, 'query': partial['query']})
                values['target'] = inferred['target']
            for key, value in partial.items():
                if key in known:
                    # Query-implied generic targets do not erase a known concrete person.
                    if key == 'target' and value['ref'] in {'视野内所有人', '物品'} and '目标' not in raw:
                        continue
                    from observation_reply import equivalent_observation_value
                    if not equivalent_observation_value(key, value, known[key], {**known, **values}, shared):
                        raise OutOfScopeInput('KNOWN_VALUE_CHANGED')
                elif key in spec['requested_fields']:
                    from observation_reply import equivalent_observation_value
                    if key in values and not equivalent_observation_value(key, values[key], value, {**known, **values}, shared):
                        raise OutOfScopeInput('CONFLICTING_CLARIFICATION')
                    values[key] = value
        if 'scope' in spec['requested_fields'] and 'scope' not in values and len(spec['allowed_view_ids']) == 1:
            values['scope'] = {'view_id': spec['allowed_view_ids'][0]}
        if set(values) != set(spec['requested_fields']):
            return None
        combined = {**known, **values}
        if 'scope' in combined and combined['scope']['view_id'] not in spec['allowed_view_ids']:
            raise OutOfScopeInput('OBSERVATION_SCOPE_OUTSIDE_ALLOWED_VIEWS')
        # A completed ASK may fill an independent subset of observation slots.
        # Only the complete OBSERVE combination is executable and checked here.
        if {'scope', 'target', 'query'} <= set(combined):
            try:
                validate('decision', {'decision': 'CALL', 'skill': 'OBSERVE', 'args': combined})
                _check_observation_args(combined, shared)
            except (PlanError, KeyError) as exc:
                raise OutOfScopeInput('OBSERVATION_REPLY_COMBINATION_INVALID') from exc
        return values
    if spec['kind'] != 'FOLLOW_PARAMS':
        try:
            return normalize_reply(raw_turns[-1], spec, shared)
        except OutOfScopeInput:
            return None
    values = {}
    for raw in raw_turns:
        known = spec['known_values']
        if 'stop_condition' in known:
            try:
                stated_stop = _stop_condition(raw, shared)
            except OutOfScopeInput:
                pass
            else:
                if stated_stop != known['stop_condition']:
                    raise OutOfScopeInput('KNOWN_VALUE_CHANGED')
        if 'target_ref' in known:
            explicit = re.match(r'^\s*跟(?:着|随)?([^，,。]+)', raw)
            duration_reply = False
            if explicit:
                try:
                    duration_reply = _stop_condition(raw, shared)['kind'] == 'DURATION'
                except OutOfScopeInput:
                    pass
            if explicit and not duration_reply and explicit.group(1).strip() not in {known['target_ref'], '我' if known['target_ref'] == '当前发出指令的用户' else known['target_ref']}:
                raise OutOfScopeInput('KNOWN_VALUE_CHANGED')
        try:
            partial = normalize_reply(raw, spec, shared)
        except OutOfScopeInput:
            continue
        for key, value in partial.items():
            if key in values and values[key] != value:
                raise OutOfScopeInput('CONFLICTING_CLARIFICATION')
            values[key] = value
    return values if set(values) == set(spec['requested_fields']) else None


def _check_stop(condition, shared):
    kind = condition['kind']
    if kind == 'ANY_OF':
        parts = condition['conditions']
        kinds = {part.get('kind') for part in parts}
        if len(parts) != 2 or kinds != {'REACH_LOCATION', 'DURATION'}:
            raise PlanError('UNSUPPORTED_FOLLOW_STOP_CONDITION')
        for part in parts:
            _check_stop(part, shared)
        return
    if kind not in {'REACH_LOCATION', 'DURATION'}:
        raise PlanError('UNSUPPORTED_FOLLOW_STOP_CONDITION')
    if kind == 'DURATION' and (type(condition['duration_seconds']) not in (int, float)
                               or not math.isfinite(condition['duration_seconds'])
                               or condition['duration_seconds'] <= 0):
        raise PlanError('INVALID_DURATION')


def _check_reply_spec(spec):
    if spec['kind'] in {'FOLLOW_PARAMS', 'OBSERVE_PARAMS'}:
        requested = set(spec['requested_fields'])
        if requested & set(spec['known_values']):
            raise PlanError('KNOWN_VALUE_REQUESTED_AGAIN')
        if 'stop_condition' in spec['known_values']:
            _check_stop(spec['known_values']['stop_condition'], None)
        if spec['kind'] == 'OBSERVE_PARAMS' and 'scope' in spec['known_values']:
            if spec['known_values']['scope']['view_id'] not in spec['allowed_view_ids']:
                raise PlanError('KNOWN_SCOPE_OUTSIDE_ALLOWED_VIEWS')


def compile_decision(decision, results, shared, state, events=None):
    concrete = resolve(decision, results)
    validate('decision', concrete)
    if concrete['decision'] == 'ASK':
        _check_reply_spec(concrete['reply_spec'])
    if concrete['decision'] == 'CALL' and concrete['skill'] == 'FOLLOW':
        _check_stop(concrete['args']['stop_condition'], shared)
        if not concrete['args']['target_ref'].strip():
            raise PlanError('EMPTY_TARGET_REFERENCE')
    if concrete['decision'] == 'CALL' and concrete['skill'] == 'MOVE_RELATIVE':
        args = concrete['args']
        amount = args.get('distance_m', args.get('angle_deg'))
        if type(amount) not in (int, float) or not math.isfinite(amount) or amount <= 0:
            raise PlanError('INVALID_MOTION_AMOUNT')
    if concrete['decision'] == 'CALL' and concrete['skill'] == 'WAIT':
        duration = concrete['args']['duration_seconds']
        if type(duration) not in (int, float) or not math.isfinite(duration) or duration <= 0:
            raise PlanError('INVALID_WAIT_DURATION')
    if concrete['decision'] == 'CALL' and concrete['skill'] == 'OBSERVE':
        _check_observation_args(concrete['args'], shared, state, events)
    return concrete


def check_result(decision, result, previous_state, shared, task_id=None, call_id=None, events=None):
    """Validate the contract and attribution; this is not a perception truth check."""
    try:
        validate('result', result)
    except PlanError as exc:
        raise OutOfScopeInput('INVALID_ACTUAL_RESULT_CONTRACT') from exc
    data, state = result['data'], result['robot_state']
    kind = decision['decision']
    expected_location = previous_state['current_location_id']
    if kind == 'CALL':
        args, skill = decision['args'], decision['skill']
        if skill == 'MOVE_TO':
            expected_location = args['location_id']
            if data != {'arrived_location_id': expected_location}:
                raise OutOfScopeInput('MOVE_RESULT_MISMATCH')
        elif skill == 'FOLLOW':
            stop = args['stop_condition']
            parts = stop['conditions'] if stop['kind'] == 'ANY_OF' else [stop]
            index = data.get('triggered_condition_index')
            if type(index) is not int or not 0 <= index < len(parts):
                raise OutOfScopeInput('FOLLOW_CONDITION_INDEX_MISMATCH')
            trigger = parts[index]
            reason = {'REACH_LOCATION': 'REACHED_LOCATION', 'DURATION': 'DURATION_ELAPSED'}.get(trigger['kind'])
            if reason is None:
                raise OutOfScopeInput('UNSUPPORTED_FOLLOW_STOP_CONDITION')
            if data.get('followed_target_ref') != args['target_ref'] or data.get('completion_reason') != reason:
                raise OutOfScopeInput('FOLLOW_RESULT_MISMATCH')
            if reason == 'REACHED_LOCATION':
                expected_location = trigger['location_id']
                if data.get('arrived_location_id') != expected_location:
                    raise OutOfScopeInput('FOLLOW_ARRIVAL_MISMATCH')
            elif reason == 'DURATION_ELAPSED':
                elapsed = data.get('elapsed_seconds')
                if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < trigger['duration_seconds']:
                    raise OutOfScopeInput('FOLLOW_DURATION_MISMATCH')
                expected_location = state['current_location_id']
        elif skill == 'MOVE_RELATIVE':
            if data != {**args, 'completion_reason': 'MOTION_COMPLETED'}:
                raise OutOfScopeInput('MOTION_RESULT_MISMATCH')
            if args['motion'] in {'FORWARD', 'BACKWARD'}:
                expected_location = state['current_location_id']
        elif skill == 'SAY':
            if data != {'spoken_text': args['text']}:
                raise OutOfScopeInput('SAY_RESULT_MISMATCH')
        elif skill == 'WAIT':
            elapsed = data.get('elapsed_seconds')
            if (set(data) != {'elapsed_seconds', 'completion_reason'}
                    or data.get('completion_reason') != 'DURATION_ELAPSED'
                    or type(elapsed) not in (int, float) or not math.isfinite(elapsed)
                    or elapsed < args['duration_seconds']):
                raise OutOfScopeInput('WAIT_DURATION_MISMATCH')
        elif skill == 'OBSERVE':
            from observation_render import observation_summary
            _check_observation_args(args, shared, previous_state, events)
            if (data.get('scope'), data.get('target'), data.get('query'), data.get('location_id')) != (
                    args['scope'], args['target'], args['query'], expected_location):
                raise OutOfScopeInput('OBSERVATION_ATTRIBUTION_MISMATCH')
            from semantic_query import compile_query
            semantics = compile_query(args, shared, events)
            if (args['target']['selection'] == 'SINGLE' and data['resolution'] == 'RESOLVED'
                    and semantics['operation'] == 'EXISTS' and data['value'] is semantics['negated']):
                raise OutOfScopeInput('SINGLE_EXISTENCE_RESOLUTION_MISMATCH')
            if data.get('summary') != observation_summary(data, shared, events):
                raise OutOfScopeInput('SUMMARY_IS_NOT_SAME_FACT')
        else:
            raise PlanError('UNKNOWN_SKILL')
    elif kind == 'ASK':
        if data.get('question') != decision['question'] or data.get('reply_spec') != decision['reply_spec']:
            raise OutOfScopeInput('ASK_RESULT_MISMATCH')
        turns = data.get('raw_turns', [])
        if not turns or data.get('raw_text') != turns[-1]:
            raise OutOfScopeInput('ASK_RAW_TURNS_MISMATCH')
        if data.get('value') != accumulate_reply(turns, decision['reply_spec'], shared):
            raise OutOfScopeInput('REPLY_BINDING_MISMATCH')
    elif data != {'outcome': decision['outcome']}:
        raise OutOfScopeInput('FINISH_RESULT_MISMATCH')
    if state['current_location_id'] != expected_location:
        raise OutOfScopeInput('ACTUAL_LOCATION_MISMATCH')


def reference_ids(value):
    if isinstance(value, dict):
        if set(value) == {'ref'} and isinstance(value['ref'], dict):
            yield value['ref']['node_id']
        else:
            for child in value.values():
                yield from reference_ids(child)
    elif isinstance(value, list):
        for child in value:
            yield from reference_ids(child)


def validate_tree(plan):
    validate('bt_output', plan)
    if plan['decision'] != 'PLAN':
        return
    tree = plan['behavior_tree']
    nodes = {n['id']: n for n in tree['nodes']}
    if len(nodes) != len(tree['nodes']):
        raise PlanError('DUPLICATE_NODE_ID')
    root = tree['root_id']
    if root not in nodes or nodes[root]['type'] != 'SEQUENCE':
        raise PlanError('ROOT_SEQUENCE_REQUIRED')
    parents, visited, stack = {}, set(), set()

    def walk(node_id):
        if node_id not in nodes:
            raise PlanError('DANGLING_CHILD')
        if node_id in stack:
            raise PlanError('CYCLE')
        if node_id in visited:
            raise PlanError('MULTIPLE_PARENTS')
        stack.add(node_id)
        node = nodes[node_id]
        children = node.get('children', [])
        if node['type'] == 'SELECTOR':
            for child in children:
                branch = nodes.get(child, {})
                if branch.get('type') != 'SEQUENCE' or not branch.get('children'):
                    raise PlanError('GUARDED_SEQUENCE_REQUIRED')
                if nodes.get(branch['children'][0], {}).get('type') != 'CONDITION':
                    raise PlanError('BRANCH_FIRST_CONDITION_REQUIRED')
        for index, child in enumerate(children):
            if child in parents:
                raise PlanError('MULTIPLE_PARENTS')
            parents[child] = (node_id, index)
            walk(child)
        stack.remove(node_id)
        visited.add(node_id)

    walk(root)
    if visited != set(nodes):
        raise PlanError('ISOLATED_NODE')
    for node_id, node in nodes.items():
        if node['type'] == 'CONDITION':
            parent, index = parents.get(node_id, (None, None))
            grandparent = parents.get(parent, (None, None))[0]
            if index != 0 or grandparent is None or nodes[grandparent]['type'] != 'SELECTOR':
                raise PlanError('CONDITION_ONLY_AS_BRANCH_GUARD')
        if node['type'] == 'END':
            cursor = node_id
            while cursor != root:
                parent, index = parents[cursor]
                if nodes[parent]['type'] == 'SEQUENCE' and index != len(nodes[parent]['children']) - 1:
                    raise PlanError('END_BEFORE_REMAINING_SEQUENCE_WORK')
                cursor = parent

    def dependencies(node_id, available):
        node = nodes[node_id]
        if not set(reference_ids(node)).issubset(available):
            raise PlanError('REFERENCE_NOT_GUARANTEED_ON_PATH: ' + node_id)
        kind = node['type']
        if kind in {'ACTION', 'ASK'}:
            return available | {node_id}, False
        if kind == 'END':
            return available, True
        if kind == 'SEQUENCE':
            ended = False
            for child in node['children']:
                if ended:
                    raise PlanError('WORK_AFTER_END')
                available, ended = dependencies(child, available)
            return available, ended
        if kind == 'SELECTOR':
            branches = [dependencies(child, set(available)) for child in node['children']]
            end_flags = {ended for _, ended in branches}
            if len(end_flags) != 1:
                raise PlanError('MIXED_TERMINAL_AND_CONTINUING_BRANCHES')
            return set.intersection(*(done for done, _ in branches)), end_flags.pop()
        return available, False

    _, ended = dependencies(root, set())
    if not ended:
        raise PlanError('TERMINAL_END_REQUIRED_ON_ALL_STRUCTURAL_PATHS')


def execute_tree(plan, initial_state, shared):
    """Yield CALL/ASK/FINISH; .send(actual_result) resumes after exactly that event.

    SELECTOR is a deliberately restricted exclusive branch selector. Exactly one
    guard must be true. Legal skills never fail, so there is no fallback/retry tick.
    """
    validate_tree(plan)
    if plan['decision'] != 'PLAN':
        raise PlanError('PLAN_REQUIRED_FOR_EXECUTION')
    nodes = {n['id']: n for n in plan['behavior_tree']['nodes']}
    results, state = {}, deepcopy(initial_state)
    count = 0

    def run(node_id):
        nonlocal state, count
        node, kind = nodes[node_id], nodes[node_id]['type']
        if kind == 'SEQUENCE':
            for child in node['children']:
                yield from run(child)
            return
        if kind == 'SELECTOR':
            matches = [child for child in node['children']
                       if evaluate(nodes[nodes[child]['children'][0]]['condition'], results)]
            if len(matches) != 1:
                raise PlanError('BRANCH_COVERAGE_OR_OVERLAP')
            yield from run(matches[0])
            return
        if kind == 'CONDITION':
            if not evaluate(node['condition'], results):
                raise PlanError('SELECTED_BRANCH_GUARD_FALSE')
            return
        if kind == 'ACTION':
            decision = {'decision': 'CALL', 'skill': node['skill'], 'args': node['args']}
        elif kind == 'ASK':
            decision = {'decision': 'ASK', 'question': node['question'], 'reply_spec': node['reply_spec']}
        else:
            decision = {'decision': 'FINISH', 'outcome': 'completed' if node['outcome'] == 'completed' else 'blocked',
                        'message': node['message']}
        decision = compile_decision(decision, results, shared, state)
        count += 1
        if count > shared['Shared_Protocol']['max_decisions_per_episode']:
            raise PlanError('DECISION_LIMIT_EXCEEDED')
        actual_result = yield deepcopy(decision)
        check_result(decision, actual_result, state, shared, task_id=plan['task_id'],
                     call_id=f'event_{count:03d}')
        state = deepcopy(actual_result['robot_state'])
        results[node_id] = deepcopy(actual_result)

    yield from run(plan['behavior_tree']['root_id'])

