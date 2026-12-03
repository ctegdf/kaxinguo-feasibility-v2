"""Deterministic catalog audits, with explicit gaps rather than assumed coverage.

Authoring metadata describes intended obligations. Reference events demonstrate
which paths were exercised; the separate task evaluator establishes correctness.
Neither this module nor its split assignment changes a public planning input.
"""
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re

from protocol import evaluate
from single_task_programs import replace_slots
from testset_common import DATASET, QUOTAS


# These are grouping links, not assertions that the texts are interchangeable.
# A contrast can deliberately change meaning and must nevertheless stay together.
CONTRAST_LINKS = [
    ('S03-02','B01-02'), ('B01-06','A08-01'), ('B01-01','B01-02'),
    ('B03-07','B03-08'), ('B09-01','B09-02'), ('A10-11','A10-12'),
    ('A08-01','A08-02'), ('A08-03','A08-04'), ('A08-05','A08-06'),
    ('A08-07','A08-08'), ('A09-07','A09-08'), ('A09-07','X-NE01'),
    ('A09-08','X-NE02'), ('B01-07','X-NO01'), ('B06-05','X-RE01'),
    ('B11-03','X-TX01'), ('B11-03','X-TX02'), ('B02-12','X-PR01'),
    ('B02-12','X-PR02'), ('B06-01','B06-02'), ('B06-03','B06-04'),
    ('B02-01','B02-06'), ('B02-02','B02-07'), ('B02-05','B02-08'),
    ('B02-02','B02-10'), ('B02-03','B02-11'), ('A01-01','X-BR-E11'),
]

MINIMAL_PAIRS = [
    ('place_recipient','S03-02','B01-02','explicit_recipient'),
    ('recipient_presence','B01-01','B01-02','observed_people_count'),
    ('initial_location','S01-01','S01-02','initial_location'),
    ('kitchen_scope','S04-04','S04-05','requested_scope'),
    ('follow_first_trigger','S08-06','S08-07','first_normal_completion_event'),
    ('missing_blank_card','B03-07','B03-08','card_missing_or_blank'),
    ('follow_end_position','B07-01','B07-02','actual_follow_end_location'),
    ('follow_unlocalized','B07-02','B07-03','actual_follow_end_location'),
    ('wait_changed_unchanged','B09-01','B09-02','post_wait_people_count'),
    ('branch_capability','A10-11','A10-12','observed_people_count'),
    ('current_evidence','A08-01','A08-02','public_evidence_validity'),
    ('current_scope','A08-03','A08-04','public_current_location'),
    ('pronoun_binding','A08-05','A08-06','public_target_binding'),
    ('return_binding','A08-07','A08-08','public_return_binding'),
    ('negated_branch_empty','A09-07','A09-08','negated_condition'),
    ('negated_branch_present','X-NE01','X-NE02','negated_condition'),
    ('unconditional_cleanup','B06-01','B06-02','cleanup_success_dependency'),
    ('and_or_cup','B02-01','B02-06','boolean_operator'),
    ('and_or_count','B02-04','B02-07','boolean_operator'),
    ('at_least_greater','X-TH02','B02-10','inclusive_threshold'),
    ('bound_bedroom','A01-01','X-BR-E11','public_bedroom_binding'),
]


def _json(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))


