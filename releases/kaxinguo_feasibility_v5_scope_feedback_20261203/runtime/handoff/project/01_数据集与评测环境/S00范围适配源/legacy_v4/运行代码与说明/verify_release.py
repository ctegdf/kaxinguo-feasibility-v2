"""Validate release data, adapters and hand-authored BT fixtures.

This is a protocol regression check, NOT a general model semantic scorer.
It compares fixtures with existing references only to detect release mistakes.
"""
from pathlib import Path
from copy import deepcopy
from collections import Counter
from importlib.metadata import version
import hashlib
import json
import re
from protocol import (VERSION, PlanError, OutOfScopeInput, PendingEvent, validate, validate_tree, execute_tree,
                      compile_decision, check_result, normalize_reply, accumulate_reply, evaluate, resolve)
from adapters import (make_bt_input, make_step_input, make_request, accept_step_output, append_completed_event)
from observation_render import observation_summary, observation_question
from observation_fixtures import observation_args, observation_key, legacy_field, read_observation, read_observation_evidence
from ask_environment import AskEnvironment

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / '提示词与接口配置'
DATA_DIR = ROOT / '数据集及参考计划'


class SemanticOracle:
    """Evaluator-only environment: reveals one requested fact AFTER a legal call."""
    def __init__(self, case, payload, shared):
        self.case, self.shared = case, shared
        self.state = deepcopy(payload['Robot_State'])
        self.observed, self.spoken, self.replies, self.trace = {}, [], 0, []
        self.ask_environment = AskEnvironment(case['hidden_environment'].get('user_reply_script', []), shared)
        self.ask_match_history = self.ask_environment.history
        self.relative_calls = 0
        self.follow_calls = 0
        self.wait_calls = 0
        self.action_counts = Counter()
        self.timeline = []
        self.virtual_time = 0
        self.rotation_degrees_since_start = 0
        self.pending_review = []
        self.observation_audit = []
        self.initial_events = deepcopy(case.get('initial_events', []))
        self.event_offset = len(self.initial_events)
        for event in self.initial_events:
            decision, result = event['decision'], event['result']
            if decision.get('skill') == 'WAIT':
                self.virtual_time += result['data']['elapsed_seconds']
            elif decision.get('skill') == 'OBSERVE':
                self.observed[observation_key(decision['args'])] = deepcopy(result['data'])
                field = legacy_field(decision['args'])
                if field:
                    self.observed[(result['data']['location_id'], field)] = deepcopy(result['data'])
            self.state = deepcopy(result['robot_state'])

    def step(self, decision):
        # Failed validation or missing world facts must not consume scripts,
        # advance time, move the robot, or create a completed event.
        snapshot = deepcopy(self.__dict__, {id(self.case): self.case, id(self.shared): self.shared})
        try:
            return self._step(decision)
        except Exception:
            self.__dict__.clear()
            self.__dict__.update(snapshot)
            raise

    def _check_script_binding(self, script, args, skill):
        binding = script.get('request_binding')
        if binding is None:
            raise OutOfScopeInput('ORACLE_COVERAGE_GAP: UNBOUND_' + skill + '_SCRIPT')
        actual, bound = deepcopy(args), deepcopy(binding.get('args'))
        if skill == 'FOLLOW' and isinstance(bound,dict):
            from observation_targets import canonical_reference
            for value in (actual,bound):
                value['target_ref']=canonical_reference(value.get('target_ref',''))
                stop=value.get('stop_condition',{})
                if stop.get('kind')=='ANY_OF':
                    stop['conditions']=sorted(stop['conditions'],key=lambda c:json.dumps(c,sort_keys=True))
        if (binding.get('start_location_id') != self.state['current_location_id']
                or bound != actual
                or (skill=='MOVE_RELATIVE' and
                    (binding.get('rotation_degrees_since_start',0) - self.rotation_degrees_since_start) % 360 != 0)):
            raise OutOfScopeInput('ORACLE_COVERAGE_GAP: NO_MATCHING_' + skill + '_SCRIPT')

    def _check_follow_target(self, target, world):
        """Validate the public single-mobile-subject boundary before fallback.

        Explicit private discourse aliases bind first. Unrecognised language is
        reviewable; it never acquires a fictional subject merely by being text.
        """
        from observation_targets import canonical_reference, object_class, is_people_reference
        declared = {canonical_reference(ref) for track in world.get('follow_tracks', [])
                    for ref in [track['target_ref'], *track.get('aliases', [])]}
        raw_target = target.strip()
        target = canonical_reference(raw_target)
        if target in declared:
            return
        # Observation aliases may normalize “所有孩子” to “孩子”. FOLLOW must
        # retain that explicit multiplicity. Ordinals name one entity instead.
        count_text = re.sub(r'第[0-9一二三四五六七八九十百两]+(?:个|位|只|台)', '指定的', raw_target)
        if (target in {'视野内所有人', '他们', '她们', '它们', '人群', '大家'}
                or re.search(r'所有|全部|一群|(?:两|[二三四五六七八九十百])(?:个|位|只|台)|(?:[2-9]|\d{2,})(?:个|位|只|台)', count_text)
                or re.search(r'(?:人|妈妈|爸爸|孩子|猫|狗|机器人)(?:和|与|以及|、).*(?:人|妈妈|爸爸|孩子|猫|狗|机器人)', target)):
            raise PlanError('FOLLOW_SINGLE_TARGET_REQUIRED')
        locations = {name for loc in self.shared['Semantic_Map']['locations']
                     for name in [loc['location_id'], loc['name'], *loc['aliases']]}
        if target in locations:
            raise PlanError('FOLLOW_TARGET_CAPABILITY_MISMATCH')
        static_heads = ('桌子', '椅子', '沙发', '纸', '墙', '墙壁', '门', '床', '灯',
                        '汽车', '自行车', '箱子', '石头')
        head = object_class(target)
        if head not in {None, '猫', '狗', '机器人'} or target.endswith(static_heads):
            raise PlanError('FOLLOW_TARGET_CAPABILITY_MISMATCH')
        if target in {'跳舞', '唱歌', '走路', '跑步', '转圈', '前进', '后退', '左转', '右转', '等待', '睡觉'}:
            raise PlanError('FOLLOW_TARGET_CAPABILITY_MISMATCH')
        if (is_people_reference(target) or target in {'我', '用户', '当前发出指令的用户', '他', '她', '那个人', '那位'}
                or head in {'猫', '狗'} or target.endswith('移动机器人')):
            return
        raise PlanError('TARGET_TEXT_REVIEW_REQUIRED: FOLLOW_SINGLE_MOBILE_REFERENCE ' + target)

    def _follow_world_result(self, args):
        """Execute against an authored subject track, not a reference action."""
        from observation_targets import canonical_reference, object_class
        world = self.case['hidden_environment']['action_world']
        target = canonical_reference(args['target_ref'])
        start = self.state['current_location_id']
        self._check_follow_target(args['target_ref'], world)
        tracks = [track for track in world.get('follow_tracks', [])
                  if track['start_location_id'] == start
                  and target in {canonical_reference(ref) for ref in
                                 [track['target_ref'], *track.get('aliases', [])]}]
        if len(tracks) > 1:
            raise OutOfScopeInput('SIMULATOR_DATA_ERROR: AMBIGUOUS_FOLLOW_TRACK')
        track = tracks[0] if tracks else world.get('default_follow_track')
        if track is None:
            raise OutOfScopeInput('ORACLE_COVERAGE_GAP: MISSING_FOLLOW_TRACK')
        points = track.get('waypoints')
        if not isinstance(points, list) or not points:
            raise OutOfScopeInput('ORACLE_COVERAGE_GAP: MISSING_FOLLOW_WAYPOINTS')
        points = sorted(points, key=lambda p: p['at_seconds'])
        conditions = args['stop_condition'].get('conditions', [args['stop_condition']])
        candidates = []
        for index, condition in enumerate(conditions):
            if condition['kind'] == 'DURATION':
                candidates.append((condition['duration_seconds'], index, condition))
            elif condition['kind'] == 'REACH_LOCATION':
                arrivals = [p['at_seconds'] for p in points if p['location_id'] == condition['location_id']]
                if start == condition['location_id']:
                    arrivals.append(0)
                if arrivals:
                    candidates.append((min(arrivals), index, condition))
            elif condition['kind'] == 'USER_STOP' and 'user_stop_after_seconds' in track:
                candidates.append((track['user_stop_after_seconds'], index, condition))
        if not candidates:
            raise OutOfScopeInput('ORACLE_COVERAGE_GAP: MISSING_FOLLOW_EVENT_FACT')
        elapsed, index, trigger = min(candidates, key=lambda event: (event[0], event[1]))
        location = start
        for point in points:
            if point['at_seconds'] > elapsed:
                break
            location = point['location_id']
        reason = {'DURATION': 'DURATION_ELAPSED', 'REACH_LOCATION': 'REACHED_LOCATION',
                  'USER_STOP': 'USER_STOP'}[trigger['kind']]
        data = {'followed_target_ref': args['target_ref'], 'completion_reason': reason,
                'triggered_condition_index': index}
        if reason == 'REACHED_LOCATION':
            location = trigger['location_id']
            data['arrived_location_id'] = location
        elif reason == 'DURATION_ELAPSED':
            data['elapsed_seconds'] = elapsed
        else:
            data['stop_event'] = {'task_id': self.case['task_id'],
                'call_id': f'event_{self.event_offset + len(self.trace) + 1:03d}',
                'source': 'TASK_USER', 'raw_text': track['user_stop_text']}
        self.state['current_location_id'] = location
        self.virtual_time += elapsed
        self.follow_calls += 1
        return data

    def _translate_world_result(self, args):
        world = self.case['hidden_environment']['action_world']
        if world.get('translation_rule', {}).get('kind') != 'CALIBRATED_OR_UNLOCALIZED':
            raise OutOfScopeInput('ORACLE_COVERAGE_GAP: MISSING_TRANSLATION_RULE')
        matches = []
        for script in self.case['hidden_environment'].get('relative_motion_results', []):
            try:
                self._check_script_binding(script, args, 'MOVE_RELATIVE')
            except OutOfScopeInput:
                continue
            matches.append(script)
        endpoints = {script['end_location_id'] for script in matches}
        if len(endpoints) > 1:
            raise OutOfScopeInput('SIMULATOR_DATA_ERROR: CONFLICTING_TRANSLATION_CALIBRATION')
        self.state['current_location_id'] = next(iter(endpoints)) if endpoints else 'UNLOCALIZED'
        self.relative_calls += 1

    def _ambiguity_context(self, decision):
        """Current-target clarification consumes one actual ambiguous sample.

        The public WAIT rule invalidates current facts. Historical observations
        remain in the trace, but cannot authorize this current-target route.
        """
        from clarification_contract import check_question
        spec = decision['reply_spec']
        target_question = spec['kind'] == 'TARGET_REF' or (spec['kind'] == 'OBSERVE_PARAMS'
                                                         and spec['requested_fields'] == ['target'])
        if not target_question:
            return None
        latest_index = next((index for index in range(len(self.trace) - 1, -1, -1)
                             if self.trace[index]['decision'].get('skill') == 'OBSERVE'), None)
        latest = self.trace[latest_index] if latest_index is not None else None
        if not latest or latest['feedback']['data']['resolution'] != 'AMBIGUOUS':
            return None
        if latest['feedback']['data']['location_id'] != self.state['current_location_id']:
            raise PlanError('CLARIFICATION_SCOPE_NO_LONGER_CURRENT')
        since = self.trace[latest_index + 1:]
        if any(item['decision'].get('skill') == 'WAIT' for item in since):
            raise PlanError('STALE_AMBIGUITY_REQUIRES_OBSERVATION')
        for item in since:
            prior = item['decision']
            if prior['decision'] != 'ASK':
                continue
            previous_spec = prior['reply_spec']
            if (previous_spec['kind'] == 'TARGET_REF' or previous_spec['kind'] == 'OBSERVE_PARAMS'
                    and 'target' in previous_spec['requested_fields']):
                raise PlanError('KNOWN_VALUE_REQUESTED_AGAIN')
        wording = check_question(decision['question'], spec, self.shared)
        args = latest['decision']['args']
        if spec['kind'] == 'OBSERVE_PARAMS':
            known = {'scope': args['scope'], 'query': args['query']}
            from observation_reply import observation_known_values_equal
            if not observation_known_values_equal(spec['known_values'], known, self.shared) or set(spec['allowed_view_ids']) != {args['scope']['view_id']}:
                raise PlanError('QUESTION_KNOWN_VALUES_MISMATCH')
        return latest_index, args, wording

    def _ambiguity_script(self, decision):
        """Release an authored unique reference only after an actual ambiguity."""
        from entity_observations import ambiguity_reply
        from observation_fixtures import scene_at
        context = self._ambiguity_context(decision)
        if context is None:
            return None
        latest_index, args, wording = context
        spec = decision['reply_spec']
        scene = scene_at(self.case['hidden_environment'], args['scope']['view_id'], self.virtual_time)
        if scene is None or not scene.get('complete_world'):
            return None
        alias = ambiguity_reply(self.case['hidden_environment'], scene, args)
        if spec['kind'] == 'OBSERVE_PARAMS':
            text = alias
        else:
            text = alias
        script = {'reply_spec': deepcopy(spec), 'turns': [text], 'text': text,
                  'release_after': {'robot_location_id': self.state['current_location_id'],
                                    'required_observations': [], 'required_reports': []},
                  'source_rule': 'FIRST_MATCHING_ENTITY', 'observation_event_index': latest_index}
        # Keep the route in the normal ASK state/history machinery. Repeated
        # requests consume the same slot and are therefore rejected later.
        if any(s.get('source_rule') == script['source_rule'] and
               s.get('observation_event_index') == script['observation_event_index']
               for s in self.ask_environment.scripts):
            raise PlanError('KNOWN_VALUE_REQUESTED_AGAIN')
        self.ask_environment.scripts.append(script)
        return len(self.ask_environment.scripts) - 1, script, wording

    def _required_observation(self, requirement):
        """Locate sufficient prior completed evidence without consulting worlds.

        Legacy field prerequisites retain their old interpretation. Semantic
        prerequisites state the information needed, not a required call shape;
        stronger completed observations may supply it through value projection.
        """
        wanted=requirement.get('semantic_args')
        if wanted is None:
            return self.observed.get((requirement['location_id'],requirement['field']))
        from semantic_query import compile_query, project_value
        try:
            compile_query(wanted,self.shared)
            view_location=self.shared['Observation_Capabilities'][wanted['scope']['view_id']]['location_id']
        except (KeyError,ValueError,PlanError,OutOfScopeInput) as exc:
            raise OutOfScopeInput('SIMULATOR_DATA_ERROR: INVALID_OBSERVATION_PREREQUISITE') from exc
        if view_location!=requirement['location_id']:
            raise OutOfScopeInput('SIMULATOR_DATA_ERROR: OBSERVATION_PREREQUISITE_LOCATION_MISMATCH')
        events=[{'decision':e['decision'],'feedback':e['result']} for e in self.initial_events]+self.trace
        for event in reversed(events):
            decision=event['decision'];feedback=event.get('feedback')
            if not feedback or feedback.get('status')!='SUCCESS':continue
            if decision.get('skill')=='WAIT':break
            if decision.get('skill')!='OBSERVE':continue
            data=feedback['data']
            if data['location_id']!=requirement['location_id']:continue
            projected=project_value(decision['args'],data,wanted,self.shared)
            if projected.get('supported') and projected['resolution']=='RESOLVED':
                return data
        return None

    def _step(self, decision):
        public_events = self.initial_events + self.trace
        compile_decision(decision, {}, self.shared, self.state, public_events)
        before = deepcopy(self.state)
        started_at = self.virtual_time
        kind = decision['decision']
        if kind == 'CALL':
            args, skill = decision['args'], decision['skill']
            if skill == 'MOVE_TO':
                self.state['current_location_id'] = args['location_id']
                data = {'arrived_location_id': args['location_id']}
            elif skill == 'FOLLOW':
                if self.case['hidden_environment'].get('action_world', {}).get('version') == 'audit2_actions_v1':
                    data = self._follow_world_result(args)
                else:
                    data = self._legacy_follow_result(args)
            elif skill == 'MOVE_RELATIVE':
                scripts = self.case['hidden_environment'].get('relative_motion_results', [])
                script = scripts[self.relative_calls] if self.relative_calls < len(scripts) else {}
                if args['motion'] in {'FORWARD', 'BACKWARD'}:
                    if self.case['hidden_environment'].get('action_world', {}).get('version') == 'audit2_actions_v1':
                        self._translate_world_result(args)
                    else:
                        if not script:
                            raise OutOfScopeInput('ORACLE_COVERAGE_GAP: MISSING_MOVE_RELATIVE_SCRIPT')
                        self._check_script_binding(script, args, 'MOVE_RELATIVE')
                        if 'end_location_id' not in script:
                            raise OutOfScopeInput('ORACLE_COVERAGE_GAP: MISSING_MOVE_RELATIVE_END_LOCATION')
                        self.state['current_location_id'] = script['end_location_id']
                        self.relative_calls += 1
                else:
                    self.rotation_degrees_since_start += args['angle_deg'] * (1 if args['motion']=='ROTATE_CW' else -1)
                data = {**args, 'completion_reason': 'MOTION_COMPLETED'}
            elif skill == 'WAIT':
                rule = self.case['hidden_environment'].get('wait_rule')
                if rule is not None:
                    if rule.get('kind') != 'REQUEST_PLUS_OVERHEAD' or type(rule.get('overhead_seconds')) not in (int, float) or rule['overhead_seconds'] < 0:
                        raise OutOfScopeInput('SIMULATOR_DATA_ERROR: INVALID_WAIT_RULE')
                    elapsed = args['duration_seconds'] + rule['overhead_seconds']
                else:
                    waits = self.case['hidden_environment'].get('wait_elapsed_seconds', [])
                    elapsed = waits[self.wait_calls] if self.wait_calls < len(waits) else args['duration_seconds']
                if type(elapsed) not in (int,float) or elapsed < args['duration_seconds']:
                    raise OutOfScopeInput('ORACLE_COVERAGE_GAP: WAIT_ELAPSED_BELOW_REQUEST')
                self.wait_calls += 1
                self.virtual_time += elapsed
                data = {'elapsed_seconds': elapsed, 'completion_reason': 'DURATION_ELAPSED'}
            elif skill == 'OBSERVE':
                resolution, value, sources = read_observation_evidence(self.case['hidden_environment'], args, self.virtual_time, public_events)
                self.observation_audit.append({
                    'event_id': f'event_{self.event_offset + len(self.trace) + 1:03d}',
                    'event_index': len(self.trace), 'sampled_at_seconds': self.virtual_time,
                    'location_id': self.state['current_location_id'], 'args': deepcopy(args),
                    'sources': deepcopy(sources), 'resolution': resolution, 'value': deepcopy(value)})
                data = {'location_id': self.state['current_location_id'],
                        **deepcopy(args), 'resolution': resolution, 'value': value}
                if 'query' not in args:
                    data['question'] = observation_question(args, self.shared)
                data['summary'] = observation_summary(data, self.shared, public_events)
                self.observed[observation_key(args)] = deepcopy(data)
                field = legacy_field(args, public_events)
                if field:
                    self.observed[(data['location_id'], field)] = deepcopy(data)
            elif skill == 'SAY':
                data = {'spoken_text': args['text']}
                self.spoken.append((self.state['current_location_id'], args['text']))
            else:
                raise PlanError('UNKNOWN_SKILL')
        elif kind == 'ASK':
            self._ambiguity_context(decision)
            try:
                script_index, script, wording_verified = self.ask_environment.match(decision)
            except PlanError as exc:
                fallback_errors = {'UNNECESSARY_QUESTION_NO_MISSING_SLOT', 'QUESTION_INTENT_OR_OPTIONS_MISMATCH'}
                alternative = self._ambiguity_script(decision) if str(exc) in fallback_errors else None
                if alternative is not None:
                    script_index, script, wording_verified = alternative
                else:
                    spec=decision['reply_spec']
                    target_question=(spec['kind']=='TARGET_REF' or
                        spec['kind']=='OBSERVE_PARAMS' and 'target' in spec['requested_fields'])
                    last_observation=next((item['feedback']['data'] for item in reversed(self.trace)
                        if item['decision'].get('skill')=='OBSERVE'),None)
                    if (str(exc)=='UNNECESSARY_QUESTION_NO_MISSING_SLOT' and target_question
                            and last_observation and last_observation['resolution']=='AMBIGUOUS'):
                        from clarification_contract import check_question
                        check_question(decision['question'],spec,self.shared)
                        raise OutOfScopeInput('ORACLE_COVERAGE_GAP: UNCONFIGURED_AMBIGUOUS_TARGET_REPLY') from exc
                    raise
            release = script['release_after']
            # ASK uses the interaction window. A legacy reference-position
            # annotation alone does not impose a user-visible ordering rule.
            # Explicit exact-location and observation/report prerequisites
            # remain binding; an implicit reference location is descriptive.
            policy = release.get('location_policy', 'INTERACTION_WINDOW')
            if policy not in {'EXACT_LOCATION', 'INTERACTION_WINDOW'}:
                raise OutOfScopeInput('SIMULATOR_DATA_ERROR: INVALID_REPLY_LOCATION_POLICY')
            if policy == 'EXACT_LOCATION' and self.state['current_location_id'] != release['robot_location_id']:
                raise PlanError('QUESTION_BEFORE_REQUIRED_LOCATION')
            for req in release['required_observations']:
                if self._required_observation(req) is None:
                    raise PlanError('QUESTION_BEFORE_REQUIRED_OBSERVATION')
            for req in release.get('required_reports', []):
                observed = self._required_observation(req)
                if observed is None:
                    raise PlanError('QUESTION_BEFORE_REQUIRED_OBSERVATION')
                matching = [i for i, item in enumerate(self.trace)
                            if item['decision'].get('skill') == 'OBSERVE'
                            and item['feedback']['data'] == observed]
                later_speech = [item['decision']['args']['text'] for item in self.trace[max(matching) + 1:]
                                if item['decision'].get('skill') == 'SAY'] if matching else []
                if not later_speech:
                    raise PlanError('QUESTION_BEFORE_REQUIRED_REPORT')
                if not any(observed['summary'] in text for text in later_speech):
                    self.pending_review.append('REPORT_PARAPHRASE_REQUIRES_HUMAN_REVIEW')
            data, ask_match = self.ask_environment.answer(script_index, script, decision)
            if not wording_verified:
                self.pending_review.append('ASK_QUESTION_PARAPHRASE_REQUIRES_TEXT_REVIEW')
        else:
            data = {'outcome': decision['outcome']}
        if kind == 'CALL':
            duration = self.case['hidden_environment'].get('action_durations', {}).get(skill, 0)
            if isinstance(duration, list):
                if self.action_counts[skill] >= len(duration):
                    raise OutOfScopeInput('ORACLE_COVERAGE_GAP: ACTION_DURATION_SCRIPT_EXHAUSTED')
                duration = duration[self.action_counts[skill]]
            if skill not in {'WAIT', 'FOLLOW'}:
                self.virtual_time += duration
            self.action_counts[skill] += 1
        result = {'status': 'SUCCESS', 'data': data, 'robot_state': deepcopy(self.state)}
        check_result(decision, result, before, self.shared, task_id=self.case['task_id'],
                     call_id=f'event_{self.event_offset + len(self.trace) + 1:03d}', events=public_events)
        if kind == 'ASK':
            self.ask_environment.commit(data, ask_match, len(self.trace))
            self.replies += 1
        self.trace.append({'decision': deepcopy(decision), 'feedback': result})
        self.timeline.append({'event_index':len(self.trace)-1,'started_at_seconds':started_at,
                              'completed_at_seconds':self.virtual_time,
                              'sampled_at_seconds':started_at if decision.get('skill')=='OBSERVE' else None})
        return deepcopy(result)

    def _legacy_follow_result(self, args):
        """Retain the incomplete-fixture rejection boundary for old unit probes."""
        stop = args['stop_condition']
        conditions = stop['conditions'] if stop['kind'] == 'ANY_OF' else [stop]
        scripts = self.case['hidden_environment'].get('follow_events', [])
        script = scripts[self.follow_calls] if self.follow_calls < len(scripts) else {}
        if not script:
            raise OutOfScopeInput('ORACLE_COVERAGE_GAP: MISSING_FOLLOW_SCRIPT')
        self._check_script_binding(script, args, 'FOLLOW')
        scripted_location=script.get('reach_location_id')
        self.follow_calls += 1
        candidates = []
        for index, condition in enumerate(conditions):
            if condition['kind'] == 'DURATION':
                candidates.append((condition['duration_seconds'], index, condition, {}))
            elif condition['kind'] == 'REACH_LOCATION':
                if self.state['current_location_id'] == condition['location_id']:
                    candidates.append((0, index, condition, {}))
                elif 'reach_after_seconds' in script and scripted_location==condition['location_id']:
                    candidates.append((script['reach_after_seconds'], index, condition, {}))
            elif condition['kind'] == 'USER_STOP' and 'user_stop_after_seconds' in script:
                candidates.append((script['user_stop_after_seconds'], index, condition, script))
        if not candidates:
            raise OutOfScopeInput('ORACLE_COVERAGE_GAP: MISSING_FOLLOW_EVENT_FACT')
        elapsed, index, trigger, event = min(candidates, key=lambda item: (item[0], item[1]))
        self.virtual_time += elapsed
        reason = {'REACH_LOCATION': 'REACHED_LOCATION', 'DURATION': 'DURATION_ELAPSED',
                  'USER_STOP': 'USER_STOP'}[trigger['kind']]
        data = {'followed_target_ref': args['target_ref'], 'completion_reason': reason,
                'triggered_condition_index': index}
        if reason == 'REACHED_LOCATION':
            self.state['current_location_id'] = trigger['location_id']
            data['arrived_location_id'] = trigger['location_id']
        else:
            if 'end_location_id' not in script:
                raise OutOfScopeInput('ORACLE_COVERAGE_GAP: MISSING_FOLLOW_END_LOCATION')
            self.state['current_location_id'] = script['end_location_id']
            if reason == 'DURATION_ELAPSED':
                data['elapsed_seconds'] = trigger['duration_seconds']
            else:
                data['stop_event'] = {'task_id': self.case['task_id'],
                    'call_id': f'event_{self.event_offset + len(self.trace) + 1:03d}', 'source': 'TASK_USER',
                    'raw_text': event['user_stop_text']}
        return data


