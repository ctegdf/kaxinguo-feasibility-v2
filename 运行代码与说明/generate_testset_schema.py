"""Generate the evaluator-only catalog case schema (not an executor DSL)."""
from pathlib import Path
import json

ROOT=Path(__file__).resolve().parent.parent


def schema():
    metadata={'type':'object','required':['case_id','source_case_id','primary_group','bucket','legacy_regression',
        'is_extension','extension_kind','family_id','contrast_group_id','changed_factor','rule_ids','coverage_tags',
        'architecture_support','architecture_support_reason','split','composition_signature'],
        'properties':{
            'case_id':{'type':'string','minLength':1},'source_case_id':{'type':'string','minLength':1},
            'primary_group':{'enum':['S','B','A']},'legacy_regression':{'type':'boolean'},'is_extension':{'type':'boolean'},
            'extension_kind':{'enum':[None,'fixed','prior','branch_completion']},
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
            'hidden_environment':{'type':'object','required':['scenes_by_view','user_reply_script'],
                'properties':{'scenes_by_view':{'type':'object'},'user_reply_script':{'type':'array'},'time_slices':{'type':'array'}}},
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
