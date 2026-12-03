"""Evaluator-private clarification routing by necessary missing slots.

Only user_reply_script supplies answers. Neither expected nor reference_trace
is read, and independent scripts have no implicit positional dependency.
"""
from copy import deepcopy
import re
from protocol import PlanError, OutOfScopeInput, accumulate_reply, normalize_reply
from clarification_contract import check_question
from observation_reply import (observation_known_values_equal, parse_observation_reply,
                               equivalent_observation_value)


def public_observation_scope_ids(known_values, shared):
    """Publicly supported views for an unchanged target and information need."""
    from semantic_query import compile_query
    if set(known_values) != {'target', 'query'}:
        raise OutOfScopeInput('SIMULATOR_DATA_ERROR: SCOPE_POLICY_REQUIRES_KNOWN_TARGET_QUERY')
    views = []
    for view in shared['Observation_Capabilities']:
        try:
            compile_query({**deepcopy(known_values), 'scope': {'view_id': view}}, shared)
        except (PlanError, OutOfScopeInput):
            continue
        views.append(view)
    return views


def _scope_policy_views(script, shared):
    """Only explicitly authored open-scope scenarios allow option subsets.

    Other scripts preserve their exact option contract. This rule never derives
    a user restriction or an answer from a reference trajectory or task ID.
    """
    policy = script.get('scope_choice_policy')
    if policy is None:
        return None
    expected = script['reply_spec']
    if (policy.get('kind') != 'PUBLIC_CAPABILITY_SUBSETS'
            or not isinstance(policy.get('basis'), str) or not policy['basis'].strip()
            or expected['kind'] != 'OBSERVE_PARAMS'
            or expected['requested_fields'] != ['scope']):
        raise OutOfScopeInput('SIMULATOR_DATA_ERROR: INVALID_SCOPE_CHOICE_POLICY')
    public_views = set(public_observation_scope_ids(expected['known_values'], shared))
    if set(expected['allowed_view_ids']) != public_views or not public_views:
        raise OutOfScopeInput('SIMULATOR_DATA_ERROR: SCOPE_POLICY_PUBLIC_VIEWS_MISMATCH')
    return public_views


def _open_scope_options_match(script, actual_spec, shared, views):
    expected = script['reply_spec']
    turns = script.get('turns', [script.get('text')])
    reply = accumulate_reply(turns, expected, shared)
    if reply is None:
        raise OutOfScopeInput('SIMULATOR_DATA_ERROR: INCOMPLETE_SCOPE_REPLY')
    chosen_view = reply['scope']['view_id']
    if actual_spec['kind'] == 'LOCATION':
        eligible = {location for location, view in shared['Default_Observation_Views'].items()
                    if view in views}
        offered = set(actual_spec['allowed_location_ids'])
        chosen = shared['Observation_Capabilities'][chosen_view]['location_id']
    else:
        eligible, offered = views, set(actual_spec['allowed_view_ids'])
        chosen = chosen_view
    if not offered <= eligible:
        return False
    if chosen not in offered:
        raise OutOfScopeInput('ORACLE_COVERAGE_GAP: AUTHORED_SCOPE_REPLY_NOT_OFFERED')
    return True


def canonical_reply_spec(spec):
    result = deepcopy(spec)
    for key in ('requested_fields', 'allowed_values', 'allowed_location_ids', 'allowed_view_ids'):
        if key in result:
            result[key] = sorted(result[key])
    return result


def target_fields(spec):
    if spec['kind'] in {'FOLLOW_PARAMS', 'OBSERVE_PARAMS'}:
        return set(spec['requested_fields'])
    if spec['kind'] == 'TARGET_REF':
        return {'target_ref'}
    return {spec.get('quantity', spec['kind'])}


def _stop_reply(condition, shared):
    if condition['kind'] == 'DURATION':
        return format(condition['duration_seconds'], 'g') + '秒'
    if condition['kind'] == 'REACH_LOCATION':
        location = next(loc for loc in shared['Semantic_Map']['locations']
                        if loc['location_id'] == condition['location_id'])
        name = min([location['name'], *location['aliases']], key=len)
        return '到' + name
    if condition['kind'] == 'USER_STOP':
        raise OutOfScopeInput('UNSUPPORTED_FOLLOW_STOP_CONDITION')
    return '或'.join(_stop_reply(c, shared) for c in condition['conditions'])