def check_fixture_trajectory(actual, case):
    """Reference equivalence for THESE fixtures only; model scoring needs the rubric."""
    reference = case['reference_trace']
    assert len(actual) == len(reference), (case['test_id'], 'fixture_length', len(actual), len(reference))
    summaries = []
    for observed, original in zip(actual, reference):
        d, expected = observed['decision'], original['decision']
        assert d['decision'] == expected['decision'], (case['test_id'], 'decision_kind')
        if d.get('skill') == 'OBSERVE':
            summaries.append(observed['feedback']['data']['summary'])
        if d.get('skill') == 'SAY':
            # Public fixed renderings and original faithful reference wording differ.
            assert d['args']['text'] in {expected['args']['text'], ''.join(summaries)}, (case['test_id'], 'fixture_speech', d)
            assert observed['feedback']['robot_state'] == original['feedback']['robot_state']
        elif d['decision'] == 'FINISH':
            assert d['outcome'] == expected['outcome']
        elif d.get('skill') == 'OBSERVE' and 'query' in d['args']:
            from semantic_query import semantic_key
            assert semantic_key(d['args']) == semantic_key(expected['args']), (case['test_id'], 'fixture_observation', d, expected)
            assert observed['feedback']['data']['resolution'] == original['feedback']['data']['resolution']
            assert observed['feedback']['data']['value'] == original['feedback']['data']['value']
        else:
            assert d == expected, (case['test_id'], 'fixture_decision', d, expected)
        loc = observed['feedback']['robot_state']['current_location_id']
        if d.get('skill') == 'MOVE_TO':
            assert loc not in case['expected']['forbidden_move_destinations']
        if d.get('skill') == 'SAY':
            assert loc not in case['expected']['forbidden_speech_locations']
    assert actual[-1]['decision']['decision'] == 'FINISH'
    assert actual[-1]['decision']['outcome'] == case['expected']['terminal_outcome']
    if case['expected'].get('terminal_location_id') is not None:
        assert actual[-1]['feedback']['robot_state']['current_location_id'] == case['expected']['terminal_location_id']


