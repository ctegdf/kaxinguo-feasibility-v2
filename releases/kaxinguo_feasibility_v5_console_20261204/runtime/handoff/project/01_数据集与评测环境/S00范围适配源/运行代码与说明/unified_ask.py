"""Public clarification parsing and independently authored reply routing.

Only the current question, public known values/history and requested reply
scripts are read. A script is not permission to change known fields or leak
unasked slots. Raw replies are parsed and checked before a successful event.
"""
from copy import deepcopy
import re
from unified_schema import execution_scope, validate
from unified_observe import compile_query, check_request, normalize, _features, _region


def _error(code):raise ValueError(code)


def _locations(text,shared):
    found=set()
    for loc in shared['Semantic_Map']['locations']:
        if any(name and name in text for name in [loc['location_id'],loc['name'],*loc.get('aliases',[])]):
            found.add(loc['location_id'])
    return found


def _scope(text,spec,shared):
    locations=_locations(text,shared);allowed=spec.get('allowed_view_ids',list(shared['Observation_Capabilities']))
    if len(locations)>1:_error('REPLY_NEEDS_CLARIFICATION: MULTIPLE_LOCATIONS')
    aliases=shared.get('Observation_Scope_Aliases',{})
    named=[(len(alias),view) for alias,view in aliases.items() if alias in text and view in allowed]
    if named:
        view=max(named)[1]
    elif locations:
        location=next(iter(locations));matches=[v for v in allowed if shared['Observation_Capabilities'][v]['location_id']==location]
        if not matches:_error('REPLY_SCOPE_OUTSIDE_ALLOWED_VIEWS')
        default=shared['Default_Observation_Views'].get(location)
        view=default if default in matches else matches[0] if len(matches)==1 else None
        if not view:_error('REPLY_NEEDS_CLARIFICATION: VIEW')
    else:return None
    return {'view_id':view}


def _query(text,known,spec,shared):
    q=re.sub(r'^(?:请|只需要|只想|只|想|希望)?(?:看看|看一下|查看|了解|观察|看)?','',text).strip('，,。.!！?？')
    if not q:return None
    q=re.sub(r'[，,](?:每次|每轮|最后)(?:告诉我|汇报).*$', '',q)
    if re.fullmatch(r'(?:正在|现在)?(?:在)?(?:做什么|干什么|忙什么)',q) and len(known.get('subjects',[]))==1:
        q=known['subjects'][0]['ref']+q
    if q in {'人数','有几个人','几个人','多少人'}:q='当前视野里有几个人'
    elif re.fullmatch(r'.+人数',q):q=q[:-2]+'有几个人'
    if re.search(r'积水|下雨|降雨|是否|有没有|是不是|明亮|关着|开着',q):typ='BOOLEAN'
    elif re.search(r'几个|几件|几种|多少|人数|数量',q):typ='NUMBER'
    elif re.search(r'文字|原文|写了|编号|颜色|显示',q):typ='TEXT'
    elif re.search(r'做什么|忙什么|干什么|外观|衣着|种类|类别|哪些|谁拿',q):typ='LIST'
    else:return None
    query={'question':q+'？','answer_type':typ}
    if execution_scope(shared):
        return query
    scope=known.get('scope') or _scope(q,spec,shared)
    if scope is None:
        # Query intent can be supplied independently before a scope. This is a
        # lexical parse, not a world read or a claim that the view is selected.
        allowed=spec.get('allowed_view_ids',[])
        if not allowed:return query
        scope={'view_id':allowed[0]}
    args={'scope':scope,'query':query}
    if 'subjects' in known:args['subjects']=known['subjects']
    compile_query(args,shared)
    return query


