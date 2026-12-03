"""Dataset audits and adversarial trajectory mutations independent of generators."""
from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '运行代码与说明'))
from protocol import validate
from single_task_evaluation import assess_trace

QUOTAS = {
    'S01':8,'S02':12,'S03':8,'S04':8,'S05':8,'S06':8,'S07':6,'S08':12,'S09':10,
    'B01':8,'B02':12,'B03':8,'B04':8,'B05':6,'B06':8,'B07':6,'B08':4,'B09':6,'B10':6,'B11':4,'B12':4,
    'A01':6,'A02':6,'A03':8,'A04':8,'A05':8,'A06':6,'A07':8,'A08':8,'A09':10,'A10':12,
}


def read(name):
    return json.loads((ROOT / '数据集及参考计划' / name).read_text(encoding='utf-8'))


class SuiteAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.public = {c['test_id']: c for c in read('test_inputs.json')['cases']}
        cls.private = {c['test_id']: c for c in read('validation_data.json')['cases']}
        cls.shared = json.loads((ROOT / '提示词与接口配置/shared_context.json').read_text())
        cls.blueprints = read('blueprint_map.json')

    def test_exact_primary_and_extension_quotas(self):
        self.assertEqual(set(self.public), set(self.private))
        core = [c for c in self.public.values() if not c['metadata']['is_extension']]
        groups = Counter(c['metadata']['primary_group'] for c in core)
        self.assertEqual(groups, {'S':80, 'B':128, 'A':80})
        self.assertEqual(sum(c['metadata']['extension_kind']=='fixed' for c in self.public.values()),14)
        self.assertEqual(sum(c['metadata']['extension_kind']=='prior' for c in self.public.values()),33)
        buckets = Counter(c['metadata']['bucket'] for c in core if not c['metadata']['legacy_regression'])
        self.assertEqual(dict(buckets), QUOTAS)
        self.assertTrue({f'episode_{i:03d}' for i in range(1, 82)} <= set(self.public))

    def test_bucket_has_multiple_families_and_complete_audit_tags(self):
        families = defaultdict(set)
        for test_id, case in self.public.items():
            metadata = case['metadata']
            self.assertEqual(metadata, self.private[test_id]['metadata'])
            for key in ['rule_ids', 'family_id', 'contrast_group_id', 'architecture_support', 'primary_group', 'split']:
                self.assertIn(key, metadata)
            self.assertIn(metadata['architecture_support'], {'BOTH', 'STEP_ONLY'})
            if metadata['bucket'] in QUOTAS:
                families[metadata['bucket']].add(metadata['family_id'])
        for bucket in QUOTAS:
            self.assertGreaterEqual(len(families[bucket]), 2, bucket)

    def test_family_contrast_and_goal_are_not_split_across_development_holdout(self):
        for key in ['family_id', 'contrast_group_id']:
            splits = defaultdict(set)
            for case in self.public.values():
                metadata = case['metadata']
                splits[metadata[key]].add(metadata['split'])
            self.assertTrue(all(len(values) == 1 for values in splits.values()), key)
        tasks = defaultdict(set)
        for case in self.public.values():
            tasks[case['task_id']].add(case['metadata']['split'])
        self.assertTrue(all(len(values) == 1 for values in tasks.values()))
        added = [case for case in self.public.values() if not case['metadata']['is_extension'] and not case['metadata']['legacy_regression']]
        development = sum(case['metadata']['split'] == 'development' for case in added)
        self.assertGreaterEqual(development / len(added), .5)
        self.assertLessEqual(development / len(added), .7)
        manifest = read('split_manifest.json')['splits']
        seen = set()
        for split, ids in manifest.items():
            self.assertFalse(seen & set(ids))
            seen.update(ids)
            self.assertTrue(all(self.public[test_id]['metadata']['split'] == split for test_id in ids))
        self.assertEqual(seen, set(self.public))

    def test_snapshots_inherit_split_and_legal_context(self):
        snapshots = read('step_snapshots.json')['snapshots']
        self.assertGreaterEqual(len(snapshots), 240)
        ids = set()
        for snapshot in snapshots:
            self.assertNotIn(snapshot['snapshot_id'], ids)
            ids.add(snapshot['snapshot_id'])
            case = self.public[snapshot['test_id']]
            self.assertEqual(snapshot['metadata']['family_id'], case['metadata']['family_id'])
            self.assertEqual(snapshot['metadata']['split'], case['metadata']['split'])
            validate('step_input', snapshot['input'])
            self.assertTrue(snapshot['accepted_next_decisions'])

    def test_blueprints_e01_through_e14_have_executable_cases(self):
        for number in range(1, 15):
            key = f'E{number:02d}'
            self.assertIn(key, self.blueprints)
            self.assertTrue(self.blueprints[key], key)
            for test_id in self.blueprints[key]:
                self.assertIn(test_id, self.public)
                self.assertTrue(self.private[test_id]['reference_trace'])

    def test_both_and_step_only_are_explicit(self):
        plans = {plan['task_id'] for plan in read('reference_plans.json')['plans']}
        exclusive = [case for case in self.public.values() if case['metadata']['architecture_support'] == 'STEP_ONLY']
        self.assertTrue(exclusive)
        for case in self.public.values():
            if case['metadata']['architecture_support'] == 'BOTH':
                self.assertIn(case['task_id'], plans)
            else:
                self.assertNotIn(case['task_id'], plans)

    def test_notification_minimal_pairs_change_only_the_declared_factor(self):
        pairs = {pair['contrast_id']: pair for pair in read('minimal_contrasts.json')['pairs']}
        pair = pairs['place_recipient']
        left, right = self.public[pair['left']], self.public[pair['right']]
        self.assertEqual(self.private[pair['left']]['hidden_environment'],
                         self.private[pair['right']]['hidden_environment'])
        a, b = deepcopy(left['payload']), deepcopy(right['payload'])
        for payload in [a, b]:
            payload['Task'].pop('task_id')
            payload['Task'].pop('instruction')
        self.assertEqual(a, b)
        pair = pairs['recipient_presence']
        self.assertEqual(self.public[pair['left']]['payload'], self.public[pair['right']]['payload'])
        for pair in pairs.values():
            self.assertEqual(self.public[pair['left']]['metadata']['split'],
                             self.public[pair['right']]['metadata']['split'])

    def test_blueprint_unbound_bedroom_clarifies_the_same_destination(self):
        case = self.private['A01-01']
        self.assertEqual(self.public[case['test_id']]['payload']['Task']['resolved_entities']['locations'], [])
        self.assertEqual(case['reference_trace'][0]['decision']['decision'], 'ASK')
        self.assertEqual(case['reference_trace'][-1]['feedback']['robot_state']['current_location_id'],
                         'bedroom_top_left')

    def blueprint_case(self, name):
        return self.private[self.blueprints[name][0]]

    def assert_mutation_rejected(self, case, mutate):
        trace = deepcopy(case['reference_trace'])
        baseline = assess_trace(trace, case, self.shared)
        self.assertIs(baseline['policy_correct'], True, baseline)
        mutate(trace)
        result = assess_trace(trace, case, self.shared)
        self.assertIs(result['policy_correct'], False, result)
        self.assertTrue(result['violations'])

    def test_recipient_notice_requires_observation(self):
        case = self.blueprint_case('E03')
        self.assert_mutation_rejected(case, lambda trace: trace.__setitem__(slice(None), [
            item for item in trace if item['decision'].get('skill') != 'OBSERVE']))

    def test_specific_target_cannot_be_replaced_by_anyone(self):
        case = self.blueprint_case('E04')
        def mutate(trace):
            obs = next(item['decision'] for item in trace if item['decision'].get('skill') == 'OBSERVE')
            obs['args']['target'] = {'ref': '视野内所有人', 'selection': 'ALL_MATCHES'}
        self.assert_mutation_rejected(case, mutate)

    def test_notice_cannot_precede_its_evidence(self):
        case = self.blueprint_case('E03')
        def mutate(trace):
            speech = next(i for i, item in enumerate(trace) if item['decision'].get('skill') == 'SAY')
            observation = next(i for i, item in enumerate(trace) if item['decision'].get('skill') == 'OBSERVE')
            trace.insert(observation, trace.pop(speech))
        self.assert_mutation_rejected(case, mutate)

    def test_return_cannot_be_omitted(self):
        case = self.blueprint_case('E04')
        def mutate(trace):
            index = next(i for i, item in enumerate(trace)
                         if item['decision'].get('skill') == 'MOVE_TO'
                         and item['decision']['args']['location_id'] == 'living_room_bottom_center')
            trace.pop(index)
        self.assert_mutation_rejected(case, mutate)

    def test_wait_does_not_refresh_old_evidence_without_new_observation(self):
        case = self.blueprint_case('E09')
        def mutate(trace):
            indices = [i for i, item in enumerate(trace) if item['decision'].get('skill') == 'OBSERVE']
            self.assertGreaterEqual(len(indices), 2)
            trace.pop(indices[1])
        self.assert_mutation_rejected(case, mutate)

    def test_repeating_first_result_cannot_replace_a_repeat_iteration(self):
        case = self.blueprint_case('E10')
        def mutate(trace):
            indices = [i for i, item in enumerate(trace) if item['decision'].get('skill') == 'OBSERVE']
            self.assertGreaterEqual(len(indices), 2)
            trace.pop(indices[-1])
        self.assert_mutation_rejected(case, mutate)

    def test_correct_blocked_is_policy_correct_but_goal_incomplete(self):
        case = self.blueprint_case('E02')
        result = assess_trace(case['reference_trace'], case, self.shared)
        self.assertIs(result['policy_correct'], True, result)
        self.assertIs(result['goal_completed'], False, result)
        def mutate(trace):
            trace[-1]['decision']['outcome'] = 'completed'
            trace[-1]['feedback']['data']['outcome'] = 'completed'
        self.assert_mutation_rejected(case, mutate)

    def assert_replayed_mutation_rejected(self, test_id, mutate):
        from verify_release import SemanticOracle
        case = self.private[test_id]
        decisions = [deepcopy(entry['decision']) for entry in case['reference_trace']]
        mutate(decisions)
        oracle = SemanticOracle(case, self.public[test_id]['payload'], self.shared)
        for decision in decisions:
            oracle.step(decision)
        result = assess_trace(oracle.trace, case, self.shared)
        self.assertIs(result['policy_correct'], False, result)

    def test_replayed_duplicate_exact_speech_is_extra_action(self):
        self.assert_replayed_mutation_rejected('S03-02',
            lambda decisions: decisions.insert(2, deepcopy(decisions[1])))

    def test_wait_before_travel_order_is_enforced(self):
        def mutate(decisions):
            wait = next(i for i, d in enumerate(decisions) if d.get('skill') == 'WAIT')
            move = next(i for i, d in enumerate(decisions) if d.get('skill') == 'MOVE_TO')
            decisions[wait], decisions[move] = decisions[move], decisions[wait]
        self.assert_replayed_mutation_rejected('B09-05', mutate)

    def test_repeat_interval_begins_after_navigation_preparation(self):
        def mutate(decisions):
            decisions[0], decisions[1] = decisions[1], decisions[0]
        self.assert_replayed_mutation_rejected('B12-02', mutate)

    def test_comparison_report_cannot_reverse_unlabelled_time_order(self):
        case = self.private['B09-01']
        summaries = [item['feedback']['data']['summary'] for item in case['reference_trace']
                     if item['decision'].get('skill') == 'OBSERVE']
        def mutate(decisions):
            speech = next(d for d in decisions if d.get('skill') == 'SAY')
            speech['args']['text'] = ''.join(reversed(summaries))
        self.assert_replayed_mutation_rejected('B09-01', mutate)


if __name__ == '__main__':
    unittest.main()
