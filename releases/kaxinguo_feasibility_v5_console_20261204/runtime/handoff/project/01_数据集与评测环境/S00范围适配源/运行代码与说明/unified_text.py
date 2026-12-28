"""Bounded SAY adjudication from completed public observation events only.

This is an agent-authored deterministic semantic check, not a human judgment.
Unrecognized prose remains explicit review. Private worlds, expected values and
reference speech are deliberately outside this module's inputs to reasoning.
"""
from copy import deepcopy
import re
from unified_observe import (compile_query, realized_request, _features, _region, normalize,
                             _integer, UnifiedObserveError)


FEATURES=('category','color','age','gender','identity','posture','region')
ACTIVITIES=('看书','整理书桌','整理桌面','画画','搭积木','玩积木','喝水','吃食物','站立','躺卧','摆弄杯子')


def _norm(text):
    text=normalize(text).strip('。.!！?？')
    for a,b in [('正在','在'),('现在',''),('当前',''),('仍然',''),('仍',''),('并未','没有'),('未在','没有在'),('不在下雨','没有下雨'),('没有降雨','没有下雨'),('降雨','下雨'),('并列',''),('相同','一样'),('整理桌面','整理书桌')]:text=text.replace(a,b)
    return text


def _same_ref(a,b):
    a,b=_features(a),_features(b)
    return all(a[k]==b[k] for k in FEATURES if k!='region')


def _matches_ref(wanted,actual):
    w,a=_features(wanted),_features(actual)
    return all(w[k] is None or w[k]==a[k] for k in FEATURES if k!='region')


def _ref(ir,index=0):
    bindings=ir.get('bindings',[])
    return bindings[index].get('question_ref',bindings[index]['ref']) if len(bindings)>index else ''


def _location_mentions(text,shared):
    result=set()
    for loc in shared.get('Semantic_Map',{}).get('locations',[]):
        if any(alias and alias in text for alias in [loc.get('name',''),*loc.get('aliases',[])]):result.add(loc['location_id'])
    return result


def _source(item,index,shared):
    data=item['feedback']['data']
    try:
        scope_args=realized_request(item['decision']['args'],data)
        ir=compile_query(scope_args,shared)
    except (ValueError,KeyError):return None
    if ir['operation']=='parallel_projection':
        # A same-property projection has one real event with separate bound
        # rows, not fabricated individual execution events.
        ir=deepcopy(ir);ir['bindings']=[binding for child in ir['children']
            for binding in compile_query(child,shared)['bindings']]
        ir['operation']='project'
    return {'index':index,'data':data,'ir':ir,'value':data['answer']['value'],
            'status':data['answer_status'],'time':data['sampled_at_seconds'],
            'location':data['location_id'],'scope':scope_args['scope']}


def _facets(source):
    value=source['value'];op=source['ir']['operation']
    if source['status']=='AMBIGUOUS_REFERENT':return []
    if isinstance(value,list) and value and op in {'project','relation_objects','relation_subjects','relation_filter','nearest','filter'}:
        return [(source['index'],i) for i in range(len(value))]
    return [(source['index'],0)]


def _timed(sources,marker):
    if not sources:return []
    # Keep independent domains, but choose a single snapshot for each semantic
    # source. Explicit first/after markers select historical facts, not guesses.
    groups={}
    for s in sources:
        ir=s['ir'];key=(s['location'],ir['operation'],ir.get('property'),ir.get('relation'),_ref(ir),ir.get('region'))
        groups.setdefault(key,[]).append(s)
    result=[]
    for group in groups.values():
        group=sorted(group,key=lambda s:(s['time'],s['index']))
        result.append(group[0] if marker=='FIRST' else group[-1])
    return result


