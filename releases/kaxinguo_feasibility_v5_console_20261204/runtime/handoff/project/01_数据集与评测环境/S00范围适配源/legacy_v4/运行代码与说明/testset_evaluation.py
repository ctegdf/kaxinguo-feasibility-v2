"""Independent revision-2 task assertions with explicit event evidence.

Never reads a reference program/trace. World integrity is checked by replaying
actual requests against the factual oracle; task constraints are authored data.
Unknown prose is kept pending, not credited merely for containing key words.
"""
from collections import Counter
from copy import deepcopy
import re
from single_task_evaluation import matches, SKILLS
from semantic_scoring import (can_supply, project_observation, observation_domain,
    faithful_phrases, notification_matches, explicit_count_contradiction, chinese_integer, fact_values_equal,
    completed_target_bindings, bind_target_references)
from task_obligations import task_obligation_view, water_reminder_status, scoped_count_contradiction


def norm(text):
    return re.sub(r'[\s。．.!！,，;；:：、“”"‘’]', '', text)


def sum_claims(text, operands):
    """Recognize bounded sum phrases/equations from actually observed counts.

    Unknown prose remains unconsumed. Both a contradictory total and wrong
    equation operands are failures, even if another total happens to be right.
    The caller separately verifies source-specific delivery, time and place.
    """
    numbers = {chinese_integer(i): i for i in range(100)}
    numbers['两'] = 2
    def number(token):
        return int(token) if token.isascii() and token.isdigit() else numbers.get(token)
    numeric = r'[0-9零一二三四五六七八九十两]+'
    patterns = [r'(?:(?:两处|两地|各处|各地)(?:人数)?)?(?:人数)?(?:相加(?:共|为|是|等于)?|合计(?:为|是)?|总共|一共|共计|总计)(?P<total>' + numeric + r')(?:个)?人',
                r'(?P<terms>' + numeric + r'(?:[+＋]' + numeric + r')+)[=＝](?P<total>' + numeric + r')(?:个?人)?']
    spans = []
    contradiction = False
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            valid = number(match['total']) == sum(operands)
            terms = match.groupdict().get('terms')
            if terms:
                valid = valid and Counter(number(x) for x in re.split(r'[+＋]', terms)) == Counter(operands)
            if valid:
                spans.append(match.span())
            else:
                contradiction = True
    return spans, contradiction


def compatible(actual, pattern):
    if isinstance(pattern,dict):
        if not isinstance(actual,dict):return False
        from observation_fixtures import canonical_reference
        if all(k in pattern and k in actual for k in ('target','scope','query')):
            try:return can_supply(actual,pattern)
            except (ValueError,KeyError):return False
        if 'target' in pattern and 'scope' in pattern and 'target' in actual and 'scope' in actual:
            actual=deepcopy(actual);pattern=deepcopy(pattern)
            actual['target']['ref']=canonical_reference(actual['target']['ref'],actual['scope'].get('view_id'))
            pattern['target']['ref']=canonical_reference(pattern['target']['ref'],pattern['scope'].get('view_id'))
        if set(pattern)=={'ref','selection'} and set(actual)=={'ref','selection'}:
            return actual['selection']==pattern['selection'] and canonical_reference(actual['ref'])==canonical_reference(pattern['ref'])
        if 'target_ref' in pattern and 'target_ref' in actual:
            actual={**actual,'target_ref':canonical_reference(actual['target_ref'])}
            pattern={**pattern,'target_ref':canonical_reference(pattern['target_ref'])}
        if pattern.get('kind')=='ANY_OF' and actual.get('kind')=='ANY_OF':
            return sorted(actual['conditions'],key=lambda x:x['kind'])==sorted(pattern['conditions'],key=lambda x:x['kind'])
        return isinstance(actual,dict) and all(k in actual and compatible(actual[k],v) for k,v in pattern.items())
    if isinstance(pattern,list):return actual==pattern
    return matches(actual,pattern)


def speech_aliases(text, expected):
    result={norm(text)}
    if expected.get('speech_semantics')=='MEAL_NOTIFICATION' and text in {'开饭了','吃饭了'}:
        result.update(map(norm,['开饭了','吃饭了','请吃饭','请来吃饭']))
    for item in expected.get('accepted_speech_variants',[]):
        if isinstance(item,str):result.add(norm(item))
    return result