def _hash(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _normalized_text(text):
    # Conservative equality normalization; numbers, negations and clause order stay.
    return re.sub(r'[\s。．.!！?？；;，,：“”"‘’\']','',text)


def _language_template(text):
    # Used only to keep close formulations in one split, never for scoring.
    value=_normalized_text(text)
    for source,target in [('查看一下','查看'),('看一下','查看'),('看看','查看'),
                          ('查一下','查看'),('数一下','数'),('请帮我',''),
                          ('跟随','跟着'),('告诉我结果','告诉我')]:
        value=value.replace(source,target)
    return value


class _Components:
    def __init__(self,ids):
        self.parents={key:key for key in ids}

    def root(self,key):
        while self.parents[key]!=key:
            self.parents[key]=self.parents[self.parents[key]]
            key=self.parents[key]
        return key

    def join(self,left,right):
        left,right=self.root(left),self.root(right)
        if left!=right:self.parents[max(left,right)]=min(left,right)

    def groups(self):
        result=defaultdict(list)
        for key in self.parents:result[self.root(key)].append(key)
        return [sorted(value) for _,value in sorted(result.items())]


def _components(specs):
    indexed={case['test_id']:case for case in specs}
    union=_Components(indexed);seen={};links=[]
    for case in specs:
        cid=case['test_id'];meta=case['metadata'];instruction=case['public']['instruction']
        keys=[('family',meta['family_id']),('contrast',meta['contrast_group_id']),
              ('public_goal',case['task_id']),('normalized_instruction',_normalized_text(instruction)),
              ('language_template',_language_template(instruction))]
        for kind,key in keys:
            token=(kind,key)
            if token in seen:
                union.join(cid,seen[token]);links.append({'left':seen[token],'right':cid,'relation':kind})
            else:seen[token]=cid
    for left,right in [*CONTRAST_LINKS,*[(a,b) for _,a,b,_ in MINIMAL_PAIRS]]:
        if left in indexed and right in indexed:
            union.join(left,right);links.append({'left':left,'right':right,'relation':'declared_cross_family_contrast'})
    return union.groups(),links


def _baseline_overlaps(specs,baseline=None):
    if baseline is None:
        source=Path(__file__).resolve().parent.parent/'数据集及参考计划/test_inputs.json'
        baseline=json.loads(source.read_text())['cases'] if source.exists() else []
    known=defaultdict(list)
    for case in baseline:
        if re.fullmatch(r'episode_\d{3}',case['test_id']):
            known[_language_template(case['payload']['Task']['instruction'])].append(case['test_id'])
    return [{'case_id':spec['test_id'],'baseline_case_ids':sorted(known[template]),
             'relation':'NORMALIZED_LANGUAGE_TEMPLATE',
             'baseline_scope':'ORIGINAL_REGRESSION_OR_PREVIOUS_EXTENSION'}
            for spec in specs if (template:=_language_template(spec['public']['instruction'])) in known]


def assign_splits(specs, baseline=None):
    """Mutate metadata.split using whole connected components, then return audit.

    The 60/40 target applies to the 240 newly authored core cases. Extensions
    inherit their component's split; old regression fixtures are not passed here.
    """
    groups,links=_components(specs);indexed={case['test_id']:case for case in specs}
    def weight(group):return sum(not indexed[cid]['metadata'].get('is_extension',False) for cid in group)
    overlaps=_baseline_overlaps(specs,baseline);overlap_ids={row['case_id'] for row in overlaps}
    forced_development={i for i,group in enumerate(groups) if set(group)&overlap_ids}
    forced=[i for i,group in enumerate(groups) if i not in forced_development
            and any(indexed[cid]['metadata']['bucket']=='B12' for cid in group)]
    total=sum(weight(group) for group in groups);target=round(total*.4)
    forced_count=sum(weight(groups[i]) for i in forced)
    # Stable subset-sum gives the closest achievable ratio without splitting a family.
    candidates=[i for i in range(len(groups)) if i not in forced and i not in forced_development]
    candidates.sort(key=lambda i:(_hash(groups[i]),groups[i]))
    solutions={0:()}
    for i in candidates:
        size=weight(groups[i])
        if size==0:continue
        for count,chosen in list(solutions.items()):
            solutions.setdefault(count+size,chosen+(i,))
    best=min(solutions,key=lambda count:(abs(forced_count+count-target),count))
    heldout=set(forced)|set(solutions[best]);rows=[]
    for i,group in enumerate(groups):
        split='heldout' if i in heldout else 'development'
        component='component_'+_hash(group)[:12]
        for cid in group:
            indexed[cid]['metadata'].update(split=split,split_component_id=component)
        rows.append({'component_id':component,'case_ids':group,'new_core_count':weight(group),
                     'split':split,'forced_composition_holdout':i in forced,
                     'baseline_overlap_forces_development':i in forced_development})
    return {'dataset_id':DATASET,'method':'CONNECTED_COMPONENTS_THEN_DETERMINISTIC_SUBSET_SUM',
            'target_new_core_development_fraction':.6,'new_core_count':total,
            'new_core_development_count':total-forced_count-best,
            'new_core_heldout_count':forced_count+best,
            'actual_new_core_development_fraction':(total-forced_count-best)/total if total else None,
            'components':rows,'grouping_links':links,'baseline_language_overlaps':overlaps,
            'heldout_scope':'Authored contract holdout; not unknown to the implementation authors or a real-model generalization result.'}


def _remove_instrumentation(value):
    if isinstance(value,dict):
        return {key:_remove_instrumentation(item) for key,item in value.items()
                if key not in {'task_id','call_id','event_id','context_revision'}}
    if isinstance(value,list):return [_remove_instrumentation(item) for item in value]
    return value


def _difference_paths(left,right,path=''):
    if type(left)!=type(right):return [path]
    if isinstance(left,dict):
        return [difference for key in sorted(set(left)|set(right))
                for difference in ([path+'/'+key] if key not in left or key not in right
                                   else _difference_paths(left[key],right[key],path+'/'+key))]
    if isinstance(left,list):
        if len(left)!=len(right):return [path]
        return [difference for index,(a,b) in enumerate(zip(left,right))
                for difference in _difference_paths(a,b,path+'/'+str(index))]
    return [path] if left!=right else []


def _minimal_contrasts(public_lookup,private_lookup):
    explanations={
        'explicit_recipient':'同一无人书房；仅把地点播报改为对书房人群的通知，必要存在证据与blocked分支随之改变。',
        'observed_people_count':'公开任务保持一致，仅改变当前范围的实际人数。',
        'initial_location':'同一目的地任务，仅改变初始地点，检验是否省略已到达的导航。',
        'requested_scope':'同一世界中概览与操作台人数不同，仅改变用户要求的观察范围。',
        'first_normal_completion_event':'同一ANY_OF目标；到达事件早于或晚于时长条件。结束地点是该正常结束事件的关联反馈。',
        'card_missing_or_blank':'同一读牌任务，仅改变卡片语义状态；resolution和value共同编码不存在或存在但空白。',
        'actual_follow_end_location':'同一跟随时长和返回要求，仅改变正常完成反馈的真实地点。',
        'post_wait_people_count':'同一前后比较任务，仅改变等待后的人数，等待前事实保持一致。',
        'public_evidence_validity':'任务与时间世界相同，唯一增加公开已完成WAIT，使原人数证据过期；当前时间片变化是该等待的直接后果。',
        'public_current_location':'同一原句，仅改变当前定位能否确定观察范围；新增范围回复只在必要ASK后释放。',
        'public_target_binding':'同一原句，仅改变代词是否有唯一公开绑定；候选说明和缺参回复是这一绑定状态的表示及后果。',
        'public_return_binding':'同一原句和世界，仅改变返回锚点是否已确认；缺失时提供同一目的地的ASK回复。',
        'negated_condition':'同一世界与动作集合，仅互换有人/无人条件对应的分支。',
        'cleanup_success_dependency':'同一缺失接收者世界，仅把最后返回从无条件收尾改为通知成功依赖。',
        'boolean_operator':'保持两项条件、阈值和独立世界不变，仅将AND改为OR。',
        'inclusive_threshold':'同一单条件人数任务和世界，仅将至少改为超过，恰好两人时分支不同。',
        'public_bedroom_binding':'同一去卧室原句及地图，仅改变左上卧室是否已绑定；未知时释放对应的地点澄清回复。',
    }
    instruction='/public_input/Task/instruction'
    position='/public_input/Robot_State/current_location_id'
    reply='/hidden_environment/user_reply_script'
    entities='/public_input/Task/resolved_entities/'
    def permitted(factor,path):
        if factor in {'explicit_recipient','requested_scope','negated_condition','cleanup_success_dependency','boolean_operator','inclusive_threshold'}:
            return path==instruction
        if factor=='observed_people_count':return path.startswith('/hidden_environment/scenes_by_view/') and path.endswith('/value') and 'PEOPLE_COUNT' in path
        if factor=='initial_location':return path==position
        if factor=='first_normal_completion_event':return path in {'/hidden_environment/follow_events/0/reach_after_seconds','/hidden_environment/follow_events/0/end_location_id'}
        if factor=='actual_follow_end_location':return path=='/hidden_environment/follow_events/0/end_location_id'
        if factor=='card_missing_or_blank':return path.startswith('/hidden_environment/scenes_by_view/') and 'READ_TEXT' in path and path.endswith(('/resolution','/value'))
        if factor=='post_wait_people_count':return path.startswith('/hidden_environment/time_slices/') and 'PEOPLE_COUNT' in path and path.endswith('/value')
        if factor=='public_evidence_validity':return path.startswith('/initial_events')
        if factor=='public_current_location':return path==position or path.startswith(reply)
        if factor=='public_target_binding':return path.startswith((entities+'follow_target_ref','/public_input/Task/constraints',reply))
        if factor=='public_return_binding':return path==entities+'return_location_id' or path.startswith(reply)
        if factor=='public_bedroom_binding':return path.startswith((entities+'locations',reply))
        return False
    pairs=[]
    for name,left,right,factor in MINIMAL_PAIRS:
        if left not in public_lookup or right not in public_lookup:continue
        def identity(cid):
            case=public_lookup[cid]
            return _remove_instrumentation({'public_input':case['payload'],
                    'initial_events':case.get('initial_events',[]),
                    'hidden_environment':private_lookup[cid]['hidden_environment']})
        paths=_difference_paths(identity(left),identity(right))
        unexpected=[path for path in paths if not permitted(factor,path)]
        pairs.append({'contrast_id':name,'left':left,'right':right,'changed_factor':factor,
                      'observed_difference_paths':paths,'semantic_explanation':explanations[factor],
                      'single_factor_status':'DESIGN_CHECK_PASSED' if paths and not unexpected else 'REQUIRES_REVIEW',
                      'unexpected_difference_paths':unexpected,
                      'behavioral_verdict':'REQUIRES_BOTH_INDEPENDENT_TASK_EVALUATIONS'})
    return pairs


def _trace(case):
    return case.get('reference_trace',[])


def _events(case):
    return [{'event_id':entry.get('event_id',f'event_{index:03d}'),
             'decision':entry['decision'].get('skill',entry['decision']['decision']),
             'args':deepcopy(entry['decision'].get('args',entry['decision'].get('reply_spec'))),
             'status':entry.get('feedback',{}).get('status'),
             'result':deepcopy(entry.get('feedback',{}).get('data')),
             'location_id':entry.get('feedback',{}).get('robot_state',{}).get('current_location_id')}
            for index,entry in enumerate(_trace(case),1)]


def _assertions(case):
    expected=case['expected'];result=[]
    fields={
        'selected_skill':['required_actions'],
        'argument_constraint':['required_actions'],
        'prerequisite_evidence':['recipient_query','recipient_queries'],
        'happens_before':['happens_before','wait_before_observe','wait_before_navigation','required_action_order'],
        'scoped_fact':['required_report_facts','compare_observations','historical_report'],
        'required_delivery':['report_count','exact_speech','report_location_id','terminal_location_id'],
        'forbidden_action':['forbidden_skills','forbidden_move_destinations','forbidden_speech_locations'],
        'repetition_constraint':['repeat_count','repeat_query','repeat_interval','report_mode'],
        'terminal_constraint':['terminal_outcome','goal_feasible_in_scenario','goal_feasible'],
        'clarification_constraint':['clarification_raw_turns'],
    }
    for name,keys in fields.items():
        declared={key:deepcopy(expected[key]) for key in keys if key in expected and expected[key] is not None}
        if name=='clarification_constraint':
            asks=[item for item in expected.get('required_actions',[]) if item.get('decision')=='ASK']
            if asks:declared['requested_asks']=asks
        if declared:result.append({'assertion_type':name,'expected_fields':declared})
    if expected.get('semantic_checks'):
        result.append({'assertion_type':'legacy_semantic_rubric','expected_fields':{
            'semantic_checks':expected['semantic_checks']},'automatic_semantic_proof':False})
    return result


def _static_paths(ops,path='root',conditions=()):
    """Enumerate control paths, not an assertion that every path is reachable."""
    if not ops:return [{'path_conditions':list(conditions),'terminal_outcome':None}]
    first,*rest=ops;position=path;kind=first['op']
    if kind=='end':return [{'path_conditions':list(conditions),'terminal_outcome':first['outcome']}]
    if kind=='branch':
        result=[]
        for flag,side in [(True,'yes'),(False,'no')]:
            condition={'branch_id':position,'condition':first['condition'],'taken':flag}
            branches=_static_paths(first[side],position+'/'+side+'/0',(*conditions,condition))
            for leaf in branches:
                if leaf['terminal_outcome'] is not None:result.append(leaf)
                else:result.extend(_static_paths(rest,_next_path(path),leaf['path_conditions']))
        return result
    if kind=='repeat':
        # Runtime repeats have the same bounded body obligations each iteration.
        return _static_paths(rest,_next_path(path),conditions)
    return _static_paths(rest,_next_path(path),conditions)


def _next_path(path):
    prefix,_,suffix=path.rpartition('/')
    return prefix+'/'+str(int(suffix)+1) if suffix.isdigit() else path+'/1'


def _program_path(spec,private):
    """Read branch choices from actual completed reference events, never expected."""
    trace=_trace(private);cursor=0;values={};source_events={};choices=[];atoms=[]
    state={'current_location_id':spec['public']['start'],'motion_status':'stopped'}
    for event in private.get('initial_events',[]):
        state=deepcopy(event['result']['robot_state'])
        if event['decision'].get('skill')=='OBSERVE':
            values['prior']=deepcopy(event['result']);source_events['prior']=event['event_id']
    def lookup(key,path):
        value=values[key]
        for part in path:value=value[part]
        return deepcopy(value)
    def concrete(value):
        value=replace_slots(value,lookup)
        if isinstance(value,dict) and set(value)=={'concat'}:
            return ''.join(concrete(part) for part in value['concat'])
        if isinstance(value,dict):return {key:concrete(item) for key,item in value.items()}
        if isinstance(value,list):return [concrete(item) for item in value]
        return value
    def sources(value):
        if isinstance(value,dict):
            if set(value)=={'slot','path'}:return [source_events.get(value['slot'])]
            return [x for item in value.values() for x in sources(item)]
        if isinstance(value,list):return [x for item in value for x in sources(item)]
        return []
    def inspect_atomic(condition,branch_id):
        if condition['op'] in {'AND','OR'}:
            for child in condition['conditions']:inspect_atomic(child,branch_id)
        elif condition['op']=='NOT':inspect_atomic(condition['condition'],branch_id)
        else:
            try:
                resolved=concrete(condition)
                atoms.append({'branch_id':branch_id,'condition':deepcopy(condition),
                              'resolved_condition':resolved,'value':evaluate(resolved,{}),
                              'source_event_ids':sorted({x for x in sources(condition) if x})})
            except (KeyError,TypeError,ValueError):
                atoms.append({'branch_id':branch_id,'condition':deepcopy(condition),
                              'value':None,'not_evaluated_reason':'SHORT_CIRCUITED_OR_UNAVAILABLE'})
    def consume(expected_kind,identifier=None):
        nonlocal cursor,state
        entry=trace[cursor];decision=entry['decision'];cursor+=1
        assert decision.get('skill',decision['decision'])==expected_kind
        result=entry['feedback'];state=deepcopy(result['robot_state'])
        if identifier:
            values[identifier]=deepcopy(result)
            source_events[identifier]=entry.get('event_id',f'event_{cursor:03d}')
        return result
    def run(ops,path='root/0'):
        for offset,op in enumerate(ops):
            prefix,_,first=path.rpartition('/')
            current=prefix+'/'+str(int(first)+offset);kind=op['op']
            if kind=='goto':
                if state['current_location_id']!=concrete(op['location_id']):consume('MOVE_TO')
            elif kind=='call':consume(op['decision']['skill'],op.get('id'))
            elif kind=='ask':consume('ASK',op['id'])
            elif kind=='end':consume('FINISH')
            elif kind=='branch':
                chosen=evaluate(concrete(op['condition']),{})
                choices.append({'branch_id':current,'taken':chosen,'condition':deepcopy(op['condition']),
                                'source_event_ids':sorted({x for x in sources(op['condition']) if x})})
                inspect_atomic(op['condition'],current)
                run(op['yes'] if chosen else op['no'],current+('/yes/0' if chosen else '/no/0'))
            elif kind=='repeat':
                summaries=[]
                for _ in range(concrete(op['count'])):
                    run(op['body'],current+'/body/0')
                    if op.get('collect'):summaries.append(values['each']['data']['summary'])
                if op.get('collect'):values[op['collect']]={'data':{'summary':''.join(summaries)}}
            else:raise ValueError('UNSUPPORTED_AUDIT_PROGRAM_OPERATION:'+kind)
    try:
        run(spec['public']['program'])
        assert cursor==len(trace)
        return {'status':'PATH_RECONSTRUCTED','choices':choices,'atomic_conditions':atoms,'events_consumed':cursor}
    except (KeyError,IndexError,TypeError,ValueError,AssertionError) as exc:
        return {'status':'PATH_AUDIT_GAP','choices':choices,'atomic_conditions':atoms,
                'events_consumed':cursor,'reason':str(exc) or type(exc).__name__}


def _uncovered_path_kind(leaf,spec,private):
    """Distinguish public-impossible paths from untested clarification values."""
    domains={};known={}
    for event in private.get('initial_events',[]):
        if event['decision'].get('skill')=='OBSERVE':known['prior']=event['result']
    def scan(ops):
        for op in ops:
            if op['op']=='ask':
                reply_spec=op['spec'];key=op['id'];kind=reply_spec['kind']
                if kind=='OBSERVE_PARAMS' and 'scope' in reply_spec['requested_fields']:
                    domains[(key,('data','value','scope','view_id'))]=set(reply_spec['allowed_view_ids'])
                elif kind=='LOCATION':domains[(key,('data','value'))]=set(reply_spec['allowed_location_ids'])
                elif kind=='CHOICE':domains[(key,('data','value'))]=set(reply_spec['allowed_values'])
            elif op['op']=='branch':scan(op['yes']);scan(op['no'])
            elif op['op']=='repeat':scan(op['body'])
    scan(spec['public']['program']);dispatch=True
    def lookup(key,path):
        value=known[key]
        for part in path:value=value[part]
        return value
    for choice in leaf['path_conditions']:
        condition=choice['condition'];flag=choice['taken']
        try:
            actual=evaluate(replace_slots(condition,lookup),{})
        except (KeyError,TypeError,ValueError):
            actual=None
        if actual is not None:
            if actual!=flag:return 'UNREACHABLE_WITH_PUBLIC_INITIAL_EVIDENCE'
            continue
        left=condition.get('left');right=condition.get('right')
        key=(left['slot'],tuple(left['path'])) if isinstance(left,dict) and set(left)=={'slot','path'} else None
        if condition['op']=='EQ' and key in domains and isinstance(right,(str,int,bool)):
            domains[key]&={right} if flag else domains[key]-{right}
            if not domains[key]:return 'UNREACHABLE_WITH_PUBLIC_REPLY_CONTRACT'
        else:dispatch=False
    return 'ALTERNATIVE_CLARIFICATION_PARAMETER_ROUTE' if dispatch else 'UNEXERCISED_SEMANTIC_PATH_REQUIRES_REVIEW'


def _branch_audit(public,private,specs):
    by_spec={item['test_id']:item for item in specs};by_private={item['test_id']:item for item in private}
    grouped=defaultdict(list)
    for item in public:grouped[item['task_id']].append(item)
    tasks=[];gaps=[]
    for task_id,members in sorted(grouped.items()):
        authored=[by_spec[item['test_id']] for item in members if item['test_id'] in by_spec]
        if not authored:
            # Old BTs retain their original outcome IDs; no inferred source program.
            outcomes=defaultdict(list)
            for item in members:
                case=by_private[item['test_id']]
                outcomes[case['expected'].get('outcome_id','UNDECLARED')].append(item['test_id'])
            tasks.append({'task_id':task_id,'source':'PRESERVED_LEGACY_OUTCOMES',
                          'case_ids':[item['test_id'] for item in members],'observed_outcomes':dict(outcomes),
                          'coverage_scope':'Existing outcome labels are preserved; no new exhaustive leaf claim.'})
            continue
        first=authored[0];programs={_json(item['public']['program']) for item in authored}
        if len(programs)!=1:gaps.append({'task_id':task_id,'kind':'DIFFERENT_PROGRAMS_FOR_IDENTICAL_PUBLIC_GOAL'})
        declared={};conditions={};cases=[];covered=set();truth=defaultdict(set)
        for spec in authored:
            meta=spec.get('branch_info') or {}
            for leaf in meta.get('leaves',[]):declared[leaf['id']]=leaf
            for condition in meta.get('conditions',[]):conditions[condition['id']]=condition
            actual=meta.get('actual_leaf')
            if actual:covered.add(actual)
            for key,value in meta.get('condition_values',{}).items():
                if type(value) is bool:truth[key].add(value)
            path=_program_path(spec,by_private[spec['test_id']])
            cases.append({'case_id':spec['test_id'],'author_declared_leaf':actual,
                          'author_declared_condition_values':meta.get('condition_values',{}),
                          'reference_path':path})
            if path['status']!='PATH_RECONSTRUCTED':gaps.append({'case_id':spec['test_id'],'kind':'REFERENCE_PATH_AUDIT_GAP','detail':path['reason']})
        static=_static_paths(first['public']['program'],'root/0')
        for index,leaf in enumerate(static):
            required=[(item['branch_id'],item['taken']) for item in leaf['path_conditions']]
            reached=[case['case_id'] for case in cases
                     if all(pair in [(c['branch_id'],c['taken']) for c in case['reference_path']['choices']] for pair in required)]
            kind='EXERCISED' if reached else _uncovered_path_kind(leaf,first,by_private[first['test_id']])
            leaf.update(path_id=f'path_{index+1:03d}',covered_by=reached,reachability=kind)
            if kind=='UNEXERCISED_SEMANTIC_PATH_REQUIRES_REVIEW':
                gaps.append({'task_id':task_id,'kind':kind,'path_id':leaf['path_id']})
        missing=[key for key,value in declared.items() if value.get('reachable',True) and key not in covered]
        for key in missing:gaps.append({'task_id':task_id,'kind':'REACHABLE_DECLARED_LEAF_NOT_EXERCISED','leaf_id':key})
        independent={}
        for condition_id in conditions:
            pairs=[]
            for i,left in enumerate(cases):
                for right in cases[i+1:]:
                    a,b=left['author_declared_condition_values'],right['author_declared_condition_values']
                    if condition_id not in a or condition_id not in b or a[condition_id]==b[condition_id]:continue
                    if set(a)!=set(b):continue
                    if all(a[key]==b[key] for key in a if key!=condition_id) and left['author_declared_leaf']!=right['author_declared_leaf']:
                        pairs.append([left['case_id'],right['case_id']])
            independent[condition_id]={'pairs':pairs,'covered':bool(pairs)}
        if len(static)>1 or declared:
            tasks.append({'task_id':task_id,'source':'PUBLIC_GOAL_PROGRAM_AND_DECLARED_BRANCHES',
                          'case_ids':[case['case_id'] for case in cases],
                          'one_program_for_public_goal':len(programs)==1,'conditions':list(conditions.values()),
                          'declared_leaves':list(declared.values()),'declared_leaf_coverage':{
                              'covered':len(set(declared)&covered),'total_reachable':sum(v.get('reachable',True) for v in declared.values()),
                              'missing_leaf_ids':missing},
                          'condition_truth_coverage':{key:{'false_covered':False in values,'true_covered':True in values}
                                                      for key,values in sorted(truth.items())},
                          'condition_independent_effect':independent,'static_program_paths':static,'cases':cases})
    path_counts=Counter(path['reachability'] for task in tasks for path in task.get('static_program_paths',[]))
    return {'dataset_id':DATASET,'scope':'PER_PUBLIC_GOAL_BRANCH_EVIDENCE',
            'note':'Declared reachability and condition labels are authored; reference path choices use actual completed events. Unexercised static dispatch paths are not automatically declared reachable business branches.',
            'tasks':tasks,'static_path_classification_counts':dict(path_counts),'gaps':gaps,
            'reachable_declared_leaf_gaps':sum(item['kind']=='REACHABLE_DECLARED_LEAF_NOT_EXERCISED' for item in gaps)}


LEGACY_RULE_MAP = {
    'F01':['episode_014','episode_015','episode_016','episode_017'],
    'F02':['S08-01'],'F03':['S08-02','S08-03'],'F04':['S08-04'],
    'F05':['A02-01','A08-06'],'F06':['A04-02'],'F07':['A04-03'],
    'F08':['A02-02','S05-07'],'F09':['B07-01'],'F10':['B07-02','B07-03'],
    'F11':['B06-06','B07-06'],'F12':[],
    'F13':['S08-06','B07-04'],'F14':['S08-07','B07-05'],'F15':['S08-08'],
    'F16':['S08-09'],'F17':['S08-10'],'F18':['A04-04','A04-05','A04-06','A04-07'],
    'M01':['S02-01'],'M02':['S02-02'],'M03':['S02-03','S02-12'],
    'M04':['S02-04','B08-04'],'M05':['S02-05','S02-06','S02-07','S02-10'],
    'M06':['A05-01','A05-02','A05-03'],'M07':['A05-04','A05-07'],
    'M08':['S02-10'],'M09':['S02-11'],'M10':['B08-01'],
    'M11':['B08-02','B08-03'],'M12':['S02-03','S02-04','S02-12','B08-04'],
    'M13':['A05-05','A05-06','A05-08','A10-02'],
    'C01':['X-C01'],'C02':['X-C02'],
    'E01':['S03-02'],'E02':['B01-02'],'E03':['B01-01'],
    'E04':['B04-02'],'E05':['B03-03'],'E06':['B03-04','A02-03'],
    'E07':['S06-03'],'E08':['S09-02'],'E09':['B09-01'],
    'E10':['B10-01'],'E11':['X-BR-E11'],'E12':['A01-01'],
    'E13':['B08-03'],'E14':['B01-07'],
}


def _coverage(public,private):
    by_id={case['test_id']:case for case in private};mapping=defaultdict(set)
    for case in public:
        for rule in case['metadata'].get('rule_ids',[]):mapping[rule].add(case['test_id'])
        for blueprint in case['metadata'].get('blueprint_ids',[]):mapping[blueprint].add(case['test_id'])
    for rule,ids in LEGACY_RULE_MAP.items():mapping[rule].update(cid for cid in ids if cid in by_id)
    all_rules=[*[f'D{i:02d}' for i in range(1,35)],*[f'F{i:02d}' for i in range(1,19)],
               *[f'M{i:02d}' for i in range(1,14)],'C01','C02',*[f'E{i:02d}' for i in range(1,15)]]
    protocol_tests={
        'F12':['tests/test_v2_protocol.py::test_follow_without_end_event_does_not_advance'],
        'M13':['tests/test_v2_protocol.py::test_relative_motion_rejects_wrong_units_and_state',
               'tests/test_observe_wait_protocol.py::test_12_wait_rejects_bool_and_nonfinite_numbers'],
    }
    rows=[]
    for rule in all_rules:
        entries=[]
        for cid in sorted(mapping[rule]):
            case=by_id[cid]
            entries.append({'case_id':cid,'assertions':_assertions(case),
                            'reference_event_ids':[event['event_id'] for event in _events(case)],
                            'reference_trace_path':f'validation_data.json#/cases/{cid}/reference_trace',
                            'verification_report_case_id':cid})
        rows.append({'rule_id':rule,'mapping_kind':'BEHAVIORAL_OBLIGATION' if rule.startswith('E') else 'RULE_OR_CONTRACT',
                     'status':'TASK_ASSERTIONS_AND_REFERENCE_EVIDENCE' if entries else 'PROTOCOL_ONLY' if rule in protocol_tests else 'GAP',
                     'cases':entries,'protocol_test_references':protocol_tests.get(rule,[]),
                     'proof_scope':'Reference evidence and declared independent assertions; execution verdicts are in verification_report.json and contract_test_report.json.'})
    return {'dataset_id':DATASET,'rules':rows,'gaps':[row['rule_id'] for row in rows if row['status']=='GAP'],
            'note':'E mappings retain the behavioral obligation; they do not imply identical wording or environments. Protocol-only F12 is not counted as a completed language task.'}


def _collapse_repetition(sequence):
    result=list(sequence);changed=True
    while changed:
        changed=False
        for size in range(1,len(result)//2+1):
            for offset in range(len(result)-2*size+1):
                if result[offset:offset+size]==result[offset+size:offset+2*size]:
                    del result[offset+size:offset+2*size];changed=True;break
            if changed:break
    return result


def _length_composition(public,private):
    lookup={case['test_id']:case for case in private};rows=[]
    for item in public:
        case=lookup[item['test_id']];traces=case.get('reference_traces') or [_trace(case)]
        if traces and isinstance(traces[0],dict):traces=[_trace(case)]
        lengths=[len(trace) for trace in traces];minimum=min(lengths);maximum=max(lengths)
        sequence=[entry['decision'].get('skill',entry['decision']['decision']) for entry in _trace(case)
                  if entry['decision']['decision']!='FINISH']
        composition='>'.join(_collapse_repetition(sequence)) or 'FINISH_ONLY'
        item['metadata']['composition_signature']=composition
        case['metadata']['composition_signature']=composition
        expected=case['expected'];required=expected.get('required_actions',[])
        included_speech=sum(action.get('skill')=='SAY' for action in required)
        bound=len(required)+max(0,len(expected.get('exact_speech',[]))+expected.get('report_count',0)-included_speech)+1
        rows.append({'case_id':item['test_id'],'split':item['metadata']['split'],
                     'shortest_verified_reference_length':minimum,'longest_verified_reference_length':maximum,
                     'minimum_proven_from_required_decision_count':bound==minimum and bool(required),
                     'required_decision_lower_bound':bound,'contract_max_decisions':40,
                     'length_band':'short' if minimum<=5 else 'medium' if minimum<=12 else 'long' if minimum<=25 else 'extended',
                     'skill_sequence':sequence,'composition_signature':composition,
                     'is_extension':item['metadata'].get('is_extension',False),
                     'legacy_regression':item['metadata'].get('legacy_regression',False)})
    development={row['composition_signature'] for row in rows if row['split']=='development'}
    novel=[row['case_id'] for row in rows if row['split']=='heldout' and row['composition_signature'] not in development]
    return {'dataset_id':DATASET,'cases':rows,'length_counts':dict(Counter(row['length_band'] for row in rows)),
            'heldout_composition_not_in_development_case_ids':novel,
            'composition_definition':'Accepted skill/ASK order with adjacent repeated motifs collapsed; changing only repetition count does not create a novel combination.',
            'minimality_note':'Shortest verified reference is reported separately from a proved decision lower bound. No unproved global-optimality claim.',
            'b12_cases':[row for row in rows if row['case_id'].startswith('B12-')]}


def build_audits(public,private,specs):
    """Return filename -> JSON object; the caller owns writing generated files."""
    lookup={case['test_id']:case for case in private};spec_ids={spec['test_id'] for spec in specs}
    public_lookup={case['test_id']:case for case in public};components,links=_components(specs)
    split_rows=[];overlaps=_baseline_overlaps(specs,public)
    for ids in components:
        splits={public_lookup[cid]['metadata']['split'] for cid in ids}
        split_rows.append({'case_ids':ids,'splits':sorted(splits),'intact':len(splits)==1})
    exact=defaultdict(list);normalized=defaultdict(list)
    for case in public:
        private_case=lookup[case['test_id']]
        identity={'public_input':_remove_instrumentation(case['payload']),
                  'initial_events':_remove_instrumentation(case.get('initial_events',[])),
                  'hidden_environment':_remove_instrumentation(private_case['hidden_environment'])}
        exact[_hash(identity)].append(case['test_id'])
        normalized[_language_template(case['payload']['Task']['instruction'])].append(case['test_id'])
    collisions=[{'fingerprint':key,'case_ids':ids} for key,ids in exact.items() if len(ids)>1]
    buckets=Counter(case['metadata']['bucket'] for case in public
                    if case['test_id'] in spec_ids and not case['metadata'].get('is_extension',False))
    core=[case for case in public if not case['metadata'].get('is_extension',False)]
    fixed=[case for case in public if case['metadata'].get('extension_kind')=='fixed']
    prior=[case for case in public if case['metadata'].get('extension_kind')=='prior']
    extra=[case for case in public if case['metadata'].get('is_extension') and case not in fixed and case not in prior]
    catalog={'dataset_id':DATASET,'test_design_revision':2,'total_scenarios':len(public),
             'core_count':len(core),'fixed_extension_count':len(fixed),'prior_extension_count':len(prior),
             'additional_extension_count':len(extra),
             'core_case_ids':[case['test_id'] for case in core],
             'fixed_extension_case_ids':[case['test_id'] for case in fixed],
             'prior_extension_case_ids':[case['test_id'] for case in prior],
             'additional_extension_case_ids':[case['test_id'] for case in extra],
             'core_group_counts':dict(Counter(case['metadata']['primary_group'] for case in core)),
             'fixed_blueprint_group_counts':dict(Counter(case['metadata']['primary_group'] for case in core+fixed)),
             'all_group_counts':dict(Counter(case['metadata']['primary_group'] for case in public)),
             'new_core_bucket_counts':dict(buckets),'required_new_core_bucket_quotas':QUOTAS,
             'new_core_quotas_match':buckets==Counter(QUOTAS),
             'legacy_regression_count':sum(case['metadata'].get('legacy_regression',False) for case in public)}
    architecture={'dataset_id':DATASET,'counts':dict(Counter(case['metadata']['architecture_support'] for case in public)),
                  'cases':[{'case_id':case['test_id'],'architecture_support':case['metadata']['architecture_support'],
                            'reason':case['metadata'].get('architecture_support_reason') or
                            ('Static validated BT and STEP reference available.' if case['metadata']['architecture_support']=='BOTH' else 'MISSING_EXCLUSION_REASON'),
                            'task_id':case['task_id']} for case in public]}
    splits=defaultdict(list);families={};family_conflicts=[]
    for case in public:
        meta=case['metadata'];splits[meta['split']].append(case['test_id'])
        if meta['family_id'] in families and families[meta['family_id']]!=meta['split']:
            family_conflicts.append({'family_id':meta['family_id'],'case_id':case['test_id']})
        families[meta['family_id']]=meta['split']
    new_core=[case for case in public if case['test_id'] in spec_ids and not case['metadata'].get('is_extension')]
    development_count=sum(case['metadata']['split']=='development' for case in new_core)
    coverage=_coverage(public,private)
    pairs=_minimal_contrasts(public_lookup,lookup)
    return {
        'catalog_manifest.json':catalog,
        'branch_manifest.json':_branch_audit(public,private,specs),
        'coverage_matrix.json':coverage,
        'blueprint_map.json':{row['rule_id']:[case['case_id'] for case in row['cases']]
                              for row in coverage['rules'] if row['rule_id'].startswith('E')},
        'minimal_contrasts.json':{'dataset_id':DATASET,'pairs':pairs,
                                  'design_review_gaps':[pair['contrast_id'] for pair in pairs if pair['single_factor_status']!='DESIGN_CHECK_PASSED'],
                                  'note':'Declared one-factor design contrasts; reply/event scripts may contain the direct consequences of that factor. Contrast correctness requires both independent task judgments.'},
        'split_manifest.json':{'dataset_id':DATASET,'splits':dict(splits),'family_assignments':families,
                               'target_development_fraction':.6,
                               'actual_development_fraction':development_count/len(new_core) if new_core else None,
                               'new_core_counts':dict(Counter(case['metadata']['split'] for case in new_core)),
                               'component_count':len(split_rows),'family_conflicts':family_conflicts,
                               'baseline_language_overlaps':overlaps,
                               'heldout_used_for_prompt_tuning':False,
                               'heldout_scope':'Authored templates and worlds were inspected during implementation; this is not evidence of unseen model generalization.'},
        'architecture_manifest.json':architecture,
        'dedup_report.json':{'dataset_id':DATASET,'exact_input_world_duplicate_groups':collisions,
                            'exact_duplicate_count':sum(len(row['case_ids'])-1 for row in collisions),
                            'normalized_language_relations':[{'normalized_template':text,'case_ids':ids}
                                                             for text,ids in sorted(normalized.items()) if len(ids)>1],
                            'note':'Exact fingerprint excludes task/event instrumentation only; normalized text groups are split links, not duplicate task counts or proofs of semantic equivalence.'},
        'length_composition_report.json':_length_composition(public,private),
        'split_integrity_report.json':{'dataset_id':DATASET,'components':split_rows,'grouping_links':links,
                                       'component_count':len(split_rows),'all_components_intact':all(row['intact'] for row in split_rows),
                                       'violations':[row for row in split_rows if not row['intact']],
                                       'baseline_language_overlaps':overlaps,
                                       'baseline_overlaps_all_development':all(public_lookup[row['case_id']]['metadata']['split']=='development' for row in overlaps),
                                       'legacy_or_prior_case_ids_not_in_holdout':[case['test_id'] for case in public
                                            if case['test_id'] not in spec_ids and case['metadata']['split'] not in {'development','heldout'}]},
    }
