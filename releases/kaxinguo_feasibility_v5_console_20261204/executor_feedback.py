"""Attribute executor receipts and keep a serializable record of each call."""

from copy import deepcopy
import json


def _encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def _unique_members(pairs):
    obj = {}
    for name, value in pairs:
        if name in obj:
            raise ValueError(f'回执含重复字段 {name}')
        obj[name] = value
    return obj


def _record(ledger, status, task_id, call_id, **details):
    entry = {'status': status, 'task_id': task_id, 'call_id': call_id, **details}
    ledger.setdefault('entries', []).append(deepcopy(entry))
    return entry


def _active_call(context):
    runtime = context.get('runtime', {})
    task_id = context.get('task_id')
    call_id = runtime.get('active_call_id')
    pending = context.get('_pending_decision', {})
    if (runtime.get('state') == 'EXECUTING' and pending.get('decision') == 'CALL'
            and isinstance(task_id, str) and task_id
            and isinstance(call_id, str) and call_id
            and not (context.get('_completed') or context.get('_superseded'))):
        return task_id, call_id
    return None


def _call(ledger, task_id, call_id):
    return ledger.get('calls', {}).get(task_id, {}).get(call_id)


def dispatch(pending, ledger):
    """Register a call before an adapter may produce any effects.

    The caller must serialize operations on one session and persist DISPATCHED
    before invoking the adapter. A resumed call can only be queried or settled.
    """
    identity = _active_call(pending)
    if identity is None:
        return _record(ledger, 'NO_PENDING', pending.get('task_id'), None,
                       reason='没有待执行的技能调用')
    task_id, call_id = identity
    call = _call(ledger, task_id, call_id)
    if call is not None:
        return _record(ledger, 'ALREADY_DISPATCHED', task_id, call_id,
                       call_state=call['state'])
    ledger.setdefault('calls', {}).setdefault(task_id, {})[call_id] = {
        'state': 'PENDING', 'checks': 0, 'decision': deepcopy(pending['_pending_decision']),
    }
    return _record(ledger, 'DISPATCHED', task_id, call_id)


def submit(pending_or_current, ledger, receipt, shared, *, operator_coverage=False):
    """Record a receipt and return the current or newly advanced context."""
    from unified_runtime import append_completed_event

    context = pending_or_current
    try:
        raw_receipt = json.loads(_encode(receipt))
    except (ValueError, TypeError, OverflowError, RecursionError):
        return context, _record(ledger, 'REJECTED', context.get('task_id'), None,
                                raw_receipt=repr(receipt), reason='回执须为可保存的 JSON')
    try:
        parsed = json.loads(receipt, object_pairs_hook=_unique_members) if isinstance(receipt, str) else raw_receipt
        matched_payload = _encode(parsed)
    except (ValueError, TypeError, OverflowError, RecursionError) as error:
        return context, _record(ledger, 'REJECTED', context.get('task_id'), None,
                                raw_receipt=raw_receipt, reason=f'回执不是有效的 JSON（{error}）')

    def record(status, task_id, call_id, **details):
        return _record(ledger, status, task_id, call_id, raw_receipt=raw_receipt, **details)

    if not isinstance(parsed, dict):
        return context, record('REJECTED', context.get('task_id'), None, reason='回执须为 JSON 对象')
    task_id, call_id = parsed.get('task_id'), parsed.get('call_id')
    for field, value in (('task_id', task_id), ('call_id', call_id)):
        if not isinstance(value, str) or not value.strip():
            return context, record('REJECTED', context.get('task_id'), None,
                                   reason=f'{field} 须为非空字符串')
    if set(parsed) != {'task_id', 'call_id', 'result'}:
        return context, record('REJECTED', task_id, call_id,
                               reason='回执须包含 task_id、call_id、result，且不得有其他字段')
    if not isinstance(parsed['result'], dict):
        return context, record('REJECTED', task_id, call_id, reason='result 须为 JSON 对象')
    if task_id != context.get('task_id'):
        return context, record('REJECTED', task_id, call_id, reason='task_id 与当前任务不符')

    call = _call(ledger, task_id, call_id)
    if call is not None and call['state'] == 'ACCEPTED':
        if matched_payload == _encode(call['receipt']):
            return context, record('DUPLICATE', task_id, call_id)
        return context, record('CONFLICT', task_id, call_id, reason='与已接收的同号回执冲突')

    identity = _active_call(context)
    if identity is None:
        return context, record('REJECTED', task_id, call_id, reason='没有待确认的技能调用')
    if call_id != identity[1]:
        return context, record('REJECTED', task_id, call_id, reason='call_id 与待确认调用不符')
    if call is None or call['decision'] != context['_pending_decision']:
        return context, record('REJECTED', task_id, call_id, reason='找不到对应的已下发调用')
    try:
        updated = append_completed_event(deepcopy(context), call['decision'], parsed['result'], shared,
                                         operator_coverage=operator_coverage)
    except (ValueError, KeyError, TypeError) as error:
        return context, record('REJECTED', task_id, call_id, reason=str(error))

    call.update(state='ACCEPTED', receipt=deepcopy(parsed))
    return updated, record('ACCEPTED', task_id, call_id, receipt=deepcopy(parsed))


def query(context, ledger, limit):
    """Count a check on the original call and expose uncertainty at the limit."""
    if type(limit) is not int or limit < 1:
        raise ValueError('核查次数上限须为正整数')
    identity = _active_call(context)
    if identity is None:
        return _record(ledger, 'NO_PENDING', context.get('task_id'), None,
                       reason='没有待确认的技能调用')
    task_id, call_id = identity
    call = _call(ledger, task_id, call_id)
    if call is None or call['state'] == 'ACCEPTED':
        return _record(ledger, 'NO_PENDING', task_id, call_id,
                       reason='没有待确认的已下发调用')
    if call['state'] == 'PENDING':
        call['checks'] += 1
        if call['checks'] >= limit:
            call['state'] = 'UNCONFIRMED'
    reason = '执行结果未确认' if call['state'] == 'UNCONFIRMED' else '等待原调用回执'
    return _record(ledger, call['state'], task_id, call_id, reason=reason, checks=call['checks'])