def _target(text,question=''):
    clean=re.sub(r'^(?:只跟着|只跟随|只跟|跟着|跟随|跟)','',normalize(text)).strip('，,。.!！?？')
    if not clean:_error('REPLY_NEEDS_CLARIFICATION: EMPTY_TARGET')
    f=_features(clean)
    # Ellipsis may borrow only the class asked publicly, never a world object.
    if re.fullmatch(r'穿?[红蓝白黑黄绿紫橙灰](?:色)?(?:衣服|衣)?的',clean):
        color=re.search('[红蓝白黑黄绿紫橙灰]',clean)[0]
        return color+'衣孩子' if '孩子' in question else color+'衣人'
    if re.fullmatch(r'(坐着|站着)(?:的)?(?:那位|那个|这位|这个)?',clean):
        noun='女性' if '女性' in question or '她' in question else '男性' if '男性' in question else '人'
        return ('坐着' if '坐着' in clean else '站着')+'的'+noun
    if not any(v for k,v in f.items() if k not in {'category','region'}) and f['category'] is None:
        _error('REPLY_NEEDS_CLARIFICATION: TARGET_REFERENCE')
    return clean


def _semantic_value(key,value,context,shared):
    if key=='scope':return (value['view_id'],_region(value.get('region_ref','')))
    if key=='subjects':return sorted((tuple(sorted(_features(s['ref']).items())),s['binding']) for s in value)
    if key=='query':
        if execution_scope(shared) and 'scope' not in context:
            from unified_observe import _scope_question, _scoped_request
            normalized, region = _scope_question(value['question'])
            grammar = '__ask_query_grammar__'
            args = _scoped_request({'query':value}, grammar, region)
            shared = {**shared, 'Observation_Capabilities': {grammar: {'outdoor':True}}}
            locations = _locations(normalized, shared)
        else:
            args={'scope':context['scope'],'query':value}
            locations = None
        if 'subjects' in context:args['subjects']=context['subjects']
        ir=compile_query(args,shared)
        fields=('operation','property','predicate','relation','region','negated','threshold','comparison','direction')
        return {**{k:ir.get(k) for k in fields},'answer_type':value['answer_type'],
                'entities':[_features(b.get('question_ref',b['ref'])) for b in ir.get('bindings',[])],
                'locations':locations}
    return value


def equivalent(key,left,right,context,shared):
    if left==right:return True
    try:return _semantic_value(key,left,context,shared)==_semantic_value(key,right,context,shared)
    except (ValueError,KeyError,TypeError):return False


def check_question(decision,events,shared):
    validate('decision',decision,shared)
    spec=decision['reply_spec'];q=normalize(decision['question']);kind=spec['kind']
    if kind!='OBSERVE_PARAMS':
        from unified_legacy import module,shared_context
        recognized=module('clarification_contract').check_question(q,spec,shared_context())
        if not recognized:_error('SEMANTIC_REVIEW_REQUIRED: ASK_QUESTION')
        return
    requested=set(spec['requested_fields']);known=spec['known_values']
    if requested & set(known):_error('ASK_KNOWN_REQUESTED_OVERLAP')
    if re.search(r'answer_type|view_id|binding|BOOLEAN|NUMBER|LIST|RECORD',q):_error('ASK_TECHNICAL_ENUM')
    axes=set()
    if re.search(r'哪里|哪个位置|哪个房间|什么地方|什么位置|观察范围|哪处',q):axes.add('scope')
    if re.search(r'哪(?:一)?位|哪一个|哪个孩子|具体对象|观察对象|观察谁|查看谁',q):axes.add('subjects')
    if re.search(r'什么内容|什么信息|哪些(?:具体)?信息|想看什么|观察什么|查看什么|想了解|看什么|(?:看看|查看|观察)[^，,；;？?]*的什么',q):axes.add('query')
    if not axes and not re.search('尚未明确|缺失|缺少|未明确',q):_error('SEMANTIC_REVIEW_REQUIRED: ASK_QUESTION')
    if axes and axes!=requested and not re.search('尚未明确|缺失|缺少|未明确',q):_error('QUESTION_REPLY_SPEC_MISMATCH')
    for e in events:
        d=e.get('decision',{});data=(e.get('result') or e.get('feedback',{})).get('data',{})
        if d.get('decision')=='ASK' and d.get('reply_spec',{}).get('kind')=='OBSERVE_PARAMS':
            if requested & set(data.get('value',{})):_error('KNOWN_VALUE_REQUESTED_AGAIN')
            for key,value in data.get('value',{}).items():
                if key in known and not equivalent(key,known[key],value,{**known,**data['value']},shared):
                    _error('KNOWN_VALUE_CHANGED')


