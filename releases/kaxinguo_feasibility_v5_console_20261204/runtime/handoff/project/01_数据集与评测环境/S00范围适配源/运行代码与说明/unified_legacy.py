"""Explicit internal bridge to the unchanged r3 six-domain implementation.

No v4 target/selection field is accepted on the v5 public wire. This module
translates supported semantic queries at an internal implementation boundary.
"""
from copy import deepcopy
import importlib
import json
import re
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / 'legacy_v4'
sys.path.append(str(LEGACY / '运行代码与说明'))


def module(name):
    return importlib.import_module(name)


def shared_context():
    return json.loads((LEGACY / '提示词与接口配置/shared_context.json').read_text())


def reverse_args(args, shared=None, events=None, *, attach_region=True):
    if set(args) - {'scope', 'query', 'subjects'}:
        raise ValueError('V5_OLD_FIELDS_REJECTED')
    from unified_observe import compile_query,bind_completed_subjects
    args=bind_completed_subjects(args,events)
    from unified_runtime import profile_context
    context=shared or profile_context('home_observation_unified_r2')
    ir=compile_query(args,context)
    subjects = deepcopy(args.get('subjects', []))
    if not subjects:
        subjects=[{k:b[k] for k in ('name','ref','binding')} for b in ir.get('bindings',[])]
    if len(subjects) != 1:
        raise ValueError('SEMANTIC_REVIEW_REQUIRED: legacy bridge needs one resolved entity predicate')
    subject = subjects[0]
    answer = args['query']['answer_type']
    question = args['query']['question']
    if answer == 'LIST':
        answer = 'STRING_LIST' if ir['operation']=='categories' else 'ENTITY_DESCRIPTION_LIST'
        if ir['operation']=='categories' and not any(s in question for s in ['种类','类别']):
            # Internal canonicalization retains the declared view and region.
            # The public request is preserved in self.trace and migrated feedback.
            question='当前指定范围内，物品有哪些种类？'
    if answer == 'RECORD':
        raise ValueError('CAPABILITY_ERROR: legacy facts do not provide RECORD')
    selection = 'SINGLE' if subject['binding'] == 'UNIQUE' else ('ANY_MATCH' if answer == 'BOOLEAN' else 'ALL_MATCHES')
    scope = deepcopy(args['scope'])
    region = scope.pop('region_ref', None)
    ref = subject['ref']
    if ir['operation']=='categories':
        # '可见物品' is the declared category-set query, not a new object
        # identity. Keep its exact table/wall qualifier at the bridge boundary.
        ref=ref.replace('可见','')
        ref=re.sub(r'^(书桌上|餐桌上|操作台上|桌面|台面)(?!的)',r'\1的',ref)
    if attach_region and region and region not in ref:
        ref = region + '的' + ref
    return {'scope': scope, 'target': {'ref': ref, 'selection': selection},
            'query': {'question': question, 'answer_type': answer}}


def reverse_value(value):
    if isinstance(value,list):return [reverse_value(x) for x in value]
    if not isinstance(value,dict):return deepcopy(value)
    if value.get('skill')=='OBSERVE' and 'args' in value:
        result=deepcopy(value);result['args']=reverse_args(value['args']);return result
    if value.get('kind')=='OBSERVE_PARAMS':
        out=deepcopy(value)
        out['requested_fields']=['target' if k=='subjects' else k for k in value['requested_fields']]
        known=deepcopy(value['known_values'])
        if 'subjects' in known:
            subs=known.pop('subjects')
            if len(subs)!=1:raise ValueError('LEGACY_PARTIAL_SUBJECT_CARDINALITY')
            answer=known.get('query',{}).get('answer_type')
            known['target']={'ref':subs[0]['ref'],'selection':'SINGLE' if subs[0]['binding']=='UNIQUE' else 'ANY_MATCH' if answer=='BOOLEAN' else 'ALL_MATCHES'}
        if known.get('query',{}).get('answer_type')=='LIST':
            q=known['query'];q['answer_type']='STRING_LIST' if any(t in q['question'] for t in ['种类','类别']) else 'ENTITY_DESCRIPTION_LIST'
        if 'query' in out['requested_fields'] and 'target' not in known and 'target' not in out['requested_fields']:
            out['requested_fields'].insert(0,'target')
        out['known_values']=known
        return out
    return {k:reverse_value(v) for k,v in value.items()}