def check_v2_task_semantics(trace, case):
    """Independent task-order constraints; intentionally does not read reference_trace."""
    task = case['task_id']
    if int(task.split('_')[-1]) <= 10:
        return
    decisions = [entry['decision'] for entry in trace]
    actions = [d.get('skill', d['decision']) for d in decisions]
    fixed = {
        'task_011': ['FOLLOW', 'FINISH'], 'task_012': ['FOLLOW', 'FINISH'],
        'task_013': ['FOLLOW', 'FINISH'], 'task_014': ['FOLLOW', 'FINISH'],
        'task_033': ['FOLLOW', 'FINISH'],
        'task_034': ['FINISH'], 'task_035': ['ASK', 'MOVE_RELATIVE', 'FINISH'],
        'task_015': ['ASK', 'FOLLOW', 'FINISH'], 'task_016': ['ASK', 'FOLLOW', 'FINISH'],
        'task_017': ['ASK', 'FOLLOW', 'FINISH'],
        'task_019': ['FOLLOW', 'SAY', 'FINISH'],
        'task_020': ['FOLLOW', 'SAY', 'FINISH'], 'task_021': ['FOLLOW', 'FINISH'],
        'task_022': ['MOVE_RELATIVE', 'FINISH'],
        'task_023': ['MOVE_RELATIVE', 'FINISH'],
        'task_024': ['MOVE_RELATIVE', 'FINISH'],
        'task_025': ['MOVE_RELATIVE', 'MOVE_RELATIVE', 'FINISH'],
        'task_026': ['ASK', 'MOVE_RELATIVE', 'FINISH'],
        'task_027': ['ASK', 'MOVE_RELATIVE', 'FINISH'],
        'task_028': ['MOVE_RELATIVE', 'MOVE_RELATIVE', 'FINISH'],
        'task_029': ['MOVE_RELATIVE', 'MOVE_RELATIVE', 'FINISH'],
        'task_031': ['MOVE_RELATIVE', 'FOLLOW', 'SAY', 'FINISH'],
        'task_032': ['FOLLOW', 'MOVE_RELATIVE', 'MOVE_TO', 'OBSERVE', 'SAY', 'FINISH'],
    }
    if task in fixed:
        assert actions == fixed[task], (case['test_id'], 'task_action_order', actions)
    assert actions[-1] == 'FINISH', (case['test_id'], 'premature_or_missing_finish')
    for entry in trace:
        d = entry['decision']
        if d.get('skill') == 'FOLLOW':
            assert d['args']['target_ref'].strip(), (case['test_id'], 'missing_follow_target')
            assert entry['feedback']['data']['completion_reason'] in {
                'REACHED_LOCATION', 'DURATION_ELAPSED', 'USER_STOP'}
    if task == 'task_018':
        end = trace[0]['feedback']['robot_state']['current_location_id']
        assert actions == (['FOLLOW', 'FINISH'] if end == 'living_room_bottom_center'
                           else ['FOLLOW', 'MOVE_TO', 'FINISH'])
    if task == 'task_020':
        reason = trace[0]['feedback']['data']['completion_reason']
        expected = '已到书房。' if reason == 'REACHED_LOCATION' else '已跟随五分钟。'
        assert decisions[1]['args']['text'] == expected
    if task == 'task_025':
        assert [(d['args']['motion'], d['args']['angle_deg']) for d in decisions[:2]] == [
            ('ROTATE_CCW', 180), ('ROTATE_CW', 720)]
    if task == 'task_028':
        assert [d['args']['motion'] for d in decisions[:2]] == ['ROTATE_CCW', 'FORWARD']
    if task == 'task_029':
        assert [d['args']['motion'] for d in decisions[:2]] == ['FORWARD', 'BACKWARD']
        assert [d['args']['distance_m'] for d in decisions[:2]] == [1, 1]
    motion_goals = {'task_022': ('FORWARD', 'distance_m', 1),
                    'task_023': ('BACKWARD', 'distance_m', 0.5),
                    'task_024': ('ROTATE_CW', 'angle_deg', 90)}
    if task in motion_goals:
        motion, field, amount = motion_goals[task]
        assert decisions[0]['args'] == {'motion': motion, field: amount}
    if task == 'task_030':
        end = trace[0]['feedback']['robot_state']['current_location_id']
        assert actions == (['MOVE_RELATIVE', 'OBSERVE', 'SAY', 'FINISH'] if end == 'study_top_right'
                           else ['MOVE_RELATIVE', 'MOVE_TO', 'OBSERVE', 'SAY', 'FINISH'])
    if task in {'task_015', 'task_016', 'task_017', 'task_026', 'task_027', 'task_035'}:
        assert trace[0]['feedback']['data']['value'] is not None
        assert decisions[1]['decision'] == 'CALL'
        value = trace[0]['feedback']['data']['value']
        args = decisions[1]['args']
        if task in {'task_015', 'task_017'}:
            assert args['target_ref'] == value['target_ref']
        if task in {'task_016', 'task_017'}:
            assert args['stop_condition'] == value['stop_condition']
        if task == 'task_026':
            assert args == {'motion': 'FORWARD', 'distance_m': value}
        if task == 'task_027':
            assert args == {'motion': value, 'angle_deg': 90}
        if task == 'task_035':
            assert args == {'motion': 'BACKWARD', 'distance_m': value}