def parse_reply(text,spec,shared,question='',known_values=None):
    if not isinstance(text,str):_error('TEXT_REPLY_REQUIRED')
    text=normalize(text).strip('。.!！?？')
    if not text:_error('REPLY_NEEDS_CLARIFICATION: EMPTY')
    kind=spec['kind']
    if kind!='OBSERVE_PARAMS':
        if kind=='TARGET_REF':return _target(text,question)
        from unified_legacy import module,shared_context
        return module('protocol').normalize_reply(text,spec,shared_context())
    known={**spec.get('known_values',{}),**(known_values or {})}
    requested=set(spec['requested_fields'])
    scope=None if execution_scope(shared) else _scope(text,spec,shared)
    if scope and 'scope' in known and scope['view_id']!=known['scope']['view_id']:_error('KNOWN_VALUE_CHANGED: SCOPE')
    result={}
    if scope and 'scope' in requested:result['scope']=scope
    query=_query(text,{**known,**result},spec,shared)
    if query and 'query' in known and not equivalent('query',query,known['query'],{**known,**result},shared):
        _error('KNOWN_VALUE_CHANGED: QUERY')
    if query and 'query' in requested:result['query']=query
    if 'subjects' in requested and not scope and (not query or execution_scope(shared) and 'query' not in requested):
        target=_target(text,question)
        result['subjects']=[{'name':'subject','ref':target,'binding':'SET' if re.search(r'所有|全部|每个',text) else 'UNIQUE'}]
    if not result:_error('REPLY_NEEDS_CLARIFICATION: REQUESTED_FIELDS')
    return result


def accumulate_reply(raw_turns,spec,shared,question=''):
    if not isinstance(raw_turns,list):_error('RAW_TURNS_ARRAY_REQUIRED')
    kind=spec['kind']
    if kind not in {'OBSERVE_PARAMS','FOLLOW_PARAMS'}:
        value=None
        for raw in raw_turns:
            try:value=parse_reply(raw,spec,shared,question)
            except ValueError as exc:
                if not str(exc).startswith(('REPLY_NEEDS_CLARIFICATION','INTEGER_REPEAT_COUNT_REQUIRED')):raise
        return value
    known=deepcopy(spec['known_values']);values={};hints={};requested=set(spec['requested_fields'])
    for raw in raw_turns:
        try:partial=parse_reply(raw,spec,shared,question,{**known,**hints,**values})
        except ValueError as exc:
            if str(exc).startswith('REPLY_NEEDS_CLARIFICATION'):
                if kind=='OBSERVE_PARAMS' and 'query' in requested and 'subjects' not in requested:
                    f=_features(raw)
                    if f['category'] and not _scope(raw,spec,shared):
                        hints['subjects']=[{'name':'subject','ref':_target(raw,question),'binding':'SET' if re.search('所有|全部',raw) else 'UNIQUE'}]
                continue
            raise
        for key,value in partial.items():
            context={**known,**values,**partial}
            if key in values and not equivalent(key,value,values[key],context,shared):_error('REPLY_CHANGED_FILLED_SLOT')
            if key in known and not equivalent(key,value,known[key],context,shared):_error('KNOWN_VALUE_CHANGED')
            if key in requested:values[key]=value
    if set(values)!=requested:return None
    if kind=='OBSERVE_PARAMS':
        combined={**known,**values}
        if 'scope' in combined and 'query' in combined:
            check_request(combined,shared)
    return values