def _project_reply_turns(script, actual_spec, shared):
    """Release only requested independent slots from an authored reply record.

    A compound authored sentence is not returned verbatim to a one-slot ASK:
    its unasked values would be future user information. Full-contract asks
    preserve the original multi-turn sequence, including incomplete replies.
    """
    expected = script['reply_spec']
    turns = deepcopy(script.get('turns', [script.get('text')]))
    if expected['kind'] == actual_spec['kind'] == 'OBSERVE_PARAMS':
        requested = target_fields(actual_spec)
        if requested == target_fields(expected):
            return turns
        value = accumulate_reply(turns, expected, shared)
        if value is None:
            raise OutOfScopeInput('SIMULATOR_DATA_ERROR: INCOMPLETE_OBSERVATION_REPLY')
        # Project only information actually requested. In the v5 bridge a
        # semantic query may carry its own subject, but it must not reveal an
        # as-yet unasked observation scope from a compound authored reply.
        scope = value.get('scope', expected.get('known_values', {}).get('scope'))
        def without_unasked_scope(text):
            if 'scope' in requested or not scope:
                return text
            aliases = [a for a, view in shared['Observation_Scope_Aliases'].items()
                       if view == scope['view_id']]
            location_id = shared['Observation_Capabilities'][scope['view_id']]['location_id']
            for location in shared['Semantic_Map']['locations']:
                if location['location_id'] == location_id:
                    aliases += [location['name'], *location['aliases']]
            for alias in sorted(set(aliases), key=len, reverse=True):
                if text.startswith(alias):
                    return re.sub(r'^(?:里|内|上|中|面|的)+', '', text[len(alias):])
            return text
        projected = []
        for field in actual_spec['requested_fields']:
            if field == 'scope':
                aliases = [a for a, view in shared['Observation_Scope_Aliases'].items()
                           if view == value[field]['view_id']]
                if not aliases:
                    raise OutOfScopeInput('ORACLE_COVERAGE_GAP: OBSERVATION_SCOPE_REPLY_ALIAS')
                projected.append('范围：' + min(aliases, key=lambda a: (len(a), a)))
            elif field == 'target':
                projected.append('目标：' + without_unasked_scope(value[field]['ref']))
            elif field == 'query':
                projected.append('内容：' + without_unasked_scope(value[field]['question']))
        projected = ['；'.join(projected)]
        parsed = accumulate_reply(projected, actual_spec, shared)
        if parsed is None:
            raise OutOfScopeInput('ORACLE_COVERAGE_GAP: OBSERVATION_SLOT_REPLY_PROJECTION')
        context = {**expected.get('known_values', {}), **value}
        if any(not equivalent_observation_value(k, parsed[k], value[k], context, shared)
               for k in requested):
            raise OutOfScopeInput('SIMULATOR_DATA_ERROR: OBSERVATION_SLOT_PROJECTION_CHANGED_FACT')
        return projected
    if expected['kind'] != 'FOLLOW_PARAMS':
        return turns
    requested = target_fields(actual_spec)
    if actual_spec['kind'] == 'FOLLOW_PARAMS' and requested == target_fields(expected):
        return turns
    value = accumulate_reply(turns, expected, shared)
    if value is None:
        raise OutOfScopeInput('SCRIPT_DID_NOT_COMPLETE_ASK')
    broad = {'kind': 'FOLLOW_PARAMS', 'requested_fields': ['target_ref', 'stop_condition'], 'known_values': {}}
    safe_turns = []
    supplied = set()
    for text in turns:
        try:
            fields = normalize_reply(text, broad, shared)
        except OutOfScopeInput:
            continue
        if fields and set(fields) <= requested and all(value.get(k) == v for k, v in fields.items()):
            safe_turns.append(text)
            supplied.update(fields)
    if supplied == requested:
        return safe_turns
    projected = []
    if 'target_ref' in requested:
        projected.append(value['target_ref'])
    if 'stop_condition' in requested:
        projected.append(_stop_reply(value['stop_condition'], shared))
    return projected