def migrate_feedback(decision, result, oracle=None, sampled_at_seconds=0, events=None, *, legacy_args=None):
    from unified_migration import migrate_value
    if decision.get('skill') != 'OBSERVE':
        return migrate_value(deepcopy(result))
    old = result['data']
    args = decision['args']
    answer_type = args['query']['answer_type']
    status = {'RESOLVED':'ANSWERED','NOT_FOUND':'REFERENT_NOT_FOUND','AMBIGUOUS':'AMBIGUOUS_REFERENT'}[old['resolution']]
    answer = {'type':answer_type,'value':deepcopy(old['value'])}
    if answer_type == 'LIST':
        answer['item_type'] = 'TEXT' if old['query']['answer_type']=='STRING_LIST' else 'RECORD'
    bindings = []
    explicit_subjects=args.get('subjects',[])
    processed=deepcopy(explicit_subjects)
    if not processed or oracle is not None:
        legacy_args=legacy_args or reverse_args(args,events=events)
    if not processed:
        processed=[{'name':'question_subject','ref':legacy_args['target']['ref'],
            'binding':'UNIQUE' if legacy_args['target']['selection']=='SINGLE' else 'SET'}]
    for sub in processed:
        matches=[]
        if oracle is not None:
            scene=module('observation_fixtures').scene_at(oracle.case['hidden_environment'],args['scope']['view_id'],sampled_at_seconds)
            semantic = module('semantic_query').compile_query(legacy_args,oracle.shared,oracle.initial_events+oracle.trace[:-1])
            interpreted = deepcopy(legacy_args)
            interpreted['target']['ref'] = semantic.get('target_ref',legacy_args['target']['ref'])
            try:
                entities=module('entity_observations').matching_entities(scene,interpreted)
                matches=[e.get('description_refs',{}).get('APPEARANCE_DESCRIPTION') or e.get('aliases',[e['category']])[0] for e in entities]
                from collections import Counter
                duplicates=Counter(matches)
                matches=[f'第{i+1}个可见的{label}' if duplicates[label]>1 else label for i,label in enumerate(matches)]
            except Exception:
                # Never fabricate a resolved binding after a parsing failure.
                raise ValueError('LEGACY_BINDING_MIGRATION_REQUIRES_REVIEW')
        bindings.append({**deepcopy(sub),'origin':'EXPLICIT' if explicit_subjects else 'QUESTION','match_status':
                         'AMBIGUOUS' if sub['binding']=='UNIQUE' and len(matches)>1 else 'RESOLVED' if matches else 'EMPTY',
                         'matches':matches})
    data={'scope':deepcopy(args['scope']), 'query':deepcopy(args['query']),
          'subjects':deepcopy(args.get('subjects',[])), 'answer_status':status,
          'answer':answer,'bindings':bindings,'location_id':result['robot_state']['current_location_id'],
          'sampled_at_seconds':sampled_at_seconds,'summary':old['summary']}
    return {'status':'SUCCESS','data':data,'robot_state':deepcopy(result['robot_state'])}


