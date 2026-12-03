"""Public branch tests and native replay of the registered R17 traces in this study."""
from copy import deepcopy
from ask_gate import ready_action,is_ask
from baseline import canonical
from panel import ARMS,BASE,CANDIDATE
from transport import digest,require,wire
from header_schema import public_header


def boundary_checks(exp, template):
    from jsonschema import Draft202012Validator
    shared=exp.rt.shared
    checks=0
    def sample(text,binding=None,ret=None):
        state=deepcopy(template)
        state["current_goal"]={"initial_request":text,"constraints":[],"completion_description":None}
        state["task_context"]["resolved_entities"]={"locations":[],"return_location_id":ret,"follow_target_ref":binding}
        return state
    def check(state, expected):
        nonlocal checks
        require(ready_action(state,shared)==expected,"Public ASK boundary: "+state["current_goal"]["initial_request"])
        checks+=1
    def rot(direction,angle):
        return {"skill":"MOVE_RELATIVE","args":{"motion":direction,"angle_deg":angle}}
    def fol(target,**stop):
        return {"skill":"FOLLOW","args":{"target_ref":target,"stop_condition":stop}}
    for goal,out in (
        ("请原地向左转半圈",rot("ROTATE_CCW",180)),("往右转0.25圈",rot("ROTATE_CW",90)),
        ("顺时针旋转三点五度",rot("ROTATE_CW",3.5)),("逆时针转两圈",rot("ROTATE_CCW",720)),
        ("请跟随蓝衣人持续七秒",fol("蓝衣人",kind="DURATION",duration_seconds=7)),
        ("跟着蓝衣人半分钟，随后去饭厅说“集合”",fol("蓝衣人",kind="DURATION",duration_seconds=30)),
        ("跟着蓝衣人到书房停止，最后说“到了”",fol("蓝衣人",kind="REACH_LOCATION",location_id="study_top_right"))):
        check(sample(goal),out)
    check(sample("跟着它半分钟。","这只猫"),fol("这只猫",kind="DURATION",duration_seconds=30))
    check(sample("跟着这台移动机器人到厨房停止","这台移动机器人"),fol("这台移动机器人",kind="REACH_LOCATION",location_id="kitchen_left_upper"))
    for goal in (
        "转半圈","左转一下","旋转","往右转零度","往右转负十度","不要向右转半圈","如果有人，向右转半圈",
        "说“向右转半圈”","绕桌子右转半圈","向右转半圈还是向左转半圈","向左转三圈，改成顺时针",
        "向右转十十度","向右转二米","向右转九十度，再前进半米","向右转半圈？","明天向右转半圈",
        "跟着他一分钟","跟着那只狗一分钟","跟着蓝衣人","请跟着那个一个人","跟着杯子一分钟",
        "跟着蓝衣人到厨房或一分钟任一先到就停","如果人少就跟着蓝衣人一分钟","跟着蓝衣人一分钟，再问我去哪",
        "跟着蓝衣人一分钟，然后回原处说“到了”","跟着蓝衣人一分钟，再去未登记的地方说“到了”",
        "前进半米，再跟着蓝衣人一分钟","跟着蓝衣人一分钟，然后回厨房说“到了”，再等十秒",
        "跟着蓝衣人十十分","跟着蓝衣人一分钟，然后去厨房说“到了”再说“等我”","先读“跟着蓝衣人一分钟”",
        "跟着蓝衣人最多一分钟","跟着蓝衣人满零秒","跟着蓝衣人一分钟；因到时说“到了”"):
        check(sample(goal),None)
    check(sample("跟着蓝衣人一分钟","红衣人"),None)
    check(sample("跟着这只狗半分钟","那只狗"),None)
    check(sample("跟着它一分钟","茶杯"),None)
    check(sample("跟着蓝衣人一分钟，然后回客厅说“到了”",ret="study_top_right"),None)
    for name in ("history","revision","goal_constraint","goal_completion","active","runtime","motion"):
        st=sample("往右转半圈")
        if name=="history":st["events"]=[{}]
        if name=="revision":st["context_revision"]=2
        if name=="goal_constraint":st["current_goal"]["constraints"]=["先询问我"]
        if name=="goal_completion":st["current_goal"]["completion_description"]="听到我的指令后结束"
        if name=="active":st["runtime"]["active_call_id"]="running"
        if name=="runtime":st["runtime"]["state"]="EXECUTING"
        if name=="motion":st["robot_state"]["motion_status"]="moving"
        check(st,None)
    for phrase,masked in (("往右转半圈",True),("往右转一下",False)):
        state=sample(phrase)
        before=exp.builder.build(state,mode=BASE)["structured_outputs"]["json"]
        after=exp.builder.build(state,mode=CANDIDATE)["structured_outputs"]["json"]
        sample_ask={**public_header(state),"decision":"ASK","question":"要转多少度？请用度回答。","reply_spec":{"kind":"NUMBER","quantity":"ANGLE_DEG"}}
        require(Draft202012Validator(before).is_valid(sample_ask) and Draft202012Validator(after).is_valid(sample_ask)!=masked,
                "ASK is not available exactly where registered")
        require([b for b in after["anyOf"] if not is_ask(b)]==[b for b in before["anyOf"] if not is_ask(b)],"A CALL or FINISH branch changed")
        checks+=1
    return checks



