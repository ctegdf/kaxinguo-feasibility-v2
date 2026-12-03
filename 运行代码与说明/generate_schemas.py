"""Generate self-contained JSON Schema 2020-12 documents from the fixed map."""
from pathlib import Path
from copy import deepcopy
import json

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / '提示词与接口配置'
VERSION = 'kaxinguo_feasibility_v3'


def obj(properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}


def arr(items, minimum=0, **kwargs):
    return {'type': 'array', 'items': items, 'minItems': minimum, **kwargs}


def const(value):
    return {'const': value}


def union(*schemas):
    return {'anyOf': list(schemas)}


def ref(name):
    return {'$ref': '#/$defs/' + name}


def definitions(shared):
    locations = [p['location_id'] for p in shared['Semantic_Map']['locations']]
    loc = {'type': 'string', 'enum': locations}
    state_loc = {'type': 'string', 'enum': [*locations, 'UNLOCALIZED']}
    text = {'type': 'string', 'minLength': 1, 'pattern': r'\S'}
    positive = {'type': 'number', 'exclusiveMinimum': 0}
    nonnegative = {'type': 'number', 'minimum': 0}
    node_id = {'type': 'string', 'pattern': '^[A-Za-z][A-Za-z0-9_]*$', 'maxLength': 64}
    result_ref = obj({'ref': obj({'node_id': node_id, 'path': {'enum': [
        ['data', 'value'], ['data', 'summary'], ['data', 'arrived_location_id'],
        ['data', 'spoken_text'], ['data', 'raw_text'],
        ['data', 'value', 'target_ref'], ['data', 'value', 'stop_condition'],
        ['data', 'completion_reason'], ['data', 'triggered_condition_index'], ['data', 'resolution'],
        ['data', 'value', 'target'], ['data', 'value', 'target', 'ref'],
        ['data', 'value', 'target', 'selection'], ['data', 'value', 'scope'],
        ['data', 'value', 'scope', 'view_id'], ['data', 'value', 'query_type'],
        ['robot_state', 'current_location_id']]}})})
    text_expr = union(text, ref('result_ref'), obj({'concat': arr(union(text, ref('result_ref')), 1)}))
    basic_stop = union(obj({'kind': const('REACH_LOCATION'), 'location_id': loc}),
                       obj({'kind': const('DURATION'), 'duration_seconds': positive}),
                       obj({'kind': const('USER_STOP')}))
    stop = union(basic_stop, obj({'kind': const('ANY_OF'),
                                  'conditions': arr(basic_stop, 2, maxItems=3)}))
    planned_basic_stop = union(obj({'kind': const('REACH_LOCATION'), 'location_id': union(loc, ref('result_ref'))}),
                               obj({'kind': const('DURATION'), 'duration_seconds': union(positive, ref('result_ref'))}),
                               obj({'kind': const('USER_STOP')}))
    planned_stop = union(ref('result_ref'), planned_basic_stop,
                         obj({'kind': const('ANY_OF'), 'conditions': arr(planned_basic_stop, 2, maxItems=3)}))
    follow_fields = {'type': 'string', 'enum': ['target_ref', 'stop_condition']}
    known_values = {'type': 'object', 'properties': {'target_ref': text, 'stop_condition': stop},
                    'additionalProperties': False}
    views = {'type': 'string', 'enum': list(shared['Observation_Capabilities'])}
    selections = {'enum': ['SINGLE', 'ALL_MATCHES', 'ANY_MATCH']}
    queries = {'enum': ['PEOPLE_COUNT', 'ACTIVITY_DESCRIPTION', 'OBJECT_CATEGORIES',
                        'PRESENCE', 'READ_TEXT', 'APPEARANCE_DESCRIPTION']}
    observe_target = obj({'ref': text, 'selection': selections})
    observe_scope = obj({'view_id': views})
    observe_properties = {'target': observe_target, 'scope': observe_scope, 'query_type': queries}
    observe_partial = {'type': 'object', 'properties': observe_properties, 'additionalProperties': False}
    observe_spec = obj({'kind': const('OBSERVE_PARAMS'),
                        'requested_fields': arr({'enum': list(observe_properties)}, 1, maxItems=3, uniqueItems=True),
                        'known_values': observe_partial, 'allowed_view_ids': arr(views, 1, uniqueItems=True)})
    quantities = {'enum': ['DISTANCE_M', 'ANGLE_DEG', 'DURATION_SECONDS', 'REPEAT_COUNT']}
    choices = union(const(['ROTATE_CW', 'ROTATE_CCW']), const(['EACH_TIME', 'AT_END']))
    reply_spec = union(obj({'kind': const('LOCATION'), 'allowed_location_ids': arr(loc, 2, uniqueItems=True)}),
                       obj({'kind': const('CONTINUE_OR_STOP')}), obj({'kind': const('TARGET_REF')}),
                       obj({'kind': const('FOLLOW_PARAMS'),
                            'requested_fields': arr(follow_fields, 1, maxItems=2, uniqueItems=True),
                            'known_values': known_values}), observe_spec,
                       obj({'kind': const('NUMBER'), 'quantity': quantities}),
                       obj({'kind': const('CHOICE'), 'allowed_values': choices}))
    observe_args = union(*(obj({'target': obj({'ref': text, 'selection': {'enum': rule['selections']}}),
                                'scope': obj({'view_id': const(view)}), 'query_type': const(query)})
                           for view, capability in shared['Observation_Capabilities'].items()
                           for query, rule in capability['queries'].items()))
    planned_observe = obj({
        'target': union(observe_target, ref('result_ref'), obj({
            'ref': union(text, ref('result_ref')), 'selection': union(selections, ref('result_ref'))})),
        'scope': union(observe_scope, ref('result_ref'), obj({'view_id': union(views, ref('result_ref'))})),
        'query_type': union(queries, ref('result_ref'))})
    scalar = union({'type': 'integer'}, {'type': 'boolean'}, {'type': 'string'}, ref('result_ref'))
    predicate = union(obj({'op': {'enum': ['EQ', 'GT', 'LT']}, 'left': scalar, 'right': scalar}),
                      obj({'op': {'enum': ['AND', 'OR']}, 'conditions': arr(ref('predicate'), 2)}),
                      obj({'op': const('NOT'), 'condition': ref('predicate')}))
    state = obj({'current_location_id': state_loc, 'motion_status': const('stopped')})
    entities = obj({'locations': arr(obj({'mention': text, 'location_id': loc})),
                    'return_location_id': union(loc, {'type': 'null'}),
                    'follow_target_ref': union(text, {'type': 'null'})})
    defs = {'location_id': loc, 'text': text, 'node_id': node_id, 'result_ref': result_ref,
            'text_expr': text_expr, 'reply_spec': reply_spec, 'observe_args': observe_args,
            'predicate': predicate, 'robot_state': state, 'resolved_entities': entities,
            'stop_condition': stop, 'planned_stop_condition': planned_stop, 'planned_observe_args': planned_observe}

    def call_variants(planned=False, base=None):
        base = base or {}
        target = union(loc, ref('result_ref')) if planned else loc
        spoken = ref('text_expr') if planned else text
        target_ref = union(text, ref('result_ref')) if planned else text
        stopping = ref('planned_stop_condition') if planned else ref('stop_condition')
        amount = union(positive, ref('result_ref')) if planned else positive
        rotation = union({'enum': ['ROTATE_CW', 'ROTATE_CCW']}, ref('result_ref')) if planned else {'enum': ['ROTATE_CW', 'ROTATE_CCW']}
        args_by_skill = {'MOVE_TO': obj({'location_id': target}),
                         'FOLLOW': obj({'target_ref': target_ref, 'stop_condition': stopping}),
                         'MOVE_RELATIVE_FORWARD': obj({'motion': const('FORWARD'), 'distance_m': amount}),
                         'MOVE_RELATIVE_BACKWARD': obj({'motion': const('BACKWARD'), 'distance_m': amount}),
                         'MOVE_RELATIVE_ROTATE_CW': obj({'motion': const('ROTATE_CW'), 'angle_deg': amount}),
                         'MOVE_RELATIVE_ROTATE_CCW': obj({'motion': const('ROTATE_CCW'), 'angle_deg': amount}),
                         'OBSERVE': ref('planned_observe_args') if planned else ref('observe_args'),
                         'WAIT': obj({'duration_seconds': amount}), 'SAY': obj({'text': spoken})}
        variants = [obj({**base, 'skill': const(skill), 'args': args})
                    for skill, args in args_by_skill.items() if not skill.startswith('MOVE_RELATIVE_')]
        variants.extend(obj({**base, 'skill': const('MOVE_RELATIVE'), 'args': args})
                        for skill, args in args_by_skill.items() if skill.startswith('MOVE_RELATIVE_'))
        if planned:
            variants.extend([
                obj({**base, 'skill': const('MOVE_RELATIVE'),
                     'args': obj({'motion': ref('result_ref'), 'distance_m': amount})}),
                obj({**base, 'skill': const('MOVE_RELATIVE'),
                     'args': obj({'motion': rotation, 'angle_deg': amount})}),
            ])
        return variants

    def decisions(meta=None):
        meta = meta or {}
        return union(*call_variants(base={**meta, 'decision': const('CALL')}),
                     obj({**meta, 'decision': const('ASK'), 'question': text, 'reply_spec': ref('reply_spec')}),
                     obj({**meta, 'decision': const('FINISH'), 'outcome': {'enum': ['completed', 'blocked']}, 'message': text}))

    defs['decision'] = decisions()
    task_id = {'type': 'string', 'pattern': '^task_[A-Za-z0-9_]+$'}
    meta = {'protocol_version': const(VERSION), 'task_id': task_id,
            'context_revision': {'type': 'integer', 'minimum': 1}}
    defs['step_output'] = decisions(meta)
    defs['node'] = union(
        obj({'id': node_id, 'type': {'enum': ['SEQUENCE', 'SELECTOR']}, 'children': arr(node_id, 1, uniqueItems=True)}),
        obj({'id': node_id, 'type': const('CONDITION'), 'condition': ref('predicate')}),
        *call_variants(True, {'id': node_id, 'type': const('ACTION')}),
        obj({'id': node_id, 'type': const('ASK'), 'question': text, 'reply_spec': ref('reply_spec')}),
        obj({'id': node_id, 'type': const('END'), 'outcome': {'enum': ['completed', 'unresolved']}, 'message': text}))
    defs['tree'] = obj({'task_name': text, 'root_id': node_id, 'nodes': arr(ref('node'), 2, maxItems=256)})
    defs['bt_output'] = union(
        obj({'protocol_version': const(VERSION), 'decision': const('PLAN'), 'task_id': task_id, 'behavior_tree': ref('tree')}),
        obj({'protocol_version': const(VERSION), 'decision': const('NEEDS_RESOLUTION'), 'task_id': task_id,
             'message': text, 'missing_information': arr(text, 1)}),
        obj({'protocol_version': const(VERSION), 'decision': const('UNSUPPORTED'), 'task_id': task_id, 'message': text}))
    defs['bt_input'] = obj({'protocol_version': const(VERSION),
        'Task': obj({'task_id': task_id, 'mode': const('NEW'), 'instruction': text,
                     'resolved_entities': ref('resolved_entities'), 'constraints': arr(text),
                     'completion_description': union(text, {'type': 'null'})}),
        'Robot_State': ref('robot_state'), 'Execution_Feedback': {'type': 'null'}})
    description = obj({'target_ref': text, 'description': text})
    value_schemas = {'PEOPLE_COUNT': {'type': 'integer', 'minimum': 0},
                     'ACTIVITY_DESCRIPTION': arr(description),
                     'OBJECT_CATEGORIES': arr(text, uniqueItems=True),
                     'PRESENCE': {'type': 'boolean'}, 'READ_TEXT': {'type': 'string'},
                     'APPEARANCE_DESCRIPTION': arr(description)}
    data_variants = []
    for view, capability in shared['Observation_Capabilities'].items():
        for query, rule in capability['queries'].items():
            for selection in rule['selections']:
                base = {'location_id': const(capability['location_id']),
                        'scope': obj({'view_id': const(view)}),
                        'target': obj({'ref': text, 'selection': const(selection)}),
                        'query_type': const(query), 'question': text, 'summary': text}
                value = value_schemas[query]
                if selection == 'SINGLE':
                    if query in {'ACTIVITY_DESCRIPTION', 'APPEARANCE_DESCRIPTION'}:
                        value = arr(description, 1, maxItems=1)
                    elif query == 'PRESENCE':
                        value = const(True)
                    data_variants.append(obj({**base, 'resolution': {'enum': ['NOT_FOUND', 'AMBIGUOUS']},
                                               'value': {'type': 'null'}}))
                data_variants.append(obj({**base, 'resolution': const('RESOLVED'), 'value': value}))
    data_variants += [obj({'arrived_location_id': loc}),
                     obj({'elapsed_seconds': nonnegative, 'completion_reason': const('DURATION_ELAPSED')}),
                     obj({'followed_target_ref': text, 'completion_reason': const('REACHED_LOCATION'),
                          'triggered_condition_index': {'type': 'integer', 'minimum': 0, 'maximum': 2},
                          'arrived_location_id': loc}),
                     obj({'followed_target_ref': text, 'completion_reason': const('DURATION_ELAPSED'),
                          'triggered_condition_index': {'type': 'integer', 'minimum': 0, 'maximum': 2},
                          'elapsed_seconds': nonnegative}),
                     obj({'followed_target_ref': text, 'completion_reason': const('USER_STOP'),
                          'triggered_condition_index': {'type': 'integer', 'minimum': 0, 'maximum': 2},
                          'stop_event': obj({'task_id': task_id, 'call_id': text,
                                             'source': const('TASK_USER'), 'raw_text': text})}),
                     obj({'spoken_text': text}), obj({'outcome': {'enum': ['completed', 'blocked']}})]
    for motion, field in [('FORWARD', 'distance_m'), ('BACKWARD', 'distance_m'),
                          ('ROTATE_CW', 'angle_deg'), ('ROTATE_CCW', 'angle_deg')]:
        data_variants.append(obj({'motion': const(motion), field: positive,
                                  'completion_reason': const('MOTION_COMPLETED')}))
    follow_value = {'type': 'object', 'properties': {'target_ref': text, 'stop_condition': stop},
                    'minProperties': 1, 'additionalProperties': False}
    for spec, value in [
        (obj({'kind': const('LOCATION'), 'allowed_location_ids': arr(loc, 2, uniqueItems=True)}), loc),
        (obj({'kind': const('CONTINUE_OR_STOP')}), {'enum': ['CONTINUE', 'STOP']}),
        (obj({'kind': const('TARGET_REF')}), text),
        (obj({'kind': const('FOLLOW_PARAMS'),
              'requested_fields': arr(follow_fields, 1, maxItems=2, uniqueItems=True),
              'known_values': known_values}), follow_value),
        (observe_spec, {**observe_partial, 'minProperties': 1}),
        (obj({'kind': const('NUMBER'), 'quantity': {'enum': ['DISTANCE_M', 'ANGLE_DEG', 'DURATION_SECONDS']}}), positive),
        (obj({'kind': const('NUMBER'), 'quantity': const('REPEAT_COUNT')}), {'type': 'integer', 'minimum': 1}),
        (obj({'kind': const('CHOICE'), 'allowed_values': choices}),
         {'enum': ['ROTATE_CW', 'ROTATE_CCW', 'EACH_TIME', 'AT_END']})]:
        data_variants.append(obj({'question': text, 'reply_spec': spec, 'raw_text': text,
                                  'raw_turns': arr(text, 1), 'value': value}))
    defs['result'] = obj({'status': const('SUCCESS'), 'data': union(*data_variants), 'robot_state': ref('robot_state')})
    defs['event'] = obj({'event_id': {'type': 'string', 'pattern': '^event_[0-9]+$'},
                        'context_revision': {'type': 'integer', 'minimum': 1},
                        'decision': ref('decision'), 'result': ref('result')})
    defs['step_input'] = obj({'protocol_version': const(VERSION), 'task_id': task_id,
        'context_revision': {'type': 'integer', 'minimum': 1},
        'current_goal': obj({'initial_request': text, 'constraints': arr(text), 'completion_description': union(text, {'type': 'null'})}),
        'task_context': obj({'start_location_id': state_loc, 'resolved_entities': ref('resolved_entities')}),
        'robot_state': ref('robot_state'), 'events': arr(ref('event'), maxItems=40),
        'runtime': obj({'state': const('DECIDING'), 'active_call_id': {'type': 'null'}})})
    return defs


def document(defs, name):
    # Keep only reachable definitions, each schema can be sent without external URLs.
    wanted, pending = set(), [name]
    def refs(x):
        if isinstance(x, dict):
            if '$ref' in x:
                yield x['$ref'].split('/')[-1]
            for v in x.values():
                yield from refs(v)
        elif isinstance(x, list):
            for v in x:
                yield from refs(v)
    while pending:
        key = pending.pop()
        if key in wanted:
            continue
        wanted.add(key)
        pending.extend(refs(defs[key]))
    result = {'$schema': 'https://json-schema.org/draft/2020-12/schema', 'title': VERSION + ':' + name,
              **deepcopy(defs[name]), '$defs': {key: deepcopy(defs[key]) for key in sorted(wanted) if key != name}}
    return result


def main():
    shared = json.loads((CONFIG_DIR / 'shared_context.json').read_text())
    defs = definitions(shared)
    folder = CONFIG_DIR / 'schemas'
    folder.mkdir(exist_ok=True)
    for name in ['bt_input', 'step_input', 'bt_output', 'step_output', 'decision', 'result']:
        (folder / (name + '.schema.json')).write_text(json.dumps(document(defs, name), ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
