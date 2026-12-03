"""Public adjudication and matched ablations; all registered denominators are retained."""
from collections import Counter
from pathlib import Path
from experiment_r21 import HERE,MODELS,VARIANTS,marker,normalized_request
from full_report import FIELDS,read_reviews,validate_review,population
from review import packet,packet_id,GOOD,CLASSES,exact_public_checks
from baseline import evidence_view,canonical
from transport import read,save,require,digest,wire,atomic
from wire_store import MissingReply
from run_r21 import stores_for,write_csv


def compare(rows,left,right,ids):
    lookup={(r['test_id'],r['lane']):r for r in rows};details=[];cells=Counter();gains=[];losses=[];pending=[]
    for key in ids:
        a,b=[lookup[key,l] for l in (left,right)];ac,bc=a['classification'],b['classification']
        if ac not in CLASSES or bc not in CLASSES:state='PENDING';pending.append(key)
        elif ac in GOOD and bc in GOOD:state='BOTH_CORRECT'
        elif ac not in GOOD and bc in GOOD:state='GAIN';gains.append(key)
        elif ac in GOOD and bc not in GOOD:state='LOSS';losses.append(key)
        else:state='NEITHER_CONFIRMED'
        cells[state]+=1;details.append({'test_id':key,'left_lane':left,'right_lane':right,'left':ac,'right':bc,'paired_result':state})
    return {'denominator':len(ids),'cells':dict(cells),'gains':gains,'losses':losses,'pending':pending,'net_correct_change':len(gains)-len(losses) if not pending else None,'cases':details}