def verify(exp):
    rt=exp.rt;first=None
    counts={};exposure={}
    for stage,cases in (("R14",exp.history),("R18",exp.pilot)):
        tested=0;gated=[]
        for key,rec in cases.items():
            state,shared,env=rt.h.context_for(exp.cases[key])
            if first is None:first=state
            for n,step in enumerate(rec["steps"],1):
                require(digest(canonical(state))==step["state_sha256"],"Changed historical public state")
                base=exp.builder.build(state,mode=BASE)
                new=exp.builder.build(state,mode=CANDIDATE)
                expected=deepcopy(base)
                proof=ready_action(state,shared)
                if proof:
                    require(n==1,"ASK changed beyond the initial decision")
                    gated.append(key)
                    sc=expected["structured_outputs"]["json"]
                    sc["anyOf"]=[b for b in sc["anyOf"] if not is_ask(b)]
                require(wire(expected)==wire(new),"R18 changes outside the one registered schema branch")
                archived=base if stage=="R14" else new
                require(digest(wire(archived))==step["request_sha256"],"Archived R14/R18 request changed")
                if stage=="R18":
                    require(digest(wire(base))==step["base_sha256"] and bool(proof)==step["ask_removed"],"R18 pilot eligibility changed")
                for arm,want in ((BASE,base),(CANDIDATE,new)):
                    actual,route=exp.request(state,shared,exp.cfg,exp.system,arm)
                    require(wire(actual)==wire(want) and route["ask_removed"]==(arm==CANDIDATE and proof is not None),"Native request differs")
                try:
                    pending,accepted=rt.h.F.accept_step_output(state,step["proposal"],shared)
                    feedback=env.step(accepted)
                    state=rt.h.F.append_completed_event(pending,accepted,feedback,shared)
                except (ValueError,RuntimeError) as exc:
                    require(step["error"]==str(exc) and n==len(rec["steps"]),"Historical error or suffix changed")
                else:
                    require(step["error"] is None and digest(canonical(feedback))==step["feedback_sha256"],"Historical feedback changed")
                tested+=1
        counts[stage]=tested
        require(sorted(gated)==exp.anchor["eligible_ids"],"ASK changed outside the original census eligibility")
        exposure[stage]=len(gated)
    require(counts=={"R14":608,"R18":76},"Historical coverage mismatch")
    return {"development_worlds":len(exp.cases),"paired_controls":len(exp.pilot),"registered_closed_loops":len(exp.schedule),
            "new_one_step_proposals":len(exp.probe_schedule),"historical_native_turns":counts,"historical_masked_first_turns":exposure,
            "boundary_checks":boundary_checks(exp,first),"fresh_model_calls":0}
