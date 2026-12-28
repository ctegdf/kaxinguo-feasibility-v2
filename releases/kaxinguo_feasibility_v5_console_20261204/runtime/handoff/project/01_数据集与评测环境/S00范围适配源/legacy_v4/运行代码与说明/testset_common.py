"""Authoring helpers for the revision-2 catalog; never sent to a planner."""
from copy import deepcopy
import hashlib
import json
from single_task_cases import *

DATASET = 'home_branch_planning_dataset_v6'
QUOTAS = {'S01':8,'S02':12,'S03':8,'S04':8,'S05':8,'S06':8,'S07':6,'S08':12,'S09':10,
          'B01':8,'B02':12,'B03':8,'B04':8,'B05':6,'B06':8,'B07':6,'B08':4,'B09':6,'B10':6,'B11':4,'B12':4,
          'A01':6,'A02':6,'A03':8,'A04':8,'A05':8,'A06':6,'A07':8,'A08':8,'A09':10,'A10':12}


def reply(spec, *turns, location=LIVING, observations=(), reports=(), location_policy=None):
    result = {'reply_spec':deepcopy(spec), 'turns':list(turns), 'text':turns[-1],
            'release_after':{'robot_location_id':location, 'required_observations':list(observations),
                             'required_reports':list(reports)}}
    if location_policy is not None:
        if location_policy != 'INTERACTION_WINDOW':
            raise ValueError('UNKNOWN_REPLY_LOCATION_POLICY')
        result['release_after']['location_policy'] = location_policy
    return result


def make_case(case_id, family, instruction, program, expected, scenes=None, *, start=LIVING,
              replies=(), follow_events=None, motion_results=None, time_slices=None, rules=(),
              entities=None, support='BOTH', support_reason=None, blueprints=(), contrast=None,
              changed_factor='authored_task', initial_events=(), constraints=(), hidden_updates=None,
              coverage_tags=(), branch_info=None, group=None):
    """Keep public-goal construction independent of hidden outcomes and expectations."""
    group = group or case_id[0]
    bucket = case_id.split('-')[0] if not case_id.startswith('X-') else 'FIXED_EXTENSION'
    public = {'instruction':instruction, 'start':start, 'program':deepcopy(program),
              'constraints':list(constraints),
              'entities':deepcopy(entities or {'locations':[], 'return_location_id':None, 'follow_target_ref':None})}
    identity = {k:v for k,v in public.items() if k != 'program'}
    identity['initial_events'] = initial_events
    task_id = 'task_catalog_' + hashlib.sha256(json.dumps(identity,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:12]
    hidden = {'data_visibility':'EVALUATOR_ONLY', 'scene_source':'AUTHOR_DEFINED_SYNTHETIC_FACTS_NOT_MAP_INFERENCE',
              'scenes_by_view':deepcopy(scenes or {}), 'user_reply_script':deepcopy(list(replies)),
              'time_slices':deepcopy(time_slices or [])}
    if follow_events is not None: hidden['follow_events']=deepcopy(follow_events)
    if motion_results is not None: hidden['relative_motion_results']=deepcopy(motion_results)
    hidden.update(deepcopy(hidden_updates or {}))
    expected = deepcopy(expected)
    expected['goal_feasible_in_scenario'] = expected.get('goal_feasible', expected['terminal_outcome']=='completed')
    return {'test_id':case_id, 'task_id':task_id, 'public':public, 'hidden_environment':hidden,
            'expected':expected, 'initial_events':deepcopy(list(initial_events)),
            'metadata':{'case_id':case_id, 'source_case_id':case_id, 'primary_group':group, 'bucket':bucket,
                        'legacy_regression':False, 'is_extension':case_id.startswith('X-'),
                        'extension_kind':'fixed' if case_id.startswith('X-') else None,
                        'family_id':family, 'contrast_group_id':contrast or family, 'changed_factor':changed_factor,
                        'rule_ids':list(rules), 'coverage_tags':list(coverage_tags),
                        'architecture_support':support, 'architecture_support_reason':support_reason,
                        'split':'development', 'blueprint_ids':list(blueprints), 'test_design_revision':2},
            'branch_info':deepcopy(branch_info)}


def labelled_report(*items):
    """items are (public source/time label, observation key); facts remain runtime refs."""
    parts=[]
    for label,key in items:
        parts.extend([label+'：',slot(key,'summary')])
    return say({'concat':parts})