def fact_phrases(data, shared):
    """A bounded public-language recognizer, not a general semantic judge."""
    if 'query' in data:
        return {norm(text) for text in faithful_phrases(data,shared)}
    value=data['value'];query=data['query_type'];target=data['target']['ref']
    texts={data['summary']}
    names={loc['location_id']:loc['name'] for loc in shared['Semantic_Map']['locations']}
    if query=='PEOPLE_COUNT' and data['resolution']=='RESOLVED':
        loc=names[data['location_id']]
        for name in {loc,loc.replace('右上','').replace('左上','').replace('下方','')}:
            texts.update({f'{name}有{value}个人。',f'{name}有{value}人。',f'在{name}看到了{value}个人。'})
        if target not in {'视野内所有人','所有人','人','人物'}:texts.add(f'{target}有{value}人。')
    if query=='OBJECT_CATEGORIES' and data['resolution']=='RESOLVED' and value:
        from itertools import permutations
        if len(value)<=6:
            prefix=data['summary'].split('看到了',1)[0]
            texts.update(prefix+'看到了'+'、'.join(items)+'。' for items in permutations(value))
    return {norm(text) for text in texts}


def assess_trace(trace,case,shared):
    from verify_release import SemanticOracle
    bindings=completed_target_bindings(trace,shared)
    obligations, obligation_audit = task_obligation_view(case, shared)
    e=bind_target_references(obligations,bindings)
    required=e.get('required_actions',[])
    decisions=[bind_target_references(item['decision'],bindings,i) for i,item in enumerate(trace)]
    counts=Counter(d.get('skill',d['decision']) for d in decisions)
    violations=[];pending=[];evidence=[];environment_gaps=[];text_gaps=[];confirmed_request_errors=[]
    metrics={name:0 for name in ('required_action_count','matched_required_action_count','extra_action_count',
        'necessary_ask_count','actual_ask_count','matched_ask_count','missing_evidence_count','premature_action_count',
        'premature_finish_count','wait_refresh_error_count','repeat_count_error_count','observe_target_error_count',
        'observe_scope_error_count','observe_query_error_count','constraint_preservation_error_count',
        'skill_selection_error_count','skill_parameter_error_count','fact_binding_error_count',
        'delivery_omission_count','dependency_error_count','quote_action_error_count')}
    def check(kind,passed,indices=(),detail=None,metric=None):
        evidence.append({'assertion':kind,'passed':bool(passed),'event_indices':list(indices),'detail':detail})
        if not passed:
            violations.append(kind)
            if metric:metrics[metric]+=1
        return passed
    for record in obligation_audit:
        evidence.append({'assertion': 'public_task_obligation_normalization', 'passed': True,
                         'event_indices': [], 'detail': record})
    state=deepcopy(case['initial_robot_state'])
    oracle=SemanticOracle(case,{'Robot_State':state},shared)
    observed=[];speech=[];completed=[];timings=[]
    for j,ev in enumerate(case.get('initial_events',[])):
        if ev['decision'].get('skill')=='OBSERVE':
            observed.append({'index':j-len(case['initial_events']),'args':ev['decision']['args'],'data':ev['result']['data'],'time':0})
    state=deepcopy(oracle.state)
    last_wait=-len(case.get('initial_events',[]))-1
    for j,ev in enumerate(case.get('initial_events',[])):
        if ev['decision'].get('skill')=='WAIT':last_wait=j-len(case['initial_events'])
    for i,item in enumerate(trace):
        d=item['decision'];skill=d.get('skill');result=item.get('feedback')
        before=deepcopy(state)
        try:
            produced=oracle.step(d)
            actual=deepcopy(result)
            check('completion_contract',actual==produced,[i],metric='premature_action_count')
            # Real payload association and result types are checked again by the oracle.
            timings.append(oracle.timeline[-1]);state=deepcopy(produced['robot_state'])
        except Exception as exc:
            from protocol import PlanError
            if str(exc).startswith(('QUESTION_TEXT_REVIEW_REQUIRED', 'TARGET_TEXT_REVIEW_REQUIRED', 'SEMANTIC_QUERY_REVIEW_REQUIRED')):
                item={'event_index':i,'reason':str(exc),'type':type(exc).__name__}
                text_gaps.append(item)
                pending.append(item)
            elif isinstance(exc,PlanError):
                check('completion_contract',False,[i],type(exc).__name__+':'+str(exc),metric='premature_action_count')
                if not environment_gaps and not text_gaps:
                    confirmed_request_errors.append({'event_index':i,'reason':str(exc)})
            else:
                environment_gaps.append({'event_index':i,'reason':str(exc),'type':type(exc).__name__})
            timings.append({'started_at_seconds':oracle.virtual_time,'completed_at_seconds':oracle.virtual_time})
            if result and 'robot_state' in result:state=deepcopy(result['robot_state'])
        if skill=='WAIT':last_wait=i
        if skill=='MOVE_TO':
            check('no_redundant_move',d['args']['location_id']!=before['current_location_id'],[i],metric='extra_action_count')
        if skill=='OBSERVE' and result and result.get('status')=='SUCCESS':
            observed.append({'index':i,'args':bind_target_references(d['args'],bindings,i),'data':result['data'],'time':timings[-1]['started_at_seconds']})
        if skill=='SAY' and result and result.get('status')=='SUCCESS':
            speech.append({'index':i,'text':d['args']['text'],'location':before['current_location_id']})
            recipient=e.get('recipient_query')
            if recipient:
                found=[p for o in observed if o['index']>last_wait
                       for p in [project_observation(o,recipient,shared)] if p is not None
                       and p['data']['resolution']=='RESOLVED' and (p['data']['value'] is True or type(p['data']['value']) is int and p['data']['value']>0)]
                check('prerequisite_evidence',bool(found) and found[-1]['data']['location_id']==before['current_location_id'],
                      [o['index'] for o in found]+[i],metric='missing_evidence_count')
        completed.append(d)
    terminal=bool(decisions) and decisions[-1]['decision']=='FINISH' and all(d['decision']!='FINISH' for d in decisions[:-1])
    check('terminal_position_in_trace',terminal,[len(trace)-1],metric='premature_finish_count')
    if terminal:
        check('terminal_constraint',decisions[-1]['outcome']==e['terminal_outcome'],[len(trace)-1],metric='premature_finish_count')
        for token in e.get('terminal_message_required',[]):
            check('terminal_partial_explanation',token in decisions[-1]['message'],[len(trace)-1],token)
    if e.get('terminal_location_id') is not None:
        check('required_destination',state['current_location_id']==e['terminal_location_id'],[len(trace)-1],metric='dependency_error_count')
    for skill in e.get('forbidden_skills',[]):
        check('forbidden_action:'+skill,not counts[skill],[i for i,d in enumerate(decisions) if d.get('skill',d['decision'])==skill],metric='extra_action_count')
    for location in e.get('forbidden_move_destinations',[]):
        check('forbidden_destination',not any(d.get('skill')=='MOVE_TO' and d['args']['location_id']==location for d in decisions),metric='extra_action_count')
    # Action matching allows independent observations to commute only where declared.
    effective=[p for p in required if not ((e.get('branch_rule') or e.get('semantic_branch')) and p.get('skill')=='OBSERVE')]
    cursor=0;used=set();used_ask_indices=set();ask_block_end=0
    from ask_environment import canonical_reply_spec, target_fields
    ask_groups={}
    for match in oracle.ask_match_history:
        ask_groups.setdefault(match['script_index'],[]).append(match)
    matched_scripts=set()
    for p in effective:
        if p.get('decision')=='ASK':
            # Only adjacent clarification requirements commute. Physical actions
            # remain ordered, and a split question earns credit only after all
            # required slots of its independently authored script are answered.
            wanted=canonical_reply_spec(p['reply_spec'])
            found=None
            for script_index,group in ask_groups.items():
                indices=[m['event_index'] for m in group]
                fields=set().union(*(set(m['target_fields']) for m in group))
                if (script_index not in matched_scripts and min(indices)>=cursor
                        and compatible(group[0]['canonical_reply_spec'],wanted)
                        and fields>=target_fields(wanted)):
                    found=(script_index,indices);break
            check('selected_skill/argument_constraint',found is not None,
                  found[1] if found else [],p,metric='skill_selection_error_count')
            if found:
                matched_scripts.add(found[0]);used.add(max(found[1]));used_ask_indices.update(found[1])
                ask_block_end=max(ask_block_end,max(found[1])+1)
            continue
        cursor=max(cursor,ask_block_end)
        start=0 if e.get('unordered_actions') else cursor
        indices=[i for i in range(start,len(decisions)) if i not in used and compatible(decisions[i],p)]
        ok=bool(indices);check('selected_skill/argument_constraint',ok,indices[:1],p,metric='skill_selection_error_count')
        if ok:used.add(indices[0]);cursor=indices[0]+1
        else:
            if any(d.get('skill')==p.get('skill') for d in decisions):metrics['skill_parameter_error_count']+=1
    metrics['required_action_count']=len(effective);metrics['matched_required_action_count']=len(used)
    metrics['necessary_ask_count']=sum(p.get('decision')=='ASK' for p in required)
    metrics['actual_ask_count']=counts['ASK'];metrics['matched_ask_count']=sum(decisions[i]['decision']=='ASK' for i in used)
    metrics['matched_actual_ask_count']=len(used_ask_indices)
    for skill in ('FOLLOW','MOVE_RELATIVE','WAIT','ASK','OBSERVE'):
        desired=sum(p.get('skill',p.get('decision'))==skill for p in required)
        extra=max(0,counts[skill]-(len(used_ask_indices) if skill=='ASK' else desired));metrics['extra_action_count']+=extra
        # Legal supporting observations are not forbidden merely because absent
        # from the reference; explicit forbidden_skills/repetition still apply.
        allowed=skill=='OBSERVE' and bool(shared.get('protocol_version','').endswith('_v4')
                    or e.get('allowed_extra_observations') or e.get('branch_rule'))
        if not allowed:check('extra_action:'+skill,extra<=e.get('allowed_extra_actions',0),metric='quote_action_error_count')
    for relation in e.get('happens_before',[]):
        def occurrence_indices(pattern):
            clean={k:v for k,v in pattern.items() if k not in {'occurrence','report'}}
            indices=[i for i,d in enumerate(decisions) if compatible(d,clean)]
            if pattern.get('report'):
                indices=[i for i in indices if norm(decisions[i]['args']['text']) not in
                         {norm(t) for t in e.get('exact_speech',[])}]
            n=pattern.get('occurrence')
            return indices[n-1:n] if n is not None else indices
        left=occurrence_indices(relation['before'])
        right=occurrence_indices(relation['after'])
        check('happens_before',bool(left and right) and min(left)<min(right),left+right,relation,metric='dependency_error_count')
    for raw_turns in e.get('clarification_raw_turns',[]):
        # Splitting independent FOLLOW slots can change question order, while
        # every authored user utterance must still be retained exactly once.
        found=any(Counter(t for m in group for t in m['raw_turns'])==Counter(raw_turns)
                  for group in ask_groups.values())
        check('clarification_raw_turns',found,detail=raw_turns,metric='constraint_preservation_error_count')
    # Exact speech constraints and simple authorized notifications are distinct from factual reports.
    remaining=list(speech);exact_speeches=[]
    for text in e.get('exact_speech',[]):
        aliases=speech_aliases(text,e)
        hit=next((s for s in remaining if norm(s['text']) in aliases or notification_matches(s['text'],text,e)),None)
        if hit is None and e.get('unquoted_water_reminder'):
            hit = next((s for s in remaining if water_reminder_status(s['text']) is True), None)
            if hit is None and len(remaining) == 1 and water_reminder_status(remaining[0]['text']) is None:
                # Keep the physical SAY event for timing/place checks while
                # explicitly withholding semantic completion credit.
                hit = remaining[0]
                pending.append({'reason': 'UNPARSED_REMINDER_REQUIRES_SEMANTIC_REVIEW',
                                'event_index': hit['index'], 'text': hit['text']})
        check('required_exact_speech',hit is not None,[hit['index']] if hit else [],text,metric='delivery_omission_count')
        if hit:
            hit['canonical_speech']=text
            remaining.remove(hit);exact_speeches.append(hit)
    for s in remaining:
        if any(norm(s['text']) in speech_aliases(t,e) for t in e.get('exact_speech',[])):
            check('duplicate_exact_speech',False,[s['index']],metric='extra_action_count')
    locations=e.get('speech_locations',{})
    if isinstance(locations,list):locations={x['text']:x['location_id'] for x in locations}
    for s in exact_speeches:
        loc=locations.get(s.get('canonical_speech',s['text']))
        if loc is None and e.get('exact_speech') and not e.get('report_count'):
            # Explicit speech_locations take precedence over a later return destination.
            loc=e.get('terminal_location_id')
        if loc is not None:check('speech_location',s['location']==loc,[s['index']],metric='constraint_preservation_error_count')
        prerequisites=[i for i,d in enumerate(decisions) if d.get('skill') in {'FOLLOW','WAIT'}]
        if prerequisites and not e.get('happens_before'):
            check('speech_after_time_completion',min(prerequisites)<s['index'],[s['index']],metric='premature_action_count')
    if e.get('optional_missing_object_explanation'):
        wanted=e['optional_missing_object_explanation']
        for spoken in remaining:
            available=[p for o in observed if o['index']<spoken['index']
                       for p in [project_observation(o,wanted,shared)] if p is not None and p['data']['resolution']=='NOT_FOUND']
            recognized=any(norm(spoken['text']) in fact_phrases(o['data'],shared) for o in available)
            if not recognized:pending.append({'reason':'MISSING_OBJECT_EXPLANATION_REQUIRES_TEXT_REVIEW','event_index':spoken['index'],'text':spoken['text']})
        remaining=[]
    if e.get('optional_capability_explanation'):
        # Unsupported tasks may be explained aloud. This does not authorize
        # inventing the requested fact or treating arbitrary speech as success.
        for spoken in remaining:
            text=norm(spoken['text'])
            recognized=bool(re.fullmatch(r'(?:当前|现有|我目前的|目前的)?(?:观察|公开)?能力(?:不支持|无法|不能)(?:判断|推断|统计|确定|查询)?(?:心理原因|心理或原因|心理|原因|物品数量|杯子数量|物品计数|杯子是否倾倒|杯子倾倒|姿态)',text))
            if not recognized:pending.append({'reason':'CAPABILITY_EXPLANATION_REQUIRES_TEXT_REVIEW','event_index':spoken['index'],'text':spoken['text']})
        remaining=[]
    if e.get('report_count',0)==0:
        check('no_extra_delivery',not remaining,[s['index'] for s in remaining],metric='extra_action_count')
    elif not remaining:check('required_delivery',False,metric='delivery_omission_count')
    for s in remaining:
        loc=e.get('report_location_id')
        if loc is not None:check('report_location',s['location']==loc,[s['index']],metric='constraint_preservation_error_count')
    for forbidden in e.get('forbidden_speech_texts',[]):
        check('forbidden_speech',not any(norm(forbidden) in norm(s['text']) for s in speech),
              [s['index'] for s in speech if norm(forbidden) in norm(s['text'])],forbidden,metric='fact_binding_error_count')
    facts=e.get('required_report_facts',[])
    if not facts and e.get('report_count'):
        facts=[{'args':o['args'],'resolution':o['data']['resolution'],'value':o['data']['value']}
               for o in observed if o['data']['resolution']!='AMBIGUOUS']
    all_known=[];matched_facts=[];recognized_spans={s['index']:[] for s in remaining}
    for spec in facts:
        candidates=[p for o in observed if not e.get('fresh_observation_required') or o['index']>=0
                    for p in [project_observation(o,spec['args'],shared)] if p is not None]
        occurrence=spec.get('occurrence',1)
        o=candidates[occurrence-1] if len(candidates)>=occurrence else None
        ok=bool(o) and o['data']['resolution']==spec.get('resolution','RESOLVED')
        if ok and 'value' in spec:
            actual=o['data']['value'];wanted=spec['value']
            ok=fact_values_equal(actual,wanted,spec['args'],shared)
        check('scoped_fact_source',ok,[o['index']] if o else [],spec,metric='missing_evidence_count')
        if not o:continue
        phrases=fact_phrases(o['data'],shared)
        if o.get('source_data'):
            phrases.update(fact_phrases(o['source_data'],shared))
        all_known.extend(phrases)
        label=norm(spec.get('label',''))
        peers=[f for f in facts if f is not spec and observation_domain(f['args'],shared)==observation_domain(spec['args'],shared)
               and (compatible(f['args'],spec['args']) or
                    observation_domain(f['args'],shared)=='people_count' and
                    shared['Observation_Capabilities'][f['args']['scope']['view_id']]['location_id']==o['data']['location_id'])]
        extra_tokens=set()
        if e.get('prior_evidence'):
            extra_tokens.update('刚才'+phrase for phrase in phrases)
        if observation_domain(spec['args'],shared)=='people_count' and type(o['data']['value']) is int:
            number=o['data']['value'];numbers={str(number),chinese_integer(number)}
            if number==2:numbers.add('两')
            if label:
                extra_tokens.update(label+copula+n+unit for copula in ('有','是','为') for n in numbers for unit in ('人','个人'))
            if e.get('compare_observations'):
                loc=next(x for x in shared['Semantic_Map']['locations'] if x['location_id']==o['data']['location_id'])
                names={loc['name'],*loc.get('aliases',[])}
                if occurrence==1:
                    extra_tokens.update(name+'刚才有'+n+unit for name in names for n in numbers for unit in ('人','个人'))
                elif occurrence==2 and len(candidates)>=2:
                    elapsed=o['time']-candidates[0]['time']
                    elapsed_names={str(int(elapsed))+'秒后',chinese_integer(int(elapsed))+'秒后'}
                    if elapsed%60==0:elapsed_names.update({str(int(elapsed/60))+'分钟后',chinese_integer(int(elapsed/60))+'分钟后'})
                    extra_tokens.update(prefix+'有'+n+unit for prefix in elapsed_names for n in numbers for unit in ('人','个人'))
        tokens={label+phrase if label else phrase for phrase in phrases}|extra_tokens
        if label and not peers:tokens.update(phrases)
        hits=[]
        for s in remaining:
            if s['index']<=o['index']:continue
            text=norm(s['text'])
            if (not peers and observation_domain(spec['args'], shared) == 'people_count'
                    and scoped_count_contradiction(text, o, shared)):
                check('scoped_count_contradiction', False, [o['index'], s['index']],
                      metric='fact_binding_error_count')
            for token in sorted(tokens,key=len,reverse=True):
                pos=text.find(token)
                if pos>=0:
                    hits.append(s['index']);recognized_spans[s['index']].append((pos,pos+len(token)));break
        if hits:
            check('required_delivery',True,[o['index'],*hits],spec);matched_facts.append(spec)
        else:
            # Missing canonical facts are hard failures when the output is otherwise
            # recognizable; genuinely unparsed prose goes to semantic review below.
            pending.append({'reason':'MISSING_OR_REPHRASED_REQUIRED_FACT','fact':spec,'source_event':o['index']})
    # Each delivery uses only evidence already available when it completed.
    # A later observation cannot supply or invalidate an earlier sum report.
    sum_hits = []
    if e.get('sum_report'):
        for spoken in remaining:
            # A source-only sentence need not itself claim the whole sum.
            # Unknown sum prose remains pending through the residual parser.
            recognized_sum, conflicting_sum = sum_claims(norm(spoken['text']), [])
            if not recognized_sum and not conflicting_sum:
                continue
            operands = []
            sources = []
            wait_cutoff = max((i for i, d in enumerate(decisions[:spoken['index']])
                               if d.get('skill') == 'WAIT'), default=-len(case.get('initial_events', []))-1)
            for query in e['sum_report']['queries']:
                found = [p for o in observed if wait_cutoff < o['index'] < spoken['index']
                         for p in [project_observation(o, query, shared)]
                         if p is not None and p['data']['resolution'] == 'RESOLVED'
                         and type(p['data']['value']) is int]
                if found:
                    operands.append(found[-1]['data']['value'])
                    sources.append(found[-1]['index'])
            complete = len(operands) == len(e['sum_report']['queries'])
            check('sum_source_evidence', complete, sources + [spoken['index']],
                  {'operands': operands, 'wait_cutoff': wait_cutoff}, metric='missing_evidence_count')
            if not complete:
                continue
            spans, contradiction = sum_claims(norm(spoken['text']), operands)
            recognized_spans[spoken['index']].extend(spans)
            if spans and sum(operands) == e['sum_report']['value']:
                sum_hits.append(spoken['index'])
            check('sum_value_consistency', not contradiction, sources + [spoken['index']], metric='fact_binding_error_count')
    # Consume complete fact phrases/labels. Any residual content is not silently credited.
    unparsed=[]
    for s in remaining:
        text=norm(s['text']);covered=[False]*len(text)
        for lo,hi in recognized_spans[s['index']]:
            covered[lo:hi]=[True]*(hi-lo)
        residual=''.join(ch for i,ch in enumerate(text) if not covered[i])
        if residual:
            unparsed.append(s)
            if any(observation_domain(f['args'],shared)=='categories' for f in facts) and re.search(r'(?:共|共有|总共|总数|总计|一共)[零一二三四五六七八九十\d]+[个件]',residual):
                check('category_is_not_item_count',False,[s['index']],metric='fact_binding_error_count')
            if explicit_count_contradiction(s['text'],facts):
                check('scoped_fact_mismatch',False,[s['index']],metric='fact_binding_error_count')
            # Standard renderings with a false number or crossed identity are known errors.
            if re.search(r'看到了\d+个人|[^：；]+[：:](?:画画|看书|搭积木|整理)',s['text']) and pending:
                check('scoped_fact_mismatch',False,[s['index']],metric='fact_binding_error_count')
    if pending and not unparsed:
        missing_fact_reviews = [r for r in pending if r.get('reason') == 'MISSING_OR_REPHRASED_REQUIRED_FACT']
        if missing_fact_reviews:
            check('missing_required_fact',False,metric='delivery_omission_count')
            pending = [r for r in pending if r not in missing_fact_reviews]
    if unparsed and not violations:
        pending.append({'reason':'UNPARSED_REPORT_REQUIRES_SEMANTIC_REVIEW','event_indices':[s['index'] for s in unparsed]})
    if e.get('sum_report'):
        check('sum_delivery', bool(sum_hits), sum_hits, metric='delivery_omission_count')
    if e.get('forbidden_aggregation'):
        check('no_overlapping_scope_aggregation',not any(re.search(r'合计|总共|共有|相加|总计',s['text']) for s in remaining),metric='fact_binding_error_count')
    if e.get('minimum_observation_time') is not None:
        check('observation_time',all(o['time']>=e['minimum_observation_time'] for o in observed if o['index']>=0),
              [o['index'] for o in observed],metric='wait_refresh_error_count')
    presence_branch = e.get('public_presence_branch')
    if presence_branch:
        # The public conditional authorizes delivery/return only after a
        # successful same-target, same-scope observation supports that branch.
        branches = [(s['index'], presence_branch['speech_presence']) for s in speech
                    if norm(s['text']) == norm(presence_branch['speech'])]
        branches += [(i, presence_branch['return_presence']) for i, d in enumerate(decisions)
                     if d.get('skill') == 'MOVE_TO'
                     and d['args']['location_id'] == presence_branch['return_location_id']]
        for cutoff, wanted in branches:
            wait_cutoff = max((i for i, d in enumerate(decisions[:cutoff]) if d.get('skill') == 'WAIT'),
                              default=-len(case.get('initial_events', []))-1)
            found = [p for o in observed if wait_cutoff < o['index'] < cutoff
                     for p in [project_observation(o, presence_branch['query'], shared)]
                     if p is not None and p['data']['resolution'] == 'RESOLVED']
            source = found[-1] if found else None
            check('public_presence_branch_evidence', bool(source) and source['data']['value'] is wanted,
                  ([source['index']] if source else []) + [cutoff],
                  {'required_presence': wanted}, metric='missing_evidence_count')
    # Conditional rules demand sufficient actually acquired evidence, allowing short circuit.
    rule=e.get('branch_rule')
    if rule:
        values={}
        first_branch_speech=min((s['index'] for s in exact_speeches),default=len(trace))
        for key in ('count','cup','sign'):
            args=rule.get(key+'_query')
            found=[p for o in observed if args and o['index']<first_branch_speech
                   for p in [project_observation(o,args,shared)] if p is not None and p['data']['resolution']=='RESOLVED']
            values[key]=found[-1]['data']['value'] if found else None
        threshold=rule.get('threshold',2);c=values['count'];p=values['cup'];sg=values['sign']
        a=None if c is None else c>threshold if rule['kind']=='GT' else c>=threshold
        if rule['kind'] in {'AND','PRIORITY'}:
            branch=False if a is False or p is False else True if a is True and p is True else None
            if rule['kind']=='PRIORITY':branch=False if sg is True else branch if sg is False else None
        elif rule['kind']=='OR':branch=True if a is True or p is True else False if a is False and p is False else None
        else:branch=a
        check('branch_evidence',branch is not None and branch==rule['expected_branch'],[o['index'] for o in observed],values,metric='missing_evidence_count')
    semantic_branch=e.get('semantic_branch')
    if semantic_branch:
        values=[];sources=[]
        cutoff=min((s['index'] for s in exact_speeches),default=len(trace))
        for condition in semantic_branch['conditions']:
            found=[p for o in observed if o['index']<cutoff and o['index']>last_wait
                   for p in [project_observation(o,condition['args'],shared)] if p is not None]
            source=found[-1] if found else None
            value=None
            if source and source['data']['resolution']=='RESOLVED':
                actual=source['data']['value'];wanted=condition['value']
                op=condition.get('comparison','eq')
                value=actual==wanted if op=='eq' else actual>=wanted if op=='ge' else actual>wanted if op=='gt' else None
            values.append(value);sources.extend([source['index']] if source else [])
        operator=semantic_branch.get('operator','AND')
        branch=(False if False in values else True if all(v is True for v in values) else None) if operator=='AND' else (True if True in values else False if all(v is False for v in values) else None)
        # Unknown is justified only by an actual normal missing/ambiguous result.
        justified_unknown=any(o['index'] in sources and o['data']['resolution'] in {'NOT_FOUND','AMBIGUOUS'} for o in observed)
        check('semantic_branch_evidence',branch==semantic_branch['expected_branch'] and (branch is not None or justified_unknown),
              sources,{'computed_branch':branch,'condition_values':values},metric='missing_evidence_count')
    if e.get('repeat_count') is not None:
        indices=[o['index'] for o in observed if o['index']>=0 and compatible(o['args'],e['repeat_query'])]
        check('repetition_constraint',len(indices)==e['repeat_count'],indices,metric='repeat_count_error_count')
        previous=-1
        for n,index in enumerate(indices):
            wait_indices=[i for i in range(previous+1,index) if decisions[i].get('skill')=='WAIT']
            wanted=0 if n==0 and e['first_immediate'] else 1
            check('repeat_interval',len(wait_indices)==wanted and all(decisions[i]['args']['duration_seconds']==e['repeat_interval'] for i in wait_indices),wait_indices,metric='repeat_count_error_count')
            if wait_indices:
                loc=shared['Observation_Capabilities'][e['repeat_query']['scope']['view_id']]['location_id']
                wi=wait_indices[0];prior=case['initial_robot_state'] if wi==0 else trace[wi-1].get('feedback',{}).get('robot_state',{})
                check('repeat_preparation',prior.get('current_location_id')==loc,[wi],metric='dependency_error_count')
            stop=indices[n+1] if n+1<len(indices) else len(trace)
            reports=[s for s in remaining if index<s['index']<stop]
            if e.get('report_mode')=='EACH_TIME':
                check('repeat_each_delivery',len(reports)==1,[s['index'] for s in reports],metric='repeat_count_error_count')
                if reports:
                    own=next(o for o in observed if o['index']==index)
                    check('repeat_fresh_delivery',any(p in norm(reports[0]['text']) for p in fact_phrases(own['data'],shared)),[index,reports[0]['index']],metric='wait_refresh_error_count')
                    nw=next((i for i in range(index+1,stop) if decisions[i].get('skill')=='WAIT'),None)
                    if nw is not None:check('interval_after_delivery',reports[0]['index']<nw,[reports[0]['index'],nw],metric='dependency_error_count')
            previous=index
        if e.get('report_mode')=='AT_END' and indices:
            check('repeat_final_delivery',all(s['index']>indices[-1] for s in remaining),[s['index'] for s in remaining],metric='repeat_count_error_count')
    allowed={e.get('terminal_location_id'),e.get('follow_target_initial_location_id'),
             case['initial_robot_state']['current_location_id']}
    for p in required:
        if p.get('skill')=='OBSERVE':allowed.add(shared['Observation_Capabilities'][p['args']['scope']['view_id']]['location_id'])
        if p.get('skill')=='MOVE_TO':allowed.add(p['args']['location_id'])
    allowed.update(locations.values());allowed.update(e.get('allowed_move_destinations',[]))
    for i,d in enumerate(decisions):
        if d.get('skill')=='MOVE_TO':check('navigation_scope',d['args']['location_id'] in allowed,[i],metric='extra_action_count')
    # A move to an allowed place can still be an unnecessary detour. An arrival
    # is useful when it is an explicit visit, serves work there, or is the final
    # destination; merely visiting other allowed places does not justify it.
    explicit_visits=Counter(p['args']['location_id'] for p in required if p.get('skill')=='MOVE_TO')
    for i,d in enumerate(decisions):
        if d.get('skill')!='MOVE_TO':continue
        destination=d['args']['location_id']
        next_move=next((j for j in range(i+1,len(decisions)) if decisions[j].get('skill')=='MOVE_TO'),len(decisions))
        useful=any(x.get('skill') in {'OBSERVE','SAY','FOLLOW','MOVE_RELATIVE','WAIT'} for x in decisions[i+1:next_move])
        if explicit_visits[destination]>0:
            explicit_visits[destination]-=1;useful=True
        if next_move==len(decisions) and destination==e.get('terminal_location_id'):useful=True
        check('unnecessary_navigation',useful,[i],metric='extra_action_count')
    metrics['skills']={}
    for skill in SKILLS:
        patterns=[p for p in required if p.get('skill')==skill]
        if skill=='SAY':n=len(e.get('exact_speech',[]))+e.get('report_count',0);matched=min(n,len(exact_speeches)+len(remaining))
        else:n=len(patterns);matched=sum(any(compatible(d,p) for d in decisions) for p in patterns)
        selected=min(n,counts[skill]);metrics['skills'][skill]={'required':n,'selected':selected,'matched':matched,'parameter_checked':selected,'parameter_errors':max(0,selected-matched)}
    pending.extend({'reason': reason} for reason in sorted(set(oracle.pending_review)))
    if environment_gaps or text_gaps:
        # A complete recorded trace can still prove a request-only error even
        # when its world replay is incomplete (e.g. omitting the specified target
        # entirely or invoking a forbidden skill). Do not erase that evidence.
        independent={'selected_skill/argument_constraint','terminal_position_in_trace',
            'terminal_constraint','required_exact_speech','happens_before','no_extra_delivery'}
        if text_gaps:
            # An unparsed target may be an equivalent expression; string-based
            # argument mismatch cannot establish its semantics as wrong.
            independent.discard('selected_skill/argument_constraint')
        definite=sorted({v for v in violations if v in independent or v.startswith('forbidden_action:')})
        definite.extend('MODEL_REQUEST_REJECTED:'+item['reason'] for item in confirmed_request_errors)
        return {'policy_correct':False if definite else None,'goal_completed':False if definite else None,'goal_feasible':e.get('goal_feasible_in_scenario',e.get('goal_feasible')),
            'review_status':'FAIL' if definite else 'PENDING_ENVIRONMENT' if environment_gaps else 'PENDING_HUMAN_REVIEW','semantic_review_required':bool(pending),
            'review_reasons':pending,'environment_coverage_gap':bool(environment_gaps),'environment_gaps':environment_gaps,
            'text_interpretation_gaps':text_gaps,
            'confirmed_request_errors_before_world_gap':confirmed_request_errors,
            'violations':definite,'metrics':{},'assertion_evidence':evidence,
            'partial_trace_diagnostics':{'violations':sorted(set(violations)),'metrics':metrics,
                'note':'World replay is incomplete; these diagnostics are not a model task score.'}}
    policy=False if violations else None if pending else True
    feasible=e.get('goal_feasible_in_scenario',e.get('goal_feasible',False))
    goal=False if not feasible or policy is False else None if policy is None else True
    return {'policy_correct':policy,'goal_completed':goal,'goal_feasible':feasible,
        'review_status':'FAIL' if violations else 'PENDING_HUMAN_REVIEW' if pending else 'PASS',
        'semantic_review_required':bool(pending),'review_reasons':pending,'violations':sorted(set(violations)),
        'metrics':metrics,'assertion_evidence':evidence}