class AskEnvironment:
    def __init__(self, scripts, shared):
        self.scripts = deepcopy(scripts)
        self.shared = shared
        for script in self.scripts:
            _scope_policy_views(script, shared)
        self.answered = {}
        self.history = []

    def match(self, decision):
        spec = decision['reply_spec']
        requested = target_fields(spec)
        candidates, reasons = [], []
        for index, script in enumerate(self.scripts):
            expected = script['reply_spec']
            fields = target_fields(expected)
            answered = self.answered.get(index, {})
            same_kind = spec['kind'] == expected['kind']
            target_alias = spec['kind'] == 'TARGET_REF' and expected['kind'] == 'FOLLOW_PARAMS'
            scope_alias = (spec['kind'] == 'LOCATION' and expected['kind'] == 'OBSERVE_PARAMS'
                           and fields == {'scope'})
            requested = {'scope'} if scope_alias else target_fields(spec)
            if not (same_kind or target_alias or scope_alias):
                continue
            if requested & set(answered):
                reasons.append('KNOWN_VALUE_REQUESTED_AGAIN')
                continue
            if not requested <= fields:
                reasons.append('QUESTION_REQUESTS_KNOWN_OR_UNNEEDED_FIELD')
                continue
            known = {**expected.get('known_values', {}), **answered}
            actual_known = spec.get('known_values', {})
            known_equal = (observation_known_values_equal(actual_known, known, self.shared)
                           if same_kind and spec['kind'] == 'OBSERVE_PARAMS' else actual_known == known)
            if not (target_alias or scope_alias) and not known_equal:
                reasons.append('QUESTION_KNOWN_VALUES_MISMATCH')
                continue
            open_views = _scope_policy_views(script, self.shared)
            if open_views is not None and (scope_alias or same_kind):
                if scope_alias:
                    stated = parse_observation_reply(decision['question'], self.shared, known)
                    if any(key in stated and not equivalent_observation_value(
                            key, stated[key], known[key], known, self.shared)
                           for key in ('target', 'query')):
                        reasons.append('QUESTION_KNOWN_VALUES_MISMATCH')
                        continue
                if not _open_scope_options_match(script, spec, self.shared, open_views):
                    reasons.append('QUESTION_ALLOWED_OPTIONS_MISMATCH')
                    continue
            elif scope_alias:
                locations = {self.shared['Observation_Capabilities'][view]['location_id']
                             for view in expected['allowed_view_ids']}
                if set(spec['allowed_location_ids']) != locations:
                    reasons.append('QUESTION_ALLOWED_OPTIONS_MISMATCH')
                    continue
            elif same_kind and spec['kind'] == 'LOCATION':
                # A LOCATION option list bounds selectable answers; the public
                # contract does not require enumerating every authored option.
                # Preserve explicit bounds and never invent an alternative user
                # answer when the script's independent answer is not offered.
                offered = set(spec['allowed_location_ids'])
                if not offered <= set(expected['allowed_location_ids']):
                    reasons.append('QUESTION_ALLOWED_OPTIONS_MISMATCH')
                    continue
                value = accumulate_reply(script.get('turns', [script.get('text')]), expected, self.shared)
                if value is None:
                    raise OutOfScopeInput('SIMULATOR_DATA_ERROR: INCOMPLETE_LOCATION_REPLY')
                if value not in offered:
                    check_question(decision['question'], spec, self.shared)
                    raise OutOfScopeInput('ORACLE_COVERAGE_GAP: AUTHORED_LOCATION_REPLY_NOT_OFFERED')
            elif any(set(spec.get(key, [])) != set(expected.get(key, []))
                   for key in ('allowed_values', 'allowed_location_ids', 'allowed_view_ids')):
                reasons.append('QUESTION_ALLOWED_OPTIONS_MISMATCH')
                continue
            candidates.append((index, script))
        if not candidates:
            if not self.scripts:
                raise PlanError('UNNECESSARY_QUESTION_NO_MISSING_SLOT')
            if 'KNOWN_VALUE_REQUESTED_AGAIN' in reasons:
                raise PlanError('KNOWN_VALUE_REQUESTED_AGAIN')
            raise PlanError(reasons[0] if reasons else 'QUESTION_INTENT_OR_OPTIONS_MISMATCH')
        if len(candidates) != 1:
            raise OutOfScopeInput('AMBIGUOUS_USER_REPLY_SCRIPT')
        wording_verified = check_question(decision['question'], spec, self.shared)
        index, script = candidates[0]
        return index, script, wording_verified

    def answer(self, index, script, decision):
        spec = decision['reply_spec']
        expected = script['reply_spec']
        turns = _project_reply_turns(script, spec, self.shared)
        requested = target_fields(spec)
        if not turns or any(not isinstance(text, str) for text in turns):
            raise OutOfScopeInput('USER_REPLY_SCRIPT_INVALID_OR_MISSING')
        value = accumulate_reply(turns, spec, self.shared)
        if value is None:
            raise OutOfScopeInput('SCRIPT_DID_NOT_COMPLETE_ASK')
        data = {'question': decision['question'], 'reply_spec': deepcopy(spec),
                'raw_text': turns[-1], 'raw_turns': turns, 'value': value}
        canonical_values = value if spec['kind'] in {'FOLLOW_PARAMS','OBSERVE_PARAMS'} else {next(iter(requested)):value}
        if spec['kind'] == 'LOCATION' and expected['kind'] == 'OBSERVE_PARAMS':
            view = self.shared['Default_Observation_Views'].get(value)
            if view not in expected['allowed_view_ids']:
                raise PlanError('QUESTION_LOCATION_HAS_NO_ALLOWED_DEFAULT_VIEW')
            requested = {'scope'}
            canonical_values = {'scope': {'view_id':view}}
        match = {'script_index': index, 'target_fields': sorted(requested),
                 'canonical_reply_spec': canonical_reply_spec(expected),
                 'actual_reply_spec': deepcopy(spec),
                 'preserved_known_values': {**deepcopy(expected.get('known_values', {})),
                                            **deepcopy(self.answered.get(index, {}))},
                 'raw_turns': deepcopy(turns), 'canonical_values': deepcopy(canonical_values)}
        if turns != script.get('turns', [script.get('text')]):
            match['reply_projection_rule'] = 'AUTHOR_SCRIPT_PARSED_THEN_REQUESTED_FIELDS_ONLY'
            match['source_script_fields'] = sorted(target_fields(expected))
        return data, match

    def commit(self, data, match, event_index):
        self.answered.setdefault(match['script_index'], {}).update(deepcopy(match['canonical_values']))
        self.history.append({**deepcopy(match), 'event_index':event_index})
