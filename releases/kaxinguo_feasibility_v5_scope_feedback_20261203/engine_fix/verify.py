"""Reproduce historical decisions on a frozen compiler and an isolated patched copy."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from install import REL, BASE, digest, transform

HERE = Path(__file__).resolve().parent
INPUT = HERE/'replay_inputs.json.gz'
def read(p): return json.loads(Path(p).read_bytes())
def dump(p,obj): Path(p).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')
def signature(obj): return digest(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode())
def checked(fn):
    try: return {'ok':fn()}
    except ValueError as exc:return {'error':str(exc)}

def controls(shared):
    from unified_cases import person,child,world
    from unified_observe import observe
    def make(ref,age,color,activity):
        return person(ref,ref,color=color,age=age,activity=activity)
    yellow=make('黄衣小朋友','CHILD','黄','画画')
    green=make('绿衣大人','ADULT','绿','看书')
    groups=[yellow,green]
    urban='view_kitchen_overview'
    def evaluate(question,entities=groups,typ='LIST',subjects=(),view=urban,room='kitchen_left_upper'):
        args={'query':{'question':question,'answer_type':typ},'scope':{'view_id':view},'subjects':list(subjects)}
        return checked(lambda:observe(args,world(view,entities),shared,room,0,[])['answer'])
    set_children=[dict(name='kids',ref='孩子',binding='SET')]
    unique=[dict(name='p',ref='人',binding='UNIQUE')]
    return {
      'two_kitchen':evaluate('厨房里的人分别在做什么？'),
      'reverse_order':evaluate('厨房里的人分别在做什么？',list(reversed(groups))),
      'one_child_filtered':evaluate('厨房里的孩子分别在做什么？',subjects=set_children),
      'empty_room':evaluate('厨房里的人分别在做什么？',[]),
      'living_room':evaluate('客厅里的人分别在做什么？',[green],view='view_living_room_overview',room='living_room_bottom_center'),
      'colloquial_verb':evaluate('厨房里的孩子分别在干什么？',subjects=set_children),
      'wrong_room_in_question':evaluate('客厅里的人分别在做什么？'),
      'narrower_subject':evaluate('厨房里的人分别在做什么？',subjects=set_children),
      'wrong_room_in_subject':evaluate('厨房里的人分别在做什么？',subjects=[dict(name='p',ref='客厅里的人',binding='SET')]),
      'explicit_unique':evaluate('厨房里的人分别在做什么？',subjects=unique),
      'scalar':evaluate('厨房里的人分别在做什么？',typ='TEXT'),
      'mixed_clause':evaluate('厨房里的人分别在做什么？有几个杯子？'),
      'unseen_modifier':evaluate('厨房里的隐形人分别在做什么？'),
      'wrong_view':evaluate('厨房里的人分别在做什么？',room='living_room_bottom_center'),
      'future':evaluate('厨房里的人明天分别在做什么？'),
      'compound_subjects':evaluate('红衣孩子和蓝衣孩子分别在做什么？',subjects=[dict(name='red',ref='红衣孩子',binding='UNIQUE'),dict(name='blue',ref='蓝衣孩子',binding='UNIQUE')]),
      'already_supported':evaluate('厨房里的人各自在做什么？'),
    }

def worker(kit,path):
    sys.path.insert(0,str((kit/REL).parent))
    from unified_legacy import LegacyEnvironment
    from unified_observe import check_request
    from unified_runtime import make_step_input,accept_step_output,append_completed_event
    configs=next((kit/'handoff/project').glob('*/20261111_V5_r4_P05_fixed294/configs'))
    data=json.loads(gzip.decompress(INPUT.read_bytes()));shared=read(configs/'shared_context.json')
    fixtures=read(configs/'private_fixtures.json')
    items=[]
    for arm,cid,split,n,args,loc,events in data['records']:
        res=checked(lambda:check_request(args,shared,loc,events))
        items.append(signature(res))
    # Frozen reference traces cover even development tasks that received no model OBSERVE.
    reference={}
    for cid,fix in sorted(fixtures.items()):
        events=list(fix['initial_events'])
        loc=events[-1]['result']['robot_state']['current_location_id'] if events else fix['initial_robot_state']['current_location_id']
        checked_turns=[]
        for n,turn in enumerate(fix['reference_trace_migrated'],1):
            d=turn['decision'];fb=turn['feedback']
            if d.get('skill')=='OBSERVE':
                result=checked(lambda:check_request(d['args'],shared,loc,events))
                checked_turns.append([n,signature(result)])
            loc=fb['robot_state']['current_location_id'];idx=len(events)+1
            events.append(dict(event_id=f'event_{idx:03d}',context_revision=idx,decision=d,result=fb))
        reference[cid]=checked_turns
    focus={}
    for arm,packet in data['focus_packets'].items():
        fix=fixtures[packet['test_id']];context=make_step_input(fix)
        src=fix['legacy_source'];env=LegacyEnvironment(src['public'],src['private'],fix,shared)
        for t in packet['turns']:
            assert context==t['public_state']
            try:
                pending,decision=accept_step_output(context,t['proposal'],shared)
                fb=env.step(decision);context=append_completed_event(pending,decision,fb,shared)
            except ValueError as exc:
                focus[arm]={'error':str(exc),'turn':t['turn']};break
            if t['feedback'] is not None:assert t['feedback']==fb
            else:
                assert context['events'][-1]['result']==fb and context['events'][-1]['decision']==decision
                focus[arm]={'turn':t['turn'],'receipt':fb,'next_decision_state':context['runtime']['state'],'next_revision':context['context_revision'],'proposal_sha256':signature(t['proposal'])}
    dump(path,{'model_signatures':items,'reference_signatures':reference,'focus':focus,'controls':controls(shared)})

def main(kit,result):
    data=json.loads(gzip.decompress(INPUT.read_bytes()))
    if digest((kit/REL).read_bytes())!=BASE:raise ValueError('supply an unmodified frozen kit')
    with tempfile.TemporaryDirectory(prefix='r25-activity-') as temp:
        temp=Path(temp);dst=temp/'kit';shutil.copytree(kit/'handoff/project',dst/'handoff/project')
        for name in ('before','after'):
            if name=='after':transform(dst)
            subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),'--kit',str(dst),'--worker',str(temp/(name+'.json'))],check=True)
        before,after=[read(temp/(name+'.json')) for name in ('before','after')]
        transform(dst,revert=True)
        assert digest((dst/REL).read_bytes())==BASE
    changed=[r[:4] for r,a,b in zip(data['records'],before['model_signatures'],after['model_signatures'],strict=True) if a!=b]
    assert all(cid=='S05-02' and n==2 for _,cid,_,n in changed) and len(changed)==4
    assert before['reference_signatures']==after['reference_signatures']
    assert set(before['focus'])==set(after['focus'])=={r[0] for r in changed}
    for arm,item in after['focus'].items():
        original=data['focus_packets'][arm]['turns'][-1]
        assert before['focus'][arm]['error']==original['error']['message']=='SEMANTIC_REVIEW_REQUIRED: UNSUPPORTED_REFERENCE_MODIFIER:分别'
        expected=[{'target_ref':'红衣人','description':'看书'},{'target_ref':'蓝衣人','description':'整理书桌'}]
        assert item['receipt']['status']=='SUCCESS' and item['receipt']['data']['answer']['value']==expected
        assert item['receipt']['data']['query']==original['proposal']['args']['query']
        assert item['next_decision_state']=='DECIDING' and item['next_revision']==3
    positive={'two_kitchen':{'黄衣小朋友':'画画','绿衣大人':'看书'},'reverse_order':{'黄衣小朋友':'画画','绿衣大人':'看书'},'one_child_filtered':{'黄衣小朋友':'画画'},'empty_room':{},'living_room':{'绿衣大人':'看书'},'colloquial_verb':{'黄衣小朋友':'画画'}}
    for name,expected in positive.items():
        obs=after['controls'][name]; assert 'error' in before['controls'][name],(name,before['controls'][name])
        assert {v['target_ref']:v['description'] for v in obs['ok']['value']}==expected,(name,obs)
    for name in before['controls'].keys()-positive.keys():
        assert before['controls'][name]==after['controls'][name],name
        assert ('ok' if name=='already_supported' else 'error') in before['controls'][name],name
    result_data={'scope':'R24 historical turn replay, no new inference','inputs_sha256':digest(INPUT.read_bytes()),'compiler_before_sha256':BASE,
        'registered_cases_by_split':{k:len(v) for k,v in data['cases_by_split'].items()},
        'registered_model_arms':4,'recorded_observe_turns':len(changed)+sum(x==y for x,y in zip(before['model_signatures'],after['model_signatures'])),
        'recorded_observe_by_split':dict(Counter(x[2] for x in data['records'])),'changed_turns':changed,'unchanged_observe_turns':len(data['records'])-len(changed),
        'frozen_reference_scenarios':len(before['reference_signatures']),'frozen_reference_observe_proposals':sum(len(v) for v in before['reference_signatures'].values()),'changed_reference_proposals':0,
        'focus_before':before['focus'],'focus_after':after['focus'],'control_before':before['controls'],'control_after':after['controls'],
        'new_model_calls':0,'continuation_after_repaired_turn':'not observed'}
    dump(result,result_data); print(f"{len(changed)} repaired recorded turns; {len(data['records'])} recorded OBSERVE; {len(positive)} positive controls.")
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--kit',type=Path,required=True);ap.add_argument('--result',type=Path,default=Path('activity_verification.json'));ap.add_argument('--worker',type=Path,help=argparse.SUPPRESS);args=ap.parse_args()
    if args.worker:worker(args.kit.resolve(),args.worker)
    else:main(args.kit.resolve(),args.result)