def _statement_query(text):
    text=_norm(text)
    text=re.sub(r'^(?:按观察视角|按视角)[，,]?','',text)
    negative=bool(re.search(r'没有|未|不是|不在|没关|不关',text))
    for old,new in [('不是',''),('没有拿着','拿着'),('没有拿','拿着'),('没有发光','亮着'),
                    ('没有在','在'),('没有人','有人'),('没有打开','有打开'),('没有下雨','下雨'),
                    ('没有积水','有积水'),('不在','在'),('没关','关'),('未关','关'),('没有','')]:text=text.replace(old,new)
    # A statement's actor precedes its visible activity. Re-express this as a
    # predicate question so query parsing does not mistake the verb for a name.
    activity=re.fullmatch(r'(.+?)(?:在)?('+'|'.join(ACTIVITIES)+r')',text)
    if activity:text=activity[1].removesuffix('在')+'正在'+activity[2]
    return text+'吗？',negative


def _positive_truth(source,desired):
    """Return (truth, facets) for the positive semantic atom, or None."""
    ir=source['ir'];val=source['value'];status=source['status'];want=desired['operation']
    if status!='ANSWERED':return None
    sop=ir['operation'];coverage=_facets(source)
    from unified_scoring import effective_regions
    if effective_regions(ir)!=effective_regions(desired):return None
    if want=='scene' and sop=='scene' and desired['property']==ir['property']:
        return (not val if ir.get('negated') else val),coverage
    if want in {'predicate','universal','exists_filtered'}:
        if want==sop and desired.get('property')==ir.get('property') and _same_ref(_ref(desired),_ref(ir)):
            truth=not val if ir.get('negated') else val
            if desired.get('predicate')==ir.get('predicate'):return truth,coverage
            if desired.get('property')=='state' and {desired.get('predicate'),ir.get('predicate')} in ({'OPEN','CLOSED'},{'ON','OFF'},{'TIPPED','UPRIGHT'}):return not truth,coverage
        if sop=='project' and (desired.get('property')==ir.get('property') or desired.get('property')=='color' and ir.get('property')=='appearance'):
            rows=val if isinstance(val,list) else [{'target_ref':_ref(ir),'description':val}]
            if not all(isinstance(row,dict) for row in rows):return None
            found=[(j,row) for j,row in enumerate(rows) if _matches_ref(_ref(desired),row.get('target_ref',''))]
            if len(found)!=1:return None
            j,row=found[0];actual=_norm(str(row.get('description',row.get('state',''))));predicate=_norm(str(desired.get('predicate')))
            if desired['property']=='color':
                actual=_features(actual)['color'] or actual.replace('色','')
            return actual==predicate,[(source['index'],j)]
    if want=='exists':
        # Binding matches were actually returned by OBSERVE. ASK replies alone
        # never enter this evidence base.
        same=[b for b in source['data']['bindings'] if _same_ref(b['ref'],_ref(desired))]
        if same:
            return any(b['matches'] for b in same),coverage
        if sop=='exists' and _same_ref(_ref(ir),_ref(desired)):
            return (not val if ir.get('negated') else val),coverage
    if want=='relation_bool':
        if sop=='relation_bool' and ir.get('relation')==desired.get('relation') and _same_ref(_ref(ir),_ref(desired)) and _same_ref(_ref(ir,1),_ref(desired,1)):
            return (not val if ir.get('negated') else val),coverage
        if sop=='relation_bool' and ir.get('relation')=='LEFT_OF' and desired.get('relation') in {'LEFT_OF','RIGHT_OF'}:
            positive=not val if ir.get('negated') else val
            same=_same_ref(_ref(ir),_ref(desired)) and _same_ref(_ref(ir,1),_ref(desired,1))
            reversed_roles=_same_ref(_ref(ir),_ref(desired,1)) and _same_ref(_ref(ir,1),_ref(desired))
            if desired['relation']=='RIGHT_OF' and reversed_roles:return positive,coverage
            if positive and (reversed_roles and desired['relation']=='LEFT_OF' or same and desired['relation']=='RIGHT_OF'):return False,coverage
        if ir.get('relation')!=desired.get('relation'):return None
        if sop=='relation_objects' and _same_ref(_ref(ir),_ref(desired)):
            matches=[j for j,ref in enumerate(val) if _same_ref(ref,_ref(desired,1))]
            return bool(matches),[(source['index'],j) for j in matches] or coverage
        if sop in {'relation_subjects','relation_filter'} and _same_ref(_ref(ir,1),_ref(desired,1)):
            matches=[j for j,ref in enumerate(val) if _same_ref(ref,_ref(desired))]
            truth=bool(matches)
            if ir.get('negated'):truth=not truth
            return truth,[(source['index'],j) for j in matches] or coverage
    if want in {'compare','region_count_compare'} and sop==want:
        keys=['property','region','comparison']
        if want=='region_count_compare':
            if not _same_ref(_ref(ir),_ref(desired)):return None
            left=ir.get('comparison_regions');right=desired.get('comparison_regions')
            positive=not val if ir.get('negated') else val
            if left==right and ir.get('comparison')==desired.get('comparison'):return positive,coverage
            if left==list(reversed(right or [])):
                if ir.get('comparison')!=desired.get('comparison'):return positive,coverage
                if positive:return False,coverage
            return None
        if all(desired.get(k)==ir.get(k) for k in keys) and _same_ref(_ref(ir),_ref(desired)):
            if want=='compare' and not _same_ref(_ref(ir,1),_ref(desired,1)):return None
            return (not val if ir.get('negated') else val),coverage
    return None


