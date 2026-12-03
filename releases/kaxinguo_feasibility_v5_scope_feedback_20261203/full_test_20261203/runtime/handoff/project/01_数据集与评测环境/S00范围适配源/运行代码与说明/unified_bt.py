"""Execute existing static BT plans through the same v5 decision environment."""
from copy import deepcopy
from unified_schema import validate


def execute(plan, environment, shared):
    validate('bt_output',plan,shared)
    if plan['decision']!='PLAN':return []
    nodes={n['id']:n for n in plan['behavior_tree']['nodes']};results={};trace=[];active=set()
    def resolve(value):
        if isinstance(value,list):return [resolve(x) for x in value]
        if not isinstance(value,dict):return value
        if set(value)=={'ref'}:
            r=value['ref'];v=results[r['node_id']]
            for p in r['path']:v=v[p]
            return deepcopy(v)
        if set(value)=={'concat'}:return ''.join(str(resolve(x)) for x in value['concat'])
        return {k:resolve(v) for k,v in value.items()}
    def predicate(value):
        op=value['op']
        if op=='AND':return all(predicate(x) for x in value['conditions'])
        if op=='OR':return any(predicate(x) for x in value['conditions'])
        if op=='NOT':return not predicate(value['condition'])
        a,b=resolve(value['left']),resolve(value['right'])
        return {'EQ':lambda:a==b,'GT':lambda:a>b,'LT':lambda:a<b}[op]()
    def node(nid):
        if nid in active:raise ValueError('CYCLIC_BT')
        active.add(nid);n=nodes[nid];typ=n['type']
        try:
            if typ=='SEQUENCE':return all(node(k) for k in n['children'])
            if typ=='SELECTOR':return any(node(k) for k in n['children'])
            if typ=='CONDITION':return predicate(n['condition'])
            if typ=='END':d={'decision':'FINISH','outcome':'blocked' if n['outcome']=='unresolved' else n['outcome'],'message':n['message']}
            elif typ=='ASK':d={'decision':'ASK','question':n['question'],'reply_spec':resolve(n['reply_spec'])}
            else:d={'decision':'CALL','skill':n['skill'],'args':resolve(n['args'])}
            validate('decision',d,shared)
            result=environment.step(d);results[nid]=deepcopy(result)
            trace.append({'decision':d,'feedback':result})
            return True
        finally:active.remove(nid)
    node(plan['behavior_tree']['root_id'])
    if not trace or trace[-1]['decision']['decision']!='FINISH':raise ValueError('BT_DID_NOT_REACH_TERMINAL')
    return trace
