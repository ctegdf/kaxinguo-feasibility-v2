"""Independent revision-2 invariants, parser boundaries and actual sample time."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'运行代码与说明'))
from protocol import normalize_reply, accumulate_reply
from verify_release import SemanticOracle
from single_task_evaluation import assess_trace
from observation_fixtures import REFERENCE_ALIASES


class CatalogIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shared=json.loads((ROOT/'提示词与接口配置/shared_context.json').read_text())
        cls.public={c['test_id']:c for c in json.loads((ROOT/'数据集及参考计划/test_inputs.json').read_text())['cases']}
        cls.private={c['test_id']:c for c in json.loads((ROOT/'数据集及参考计划/validation_data.json').read_text())['cases']}

    def test_legacy_ids_instructions_worlds_and_replies_unchanged(self):
        baseline=json.loads((ROOT/'数据集及参考计划/legacy_baseline_v5.json').read_text())
        for old in baseline['public_cases']:
            self.assertEqual(old['payload'],self.public[old['test_id']]['payload'])
        for old in baseline['private_cases']:
            self.assertEqual(old['hidden_environment'],self.private[old['test_id']]['hidden_environment'])
        regression=[c for c in self.public.values() if c['metadata']['legacy_regression']]
        self.assertEqual(len(regression),48)
        self.assertEqual(len({c['task_id'] for c in regression}),10)

    def test_public_rules_and_parser_aliases_are_published(self):
        for n in range(1,35):self.assertIn(f'D{n:02d}',self.shared['Default_Policies'])
        self.assertEqual(self.shared['Observation_Target_Binding']['reference_aliases'],REFERENCE_ALIASES)

    def test_quantity_phrases_keep_negative_and_fractional_count_invalid(self):
        cases=[('一点五分钟','DURATION_SECONDS',90),('每隔一分钟','DURATION_SECONDS',60),('前进半米','DISTANCE_M',.5)]
        for text,quantity,value in cases:self.assertEqual(normalize_reply(text,{'kind':'NUMBER','quantity':quantity},self.shared),value)
        self.assertIsNone(accumulate_reply(['负一米'],{'kind':'NUMBER','quantity':'DISTANCE_M'},self.shared))
        self.assertIsNone(accumulate_reply(['2.5次'],{'kind':'NUMBER','quantity':'REPEAT_COUNT'},self.shared))

    def test_follow_duration_reply_does_not_replace_known_target(self):
        spec={'kind':'FOLLOW_PARAMS','requested_fields':['stop_condition'],'known_values':{'target_ref':'当前发出指令的用户'}}
        self.assertEqual(accumulate_reply(['跟一分钟'],spec,self.shared),{'stop_condition':{'kind':'DURATION','duration_seconds':60}})

    def test_navigation_time_is_not_counted_as_wait(self):
        trace=self.private['B09-05']['reference_trace']
        move=next(x for x in trace if x['decision'].get('skill')=='MOVE_TO')
        wait=next(x for x in trace if x['decision'].get('skill')=='WAIT')
        observe=next(x for x in trace if x['decision'].get('skill')=='OBSERVE')
        self.assertEqual(move['timing']['completed_at_seconds'],10)
        self.assertEqual(wait['timing']['started_at_seconds'],10)
        self.assertEqual(observe['timing']['sampled_at_seconds'],70)

    def test_actual_wait_duration_selects_actual_stage(self):
        trace=self.private['B09-06']['reference_trace']
        self.assertEqual(trace[0]['feedback']['data']['elapsed_seconds'],61)
        obs=next(x for x in trace if x['decision'].get('skill')=='OBSERVE')
        self.assertEqual(obs['timing']['sampled_at_seconds'],61)
        self.assertEqual(obs['feedback']['data']['value'],2)

    def test_observation_samples_at_start_and_next_interval_follows_delivery(self):
        trace=self.private['B10-04']['reference_trace']
        obs=[x for x in trace if x['decision'].get('skill')=='OBSERVE']
        self.assertEqual([x['timing']['sampled_at_seconds'] for x in obs],[60,130])
        self.assertEqual([x['timing']['completed_at_seconds'] for x in obs],[65,135])
        self.assertEqual([x['feedback']['data']['value'] for x in obs],[1,2])
        # A change during observation must not retroactively alter its start sample.
        case=deepcopy(self.private['B10-04']); stage=deepcopy(case['hidden_environment']['time_slices'][1]);stage['at_seconds']=62
        case['hidden_environment']['time_slices'].append(stage)
        oracle=SemanticOracle(case,self.public['B10-04']['payload'],self.shared)
        for item in trace:
            result=oracle.step(item['decision'])
            if item['decision'].get('skill')=='OBSERVE':
                self.assertEqual(result['data']['value'],1);break

    def test_legacy_scorer_independent_of_reference_and_expected(self):
        from legacy_task_evaluation import assess_trace as legacy
        baseline=json.loads((ROOT/'数据集及参考计划/legacy_baseline_v5.json').read_text())
        for c in baseline['private_cases'][:48]:
            trace=self.private[c['test_id']]['reference_trace'];clean=deepcopy(c)
            clean.pop('reference_trace');clean.pop('expected');clean['initial_robot_state']=self.public[c['test_id']]['payload']['Robot_State']
            self.assertTrue(legacy(trace,clean,self.shared)['policy_correct'],c['test_id'])

    def replay(self,cid,decisions):
        oracle=SemanticOracle(self.private[cid],self.public[cid]['payload'],self.shared)
        for d in decisions:oracle.step(d)
        return assess_trace(oracle.trace,self.private[cid],self.shared)

    def test_equivalent_target_reference_has_same_world_and_task(self):
        trace=deepcopy(self.private['S05-05']['reference_trace'])
        for x in trace:
            if x['decision'].get('skill')=='OBSERVE':x['decision']['args']['target']['ref']='穿红衣服的孩子'
        self.assertTrue(self.replay('S05-05',[x['decision'] for x in trace])['policy_correct'])

    def test_multi_fact_delivery_can_be_split_without_author_labels(self):
        case=self.private['B03-01'];decisions=[]
        summaries=[x['feedback']['data']['summary'] for x in case['reference_trace'] if x['decision'].get('skill')=='OBSERVE']
        for item in case['reference_trace']:
            if item['decision'].get('skill')=='SAY':
                decisions += [{'decision':'CALL','skill':'SAY','args':{'text':s}} for s in summaries]
            else:decisions.append(deepcopy(item['decision']))
        self.assertTrue(self.replay('B03-01',decisions)['policy_correct'])

    def test_extra_round_trip_between_allowed_places_is_counted(self):
        decisions=[deepcopy(x['decision']) for x in self.private['S01-01']['reference_trace']]
        decisions[1:1]=[{'decision':'CALL','skill':'MOVE_TO','args':{'location_id':loc}}
                         for loc in ['living_room_bottom_center','study_top_right']]
        result=self.replay('S01-01',decisions)
        self.assertIs(result['policy_correct'],False)
        self.assertGreater(result['metrics']['extra_action_count'],0)

    def test_initial_notification_cannot_be_moved_after_follow(self):
        decisions=[deepcopy(x['decision']) for x in self.private['B12-04']['reference_trace']]
        prefix=decisions[:2];decisions=decisions[2:]
        index=next(i for i,d in enumerate(decisions) if d.get('skill')=='FOLLOW')+1
        decisions[index:index]=prefix
        self.assertIs(self.replay('B12-04',decisions)['policy_correct'],False)

    def test_conditional_and_follow_speech_require_prior_completion(self):
        for cid,position in [('B02-02',1),('B07-01',0)]:
            decisions=[deepcopy(x['decision']) for x in self.private[cid]['reference_trace']]
            index=next(i for i,d in enumerate(decisions) if d.get('skill')=='SAY')
            decisions.insert(position,decisions.pop(index))
            self.assertIs(self.replay(cid,decisions)['policy_correct'],False,cid)

    def test_follow_arrival_world_does_not_adapt_to_wrong_destination(self):
        from protocol import PendingEvent
        cid='S08-01';oracle=SemanticOracle(self.private[cid],self.public[cid]['payload'],self.shared)
        decision=deepcopy(self.private[cid]['reference_trace'][0]['decision'])
        decision['args']['stop_condition']['location_id']='kitchen_left_upper'
        with self.assertRaises(PendingEvent):oracle.step(decision)


if __name__=='__main__':unittest.main()