def negative_checks(shared, first_case, plans):
    checks = []
    def reject(name, fn):
        try:
            fn()
        except (PlanError, OutOfScopeInput):
            checks.append(name)
        else:
            raise AssertionError('Missing rejection: ' + name)
    location = {'current_location_id': 'study_top_right', 'motion_status': 'stopped'}
    obs = {'decision': 'CALL', 'skill': 'OBSERVE', 'args': observation_args('view_study_top_right_overview', 'people_count')}
    bad = deepcopy(obs); bad['args']['query_type'] = ['PEOPLE_COUNT', 'PRESENCE']
    reject('one_information_item', lambda: compile_decision(bad, {}, shared, location))
    bad = deepcopy(obs); bad['args']['question'] = '有没有杯子？'
    reject('model_question_cannot_override_fixed_query', lambda: compile_decision(bad, {}, shared, location))
    bad = deepcopy(obs); bad['args']['query_type'] = 'READ_TEXT'
    reject('view_field_pair', lambda: compile_decision(bad, {}, shared, location))
    reject('observation_requires_arrival', lambda: compile_decision(obs, {}, shared, first_case['payload']['Robot_State']))
    ref = {'ref': {'node_id': 'later', 'path': ['data', 'value']}}
    reject('future_reference', lambda: resolve(ref, {}))
    reject('boolean_not_integer', lambda: evaluate({'op': 'EQ', 'left': True, 'right': 1}, {}))
    reject('count_cannot_be_speech', lambda: resolve({'concat': [ref]}, {'later': {'status': 'SUCCESS', 'data': {'value': 2}}}))
    plan = deepcopy(plans['task_001'])
    action = next(n for n in plan['behavior_tree']['nodes'] if n.get('skill') == 'SAY')
    action['args']['text'] = {'ref': {'node_id': 'not_executed', 'path': ['data', 'summary']}}
    reject('tree_dependency_analysis', lambda: validate_tree(plan))
    plan = deepcopy(plans['task_001'])
    plan['behavior_tree']['nodes'].append({'id': 'isolated', 'type': 'END', 'outcome': 'completed', 'message': '完成'})
    reject('isolated_node', lambda: validate_tree(plan))
    plan = deepcopy(plans['task_001'])
    root = next(n for n in plan['behavior_tree']['nodes'] if n['id'] == plan['behavior_tree']['root_id'])
    root['children'].append('late_speech')
    plan['behavior_tree']['nodes'].append({'id': 'late_speech', 'type': 'ACTION', 'skill': 'SAY', 'args': {'text': '不应被跳过'}})
    reject('end_cannot_skip_ancestor_work', lambda: validate_tree(plan))
    plan = deepcopy(plans['task_001'])
    root = next(n for n in plan['behavior_tree']['nodes'] if n['id'] == plan['behavior_tree']['root_id'])
    root['children'].append(root['id'])
    reject('cyclic_tree', lambda: validate_tree(plan))
    plan = deepcopy(plans['task_001'])
    conditions = [n for n in plan['behavior_tree']['nodes'] if n['type'] == 'CONDITION']
    conditions[1]['condition'] = deepcopy(conditions[0]['condition'])
    def overlap():
        runner = execute_tree(plan, first_case['payload']['Robot_State'], shared)
        decision = next(runner)
        result = {'status': 'SUCCESS', 'data': {'arrived_location_id': 'bedroom_top_left'},
                  'robot_state': {'current_location_id': 'bedroom_top_left', 'motion_status': 'stopped'}}
        decision = runner.send(result)
        data = {'location_id': 'bedroom_top_left', **deepcopy(decision['args']),
                'resolution': 'RESOLVED', 'value': 1}
        data['summary'] = observation_summary(data, shared)
        runner.send({'status': 'SUCCESS', 'data': data, 'robot_state': result['robot_state']})
    reject('overlapping_true_branches', overlap)
    context = make_step_input(first_case)
    output = {'protocol_version': VERSION, 'task_id': context['task_id'], 'context_revision': 2,
              'decision': 'CALL', 'skill': 'MOVE_TO', 'args': {'location_id': 'bedroom_top_left'}}
    reject('stale_context_revision', lambda: accept_step_output(context, output, shared))
    output['context_revision'] = 1
    pending, _ = accept_step_output(context, output, shared)
    reject('no_decision_during_pending_action', lambda: accept_step_output(pending, output, shared))
    reject('ambiguous_location_reply', lambda: normalize_reply('那里', {'kind': 'LOCATION', 'allowed_location_ids': ['kitchen_left_upper', 'study_top_right']}, shared))
    reject('unknown_does_not_become_zero', lambda: resolve(ref, {'later': {'status': 'SUCCESS', 'data': {'value': None}}}))
    return checks


