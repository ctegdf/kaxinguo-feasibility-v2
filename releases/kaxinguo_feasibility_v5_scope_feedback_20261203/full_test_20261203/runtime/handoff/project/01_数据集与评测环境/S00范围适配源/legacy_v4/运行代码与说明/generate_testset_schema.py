"""Generate the evaluator-only catalog case schema (not an executor DSL)."""
from pathlib import Path
from copy import deepcopy
import json
from generate_schemas import definitions

ROOT=Path(__file__).resolve().parent.parent


def hidden_schema(shared):
    """The runtime's explicit world contract, including script bindings.

    Retain legacy source fields for provenance; semantic preflight verifies
    cross-references, complete views and source-claim consistency separately.
    """
    text={'type':'string','minLength':1}
    locations=[p['location_id'] for p in shared['Semantic_Map']['locations']]
    location={'enum':locations}
    state_location={'enum':locations+['UNLOCALIZED']}
    person_attributes={'type':'object','required':['age_group','clothing_color','identity','activity','appearance'],
        'properties':{key:{'type':'string'} for key in ['age_group','clothing_color','identity','activity','appearance']}}
    entity={'type':'object','required':['entity_id','kind','category','region_id','aliases','attributes','description_refs'],
        'properties':{'entity_id':text,'kind':{'enum':['PERSON','OBJECT']},'category':text,'region_id':text,
            'aliases':{'type':'array','minItems':1,'uniqueItems':True,'items':text},'attributes':{'type':'object'},
            'description_refs':{'type':'object','additionalProperties':{'type':'string'}}},
        'allOf':[{'if':{'properties':{'kind':{'const':'PERSON'}}},'then':{'properties':{'attributes':person_attributes}}},
                 {'if':{'properties':{'kind':{'const':'OBJECT'}}},'then':{'properties':{'attributes':{
                     'type':'object','required':['text'],'properties':{'text':{'type':'string'}}}}}}]}
    scene={'type':'object','required':['complete_world','location_id','regions','entities','category_region_ids','visible_region_ids'],
        'properties':{'complete_world':{'const':True},'location_id':location,
            'regions':{'type':'array','minItems':1,'items':{'type':'object','required':['region_id','role'],
                'properties':{'region_id':text,'role':text}}},
            'entities':{'type':'array','items':entity},
            'person_attribute_rules':{'type':'array','items':{'type':'object',
                'required':['target_ref','attributes','basis'], 'additionalProperties':False,
                'properties':{'target_ref':text,'basis':text,
                    'attributes':{'type':'object','required':['gender'],'additionalProperties':False,
                        'properties':{'gender':{'enum':['FEMALE','MALE']}}}}}},
            'category_region_ids':{'type':'array','items':text,'uniqueItems':True},
            'visible_region_ids':{'type':'array','minItems':1,'items':text,'uniqueItems':True}}}
    scenes={'type':'object','propertyNames':{'enum':list(shared['Observation_Capabilities'])},
            'additionalProperties':scene}
    binding={'type':'object','required':['start_location_id','args'],
        'properties':{'start_location_id':state_location,'args':{'type':'object'},
                      'rotation_degrees_since_start':{'type':'number'}}}
    scripts={'type':'array','items':{'type':'object','required':['request_binding','end_location_id'],
        'properties':{'request_binding':binding,'end_location_id':state_location,
            'reach_location_id':location, 'reach_after_seconds':{'type':'number','minimum':0},
            'user_stop_after_seconds':{'type':'number','minimum':0}, 'user_stop_text':text}}}
    translation_scripts=deepcopy(scripts)
    translation_scripts['items']['properties']['request_binding']['required'].append('rotation_degrees_since_start')
    track={'type':'object','required':['waypoints','user_stop_after_seconds','user_stop_text'],
        'properties':{'target_ref':text,'aliases':{'type':'array','items':text},
            'start_location_id':state_location,
            'waypoints':{'type':'array','minItems':1,'items':{'type':'object','required':['at_seconds','location_id'],
                'properties':{'at_seconds':{'type':'number','minimum':0},'location_id':state_location}}},
            'user_stop_after_seconds':{'type':'number','minimum':0},'user_stop_text':text}}
    observation_prerequisite={'type':'object','required':['location_id'],'additionalProperties':False,
        'properties':{'location_id':location,'field':text,
                      'semantic_args':deepcopy(definitions(shared)['observe_args']),
                      'allow_same_utterance':{'type':'boolean'}},
        'oneOf':[{'required':['field'],'not':{'required':['semantic_args']}},
                 {'required':['semantic_args'],'not':{'required':['field']}}]}
    return {'type':'object','required':['scenes_by_view','user_reply_script','scene_world_version',
            'temporal_policy','wait_rule','action_world','ambiguity_reply_rule'],
        'properties':{
            'scene_world_version':{'const':'audit2_entities_v1'},
            'scenes_by_view':{**scenes,'required':list(shared['Observation_Capabilities'])},
            'user_reply_script':{'type':'array','items':{'type':'object','required':['reply_spec','release_after'],
                'properties':{'reply_spec':deepcopy(definitions(shared)['reply_spec']),
                    'scope_choice_policy':{'type':'object','required':['kind','basis'],
                        'additionalProperties':False,
                        'properties':{'kind':{'const':'PUBLIC_CAPABILITY_SUBSETS'},'basis':text}},
                    'turns':{'type':'array','minItems':1,'items':text},'text':text,
                    'release_after':{'type':'object','required':['robot_location_id','required_observations'],
                        'properties':{'robot_location_id':state_location,'required_observations':{'type':'array','items':observation_prerequisite},
                            'required_reports':{'type':'array','items':deepcopy(observation_prerequisite)},
                            'location_policy':{'enum':['EXACT_LOCATION','INTERACTION_WINDOW']}}}},
                'anyOf':[{'required':['turns']},{'required':['text']}]}},
            'time_slices':{'type':'array','items':{'type':'object','required':['at_seconds','scenes_by_view'],
                'properties':{'at_seconds':{'type':'number','minimum':0},'scenes_by_view':scenes}}},
            'temporal_policy':{'type':'object','required':['mode','sampling'],
                'properties':{'mode':{'const':'HOLD_LAST_STATE'},'sampling':{'const':'AT_OBSERVE_START'}}},
            'wait_rule':{'type':'object','required':['kind','overhead_seconds'],
                'properties':{'kind':{'const':'REQUEST_PLUS_OVERHEAD'},'overhead_seconds':{'type':'number','minimum':0}}},
            'ambiguity_reply_rule':{'type':'object','required':['kind','order','reply'],
                'properties':{'kind':{'const':'FIRST_MATCHING_ENTITY'},'order':{'const':'ENTITY_ID'},
                              'reply':{'const':'UNIQUE_ALIAS_ONLY'}}},
            'follow_events':scripts, 'relative_motion_results':translation_scripts,
            'action_world':{'type':'object','required':['version','follow_tracks','default_follow_track','translation_rule'],
                'properties':{'version':{'const':'audit2_actions_v1'},'follow_tracks':{'type':'array','items':{
                        **track,'required':[*track['required'],'target_ref','aliases','start_location_id']}},
                    'default_follow_track':track,
                    'translation_rule':{'type':'object','required':['kind'],
                        'properties':{'kind':{'const':'CALIBRATED_OR_UNLOCALIZED'}}}}}}}