def _release(script,events,state):
    release=script.get('release_after',{})
    if release.get('location_policy')=='EXACT_LOCATION' and release.get('robot_location_id')!=state['current_location_id']:
        _error('QUESTION_BEFORE_REQUIRED_LOCATION')
    observation_indices=[]
    for requirement in release.get('required_observations',[]):
        hits=[i for i,e in enumerate(events) if e['decision'].get('skill')=='OBSERVE'
              and all(e['result']['data'].get(k)==v for k,v in requirement.items())]
        if not hits:_error('QUESTION_BEFORE_REQUIRED_OBSERVATION')
        observation_indices.extend(hits)
    for requirement in release.get('required_reports',[]):
        cutoff=max(observation_indices,default=-1)
        candidates=[e for i,e in enumerate(events) if i>cutoff and e['decision'].get('skill')=='SAY'
                    and e['result'].get('status')=='SUCCESS']
        if requirement.get('text') is not None:
            wanted=normalize(requirement['text']).rstrip('。！!.')
            candidates=[e for e in candidates if normalize(e['result']['data']['spoken_text']).rstrip('。！!.')==wanted]
        if requirement.get('location_id'):
            candidates=[e for e in candidates if e['result']['robot_state']['current_location_id']==requirement['location_id']]
        if not candidates:_error('QUESTION_BEFORE_REQUIRED_REPORT')


def _parts(script,requested):
    """Select exactly requested slots before exposing any raw user text."""
    per=script.get('per_slot_replies')
    if per:
        rows=[]
        for field in requested:
            if field not in per:return None
            part=per[field];rows.append((field,part['value'],part['raw_turns']))
        return rows
    value=script.get('value')
    if not isinstance(value,dict):return None
    covered=set(value)&set(requested)
    if not covered:return None
    # A whole compound scripted reply cannot be sent for a smaller question.
    if set(value)!=covered:_error('WORLD_DATA_MISSING: ASK_SLOT_REPLY_ROUTING')
    return [(None,{k:deepcopy(v) for k,v in value.items() if k in covered},script.get('raw_turns',script.get('turns',[])))]


def match_and_answer(decision,scripts,events,state,shared,answered):
    check_question(decision,events,shared);spec=decision['reply_spec'];kind=spec['kind']
    candidates=[]
    for index,script in enumerate(scripts):
        authored=script.get('reply_spec',{'kind':script.get('kind')})
        if authored['kind']!=kind:continue
        if kind in {'NUMBER','CHOICE'} and any(authored.get(k)!=spec.get(k) for k in ('quantity','allowed_values') if k in authored):continue
        if kind=='OBSERVE_PARAMS':
            wanted=set(spec['requested_fields']);available=set(script.get('per_slot_replies') or script.get('value',{}))
            if not wanted&available:continue
            for key,value in authored.get('known_values',{}).items():
                if key not in spec['known_values'] or not equivalent(key,spec['known_values'][key],value,{**authored.get('known_values',{}),**spec['known_values']},shared):
                    _error('KNOWN_VALUE_CHANGED_OR_OMITTED')
        candidates.append((index,script))
    if not candidates:_error('UNNECESSARY_QUESTION_NO_MISSING_SLOT')
    turns=[];expected={};used=[]
    if kind=='OBSERVE_PARAMS':
        requested=spec['requested_fields']
        for index,script in candidates:
            available=set(script.get('per_slot_replies') or script.get('value',{}))
            remaining=[f for f in requested if f not in expected and f in available]
            if not remaining:continue
            parts=_parts(script,remaining)
            if not parts:continue
            _release(script,events,state)
            for field,value,raw in parts:
                if not raw or not all(isinstance(x,str) for x in raw):_error('WORLD_DATA_MISSING: ASK_RAW_TURNS')
                fields=[field] if field else list(value)
                for f in fields:
                    if (index,f) in answered:_error('KNOWN_VALUE_REQUESTED_AGAIN')
                expected.update({field:deepcopy(value)} if field else deepcopy(value));turns.extend(raw)
                used.extend((index,f) for f in fields)
        if set(expected)!=set(requested):_error('WORLD_DATA_MISSING: INCOMPLETE_ASK_SCRIPT')
    else:
        index,script=candidates[0];_release(script,events,state)
        if (index,kind) in answered:_error('KNOWN_VALUE_REQUESTED_AGAIN')
        expected=deepcopy(script['value']);turns=deepcopy(script.get('raw_turns',script.get('turns',[])))
        used=[(index,kind)]
    if not turns:_error('WORLD_DATA_MISSING: ASK_RAW_TURNS')
    if kind=='OBSERVE_PARAMS':
        for raw in turns:
            context=deepcopy(spec['known_values'])
            unasked_scope=None if execution_scope(shared) else _scope(normalize(raw),spec,shared)
            if unasked_scope and 'scope' not in spec['requested_fields'] and 'scope' not in context:
                _error('WORLD_DATA_MISSING: UNASKED_SLOT_IN_SCRIPT_REPLY')
            unasked_query=_query(normalize(raw),context,spec,shared)
            if unasked_query and 'query' not in spec['requested_fields'] and 'query' not in context:
                _error('WORLD_DATA_MISSING: UNASKED_SLOT_IN_SCRIPT_REPLY')
    parsed=accumulate_reply(turns,spec,shared,decision['question'])
    if parsed is None:_error('WORLD_DATA_MISSING: INCOMPLETE_ASK_REPLY')
    if kind=='OBSERVE_PARAMS':
        context={**spec['known_values'],**expected}
        if any(not equivalent(k,parsed[k],expected[k],context,shared) for k in expected):_error('SCRIPT_RAW_VALUE_MISMATCH')
    elif kind=='TARGET_REF':
        if _features(_target(parsed,decision['question']))!=_features(_target(expected,decision['question'])):_error('SCRIPT_RAW_VALUE_MISMATCH')
    elif parsed!=expected:_error('SCRIPT_RAW_VALUE_MISMATCH')
    result={'question':decision['question'],'reply_spec':deepcopy(spec),'raw_text':turns[-1],
            'raw_turns':deepcopy(turns),'value':expected}
    answered.update(used)
    return result


