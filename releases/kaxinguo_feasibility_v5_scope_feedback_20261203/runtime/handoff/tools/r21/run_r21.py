#!/usr/bin/env python3
"""Run/resume or replay R21; no score-triggered reruns and no model-output repair."""
import argparse
import os
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from tempfile import NamedTemporaryFile
import sys
sys.dont_write_bytecode=True
from experiment_r21 import HERE,MODELS,Experiment,marker,runtime
from run_full import lock,write_csv
from transport import read,require,digest,save,utc_now,check_service
from baseline import canonical
from wire_store import WireStore,MissingReply


def check_kit():
    for name,h in read(HERE/'KIT_SHA256.json').items():
        require(digest((HERE/name).read_bytes())==h,f'Changed kit file: {name}')


def stores_for(exp,root,*,live=False,factory=None):
    result={}
    for lane in exp.lanes:
        p=root/'arms'/lane
        if live:p.mkdir(parents=True,exist_ok=True)
        result[lane]=WireStore(p,exp.store_config(lane),live=live,opener=factory(lane) if factory else None)
    return result


def run(exp,root,models=MODELS,*,factory=None,verbose=True):
    require(models and set(models)<=set(MODELS),'Unknown selected model')
    with lock(root,exp.manifest,create=True):
        key=lane=None
        try:
            stores=stores_for(exp,root,live=True,factory=factory)
            # Preflight every selected model/lane before any new inference.
            for lane,st in stores.items():
                if exp.lanes[lane]['model_key'] in models and any(not(st.root/'cases'/f'{k}.json').exists() for k in exp.lane_ids[lane]):
                    check_service(st.root,st.opener,st.rt.manifest);st.checked=True
            seen=set()
            for st in stores.values():
                require(not seen.intersection(st.response_ids) and not exp.prior_ids.intersection(st.response_ids),'Duplicate/historical response ID')
                seen.update(st.response_ids)
            known_by_lane={l:set(st.response_ids) for l,st in stores.items()}
            selected=[(k,l) for k,l in exp.schedule if exp.lanes[l]['model_key'] in models]
            for i,(key,lane) in enumerate(selected,1):
                st=stores[lane];trace=exp.episode(key,lane,st.fetch)
                st.require_no_suffix(key,len(trace['turns']))
                new_ids=set(st.response_ids)-known_by_lane[lane]
                require(not seen.intersection(new_ids) and not exp.prior_ids.intersection(new_ids),'Reused response ID across lanes/history')
                require(exp.synthetic or not any(x.startswith('synthetic-') for x in new_ids),'Synthetic response in formal run')
                known_by_lane[lane].update(new_ids);seen.update(new_ids)
                dest=st.root/'cases'/f'{key}.json';rec=marker(trace)
                if dest.exists():require(read(dest)==rec,'Saved marker differs from replay')
                else:save(dest,rec)
                if verbose:print(f'{i}/{len(selected)} {lane} {key}: {len(trace["turns"])} calls',flush=True)
        except Exception as exc:
            save(root/'status.json',{'status':'STOPPED','test_id':key,'lane':lane,'reason':f'{type(exc).__name__}: {exc}','at':utc_now()})
            raise
        counts={l:sum((root/'arms'/l/'cases'/f'{k}.json').exists() for k in ids) for l,ids in exp.lane_ids.items()}
        save(root/'status.json',{'status':'COMPLETE' if all(counts[l]==len(exp.lane_ids[l]) for l in counts) else 'PARTIAL','completed_by_lane':counts,'at':utc_now()})


def collect(root,destination):
    destination=destination.resolve();require(not destination.is_relative_to(root.resolve()),'Put archive outside run directory')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent,delete=False) as f:tmp=Path(f.name)
    try:
        hashes={}
        with ZipFile(tmp,'w',compression=ZIP_DEFLATED) as z:
            for p in sorted(root.rglob('*')):
                rel=p.relative_to(root);require(not p.is_symlink(),'Evidence symlink')
                if not p.is_file() or any(x.startswith('.') for x in rel.parts):continue
                allowed=rel.as_posix() in {'manifest.json','status.json','reviews.json'} or rel.parts[0] in {'report','review_history'} or (len(rel.parts)>=3 and rel.parts[0]=='arms' and rel.parts[2] in {'wire','cases','service','call_ledger.jsonl'})
                if allowed:
                    b=p.read_bytes();hashes[rel.as_posix()]=digest(b);z.writestr(rel.as_posix(),b)
            z.writestr('return_hashes.json',canonical(hashes))
        with ZipFile(tmp) as z:
            require(z.testzip() is None and set(z.namelist())==set(hashes)|{'return_hashes.json'} and all(digest(z.read(n))==h for n,h in hashes.items()),'Invalid archive')
        os.replace(tmp,destination)
    finally:tmp.unlink(missing_ok=True)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('mode',choices=['verify','run','report','collect'])
    p.add_argument('--project',type=Path,required=True);p.add_argument('--run-dir',type=Path);p.add_argument('--output',type=Path);p.add_argument('--reviews',type=Path)
    p.add_argument('--models',choices=['both',*MODELS],default='both')
    p.add_argument('--endpoint-qwen36',default=os.environ.get('R21_ENDPOINT_QWEN36'));p.add_argument('--endpoint-qwen35',default=os.environ.get('R21_ENDPOINT_QWEN35'))
    a=p.parse_args()
    if a.mode!='verify' and a.run_dir is None:p.error('--run-dir is required')
    if a.mode=='collect' and a.output is None:p.error('--output is required')
    if a.reviews and a.mode not in ['report','collect']:p.error('reviews require report/collect')
    check_kit()
    with runtime(a.project) as rt:
        exp=Experiment(rt,{'qwen36':a.endpoint_qwen36,'qwen35':a.endpoint_qwen35})
        if a.mode=='verify':
            from verify_r21 import verify
            print(__import__('json').dumps(verify(exp),ensure_ascii=False));return
        root=a.run_dir.resolve()
        if a.mode=='run':run(exp,root,MODELS if a.models=='both' else (a.models,));return
        from report_r21 import report
        with lock(root,exp.manifest):
            result=report(exp,root,a.reviews)
            if a.mode=='collect':collect(root,a.output)
        print(__import__('json').dumps({'registered':result['registered_episodes'],'completed':result['completed_episodes'],'responses':result['fresh_response_ids'],'pending_public_packets':result['pending_public_packets'],'combined_development':result['combined_development']},ensure_ascii=False))

if __name__=='__main__':main()
