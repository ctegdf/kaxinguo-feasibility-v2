"""Public observation wording: render only the requested fact and resolution."""


def observation_question(args, shared_context):
    """Render a deterministic question from the concrete three-axis request."""
    target = args['target']['ref']
    query = args['query_type']
    templates = {
        'PEOPLE_COUNT': '当前指定视野中，{target}有多少人？',
        'ACTIVITY_DESCRIPTION': '当前指定视野中，{target}正在做什么？',
        'OBJECT_CATEGORIES': '当前指定区域中，{target}有哪些种类？',
        'PRESENCE': '当前指定视野中是否存在{target}？',
        'READ_TEXT': '当前指定视野中，{target}写了什么？请返回原文。',
        'APPEARANCE_DESCRIPTION': '请描述当前指定视野中{target}的外观。',
    }
    return templates[query].format(target=target)


def observation_summary(data, shared_context):
    """NOT_FOUND/AMBIGUOUS are normal results; never invent an activity."""
    target = data['target']['ref']
    resolution = data['resolution']
    if resolution == 'NOT_FOUND':
        return f'当前指定视野中未找到所指的{target}。'
    if resolution == 'AMBIGUOUS':
        return f'当前指定视野中有多个匹配的{target}，需要明确具体对象。'
    query, value = data['query_type'], data['value']
    names = {loc['location_id']: loc['name'] for loc in shared_context['Semantic_Map']['locations']}
    if query == 'PEOPLE_COUNT':
        if target in {'视野内所有人', '所有人', '人', '人物'}:
            return f"{names[data['location_id']]}的当前指定视野里看到了{value}个人。"
        return f'当前指定视野中匹配{target}的有{value}人。'
    if query in {'ACTIVITY_DESCRIPTION', 'APPEARANCE_DESCRIPTION'}:
        label = '行动' if query == 'ACTIVITY_DESCRIPTION' else '外观'
        if not value:
            return f'当前指定视野中没有匹配{target}的人物{label}结果。'
        return '；'.join(f"{item['target_ref']}：{item['description']}" for item in value) + '。'
    if query == 'OBJECT_CATEGORIES':
        area = '书桌上' if 'study' in data['scope']['view_id'] else '厨房操作台上'
        return area + ('看到了' + '、'.join(value) + '。' if value else '没有看到物品。')
    if query == 'PRESENCE':
        if target == '杯子':
            area = '书桌上' if 'study' in data['scope']['view_id'] else '厨房操作台上'
            return area + ('看到了杯子。' if value else '没有看到杯子。')
        if target == '餐具':
            return '餐桌上' + ('看到了餐具。' if value else '没有看到餐具。')
        if target == '请勿打扰标识':
            return '书桌上' + ('有' if value else '没有') + '“请勿打扰”标识。'
        return f'当前指定视野中' + ('存在' if value else '没有看到') + target + '。'
    if query == 'READ_TEXT':
        return f'{target}写着“{value}”。' if value else f'{target}为空白。'
    raise ValueError('UNKNOWN_OBSERVATION_QUERY')