def report(exp,root,review_path=None):
    stores=stores_for(exp,root);ids=set()
    for st in stores.values():
        require(not ids.intersection(st.response_ids) and not exp.prior_ids.intersection(st.response_ids),'Historical/duplicate response ID')
        ids.update(st.response_ids)
    require(exp.synthetic or not any(x.startswith('synthetic-') for x in ids),'Synthetic result in formal report')
    previous=read(root/'reviews.json') if (root/'reviews.json').exists() else {}
    submitted=read_reviews(review_path);manual={**previous,**submitted};destination=root/'report'
    packets={};native={};rows=[];same_state={};matched=0
    for lane,info in exp.lanes.items():
        st=stores[lane]
        for key in exp.lane_ids[lane]:
            meta=next(x for x in exp.panel if x['test_id']==key)
            row={**meta,**info,'model':info['model_key'],'lane':lane,'classification':'UNTESTED','review_method':'NONE','process_status':'UNREVIEWED','model_calls':0,'total_tokens':0,'error_family':'','first_error_turn':''};rows.append(row)
            stored=st.root/'cases'/f'{key}.json'
            if not stored.exists() and not any(k==key for k,n in st.all_keys):continue
            try:trace=exp.episode(key,lane,st.fetch)
            except MissingReply as exc:
                require(not stored.exists(),'Completed marker without complete response');row.update(classification='INTERRUPTED',reason=str(exc));continue
            st.require_no_suffix(key,len(trace['turns']))
            if stored.exists():require(read(stored)==marker(trace),'Marker/native replay mismatch')
            evidence=evidence_view(trace);data=packet(evidence);h=packet_id(data)
            require(h not in packets or packets[h]==data,'Public packet collision')
            packets[h]=data;native[h]=evidence;save(destination/'packets'/f'{h}.json',data)
            row.update(classification='PENDING_REVIEW',evidence_sha256=h,native_class=trace['classification'],execution_outcome=trace['outcome'],model_calls=len(trace['turns']),total_tokens=trace['usage']['total_tokens'])
            schema_errors=[];headers=[];says=[]
            for t in trace['turns']:
                req=exp.request(t['input'],lane);raw=(st.folder((key,t['turn']))/'request.json').read_bytes()
                require(raw==wire(req) and digest(raw)==t['request_sha256'],'Wire differs from frozen prompt')
                output=t.get('output')
                if output is None or not exp.validator(req).is_valid(output):schema_errors.append(t['turn'])
                if isinstance(output,dict) and any(output.get(k)!=t['input'][k] or type(output.get(k))!=type(t['input'][k]) for k in ['protocol_version','task_id','context_revision']):headers.append(t['turn'])
                statehash=digest(canonical(t['input']));norm=digest(canonical(normalized_request(req)));tag=info['variant'],statehash
                if tag in same_state:require(same_state[tag]==norm,'Same variant/public state differs beyond model');matched+=1
                else:same_state[tag]=norm
                act=t.get('decision') or {};fb=t.get('feedback') or {}
                if act.get('skill')=='SAY' and fb.get('status')=='SUCCESS':says.append({'turn':t['turn'],'text':fb.get('data',{}).get('spoken_text'),'location':fb.get('robot_state',{}).get('current_location_id')})
            row.update(schema_violation_turns=schema_errors,header_mismatch_turns=headers,successful_says=says)
    require(set(manual)<=set(packets),'Review without a complete matching packet')
    validated={h:validate_review(r,packets[h],h) for h,r in manual.items()};inherited={};auto={}
    for h,p in packets.items():
        if h in exp.history:inherited[h]=validate_review(exp.history[h],p,h)
        exact=exact_public_checks(native[h])
        if exact:auto[h]=validate_review({**exact,'evidence_sha256':h},p,h)
    for row in rows:
        h=row.get('evidence_sha256');v=validated.get(h) or inherited.get(h) or auto.get(h)
        if not v:continue
        row.update({k:v[k] for k in ['classification','reason','first_error_turn','error_family','evidence_turns','process_status','process_error_turns','process_reason']})
        row['review_method']='PUBLIC_REVIEW' if h in validated else 'IDENTICAL_R20_PUBLIC_PACKET' if h in inherited else 'EXACT_PROTOCOL_CHECK'
    if submitted:
        for h,v in validated.items():
            if h in previous and previous[h]!=v:save(root/'review_history'/h/f'{digest(canonical(previous[h]))}.json',previous[h])
        save(root/'reviews.json',validated)
    pending=sorted(set(packets)-set(validated)-set(inherited)-set(auto),key=lambda h:digest(('R21-blind:'+h).encode()))
    write_csv(destination/'to_review.csv',FIELDS,[{'test_id':packets[h]['test_id'],'evidence_sha256':h} for h in pending])
    optional=sorted({r['evidence_sha256'] for r in rows if r['classification']=='GOAL_COMPLETED' and r['process_status']=='UNREVIEWED'})
    write_csv(destination/'process_to_review.csv',FIELDS,[{'test_id':packets[h]['test_id'],'evidence_sha256':h} for h in optional])
    for v in VARIANTS:save(destination/'public_contracts'/f'{v}.json',exp.public_contract(v))
    atomic(destination/'review_policy.md',(HERE/'review_policy.md').read_bytes())
    save(destination/'results.json',rows)
    fields=['test_id','category','split','family','model','variant','lane','classification','native_class','review_method','model_calls','total_tokens','error_family','first_error_turn','reason','evidence_turns','process_status','process_error_turns','process_reason','schema_violation_turns','header_mismatch_turns','successful_says','evidence_sha256']
    write_csv(destination/'cases.csv',fields,rows)
    combined={m:{'overall':population([r for r in rows if r['lane']==f'{m}__combined']), 'category':{c:population([r for r in rows if r['lane']==f'{m}__combined' and r['category']==c]) for c in 'SAB'}} for m in MODELS}
    factorial={m:{v:population([r for r in rows if r['lane']==f'{m}__{v}' and r['test_id'] in exp.pilot]) for v in VARIANTS} for m in MODELS}
    paired={};pair_rows=[]
    for m in MODELS:
        for a,b in [('base','ask'),('base','delivery'),('base','combined'),('ask','combined'),('delivery','combined')]:
            k=f'{m}:{a}->{b}';s=compare(rows,f'{m}__{a}',f'{m}__{b}',exp.pilot);pair_rows+=s.pop('cases');paired[k]=s
    model_pair=compare(rows,'qwen36__combined','qwen35__combined',exp.ids);pair_rows+=model_pair.pop('cases');paired['combined:qwen36->qwen35']=model_pair
    write_csv(destination/'paired_cases.csv',['test_id','left_lane','right_lane','left','right','paired_result'],pair_rows)
    changes=[];ref={(r['test_id'],r['model']):r for r in exp.reference}
    for r in rows:
        if r['variant']=='combined':
            old=ref[r['test_id'],r['model']];changes.append({'test_id':r['test_id'],'category':r['category'],'model':r['model'],'r20':old['classification'],'r21':r['classification'],'comparison_kind':'HISTORICAL_NOT_FRESH_CONTROL'})
    write_csv(destination/'r20_historical_comparison.csv',['test_id','category','model','r20','r21','comparison_kind'],changes)
    errors=[]
    for m in MODELS:
        for c in ['ALL','S','A','B']:
            rs=[r for r in rows if r['lane']==f'{m}__combined' and r['classification']=='MODEL_ERROR' and(c=='ALL' or r['category']==c)]
            for family,n in Counter(r['error_family'] for r in rs).most_common():errors.append({'model':m,'category':c,'error_family':family,'count':n,'test_ids':[r['test_id'] for r in rs if r['error_family']==family]})
    write_csv(destination/'first_errors_by_SAB.csv',['model','category','error_family','count','test_ids'],errors)
    controls=exp.reg['strata']['passing_controls'];control_rows=[r for r in rows if r['test_id'] in controls]
    write_csv(destination/'passing_controls.csv',fields,control_rows)
    summary={'experiment':exp.manifest['experiment'],'purpose':exp.manifest['purpose'],'registered_episodes':448,'completed_episodes':sum('evidence_sha256' in r for r in rows),'fresh_response_ids':len(ids),'unique_public_packets':len(packets),'pending_public_packets':len(pending),'optional_process_packets':len(optional),'combined_development':combined,'ablation_24':factorial,'paired':paired,'same_variant_same_state_checks':matched,'accounting':{l:{'registered':len(exp.lane_ids[l]),'receipts':len(st.receipts),'send_intents':len(st.intents),'unresolved':len(st.unresolved),'total_tokens':sum((x.get('usage') or {}).get('total_tokens',0) for x in st.receipts.values())} for l,st in stores.items()},'historical_r20_development':{'qwen36':102,'qwen35':91,'denominator':152},'primary_candidate':'combined','status':read(root/'status.json') if (root/'status.json').exists() else None}
    if exp.synthetic:summary['model_accuracy_claim']='NOT_MEASURED_SYNTHETIC_ONLY'
    save(destination/'summary.json',summary);markdown(summary,destination/'REPORT.md')
    return summary


