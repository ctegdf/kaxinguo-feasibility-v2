"""Bounded checks of ASK wording against its public reply contract.

This is not a natural-language oracle. Clear contradictions are model errors;
unrecognised paraphrases remain explicitly reviewable, never silently verified.
"""
import re
from protocol import PlanError


def check_question(question, spec, shared=None):
    text = re.sub(r'\s+', '', question)
    # Do not mistake a declarative recap ("间隔一分钟，重复几次？")
    # for a request to ask the already-known interval again.
    clauses = re.split(r'[，,；;。？?]', text)
    asked = [part for part in clauses if re.search(r'请|多少|几|哪|谁|什么|多久|多远|多长|何时|还是|是否|吗|^(?:以及|及)', part)]
    text = '，'.join(asked) if asked else text
    kind = spec['kind']
    signals = {
        'target': bool(re.search(r'谁|哪(?:一?个|一?位)(?:人|孩子|对象)?|(?:目标|对象|身份|指代)|红衣和蓝衣', text)),
        'location': bool(re.search(r'哪(?:里|儿|一?处|个房间|间|个地点)|去(?:哪一个|哪个)|什么(?:地点|位置|房间)|地点|位置|房间|卧室|阳台', text)),
        'duration': bool(re.search(r'多久|多长时间|时长|间隔|多少秒|几秒|几分钟|多少分钟|秒数', text)),
        # Integer-ness is a numeric constraint, not a request for repetitions.
        # In particular "正整数秒数" still asks only for duration.
        'repeat': bool(re.search(r'几次|多少次|次数', text)),
        'distance': bool(re.search(r'多远|距离|多少米|几米|厘米', text)),
        'angle': bool(re.search(r'角度|多少度|几度|圈数', text)),
        'rotation': bool(re.search(r'顺时针|逆时针|左转|右转|旋转方向', text)),
        'report_mode': bool(re.search(r'每次|每轮|最后|统一', text) and re.search(r'汇报|告诉|报告', text)),
        'stop': bool(re.search(r'结束条件|停止条件|什么(?:时候|条件).*?(?:停|结束)|何时.*?(?:停|结束)|多久|到.*?结束', text)),
        'observation': bool(re.search(r'观察|查看|看什么|什么信息|什么内容|哪些信息|做什么|范围|内容', text)),
    }
    report_request = bool(signals['report_mode'] and re.search(r'还是|是否|吗|怎么|如何', text)
                          or re.search(r'汇报方式|报告方式', text))
    if kind == 'NUMBER':
        axis = {'DURATION_SECONDS':'duration', 'REPEAT_COUNT':'repeat',
                'DISTANCE_M':'distance', 'ANGLE_DEG':'angle'}[spec['quantity']]
        # Only interrogative quantity terms count as a second requested slot.
        extra = [key for key in ('duration','repeat','distance','angle') if key != axis and signals[key]]
        # A question can contain the right quantity and independently request a
        # second slot. Its reply contract must cover *all* information asked.
        # Mere action context ("观察几次") is not an observation-content question.
        if (report_request
                or re.search(r'观察谁|查看谁|跟随谁|跟谁|选谁|哪(?:里|儿|个地点|一处)|'
                             r'什么(?:信息|内容|范围)|哪些信息|看什么|'
                             r'(?:左转还是右转|顺时针还是逆时针)', text)):
            extra.append('independent_non_quantity_slot')
        if extra or (not signals[axis] and any(signals[k] for k in ('target','location','rotation','report_mode'))):
            raise PlanError('QUESTION_TEXT_REPLY_SPEC_MISMATCH')
        return signals[axis]
    if kind == 'CHOICE':
        axis = 'rotation' if set(spec['allowed_values']) == {'ROTATE_CW','ROTATE_CCW'} else 'report_mode'
        if not signals[axis] and any(signals.values()):
            raise PlanError('QUESTION_TEXT_REPLY_SPEC_MISMATCH')
        if any(signals[key] for key in ('duration', 'repeat', 'distance', 'angle')):
            raise PlanError('QUESTION_TEXT_REPLY_SPEC_MISMATCH')
        if re.search(r'去哪(?:里|儿|一?处)|在哪(?:里|儿|一?处)|哪个房间|谁|几次|多少次|多久|多少秒', text):
            raise PlanError('QUESTION_TEXT_REPLY_SPEC_MISMATCH')
        return signals[axis]
    if kind == 'TARGET_REF':
        if (any(signals[key] for key in ('stop', 'duration', 'repeat', 'distance', 'angle', 'rotation')) or report_request
                or (signals['location'] and not signals['target'])):
            raise PlanError('QUESTION_TEXT_REPLY_SPEC_MISMATCH')
        return signals['target']
    if kind == 'LOCATION':
        if shared is not None:
            names = {name:loc['location_id'] for loc in shared['Semantic_Map']['locations']
                     for name in (loc['location_id'],loc['name'],*loc['aliases'])}
            options = '|'.join(re.escape(name) for name in sorted(names,key=len,reverse=True))
            # Only explicit X-or-Y alternatives are binding here; a start-place
            # mentioned in surrounding narrative is not an offered destination.
            for match in re.finditer('('+options+r')(?:还是|或者|或)('+options+')',text):
                if any(names[name] not in spec['allowed_location_ids'] for name in match.groups()):
                    raise PlanError('QUESTION_TEXT_OPTIONS_MISMATCH')
        if any(signals[k] for k in ('duration','repeat','distance','angle','stop','rotation')) or report_request:
            raise PlanError('QUESTION_TEXT_REPLY_SPEC_MISMATCH')
        return signals['location'] or bool(re.search(r'选.*还是', text))
    if kind == 'CONTINUE_OR_STOP':
        if any(signals[k] for k in ('duration','repeat','distance','angle','rotation')):
            raise PlanError('QUESTION_TEXT_REPLY_SPEC_MISMATCH')
        if re.search(r'(?:不再|不要|不用|停止|取消).*?[吗？?]|是否.*(?:停止|取消)', text):
            raise PlanError('QUESTION_POLARITY_MISMATCH')
        return bool(re.search(r'还需要|是否.*(?:继续|需要)|继续.*[吗？?]', text))
    if kind == 'FOLLOW_PARAMS':
        fields = set(spec['requested_fields'])
        if ('target_ref' not in fields and re.search(r'跟随谁|跟谁|跟随(?:对象|目标)', text)) or (
                'stop_condition' not in fields and re.search(r'什么时候停止|何时停止|请.*(?:结束条件|停止条件)', text)):
            raise PlanError('QUESTION_REQUESTS_KNOWN_FIELD')
        if ('stop_condition' not in fields and (signals['duration'] or signals['stop'])):
            raise PlanError('QUESTION_REQUESTS_KNOWN_FIELD')
        if any(signals[key] for key in ('repeat', 'distance', 'angle', 'rotation')) or report_request:
            raise PlanError('QUESTION_TEXT_REPLY_SPEC_MISMATCH')
        return (('target_ref' not in fields or signals['target']) and
                ('stop_condition' not in fields or signals['stop']))
    if kind == 'OBSERVE_PARAMS':
        if any(signals[key] for key in ('duration', 'repeat', 'distance', 'angle', 'rotation', 'stop')) or report_request:
            raise PlanError('QUESTION_TEXT_REPLY_SPEC_MISMATCH')
        # The generic public fallback explicitly asks only for still-missing axes.
        generic = bool(re.search(r'尚未明确|缺失|缺少|未明确', text))
        if not generic:
            requests = {'scope': bool(re.search(r'哪(?:里|个房间|一?处)|什么(?:范围|位置)|请.*(?:范围|地点)', text)),
                        'target': bool(re.search(r'观察(?:谁|哪位|哪个)|查看(?:谁|哪位|哪个)|哪个(?:对象|孩子)|请.*(?:观察对象|目标对象)', text)),
                        'query': bool(re.search(r'什么(?:信息|内容)|哪些(?:具体)?信息|看什么|(?:看看|查看|观察)[^，,；;？?]*的什么|请.*(?:观察内容|想知道的内容)', text))}
            if any(requests[field] for field in spec['known_values']):
                raise PlanError('QUESTION_REQUESTS_KNOWN_FIELD')
            if any(value and field not in spec['requested_fields'] for field, value in requests.items()):
                raise PlanError('QUESTION_TEXT_REPLY_SPEC_MISMATCH')
        return generic or signals['observation'] or signals['target'] or signals['location']
    return False
