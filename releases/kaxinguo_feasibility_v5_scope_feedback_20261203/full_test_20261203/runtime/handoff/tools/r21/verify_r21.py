"""Offline request invariants; never infer planning accuracy from these checks."""
from collections import Counter
from copy import deepcopy
from experiment_r21 import HERE,MODELS,VARIANTS,normalized_request
from prompt_changes import ASK_SECTION,DELIVERY_SECTION,rewrite_request,rewrite_system
from transport import read,digest,wire,require


def verify(exp):
    require(Counter(p['category'] for p in exp.panel)=={'S':49,'A':45,'B':58},'SAB denominator drift')
    require(len(exp.schedule)==448 and len(set(exp.schedule))==448,'Run cells not unique')
    expected={(k,l) for l,ks in exp.lane_ids.items() for k in ks}
    require(set(exp.schedule)==expected,'Missing/extra lane world')
    require(Counter(exp.lanes[exp.schedule[i][1]]['model_key'] for i in range(0,len(exp.schedule),2))=={'qwen36':112,'qwen35':112},'Model order imbalance')
    require(Counter(exp.lanes[exp.schedule[i*8][1]]['variant'] for i in range(24))==dict.fromkeys(VARIANTS,6),'Ablation order imbalance')
    hashes=read(HERE/'r20_actual_initial_hashes.json');checked=0
    for key,state in exp.initial_state.items():
        base={m:exp.parent.request(state,m) for m in MODELS}
        for m in MODELS:require(digest(wire(base[m]))==hashes[key][m],'Baseline differs from actual R20 request')
        for v in VARIANTS:
            reqs=[exp.request(state,f'{m}__{v}') for m in MODELS]
            require(normalized_request(reqs[0])==normalized_request(reqs[1]),'Models differ beyond model field')
            for m,req in zip(MODELS,reqs):
                old=base[m]
                require({k:val for k,val in req.items() if k!='messages'}=={k:val for k,val in old.items() if k!='messages'},'Decoder/schema/transport changed')
                require(req['messages'][1:]==old['messages'][1:] and req['messages'][0]['role']==old['messages'][0]['role'],'Public input changed')
                require(req['messages'][0]['content'].partition('\nShared_Context=')[2]==old['messages'][0]['content'].partition('\nShared_Context=')[2],'Shared capability contract changed')
                if v=='base':require(wire(req)==wire(old),'Base wire differs')
                else:require(req['messages'][0]['content']!=old['messages'][0]['content'],'Candidate is a no-op')
                exp.validator(req);checked+=1
    # A request cannot be mutated by rendering a different ablation next.
    state=next(iter(exp.initial_state.values()));old=exp.parent.request(state,'qwen36');snapshot=wire(old)
    for v in VARIANTS:rewrite_request(old,v)
    require(wire(old)==snapshot,'Rendering mutated parent request')
    require(rewrite_system(rewrite_system(exp.parent.system,'ask'),'delivery')==rewrite_system(exp.parent.system,'combined'),'Combined is not the declared two-factor composition')
    require(rewrite_system(rewrite_system(exp.parent.system,'delivery'),'ask')==rewrite_system(exp.parent.system,'combined'),'Factors interfere structurally')
    # Text in the user request/events is not searched/replaced by a system rewrite.
    sentinel=deepcopy(old);sentinel['messages'][-1]['content']='【简单问答】观察后，用成功事件确定当前生效的分支 Shared_Context= USER_SENTINEL'
    for v in VARIANTS:require(rewrite_request(sentinel,v)['messages'][-1]==sentinel['messages'][-1],'User data was rewritten')
    for section in [ASK_SECTION,DELIVERY_SECTION]:
        require(not any(k in section for k in exp.parent.ids),'Prompt includes test IDs')
    require(all('schema_violation_turns' not in req for req in [old]),'Evaluation metadata leaked')
    return {'kind':'OFFLINE_REQUEST_INVARIANTS','registered_episodes':448,'combined_development_per_model':152,'ablation_per_model_per_variant':24,'SAB_per_model':{'S':49,'A':45,'B':58},'request_comparisons':checked,'exact_R20_initial_requests':304,'only_system_text_changed':True,'user_and_events_unchanged':True,'schema_and_sampling_unchanged':True,'models_differ_only_model_id':True,'factor_composition':'PASS','fresh_model_calls':0,'model_accuracy':None}
