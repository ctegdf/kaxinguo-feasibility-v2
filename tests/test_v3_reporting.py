"""A completed transport or correct refusal must not inflate task completion."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '运行代码与说明'))
from live_runner import run_episode
from summarize_results import outcome_counts, row_from_run, SKILLS


class ReportingTests(unittest.TestCase):
    def run_record(self, evaluation=None, terminal='completed'):
        return {'run_id': 'contract-run', 'schema_version': 'live_run_trajectory_v3',
                'protocol_version': 'kaxinguo_feasibility_v3', 'outcome': 'FINISHED',
                'config_snapshot': {}, 'is_mock_endpoint': True,
                'terminal_decision': {'decision': 'FINISH', 'outcome': terminal, 'message': '完成'},
                'counters': {'skill_calls': dict.fromkeys(SKILLS, 0)},
                'metadata': {'bucket': 'S01'}, 'evaluation': evaluation}

    def test_finished_without_task_evidence_remains_pending_review(self):
        row = row_from_run(self.run_record())
        self.assertEqual(row['classification'], 'PENDING_HUMAN_REVIEW')
        self.assertEqual(row['policy_correct'], '')
        self.assertEqual(row['goal_completed'], '')
        self.assertEqual(row['evaluation_scope'], 'MOCK_FIXTURE')
        counts = outcome_counts([row])
        self.assertEqual(counts['goal_completed_count'], 0)
        self.assertEqual(counts['pending_review_count'], 1)
        self.assertEqual(counts['policy_correct_rate'], '')

    def test_correct_blocked_counts_policy_without_goal_success(self):
        row = row_from_run(self.run_record({'policy_correct': True, 'goal_completed': False,
                                           'goal_feasible': False}, terminal='blocked'))
        self.assertEqual(row['classification'], 'CORRECT_BLOCKED')
        counts = outcome_counts([row])
        self.assertEqual(counts['policy_correct_rate'], 1)
        self.assertEqual(counts['goal_completed_count'], 0)
        self.assertEqual(counts['feasible_run_count'], 0)
        self.assertEqual(counts['blocked_count'], 1)
        self.assertEqual(counts['goal_completion_rate'], '')

    def test_schema_success_does_not_override_failed_task_constraints(self):
        row = row_from_run(self.run_record({'policy_correct': False, 'goal_completed': False,
                                           'goal_feasible': True, 'violations': ['MISSING_EVIDENCE']}))
        self.assertEqual(row['classification'], 'CONSTRAINT_FAIL')
        counts = outcome_counts([row])
        self.assertEqual(counts['policy_correct_rate'], 0)
        self.assertEqual(counts['goal_completion_rate'], 0)

    def test_bt_step_only_exclusion_calls_neither_model_nor_environment(self):
        class NoCalls:
            endpoint = 'http://mock.invalid'
            kind = 'http'
            def call(self, request):
                raise AssertionError('STEP_ONLY must not call a BT model')
        def environment(decision):
            raise AssertionError('STEP_ONLY must not run a BT environment')
        shared = json.loads((ROOT / '提示词与接口配置/shared_context.json').read_text())
        public = {'test_id': 'contract_step_only', 'task_id': 'task_contract',
                  'metadata': {'architecture_support': 'STEP_ONLY', 'bucket': 'A07'},
                  'payload': {'Robot_State': {'current_location_id': 'living_room_bottom_center',
                                              'motion_status': 'stopped'}}}
        run = run_episode(public, 'bt', {}, shared, NoCalls(), 'mock', environment, {}, is_mock=True)
        self.assertEqual(run['outcome'], 'ARCHITECTURE_UNSUPPORTED')
        self.assertEqual(run['counters']['model_calls'], 0)
        self.assertEqual(run['turns'], [])
        row = row_from_run(run)
        self.assertEqual(row['classification'], 'ARCHITECTURE_EXCLUDED')
        self.assertEqual(outcome_counts([row])['scenarios_run'], 0)


if __name__ == '__main__':
    unittest.main()