def markdown(s,path):
    fmt=lambda x:'待运行/复核' if x['confirmed_correct_rate'] is None else f"{x['confirmed_correct']}/{x['registered']}（{x['confirmed_correct_rate']:.2%}）"
    lines=['# R21 ASK与交付规则开发集验证','', '主候选为两项合并；每模型152个开发场景，S=49、A=45、B=58。四组消融仅比较同一24题，不能与152题直接比率。','', '| 开发集 | Qwen3.6 | Qwen3.5 |','|---|---:|---:|']
    for c in ['S','A','B','ALL']:
        gs=[s['combined_development'][m]['overall'] if c=='ALL' else s['combined_development'][m]['category'][c] for m in MODELS]
        lines.append(f'| {c} | {fmt(gs[0])} | {fmt(gs[1])} |')
    lines+=['','| 同24题消融 | Qwen3.6 | Qwen3.5 |','|---|---:|---:|']
    for v in VARIANTS:lines.append(f"| {v} | {fmt(s['ablation_24']['qwen36'][v])} | {fmt(s['ablation_24']['qwen35'][v])} |")
    lines+=['',f"已完成 {s['completed_episodes']}/448 条闭环；新响应 {s['fresh_response_ids']}；不同公开轨迹待审 {s['pending_public_packets']}。",'','正确=任务完成+正确阻塞。环境/解析、语义待定、未运行/未审均不计正确，分母不删。未审完时不发布正式准确率。','R20历史开发集为Qwen3.6 102/152、Qwen3.5 91/152；历史差值与本轮24题同期消融分别报告。','一次读到TEXT或模型自称完成不是整题完成。逐题首错、原生分数、复核理由和控制题回退均随报告保留。','若本轮为SYNTHETIC_INTEGRATION_ONLY，全部数字仅检验管线，不是模型实测。']
    atomic(path,('\n'.join(lines)+'\n').encode())
