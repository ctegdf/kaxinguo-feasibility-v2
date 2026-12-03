"""Three explicit single-threshold worlds for a genuine inclusive/exclusive pair."""
from testset_common import (LIVING, STUDY, SV, make_case, move, observe, branch, slot,
                           say, end, obs_args, observation_args, facts, fact,
                           expectations, oreq)


def specifications():
    count=obs_args(SV);cup=observation_args(SV,'cup_visible');sign=observation_args(SV,'quiet_sign_visible')
    text='去书房查看，如果至少两个人，就说“可以开始了”；否则回客厅，不用播报。'
    condition={'op':'NOT','condition':{'op':'LT','left':slot('n'),'right':2}}
    program=[move(STUDY),observe('n',count),branch(condition,[say('可以开始了'),end()],[move(LIVING),end()])]
    result=[]
    for index,n in enumerate((1,2,3),1):
        positive=n>=2
        case=make_case(f'X-TH{index:02d}','single_inclusive_threshold',text,program,
            expectations([oreq(count)],location=STUDY if positive else LIVING,
                exact=['可以开始了'] if positive else [],forbidden=['ASK','WAIT']+([] if positive else ['SAY']),
                unordered_actions=True,allowed_extra_observations=True,
                branch_rule={'kind':'GE','count_query':count,'cup_query':cup,'sign_query':sign,
                             'threshold':2,'expected_branch':positive,'expected_leaf':'notify' if positive else 'return'},
                speech_locations=[{'text':'可以开始了','location_id':STUDY}] if positive else []),
            facts(fact(count,n),fact(cup,False),fact(sign,False)),
            entities={'locations':[],'return_location_id':LIVING,'follow_target_ref':None},
            rules=['D13','D24','D33'],contrast='boolean_threshold_and_or',group='B',
            changed_factor='inclusive_threshold_or_boundary_people_count',
            branch_info={'conditions':[{'id':'count','description':'人数>=2','required_evidence':[count]}],
                         'leaves':[{'id':'notify','condition':'people_count >= 2','reachable':True},
                                   {'id':'return','condition':'people_count < 2','reachable':True}],
                         'actual_leaf':'notify' if positive else 'return','condition_values':{'count':positive}})
        case['metadata'].update(bucket='BRANCH_EXTENSION',extension_kind='branch_completion')
        case['extension_reason']='Single-condition inclusive threshold, with the exact B02-GT world; no extra cup condition.'
        result.append(case)
    return result
