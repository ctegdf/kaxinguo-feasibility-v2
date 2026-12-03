"""Execute authored fixture programs or compile their static form to ordinary BTs."""
from copy import deepcopy
from build_reference_plans import Builder
from protocol import VERSION, evaluate


def replace_slots(value, lookup):
    if isinstance(value, dict):
        if set(value)=={'slot','path'}:
            return lookup(value['slot'],value['path'])
        return {k:replace_slots(v,lookup) for k,v in value.items()}
    if isinstance(value,list):return [replace_slots(v,lookup) for v in value]
    return deepcopy(value)


def compile_program(spec):
    if spec['metadata']['architecture_support']!='BOTH':
        raise ValueError('STEP_ONLY_DYNAMIC_OR_HISTORY_PROGRAM')
    builder=Builder(spec['task_id'])
    initial=spec['public']['start']
    def build(ops, variables, location):
        nodes=[];variables=dict(variables)
        def lookup(key,path):return {'ref':{'node_id':variables[key],'path':path}}
        for op in ops:
            kind=op['op']
            if kind=='goto':
                destination=replace_slots(op['location_id'],lookup)
                if location==destination:continue
                if isinstance(location,dict) or isinstance(destination,dict):
                    condition={'op':'EQ','left':deepcopy(location),'right':deepcopy(destination)}
                    nodes.append(builder.choose(builder.branch(condition),builder.branch({'op':'NOT','condition':condition},builder.move(destination))))
                else:nodes.append(builder.move(destination))
                location=destination
            elif kind=='call':
                decision=replace_slots(op['decision'],lookup)
                node=builder.action(decision['skill'],**decision['args']);nodes.append(node)
                if 'id' in op:variables[op['id']]=node
                if decision['skill'] in {'FOLLOW','MOVE_RELATIVE','MOVE_TO'}:
                    location={'ref':{'node_id':node,'path':['robot_state','current_location_id']}}
            elif kind=='ask':
                node=builder.ask_spec(op['question'],op['spec']);nodes.append(node);variables[op['id']]=node
            elif kind=='end':
                if 'message' in op:
                    nodes.append(builder.add('END',outcome='completed' if op['outcome']=='completed' else 'unresolved',message=op['message']))
                else:
                    nodes.append(builder.end('completed' if op['outcome']=='completed' else 'unresolved'))
            elif kind=='branch':
                condition=replace_slots(op['condition'],lookup)
                yes=build(op['yes'],variables,location);no=build(op['no'],variables,location)
                nodes.append(builder.choose(builder.branch(condition,*yes),builder.branch({'op':'NOT','condition':condition},*no)))
            else:raise ValueError('STATIC_BT_CANNOT_EXPAND_RUNTIME_REPEAT')
        return nodes
    return builder.finish(builder.seq(*build(spec['public']['program'],{},initial)))


def execute_program(spec, initial_events=()):
    """An evaluator fixture interpreter, never used as a model planning fallback."""
    values={};state={'current_location_id':spec['public']['start'],'motion_status':'stopped'}
    for entry in initial_events:
        state=deepcopy(entry['result']['robot_state'])
        if entry['decision'].get('skill')=='OBSERVE':values['prior']=deepcopy(entry['result'])
    def lookup(key,path):
        value=values[key]
        for part in path:value=value[part]
        return deepcopy(value)
    def concrete(value):
        value=replace_slots(value,lookup)
        if isinstance(value,dict) and set(value)=={'concat'}:
            return ''.join(str(concrete(part)) for part in value['concat'])
        if isinstance(value,dict) and set(value)=={'sum'}:
            return sum(concrete(part) for part in value['sum'])
        if isinstance(value,dict):return {key:concrete(item) for key,item in value.items()}
        if isinstance(value,list):return [concrete(item) for item in value]
        return value
    def run(ops):
        nonlocal state
        for op in ops:
            kind=op['op']
            if kind=='goto':
                destination=concrete(op['location_id'])
                if state['current_location_id']==destination:continue
                result=yield {'decision':'CALL','skill':'MOVE_TO','args':{'location_id':destination}}
                state=deepcopy(result['robot_state'])
            elif kind=='call':
                result=yield concrete(op['decision']);state=deepcopy(result['robot_state'])
                if 'id' in op:values[op['id']]=deepcopy(result)
            elif kind=='ask':
                result=yield {'decision':'ASK','question':op['question'],'reply_spec':deepcopy(op['spec'])}
                values[op['id']]=deepcopy(result);state=deepcopy(result['robot_state'])
            elif kind=='end':
                outcome=op['outcome']
                yield {'decision':'FINISH','outcome':outcome,'message':op.get('message', '已完成当前任务。' if outcome=='completed' else '目标未满足或当前能力不支持；已完成明确的独立收尾。')}
            elif kind=='branch':
                condition=concrete(op['condition']);yes=evaluate(condition,{})
                yield from run(op['yes'] if yes else op['no'])
            elif kind=='repeat':
                count=concrete(op['count'])
                if type(count) is not int or count<=0:raise ValueError('INVALID_REPEAT_COUNT')
                summaries=[]
                for _ in range(count):
                    yield from run(op['body'])
                    if op.get('collect'):
                        summaries.append(values['each']['data']['summary'])
                if op.get('collect'):values[op['collect']]={'data':{'summary':''.join(summaries)}}
            else:raise ValueError(kind)
    yield from run(spec['public']['program'])
