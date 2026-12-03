"""R21: frozen development census plus a preregistered 2x2 prompt ablation."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys

HERE=Path(__file__).resolve().parent
sys.dont_write_bytecode=True
sys.path.insert(0,str(HERE/'parent_r20'))
from full_experiment import FullExperiment as R20Experiment, MODELS, SAMPLING, marker, normalized_request, runtime
from baseline import NativeBridge, canonical, evidence_view
from transport import digest, read, require, wire
from prompt_changes import VARIANTS, rewrite_request, rewrite_system
from planner_r21 import Planner

VERSION='R21-ASK-delivery-factorial-development-v1'

class Experiment:
    def __init__(self,rt,endpoints=None,*,synthetic=False):
        self.rt=rt;self.synthetic=synthetic
        self.parent=R20Experiment(rt,endpoints)
        self.models=self.parent.models;self.reg=read(HERE/'registration.json')
        self.planner=Planner(rt.project,builder=self.parent.builder,models=self.models)
        self.panel=self.reg['development'];self.ids=[p['test_id'] for p in self.panel]
        require(len(self.ids)==len(set(self.ids))==152 and all(p['split']=='development' for p in self.panel),'Development scope drift')
        require(self.panel==[p for p in self.parent.panel if p['split']=='development'],'Changed catalogue/splits')
        self.pilot=self.reg['ablation_ids']
        require(len(self.pilot)==len(set(self.pilot))==24 and set(self.pilot)<=set(self.ids),'Ablation scope drift')
        self.history=read(HERE/'reference_reviews.json');self.prior_ids=set(read(HERE/'prior_response_ids.json'))
        self.reference=read(HERE/'r20_development_reference.json')
        self.initial_state={k:self.parent.initial_state[k] for k in self.ids}
        self.lanes={f'{m}__{v}':{'model_key':m,'variant':v} for m in MODELS for v in VARIANTS}
        self.lane_ids={l:self.ids if x['variant']=='combined' else self.pilot for l,x in self.lanes.items()}
        self.configs={l:{**self.parent.configs[x['model_key']], 'run_id':VERSION} for l,x in self.lanes.items()}
        self.schedule=[]
        for i,k in enumerate(self.pilot):
            variants=VARIANTS[i%4:]+VARIANTS[:i%4]
            for j,v in enumerate(variants):
                for m in (MODELS if (i+j)%2==0 else MODELS[::-1]):self.schedule.append((k,f'{m}__{v}'))
        rest=[k for k in self.ids if k not in self.pilot]
        for i,k in enumerate(rest):
            for m in (MODELS if i%2==0 else MODELS[::-1]):self.schedule.append((k,f'{m}__combined'))
        require(len(self.schedule)==len(set(self.schedule))==448,'Duplicate or missing run cells')
        self.initial={l:{k:self.request(self.initial_state[k],l) for k in keys} for l,keys in self.lane_ids.items()}
        self.manifest={
            'experiment':VERSION+('-SYNTHETIC-ONLY' if synthetic else ''),
            'purpose':'SYNTHETIC_INTEGRATION_ONLY' if synthetic else 'FRESH_MODEL_EVALUATION',
            'models':self.models,'sampling':SAMPLING,'max_decisions':40,'lanes':self.lanes,
            'development_panel':self.panel,'ablation_ids':self.pilot,'lane_ids':self.lane_ids,
            'schedule':[list(p) for p in self.schedule],
            'kit_sha256':digest((HERE/'KIT_SHA256.json').read_bytes()),
            'review_policy_sha256':digest((HERE/'review_policy.md').read_bytes()),
            'r20_source':read(HERE/'source_audit.json'),
            'shared_context_sha256':digest(canonical(rt.shared)),
            'system_sha256':{v:digest(rewrite_system(self.parent.system,v).encode()) for v in VARIANTS},
            'fixture_sha256':{k:self.parent.manifest['fixture_sha256'][k] for k in self.ids},
            'initial_request_sha256':{l:{k:digest(wire(req)) for k,req in rs.items()} for l,rs in self.initial.items()}}

    def request(self,state,lane):
        spec=self.lanes[lane]
        return self.planner.build(state,model=spec['model_key'],variant=spec['variant'])

    def public_contract(self,variant):
        return {'shared_context':self.rt.shared,'common_planner_guidance':rewrite_system(self.parent.system,variant).partition('\nShared_Context=')[0].strip()}

    def validator(self,request):return self.parent.validator(request)

    def store_config(self,lane):
        return SimpleNamespace(manifest={**self.manifest,**self.models[self.lanes[lane]['model_key']],'arm':lane},
            cfg=self.configs[lane],reg={'schedule':self.lane_ids[lane]})

    def episode(self,key,lane,exchange):
        require(key in self.lane_ids[lane],'Unregistered lane/world')
        h=self.rt.h;bridge=NativeBridge(key,exchange)
        old_request,old_first=h.make_request,h.expected_first_request
        h.make_request=lambda context,shared,cfg,system:self.request(context,lane)
        h.expected_first_request=lambda cfg,arm,cid:self.initial[lane][cid]
        try:
            with TemporaryDirectory(prefix='r21-native-') as tmp:
                h.RUN=Path(tmp);h.STOP_REQUESTS.clear()
                try:
                    trace=h.run_arm(lane,key,self.parent.cases[key],self.configs[lane],self.rt.shared,
                        rewrite_system(self.parent.system,self.lanes[lane]['variant']),bridge)
                except h.SystemicPause:
                    if bridge.failure is not None:raise bridge.failure
                    raise
        finally:
            h.make_request,h.expected_first_request=old_request,old_first;h.STOP_REQUESTS.clear()
        require(bridge.turn==trace['model_calls']==len(trace['turns']) and not trace['is_mock']
                and trace['unexecuted_suffix_scored'] is False,'Invalid native accounting')
        return trace
