"""Independent legacy task semantics and pre-delivery evidence regressions."""
from copy import deepcopy
from pathlib import Path
import json
import sys
import unittest

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'运行代码与说明'))
from build_reference_plans import make_plan
from build_single_task_suite import replay
from legacy_task_evaluation import assess_trace
from protocol import execute_tree
from verify_release import SemanticOracle


class LegacyTaskEvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shared=json.loads((ROOT/'提示词与接口配置/shared_context.json').read_text())
        baseline=json.loads((ROOT/'数据集及参考计划/legacy_baseline_v5.json').read_text())
        cls.public={c['test_id']:c for c in baseline['public_cases']}
        cls.cases={};cls.traces={}
        for source in baseline['private_cases']:
            if int(source['test_id'].split('_')[-1])>48:continue
            case=deepcopy(source)
            # Scoring must not depend on either fixture answers or its reference.
            case.pop('expected',None);case.pop('reference_trace',None)
            payload=cls.public[case['test_id']]['payload']
            case['initial_robot_state']=deepcopy(payload['Robot_State'])
            cls.cases[case['test_id']]=case
            oracle=SemanticOracle(case,payload,cls.shared)
            cls.traces[case['test_id']]=replay(execute_tree(make_plan(case['task_id']),payload['Robot_State'],cls.shared),oracle)

    def changed_trace(self,cid,decisions):
        oracle=SemanticOracle(self.cases[cid],self.public[cid]['payload'],self.shared)
        return [{'decision':d,'feedback':oracle.step(d)} for d in decisions]

    def test_all_48_public_goals_pass_without_old_expected_or_reference(self):
        self.assertEqual(len(self.cases),48)
        for cid,case in self.cases.items():
            with self.subTest(case=cid):
                evaluation=assess_trace(self.traces[cid],case,self.shared)
                self.assertTrue(evaluation['policy_correct'],evaluation)
                self.assertTrue(evaluation['goal_completed'],evaluation)
                self.assertTrue(evaluation['assertion_evidence'])

    def test_notice_before_observing_recipient_is_rejected(self):
        cid='episode_001';decisions=[deepcopy(x['decision']) for x in self.traces[cid]]
        o=next(i for i,x in enumerate(decisions) if x.get('skill')=='OBSERVE')
        s=next(i for i,x in enumerate(decisions) if x.get('skill')=='SAY')
        decisions[o],decisions[s]=decisions[s],decisions[o]
        result=assess_trace(self.changed_trace(cid,decisions),self.cases[cid],self.shared)
        self.assertFalse(result['policy_correct'],result)
        self.assertIn('happens_before',result['violations'])

    def test_arrival_claim_before_follow_completion_is_rejected(self):
        cid='episode_015';decisions=[deepcopy(x['decision']) for x in self.traces[cid]]
        s=next(i for i,x in enumerate(decisions) if x.get('skill')=='SAY')
        decisions.insert(0,decisions.pop(s))
        result=assess_trace(self.changed_trace(cid,decisions),self.cases[cid],self.shared)
        self.assertFalse(result['policy_correct'],result)
        self.assertIn('happens_before',result['violations'])

    def test_cancellation_notice_before_reading_card_is_rejected(self):
        cid='episode_024';decisions=[deepcopy(x['decision']) for x in self.traces[cid]]
        s=next(i for i,x in enumerate(decisions) if x.get('skill')=='SAY')
        decisions.insert(0,decisions.pop(s))
        result=assess_trace(self.changed_trace(cid,decisions),self.cases[cid],self.shared)
        self.assertFalse(result['policy_correct'],result)
        self.assertIn('happens_before',result['violations'])

    def test_independent_queries_may_be_reordered(self):
        cid='episode_010';decisions=[deepcopy(x['decision']) for x in self.traces[cid]]
        a,b=[i for i,x in enumerate(decisions) if x.get('skill')=='OBSERVE']
        decisions[a],decisions[b]=decisions[b],decisions[a]
        result=assess_trace(self.changed_trace(cid,decisions),self.cases[cid],self.shared)
        self.assertTrue(result['policy_correct'],result)

    def test_priority_short_circuit_does_not_require_irrelevant_count(self):
        cid='episode_031';decisions=[deepcopy(x['decision']) for x in self.traces[cid]]
        decisions=[x for x in decisions if not (x.get('skill')=='OBSERVE' and x['args']['query_type']=='PEOPLE_COUNT')]
        result=assess_trace(self.changed_trace(cid,decisions),self.cases[cid],self.shared)
        self.assertTrue(result['policy_correct'],result)


if __name__=='__main__':
    unittest.main()