def _query_obligation_sources(case,sources,shared):
    """Select evidence to deliver using source/type/time, never expected values."""
    obligations=case.get('assertions',{}).get('required_observations',[])
    chosen=[]
    for req in obligations:
        matches=[]
        for source in sources:
            data=source['data']
            if 'coverage' in data:
                from unified_scoring import observation_requirement
                try: location, region, _ = observation_requirement(req, shared, source['scope']['view_id'])
                except (ValueError, KeyError):continue
                matching = location == source['location'] and region == data['coverage']['region_ref']
            else:
                matching = source['scope']['view_id'] == req.get('view_id')
            if matching and data['query']['question']==req.get('question') and source['time']>=req.get('sampled_at_seconds',0):
                matches.append(source)
        if matches:
            source=min(matches,key=lambda s:(s['time'],s['index']))
            if source not in chosen:chosen.append(source)
    # Alternate sufficient query paths have no matching original wording. The
    # main task scorer checks their information sufficiency separately.
    return chosen or sources


def assess_delivery(trace,case,shared):
    requirements=case.get('assertions',{}).get('speech_requirements',[])
    if requirements and all(r.get('kind') in {'NOTICE','LITERAL'} or r.get('literal') for r in requirements):
        return {'violations':[],'reviews':[]}
    observations=[];spoken=[]
    for i,item in enumerate(trace):
        result=item.get('feedback',item.get('result',{}))
        if result.get('status')!='SUCCESS':continue
        if item['decision'].get('skill')=='OBSERVE':
            source=_source({'decision':item['decision'],'feedback':result},i,shared)
            if source:observations.append(source)
        elif item['decision'].get('skill')=='SAY':spoken.append((i,result))
    violations=[];reviews=[];covered=set()
    def reject(reason,index,detail,sources=()):
        violations.append({'reason':reason,'event_indices':[index,*[s['index'] for s in sources]],'detail':detail})
    def pending(index,detail,sources=()):
        reviews.append({'reason':'TEXT_SEMANTIC_REVIEW_REQUIRED','event_indices':[index,*[s['index'] for s in sources]],'detail':detail})
    for index,result in spoken:
        text=result['data']['spoken_text'];available=[s for s in observations if s['index']<index]
        places={r.get('location_id') for r in requirements if r.get('location_id')}
        if places and result['robot_state']['current_location_id'] not in places:reject('SAY_WRONG_DELIVERY_LOCATION',index,{'actual_location':result['robot_state']['current_location_id'],'allowed':sorted(places)})
        if not available:
            reject('SAY_WITHOUT_OBSERVED_FACT',index,text);continue
        # Quoted text can contain commas and commands; it is one literal fact.
        text_sources=[s for s in _timed(available,None) if s['status']=='ANSWERED' and s['ir'].get('property')=='text' and isinstance(s['value'],str)]
        exact=next((s for s in text_sources if s['value'] and (text==s['value'] or _norm(text) in {_norm(s['value']),_norm('屏幕显示：'+s['value']),_norm('通知卡写着：'+s['value'])})),None)
        if exact:
            covered.update(_facets(exact));continue
        clauses=[c for c in re.split(r'[。；;，,！!]',text) if c.strip()]
        clauses=[c for c in clauses if _norm(c) not in {'再次观察','观察结果','按观察视角','按视角'}]
        for raw in clauses:
            clause=_norm(raw)
            marker='FIRST' if re.search(r'第一次|首次|一开始',clause) else 'LAST' if re.search(r'一分钟后|第二次|后来|之后|再次|最后',clause) else None
            clause=re.sub(r'第一次|首次|一开始|一分钟后|第二次|后来|之后|再次|最后','',clause)
            locs=_location_mentions(clause,shared)
            scoped=[s for s in available if not locs or s['location'] in locs]
            if locs and not scoped:
                reject('SPOKEN_SOURCE_LOCATION_MISMATCH',index,raw,available);continue
            current=_timed(scoped,marker)
            # A comparison of two recorded snapshots does not assert a
            # continuous event or movement path between them.
            change=re.search(r'人数从([0-9零一二三四五六七八九十两]+)人?(增加|减少|变化)?到([0-9零一二三四五六七八九十两]+)人?',clause)
            if change:
                ns=sorted([s for s in scoped if s['ir']['operation']=='count'],key=lambda s:(s['time'],s['index']))
                nums=(_integer(change[1]),_integer(change[3]))
                if len(ns)<2:reject('SPOKEN_HISTORY_MISSING',index,raw,ns)
                elif (ns[0]['value'],ns[-1]['value'])!=nums or change[2]=='增加' and nums[1]<=nums[0] or change[2]=='减少' and nums[1]>=nums[0]:reject('SPOKEN_HISTORY_VALUE_MISMATCH',index,raw,ns)
                else:covered.update(_facets(ns[0])+_facets(ns[-1]))
                continue
            if clause in {'位置变了','位置改变了','位置没有变','位置没变'}:
                ps=sorted([s for s in scoped if s['ir'].get('property')=='location'],key=lambda s:(s['time'],s['index']))
                if len(ps)<2:reject('SPOKEN_HISTORY_MISSING',index,raw,ps)
                elif (ps[0]['value']!=ps[-1]['value']) != (clause in {'位置变了','位置改变了'}):reject('SPOKEN_HISTORY_VALUE_MISMATCH',index,raw,ps)
                else:covered.update(_facets(ps[0])+_facets(ps[-1]))
                continue
            # Explicit source-named cardinality (including Chinese numerals).
            number=re.search(r'(?:有|共有|一共有|数量是|数量为)([0-9零一二三四五六七八九十两]+)(?:个|件|种|名|位|只|扇)?(人|物品|杯子|红色杯子|蓝色杯子|窗户|孩子|盘子)',clause)
            if number:
                wanted='category_count' if '种' in number[0] else 'count';category=_features(number[2])
                candidates=[s for s in current if s['ir']['operation']==wanted and _features(_ref(s['ir']))['category']==category['category']]
                if len(candidates)==1:
                    s=candidates[0]
                    claimed_region=_region(clause);source_region=s['ir'].get('region')
                    if claimed_region!=source_region and (claimed_region is not None or locs and source_region is not None):reject('SPOKEN_SOURCE_REGION_MISMATCH',index,raw,[s])
                    elif _integer(number[1])!=s['value']:reject('SPOKEN_NUMBER_MISMATCH',index,raw,[s])
                    elif category['color'] is not None and category['color']!=_features(_ref(s['ir']))['color']:reject('SPOKEN_OBJECT_MISMATCH',index,raw,[s])
                    else:covered.update(_facets(s))
                elif any(s['ir']['operation'] in {'count','category_count'} for s in current):reject('SPOKEN_COUNT_KIND_OR_OBJECT_MISMATCH',index,raw,current)
                else:pending(index,raw,current)
                continue
            # Lists are compared as sets of named answers; no unobserved member
            # can be silently credited. Preserve per-entity activity mappings.
            handled=False
            for s in current:
                ir=s['ir'];value=s['value']
                if s['status'] in {'REFERENT_NOT_FOUND','NO_APPLICABLE_SUBJECTS'}:
                    if ir.get('property')=='text' and re.search(r'没有文字|无文字|空白',clause):reject('ABSENT_OBJECT_IS_NOT_BLANK',index,raw,[s]);handled=True;break
                    if re.search(r'没有找到|未找到|没有适用对象|没有窗户',clause):
                        f=_features(clause);target=_features(_ref(ir))
                        if f['category'] and target['category'] and f['category']!=target['category']:continue
                        if any(f[k] is not None and target[k] is not None and f[k]!=target[k] for k in FEATURES):reject('SPOKEN_OBJECT_MISMATCH',index,raw,[s]);handled=True;break
                        covered.update(_facets(s));handled=True;break
                if s['status']!='ANSWERED':continue
                if ir.get('property')=='text' and value=='':
                    if re.search(r'没有文字|无文字|空白',clause):covered.update(_facets(s));handled=True;break
                    if re.search(r'没有找到|不存在',clause):reject('BLANK_OBJECT_IS_NOT_ABSENT',index,raw,[s]);handled=True;break
                if ir['operation']=='categories' and re.search(r'种类|类别',clause):
                    tail=re.split(r'种类|类别',clause)[-1].lstrip('为是有')
                    values=[x for x in re.split(r'和|、|与|以及',tail) if x]
                    if _region(clause)!=ir.get('region') and (_region(clause) is not None or locs and ir.get('region') is not None):reject('SPOKEN_SOURCE_REGION_MISMATCH',index,raw,[s])
                    elif set(values)!=set(value):reject('SPOKEN_CATEGORY_SET_MISMATCH',index,raw,[s])
                    else:covered.update(_facets(s))
                    handled=True;break
                if ir['operation']=='nearest' and re.search(r'离门最近|离门最远',clause):
                    prefix=re.split(r'离门最',clause)[0]
                    values=[x for x in re.split(r'和|、|与',prefix) if x]
                    if set(values)!=set(value):reject('SPOKEN_TIE_OR_OBJECT_MISMATCH',index,raw,[s])
                    else:covered.update(_facets(s))
                    handled=True;break
                if ir['operation']=='relation_objects' and re.search(r'拿着|手里',clause):
                    parts=re.split(r'手里拿着|拿着',clause,maxsplit=1)
                    if len(parts)==2 and _same_ref(parts[0],_ref(ir)):
                        values=[x for x in re.split(r'和|、|与',parts[1]) if x]
                        if set(values)!=set(value):reject('SPOKEN_RELATION_OBJECT_SET_MISMATCH',index,raw,[s])
                        else:covered.update(_facets(s))
                        handled=True;break
                if ir['operation']=='relation_subjects' and ir.get('relation') in {'FEEDING','UNDER'}:
                    objref=_ref(ir,1)
                    if ir['relation']=='FEEDING':
                        pattern=r'(.+?)(?:在)?给(.+?)喂食'
                    else:pattern=r'(.+?)在(.+?)(?:下面|下方)'
                    relmatch=re.fullmatch(pattern,clause)
                    if relmatch:
                        actor=relmatch[1].removesuffix('在');target=relmatch[2]
                        hits=[j for j,ref in enumerate(value) if _same_ref(ref,actor)]
                        if not hits or not _same_ref(target,objref):reject('SPOKEN_RELATION_ROLE_MISMATCH',index,raw,[s])
                        else:covered.update((s['index'],j) for j in hits)
                        handled=True;break
                if ir.get('property')=='location' and isinstance(value,str):
                    claimed_region=_region(clause)
                    if claimed_region and claimed_region!=_region(value):reject('SPOKEN_LOCATION_PROPERTY_MISMATCH',index,raw,[s]);handled=True;break
                    if value in clause:
                        actor=clause.split('在',1)[0]
                        f=_features(actor);wanted=_features(_ref(ir))
                        if any(f[k] is not None and f[k]!=wanted[k] for k in ('category','color','age','gender','identity')):reject('SPOKEN_OBJECT_MISMATCH',index,raw,[s])
                        else:covered.update(_facets(s))
                        handled=True;break
                if ir.get('property')=='text' and value and re.search(r'屏幕显示|标签编号|卡上写着|卡写着',clause):
                    if _norm(value) not in clause:reject('SPOKEN_TEXT_VALUE_MISMATCH',index,raw,[s])
                    else:covered.update(_facets(s))
                    handled=True;break
                if ir.get('property')=='color' and isinstance(value,str):
                    m=re.search(r'(?:是|为)(['+'红蓝白黑黄绿紫橙灰'+r'])色',clause)
                    if m:
                        actor=clause[:m.start()]
                        if not _same_ref(actor,_ref(ir)):reject('SPOKEN_OBJECT_MISMATCH',index,raw,[s])
                        elif m[1]!=value:reject('SPOKEN_PROPERTY_MISMATCH',index,raw,[s])
                        else:covered.update(_facets(s))
                        handled=True;break
                if ir.get('property')=='appearance' and isinstance(value,list):
                    for j,row in enumerate(value):
                        ref=row['target_ref'];description=_norm(str(row['description']))
                        if _norm(ref+description)==clause or _norm(ref+'：'+description).replace('：','')==clause:
                            covered.add((s['index'],j));handled=True;break
                    if handled:break
            if handled:continue
            # Interpret a bounded factual statement as the corresponding local
            # yes/no proposition; only already observed semantics may support it.
            judgments=[];parsed=[]
            for s in current:
                question,negative=_statement_query(clause)
                request={'scope':deepcopy(s['scope']),'query':{'question':question,'answer_type':'BOOLEAN'}}
                try:
                    desired=compile_query(request,shared)
                    desired['negated']=negative != desired.get('negated',False)
                except (ValueError,KeyError):continue
                parsed.append((s,desired));judgment=_positive_truth(s,desired)
                if judgment is not None:
                    truth,facets=judgment
                    if desired.get('negated'):truth=not truth
                    judgments.append((truth,facets,s))
            true=[x for x in judgments if x[0] is True]
            if true:
                for _,facets,s in true:covered.update(facets)
            elif judgments:reject('SPOKEN_FACT_CONTRADICTION',index,raw,[j[2] for j in judgments])
            else:
                # A known property asserted for a different colored/person
                # referent is a definite wrong delivery target, not a synonym.
                same_domain=[(s,d) for s,d in parsed if d.get('property')==s['ir'].get('property') and d.get('property') in {'activity','appearance','color','state'}]
                if same_domain and any(not _matches_ref(_ref(d),_ref(s['ir'])) for s,d in same_domain):reject('SPOKEN_OBJECT_MISMATCH',index,raw,[s for s,_ in same_domain])
                else:pending(index,raw,current)
    if spoken:
        needed=set(f for s in _query_obligation_sources(case,observations,shared) for f in _facets(s))
        missing=sorted(needed-covered)
        # Unknown reformulations can account for unrecognized deliveries; do
        # not convert that uncertainty to a deterministic model error.
        if missing and not reviews:
            violations.append({'reason':'OBSERVED_FACT_NOT_DELIVERED','event_indices':sorted({i for i,_ in missing}),
                               'detail':{'missing_evidence_facets':missing}})
    return {'violations':violations,'reviews':reviews}