def schema():
    shared=json.loads((ROOT/'提示词与接口配置/shared_context.json').read_text())
    metadata={'type':'object','required':['case_id','source_case_id','primary_group','bucket','legacy_regression',
        'is_extension','extension_kind','family_id','contrast_group_id','changed_factor','rule_ids','coverage_tags',
        'architecture_support','architecture_support_reason','split','composition_signature'],
        'properties':{
            'case_id':{'type':'string','minLength':1},'source_case_id':{'type':'string','minLength':1},
            'primary_group':{'enum':['S','B','A']},'legacy_regression':{'type':'boolean'},'is_extension':{'type':'boolean'},
            'extension_kind':{'enum':[None,'fixed','prior','branch_completion','observe_semantic']},
            'architecture_support':{'enum':['BOTH','STEP_ONLY']},
            'architecture_support_reason':{'type':['string','null']},
            'split':{'enum':['development','heldout','regression','prior_regression']},
            'rule_ids':{'type':'array','items':{'type':'string'},'uniqueItems':True},
            'coverage_tags':{'type':'array','items':{'type':'string'}},
            'composition_signature':{'type':'string'}},
        'allOf':[{'if':{'properties':{'architecture_support':{'const':'STEP_ONLY'}}},
                  'then':{'properties':{'architecture_support_reason':{'type':'string','minLength':1}}}}]}
    expected={'type':'object','required':['terminal_outcome','goal_feasible_in_scenario','must_finish'],
        'properties':{'terminal_outcome':{'enum':['completed','blocked']},'goal_feasible_in_scenario':{'type':'boolean'},
                      'required_actions':{'type':'array'},'required_report_facts':{'type':'array'},
                      'terminal_location_id':{'type':['string','null']}}}
    return {'$schema':'https://json-schema.org/draft/2020-12/schema',
        'title':'Single-task catalog evaluator fixture, design revision 2',
        'type':'object','required':['test_id','task_id','metadata','initial_robot_state','hidden_environment','expected','reference_trace'],
        'properties':{'test_id':{'type':'string','minLength':1},'task_id':{'type':'string','minLength':1},'metadata':metadata,
            'initial_robot_state':{'type':'object','required':['current_location_id','motion_status']},
            'hidden_environment':hidden_schema(shared),
            'expected':expected,'reference_trace':{'type':'array','minItems':1,'items':{'type':'object',
                'required':['step','event_id','decision','feedback','timing'],
                'properties':{'step':{'type':'integer','minimum':1},'decision':{'type':'object'},'feedback':{'type':'object'},
                    'timing':{'type':'object','required':['started_at_seconds','completed_at_seconds'],
                        'properties':{'started_at_seconds':{'type':'number','minimum':0},'completed_at_seconds':{'type':'number','minimum':0}}}}}}}}


def main():
    path=ROOT/'数据集及参考计划/fixture.schema.json'
    path.write_text(json.dumps(schema(),ensure_ascii=False,indent=2)+'\n')
    print(path.relative_to(ROOT))


if __name__=='__main__':main()
