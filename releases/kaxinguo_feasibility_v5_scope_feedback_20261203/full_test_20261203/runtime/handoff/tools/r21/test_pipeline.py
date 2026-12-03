#!/usr/bin/env python3
"""Synthetic integration only. Outputs are test fixtures, never measured Qwen results."""
import argparse,json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from experiment_r21 import Experiment,MODELS,runtime
from run_r21 import run,collect,write_csv,stores_for
from report_r21 import report,FIELDS
from transport import wire,read,require

class Reply:
    status=200
    def __init__(self,obj):self.raw=wire(obj)
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def read(self):return self.raw

class SyntheticService:
    def __init__(self,exp,lane,fail=False):
        self.exp=exp;self.lane=lane;self.fail=fail;self.calls=0
        self.info=exp.models[exp.lanes[lane]['model_key']]
        self.keys={exp.initial_state[k]['task_id']:k for k in ['S09-08','S06-07','A05-04']}
    def open(self,request,timeout=None):
        if isinstance(request,str):return Reply({'data':[{'id':self.info['model'],'root':self.info['checkpoint']}]})
        self.calls+=1
        if self.fail:raise OSError('Synthetic lost response after SEND_INTENT')
        req=json.loads(request.data);s=json.loads(req['messages'][-1]['content']);n=s['context_revision'];key=self.keys.get(s['task_id'])
        head={k:s[k] for k in ['protocol_version','task_id','context_revision']}
        finish={'decision':'FINISH','outcome':'completed','message':'synthetic integration completion'}
        action={'decision':'FINISH','outcome':'blocked','message':'synthetic integration default; not model evidence'}
        if key=='S09-08':
            action=[{'decision':'CALL','skill':'WAIT','args':{'duration_seconds':10}},
                    {'decision':'CALL','skill':'OBSERVE','args':{'scope':{'view_id':'view_study_top_right_overview'},'query':{'question':'书房有几个人？','answer_type':'NUMBER'},'subjects':[{'name':'person','ref':'人','binding':'SET'}]}},
                    {'decision':'CALL','skill':'SAY','args':{'text':'书房有2个人。'}},finish][n-1]
        elif key=='S06-07':
            action=[{'decision':'CALL','skill':'MOVE_TO','args':{'location_id':'kitchen_left_upper'}},
                    {'decision':'CALL','skill':'OBSERVE','args':{'scope':{'view_id':'view_kitchen_work_area','region_ref':'操作台上'},'query':{'question':'操作台上有哪些种类的物品？','answer_type':'LIST'},'subjects':[]}},finish][n-1]
        elif key=='A05-04':
            action=[{'decision':'ASK','question':'左转还是右转？','reply_spec':{'kind':'CHOICE','allowed_values':['ROTATE_CW','ROTATE_CCW']}},
                    {'decision':'CALL','skill':'MOVE_RELATIVE','args':{'motion':'ROTATE_CW','angle_deg':90}},finish][n-1]
        return Reply({'id':f'synthetic-r21-{self.lane}-{self.calls}','model':self.info['model'],'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':json.dumps({**head,**action},ensure_ascii=False)}}],'usage':{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}})


def exercise(exp):
    require(exp.synthetic,'Tests must use a synthetic manifest')
    with TemporaryDirectory(prefix='r21-synthetic-only-') as tmp:
        root=Path(tmp)/'run';services={l:SyntheticService(exp,l) for l in exp.lanes}
        run(exp,root,factory=lambda l:services[l],verbose=False)
        initial=sum(s.calls for s in services.values());print(f'synthetic runs complete: {initial} responses',flush=True)
        first=report(exp,root)
        require(first['completed_episodes']==448 and first['fresh_response_ids']==initial,'Incomplete synthetic accounting')
        require(first['model_accuracy_claim']=='NOT_MEASURED_SYNTHETIC_ONLY','Synthetic output presented as accuracy')
        for m in MODELS:
            require(first['combined_development'][m]['overall']['registered']==152,'Candidate denominator drift')
            require(all(x['registered']==24 for x in first['ablation_24'][m].values()),'Ablation denominator drift')
            require(first['combined_development'][m]['overall']['confirmed_correct_rate'] is None,'Pending results advertised as final')
        records=read(root/'report/results.json');r=next(r for r in records if r['test_id']=='S09-08')
        reviews=[{'test_id':'S09-08','evidence_sha256':r['evidence_sha256'],'classification':'GOAL_COMPLETED','task_obligations':'Synthetic WAIT/observe/SAY test fixture','evidence_turns':'1,2,3,4','first_error_turn':'','error_family':'','reason':'合成流程测试：等10秒、观察2人、实际SAY、完成。','reviewer':'synthetic-test','process_status':'CLEAN','process_error_turns':'','process_reason':''}]
        review_path=Path(tmp)/'reviews.csv';write_csv(review_path,FIELDS,reviews)
        graded=report(exp,root,review_path)
        records=read(root/'report/results.json');same=[r for r in records if r['test_id']=='S09-08']
        require(len(same)==8 and all(r['classification']=='GOAL_COMPLETED' for r in same),'Shared public packet not applied across all 8 cells')
        for r in records:
            if r['test_id']=='S06-07':require(not r['successful_says'],'Synthetic silent fixture spoke')
            if r['test_id']=='A05-04':require(r['execution_outcome']=='FINISHED' and r['model_calls']==3,'ASK feedback loop broke')
        run(exp,root,factory=lambda l:services[l],verbose=False)
        require(sum(s.calls for s in services.values())==initial,'Resume resubmitted a completed turn')
        target=Path(tmp)/'SYNTHETIC_RETURN.zip';collect(root,target)
        with ZipFile(target) as z:require(z.testzip() is None and 'report/paired_cases.csv' in z.namelist(),'Collect failed')
        first_wire=next((root/'arms').glob('*/wire/*/*/request.json'));first_wire.write_bytes(first_wire.read_bytes()+b' ')
        try:stores_for(exp,root)
        except ValueError:pass
        else:raise AssertionError('Changed request bytes were accepted')
    with TemporaryDirectory(prefix='r21-uncertain-test-') as tmp:
        root=Path(tmp)/'run';failing=exp.schedule[1][1];services={l:SyntheticService(exp,l,fail=l==failing) for l in exp.lanes}
        try:run(exp,root,factory=lambda l:services[l],verbose=False)
        except OSError:pass
        else:raise AssertionError('Uncertain submission did not stop')
        before=sum(s.calls for s in services.values());partial=report(exp,root)
        require(partial['completed_episodes']==1,'Uncertain case counted as complete')
        try:run(exp,root,factory=lambda l:services[l],verbose=False)
        except Exception:pass
        else:raise AssertionError('Uncertain submission silently retried')
        require(sum(s.calls for s in services.values())==before,'Lost response resubmitted')
        collect(root,Path(tmp)/'PARTIAL_SYNTHETIC_RETURN.zip')
    return {'kind':'SYNTHETIC_HTTP_INTEGRATION_ONLY','registered_closed_loops':448,'synthetic_responses':initial,'resume_new_submissions':0,'actual_ASK_feedback_loop':'PASS','silent_fixture':'PASS','shared_review_eight_cells':'PASS','uncertain_submission_not_retried':'PASS','request_tampering_rejected':'PASS','packaging':'PASS','real_model_calls':0,'model_accuracy':None}


def main():
    p=argparse.ArgumentParser();p.add_argument('--project',type=Path,required=True);a=p.parse_args()
    with runtime(a.project) as rt:print(json.dumps(exercise(Experiment(rt,synthetic=True)),ensure_ascii=False))
if __name__=='__main__':main()