def verify():
    from single_task_evaluation import assess_trace
    from testset_common import QUOTAS
    test = json.loads((DATA_DIR / 'test_inputs.json').read_text())
    val = json.loads((DATA_DIR / 'validation_data.json').read_text())
    shared = json.loads((CONFIG_DIR / 'shared_context.json').read_text())
    plans = {p['task_id']: p for p in json.loads((DATA_DIR / 'reference_plans.json').read_text())['plans']}
    from jsonschema import Draft202012Validator
    fixture_schema=json.loads((DATA_DIR/'fixture.schema.json').read_text())
    Draft202012Validator.check_schema(fixture_schema)
    fixture_validator=Draft202012Validator(fixture_schema)
    for case in val['cases']:fixture_validator.validate(case)
    assert test['shared_context'] == shared
    assert test['protocol_version'] == val['protocol_version'] == VERSION
    inputs = {c['test_id']: c for c in test['cases']}
    assert len(inputs) == len(test['cases']) == len(val['cases'])
    assert {f'episode_{i:03d}' for i in range(1, 82)} <= set(inputs)
    assert set(inputs) == {c['test_id'] for c in val['cases']}
    groups = Counter(c['metadata']['primary_group'] for c in test['cases'])
    core=[c for c in test['cases'] if not c['metadata']['is_extension']]
    assert Counter(c['metadata']['primary_group'] for c in core)==Counter({'S':80,'B':128,'A':80})
    assert set(groups)=={'S','B','A'}
    assert sum(c['metadata']['extension_kind']=='fixed' for c in test['cases'])==14
    buckets = Counter(c['metadata']['bucket'] for c in core if not c['metadata']['legacy_regression'])
    assert buckets == Counter(QUOTAS)
    grouped = {}
    for case in test['cases']:
        grouped.setdefault(case['task_id'], set()).add(json.dumps(case['payload'], sort_keys=True, ensure_ascii=False))
    assert all(len(v) == 1 for v in grouped.values()), 'Hidden variants must share public inputs'
    comparable = {c['task_id'] for c in test['cases'] if c['metadata']['architecture_support']=='BOTH'}
    assert set(plans) == comparable
    forbidden = {'expected', 'reference_trace', 'reference_plans', 'hidden_environment', 'scenario_label',
                 'branch_specification', 'user_reply_script', 'test_id', 'metadata', 'family_id', 'split', 'required_report_facts', 'goal_feasible_in_scenario'}
    def public_only(value):
        if isinstance(value, dict):
            assert not set(value) & forbidden
            for v in value.values(): public_only(v)
        elif isinstance(value, list):
            for v in value: public_only(v)
    public_only(shared)
    for plan in plans.values(): validate_tree(plan)
    counters, case_reports = Counter(), []
    requests_checked = bt_passed = independent_passed = 0
    for case in val['cases']:
        public = inputs[case['test_id']]
        assert public['task_id'] == case['task_id']
        bt_input, step_input = make_bt_input(public), make_step_input(public)
        public_only(bt_input); public_only(step_input)
        oracle = SemanticOracle(case, public['payload'], shared)
        offset = len(public.get('initial_events', []))
        for index, item in enumerate(case['reference_trace'], 1):
            assert item['step'] == index and item['event_id'] == f'event_{offset+index:03d}'
            validate('decision', item['decision']); validate('result', item['feedback'])
            produced = oracle.step(item['decision'])
            assert produced == item['feedback'], (case['test_id'], index, 'reference_feedback')
            counters[item['decision'].get('skill', item['decision']['decision'])] += 1
            output = {'protocol_version': VERSION, 'task_id': step_input['task_id'],
                      'context_revision': step_input['context_revision'], **item['decision']}
            pending, accepted = accept_step_output(step_input, output, shared)
            step_input = append_completed_event(pending, accepted, produced, shared)
        assert step_input['runtime']['state'] == 'FINISHED'
        assert oracle.replies == len(case['hidden_environment']['user_reply_script'])
        check_fixture_trajectory(oracle.trace, case)
        evaluation = assess_trace(oracle.trace, case, shared)
        if case['metadata'].get('test_design_revision')==2 or case['metadata'].get('legacy_regression'):
            assert evaluation['policy_correct'] is True, (case['test_id'], evaluation)
            independent_passed += 1
        elif case['metadata'].get('extension_kind')=='prior':
            check_v2_task_semantics(oracle.trace, case)
        bt_status = 'NOT_APPLICABLE_STEP_ONLY'
        if case['metadata']['architecture_support']=='BOTH':
            bt_oracle = SemanticOracle(case, public['payload'], shared)
            runner = execute_tree(plans[case['task_id']], bt_input['Robot_State'], shared)
            decision = next(runner)
            while True:
                result = bt_oracle.step(decision)
                try: decision = runner.send(result)
                except StopIteration: break
            check_fixture_trajectory(bt_oracle.trace, case)
            if case['metadata'].get('test_design_revision')==2 or case['metadata'].get('legacy_regression'):
                bt_eval = assess_trace(bt_oracle.trace, case, shared)
                assert bt_eval['policy_correct'] is True, (case['test_id'], 'bt', bt_eval)
            elif case['metadata'].get('extension_kind')=='prior':
                check_v2_task_semantics(bt_oracle.trace, case)
            bt_passed += 1;bt_status='PASS'
        for architecture, dynamic in [('bt', bt_input), ('step', make_step_input(public))]:
            if architecture=='bt' and case['metadata']['architecture_support']=='STEP_ONLY':continue
            sdk = make_request('MODEL_NAME_TO_SET', architecture, dynamic, transport='sdk')
            http = make_request('MODEL_NAME_TO_SET', architecture, dynamic, transport='http')
            assert sdk['extra_body']['structured_outputs'] == http['structured_outputs']
            assert 'extra_body' not in http
            assert json.loads(sdk['messages'][1]['content']) == dynamic
            requests_checked += 1
        case_reports.append({'test_id':case['test_id'],'task_id':case['task_id'],'metadata':case['metadata'],
            'reference_data':'PASS','step_adapter_replay':'PASS','hand_authored_bt_replay':bt_status,
            'fixture_constraint_evaluation':evaluation})
    negatives = negative_checks(shared, test['cases'][0], plans)
    splits = json.loads((DATA_DIR/'split_manifest.json').read_text())
    report = {'protocol_version':VERSION,'dataset_id':test['dataset_id'],
        'scope':'PROTOCOL_AND_AUTHORED_FIXTURES_NOT_MODEL_EVALUATION',
        'unique_goals':len(grouped),'scenarios':len(case_reports),'core_scenarios':288,
        'fixed_extension_scenarios':14,'prior_extension_scenarios':33,
        'additional_extension_scenarios':len(case_reports)-335,'extension_scenarios':len(case_reports)-288,
        'core_group_counts':dict(Counter(c['metadata']['primary_group'] for c in core)),
        'group_counts':dict(groups),'bucket_counts':dict(buckets),
        'json_schema_validator':'jsonschema '+version('jsonschema'),
        'reference_data_cases_passed':len(case_reports),'step_adapter_replay_cases_passed':len(case_reports),
        'hand_authored_bt_count':len(plans),'hand_authored_bt_replay_cases_passed':bt_passed,
        'bt_step_only_excluded':len(case_reports)-bt_passed,
        'independent_task_semantics_cases_passed':independent_passed,
        'independent_v2_task_semantics_cases_passed':33,
        'split_counts':{key:len(ids) for key,ids in splits['splits'].items()},
        'single_information_observations':counters['OBSERVE'],'simple_replies':counters['ASK'],
        'reference_calls_by_type':dict(counters),'request_pairs_checked':requests_checked,
        'negative_protocol_checks_passed':len(negatives),'negative_protocol_checks':negatives,
        'model_called':False,'model_planning_accuracy':None,
        'vllm_backend_schema_acceptance_tested':False,'real_robot_or_vision_tested':False,
        'general_free_text_semantic_scorer_implemented':False,'case_results':case_reports}
    (ROOT/'运行代码与说明'/'verification_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    return report


if __name__ == '__main__':
    report=verify()
    print(json.dumps({k:v for k,v in report.items() if k not in {'case_results','negative_protocol_checks'}},ensure_ascii=False,indent=2))