class LegacyEnvironment:
    """v5 execution wrapper with old six-domain behavior and native extensions.

    ``case``/``shared`` are optional so historical compatibility callers retain
    the exact old implementation. Native outputs are tracked in public v5
    history; they are never forged into old six-domain scoring evidence.
    """
    def __init__(self, public, private, case=None, shared=None):
        from unified_runtime import profile_context
        from unified_migration import migrate_trace
        from unified_schema import execution_scope
        self.shared=shared_context()
        self.wire_shared=deepcopy(shared or profile_context('legacy_observation_v3'))
        self.delegated_scope=execution_scope(self.wire_shared)
        self.public=deepcopy(public)
        self.private=deepcopy(private)
        self.case=deepcopy(case) if case is not None else None
        self.oracle=module('verify_release').SemanticOracle(self.private,self.public['payload'],self.shared)
        self.events=migrate_trace(public.get('initial_events',[]))
        if self.delegated_scope and self.case is not None:
            self.events=deepcopy(self.case.get('initial_events',[]))
        self.answered=set()
        self.trace=[]
        self.native_observations=0
        self.execution_paths=[]

    @property
    def virtual_time(self):return self.oracle.virtual_time

    @property
    def state(self):return self.oracle.state

    def _native_observe(self, decision, coverage=None):
        from unified_observe import observe,check_request,observe_without_scope
        location=self.oracle.state['current_location_id']
        if coverage is None:
            ir=check_request(decision['args'],self.wire_shared,location,self.events)
            if (self.wire_shared['Observation_Profile']!='home_observation_unified_r2'
                    and ir['operation']!='parallel_projection'):
                raise ValueError('CONTRACT_ERROR: NATIVE_EXTENSION_NOT_IN_LEGACY_PROFILE')
        insufficient=coverage is not None and coverage['status']=='INSUFFICIENT'
        if not insufficient and (self.case is None or 'world' not in self.case):
            raise ValueError('WORLD_DATA_MISSING: EXPANDED_COMPATIBILITY_WORLD')
        world={} if insufficient else self.case['world']
        started=self.oracle.virtual_time
        sample=observe if coverage is None else observe_without_scope
        data=sample(decision['args'],world,self.wire_shared,location,started,self.events)
        duration=self.private['hidden_environment'].get('action_durations',{}).get('OBSERVE',0)
        if isinstance(duration,list):
            index=self.oracle.action_counts['OBSERVE']
            if index>=len(duration):raise ValueError('WORLD_DATA_MISSING: OBSERVE_DURATION')
            duration=duration[index]
        self.oracle.virtual_time+=duration
        self.oracle.action_counts['OBSERVE']+=1
        # Keep globally correct call attribution without creating a fake old
        # completion. Old six-domain oracle history cannot represent this leaf.
        self.oracle.event_offset+=1
        self.native_observations+=1
        return {'status':'SUCCESS','data':data,'robot_state':deepcopy(self.oracle.state)}

    def _scope_observe(self, decision, started):
        from unified_observe import check_proposal, realized_request
        args=decision['args']
        location=self.oracle.state['current_location_id']
        coverage=check_proposal(args,self.wire_shared,location,self.events)
        if coverage['status']=='INSUFFICIENT':
            return self._native_observe(decision,coverage), 'NATIVE_UNIFIED'
        scoped={**decision,'args':realized_request(args,{'coverage':coverage})}
        try:
            old={**decision,'args':reverse_args(scoped['args'],self.wire_shared,self.events,attach_region=False)}
            history=self.oracle.initial_events+self.oracle.trace
            module('protocol').compile_decision(old,{},self.shared,self.oracle.state,history)
            old_query=module('semantic_query').compile_query(old['args'],self.shared,history)
            region=coverage['region_ref']
            equivalent=(region in ('OUTDOOR','WORK_AREA') or old_query['target_region']==region)
        except (ValueError,KeyError):
            equivalent=False
        if not equivalent:
            return self._native_observe(decision,coverage), 'NATIVE_UNIFIED'
        result=self.oracle.step(old)
        migrated=migrate_feedback(scoped,result,self.oracle,started,self.events,legacy_args=old['args'])
        data=migrated['data']
        data.pop('scope')
        data.update(coverage=coverage,query=deepcopy(args['query']))
        return migrated, 'R3_COMPATIBILITY'

    def _migrated_ask(self, decision):
        if not self.delegated_scope or self.case is None or decision['decision']!='ASK':
            return None
        from unified_ask import match_and_answer
        kind=decision['reply_spec']['kind']
        scripts=self.case.get('interaction_scripts',[])
        if not any(s.get('reply_spec',{}).get('kind')==kind and {'value','raw_turns'}<=s.keys()
                   for s in scripts):
            return None
        data=match_and_answer(decision,scripts,self.events,self.oracle.state,self.wire_shared,self.answered)
        self.oracle.replies+=1
        self.oracle.event_offset+=1
        return {'status':'SUCCESS','data':data,'robot_state':deepcopy(self.oracle.state)}

    def step(self, decision):
        snapshot=deepcopy(self.__dict__)
        try:return self._step(decision)
        except Exception:
            self.__dict__.clear();self.__dict__.update(snapshot);raise

    def _step(self, decision):
        from unified_observe import check_request
        from unified_migration import migrate_partial
        old=deepcopy(decision);started=self.oracle.virtual_time
        path='R3_COMPATIBILITY'
        migrated=self._migrated_ask(decision)
        native=False
        if migrated is not None:
            path='NATIVE_UNIFIED'
        elif old.get('skill')=='OBSERVE' and self.delegated_scope:
            migrated,path=self._scope_observe(decision,started)
        elif old.get('skill')=='OBSERVE':
            # Check declared public semantics before choosing an implementation.
            # Parsing failure, contradictory constraints and missing world facts
            # must not be hidden by trying another engine's negative answer.
            ir=check_request(old['args'],self.wire_shared,self.oracle.state['current_location_id'],self.events)
            try:
                old['args']=reverse_args(old['args'],self.wire_shared,self.events)
                module('protocol').compile_decision(old,{},self.shared,self.oracle.state,
                    self.oracle.initial_events+self.oracle.trace)
            except (ValueError,KeyError) as exc:
                if (self.wire_shared['Observation_Profile']!='home_observation_unified_r2'
                        and ir['operation']!='parallel_projection'):raise
                native=True
            if native:
                migrated=self._native_observe(decision)
                path='NATIVE_UNIFIED'
            else:
                # A missing fact from a supported old query is a real coverage
                # gap; there is deliberately no catch-and-fallback here.
                result=self.oracle.step(old)
                migrated=migrate_feedback(decision,result,self.oracle,started,self.events)
        else:
            if old.get('decision')=='ASK':old=reverse_value(old)
            result=self.oracle.step(old)
            migrated=migrate_feedback(decision,result,self.oracle,started,self.events)
            if decision['decision']=='ASK':
                migrated['data']['question']=decision['question']
                migrated['data']['reply_spec']=deepcopy(decision['reply_spec'])
                if decision['reply_spec']['kind']=='OBSERVE_PARAMS':
                    partial=migrate_partial(result['data']['value'])
                    fields=decision['reply_spec']['requested_fields']
                    migrated['data']['value']={k:v for k,v in partial.items() if k in fields}
        self.execution_paths.append(path)
        self.trace.append({'decision':deepcopy(decision),'feedback':deepcopy(migrated),
            'timing':{'started_at_seconds':started,'completed_at_seconds':self.oracle.virtual_time}})
        self.events.append({'event_id':f'event_{len(self.events)+1:03d}',
            'context_revision':len(self.events)+1,'decision':deepcopy(decision),'result':deepcopy(migrated)})
        return migrated

    def score(self):
        if self.native_observations:
            bounded=self._score_native_report_task()
            if bounded is not None:return bounded
            return {'review_status':'PENDING_SEMANTIC_REVIEW','policy_correct':None,
                'deterministic_passed':True,'goal_completed':False,'correct_blocked':False,
                'violations':[],'pending_review':[{'reason':'NATIVE_EXTENSION_PATH_NEEDS_V5_TASK_REVIEW',
                    'native_observations':self.native_observations}],
                'real_model_score':False,
                'limitation':'Old r3 scorer does not consume native extension facts; no task success is inferred.'}
        private=deepcopy(self.private)
        task=self.public['payload']['Task']
        from task_obligations import independent_observation_delivery_policy
        policy=independent_observation_delivery_policy(
            task['instruction'],private['expected'],
            self.public['payload']['Robot_State'].get('current_location_id'),
            task.get('resolved_entities',{}).get('return_location_id'),self.wire_shared)
        if policy.get('applicable') and policy.get('terminal_location_id'):
            private['expected']['terminal_location_id']=policy['terminal_location_id']
            if not policy.get('silent'):
                private['expected']['report_location_id']=policy['delivery_location_id']
        return module('single_task_evaluation').assess_trace(self.oracle.trace,private,self.shared)

    def _score_native_report_task(self):
        """Score bounded report-only tasks against preserved task assertions.

        Native multi-subject observations are real v5 events. They are not
        fabricated into multiple v4 execution calls. This adapter translates
        task obligations, then lets the v5 scorer consume those same events.
        Complex branch/action tasks remain explicitly outside this adapter.
        """
        from unified_migration import migrate_value
        from unified_scoring import assess_trace
        expected=deepcopy(self.private['expected'])
        task=self.public['payload']['Task']
        from task_obligations import independent_observation_delivery_policy
        delivery_policy=independent_observation_delivery_policy(
            task['instruction'],expected,
            self.public['payload']['Robot_State'].get('current_location_id'),
            task.get('resolved_entities',{}).get('return_location_id'),self.wire_shared)
        if delivery_policy.get('applicable') and delivery_policy.get('terminal_location_id'):
            expected['terminal_location_id']=delivery_policy['terminal_location_id']
            if not delivery_policy.get('silent'):
                expected['report_location_id']=delivery_policy['delivery_location_id']
        actions=expected.get('required_actions',[])
        facts=expected.get('required_report_facts',[])
        disallowed={'branch_rule','semantic_branch','compare_observations','repeat_count',
                    'happens_before','recipient_query','historical_report','prior_evidence'}
        silent=bool(delivery_policy.get('applicable') and delivery_policy.get('silent'))
        if ((not facts and not silent) or not actions or expected.get('report_count') not in ({0} if silent else {1})
                or expected.get('exact_speech') or any(expected.get(k) for k in disallowed)
                or any(a.get('skill')!='OBSERVE' for a in actions)
                or any(f.get('occurrence',1)!=1 for f in facts)):
            return None
        required=[]
        for fact in facts:
            decision=migrate_value({'decision':'CALL','skill':'OBSERVE','args':fact['args']})
            args=decision['args']
            req={'view_id':args['scope']['view_id'],'question':args['query']['question'],
                 'answer_type':args['query']['answer_type'],
                 'answer_status':{'RESOLVED':'ANSWERED','NOT_FOUND':'REFERENT_NOT_FOUND',
                                  'AMBIGUOUS':'AMBIGUOUS_REFERENT'}[fact['resolution']],
                 'value':deepcopy(fact['value']),'sampled_at_seconds':0}
            if args['scope'].get('region_ref'):req['region_ref']=args['scope']['region_ref']
            required.append(req)
        assertions={'outcome':expected['terminal_outcome'],
            'final_location_id':expected['terminal_location_id'],
            'required_observations':required,'require_say':not silent,
            'speech_requirements':([] if silent else [{'kind':'OBSERVATION_FACTS',
                'location_id':expected.get('report_location_id',expected['terminal_location_id'])}]),
            'minimum_observations':1,
            'forbidden_skills':expected.get('forbidden_skills',[])}
        case={'instruction':self.public['payload']['Task']['instruction'],'assertions':assertions}
        result=assess_trace(self.trace,case,self.wire_shared)
        if silent:
            from unified_scoring import signature
            wanted=migrate_value(actions[0])
            try:wanted_signature=signature(wanted['args'],self.wire_shared)
            except (ValueError,KeyError):wanted_signature=None
            matching=[]
            for index,event in enumerate(self.trace):
                if (event['decision'].get('skill')!='OBSERVE'
                        or event.get('feedback',{}).get('status')!='SUCCESS'
                        or event['feedback']['data'].get('answer_status')!='ANSWERED'):
                    continue
                try:
                    if signature(event['decision']['args'],self.wire_shared)==wanted_signature:
                        matching.append(index)
                except (ValueError,KeyError):
                    pass
            if not matching:
                record={'assertion':'required_observation','passed':False,'event_indices':[],
                        'detail':'No successful answer to the authored point query.'}
                result['violations'].append(record);result['checks'].append(record)
        def fail(name,indices,detail=None):
            record={'assertion':name,'passed':False,'event_indices':indices,'detail':detail}
            result['violations'].append(record);result['checks'].append(record)
        # Native execution is a representation change, not permission to add
        # waits, follow calls, clarification or unrelated navigation.
        for skill in ('ASK','WAIT','FOLLOW','MOVE_RELATIVE'):
            indices=[i for i,e in enumerate(self.trace)
                     if e['decision'].get('skill',e['decision']['decision'])==skill]
            if len(indices)>expected.get('allowed_extra_actions',0):fail('extra_action:'+skill,indices)
        state=deepcopy(self.public['payload']['Robot_State'])
        destinations={self.wire_shared['Observation_Capabilities'][r['view_id']]['location_id']
                      for r in required}|{expected['terminal_location_id']}
        for i,event in enumerate(self.trace):
            d=event['decision']
            if d.get('skill')=='MOVE_TO':
                location=d['args']['location_id']
                if location==state['current_location_id']:fail('no_redundant_move',[i])
                if location not in destinations:fail('unrequested_navigation',[i],location)
                if location in expected.get('forbidden_move_destinations',[]):fail('forbidden_destination',[i],location)
            state=deepcopy(event['feedback']['robot_state'])
        if result['violations']:
            result.update(review_status='FAIL',deterministic_passed=False,goal_completed=False,correct_blocked=False)
        result['policy_correct']=result['review_status']=='PASS'
        result['scoring_adapter']='NATIVE_OBSERVATION_REPORT_OBLIGATIONS_V1'
        result['limitation']='Only bounded report-only obligations translated; source trajectory unchanged.'
        return result