def validate_reply_data(decision,data,shared):
    """Check externally delivered ASK feedback against actual raw text."""
    spec=decision['reply_spec'];parsed=accumulate_reply(data['raw_turns'],spec,shared,decision['question'])
    if parsed is None:_error('ASK_INCOMPLETE_REPLY')
    if spec['kind']=='OBSERVE_PARAMS':
        if set(data['value'])!=set(spec['requested_fields']):_error('ASK_INCOMPLETE_OR_EXCESS_FIELDS')
        context={**spec['known_values'],**data['value']}
        if any(not equivalent(k,parsed[k],data['value'][k],context,shared) for k in parsed):_error('ASK_RAW_VALUE_MISMATCH')
    elif spec['kind']=='TARGET_REF':
        if _features(_target(parsed,decision['question']))!=_features(_target(data['value'],decision['question'])):_error('ASK_RAW_VALUE_MISMATCH')
    elif parsed!=data['value']:_error('ASK_RAW_VALUE_MISMATCH')
    return True


def collect_ask_reply(pending,raw_text,shared):
    if (pending.get('_completed') or pending.get('_superseded') or
            pending.get('runtime',{}).get('state')!='WAITING_USER' or
            pending.get('_pending_decision',{}).get('decision')!='ASK'):_error('NO_PENDING_ASK')
    working=deepcopy(pending);turns=working.setdefault('_raw_turns',[]);turns.append(raw_text)
    decision=working['_pending_decision'];value=accumulate_reply(turns,decision['reply_spec'],shared,decision['question'])
    if value is None:
        working['_clarification_question']='请补充尚未明确的信息，已知条件保持不变。'
        pending['_superseded']=True
        return working,None
    data={'question':decision['question'],'reply_spec':deepcopy(decision['reply_spec']),
          'raw_text':turns[-1],'raw_turns':deepcopy(turns),'value':value}
    feedback={'status':'SUCCESS','data':data,'robot_state':deepcopy(working['robot_state'])}
    working.pop('_raw_turns',None);working.pop('_clarification_question',None)
    from unified_runtime import append_completed_event
    completed=append_completed_event(working,decision,feedback,shared);pending['_completed']=True
    return completed,feedback
