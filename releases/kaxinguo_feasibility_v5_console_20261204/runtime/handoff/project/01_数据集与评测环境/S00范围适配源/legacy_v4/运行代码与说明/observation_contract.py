"""Public v4 observation capabilities and explicit authoring compatibility.

The legacy projection is only for offline data construction, never a model-output
repair. The public interface contains questions and answer shapes, not operations.
"""
from copy import deepcopy

VERSION = 'kaxinguo_feasibility_v4'
DATASET = 'home_branch_planning_dataset_v7'
ANSWER_SELECTIONS = {
    'BOOLEAN': ['SINGLE', 'ANY_MATCH'],
    'NUMBER': ['ALL_MATCHES'],
    'TEXT': ['SINGLE'],
    'STRING_LIST': ['ALL_MATCHES'],
    'ENTITY_DESCRIPTION_LIST': ['SINGLE', 'ALL_MATCHES'],
}
LEGACY_DOMAINS = {
    'PEOPLE_COUNT': 'people_count', 'ACTIVITY_DESCRIPTION': 'activity',
    'APPEARANCE_DESCRIPTION': 'appearance', 'OBJECT_CATEGORIES': 'categories',
    'PRESENCE': 'existence', 'READ_TEXT': 'text',
}


def legacy_capabilities(shared):
    """Explicit offline projection for preserved v3 authored fact fixtures."""
    result = {}
    for view, capability in shared['Observation_Capabilities'].items():
        if 'queries' in capability:
            result[view] = deepcopy(capability)
            continue
        queries = {}
        for legacy, domain in LEGACY_DOMAINS.items():
            if domain not in capability['facts']:
                continue
            fact = capability['facts'][domain]
            selections = (['SINGLE', 'ALL_MATCHES'] if domain in {'activity', 'appearance'}
                          else ['ANY_MATCH', 'SINGLE'] if domain == 'existence'
                          else ['SINGLE'] if domain == 'text' else ['ALL_MATCHES'])
            queries[legacy] = {key: deepcopy(fact[key]) for key in ('target_scope', 'target_refs') if key in fact}
            queries[legacy]['selections'] = selections
        result[view] = {'location_id': capability['location_id'], 'queries': queries}
    return result


def build_v4_shared(source):
    """Rebuild public v4 capabilities from the unchanged v3 declarations."""
    shared = deepcopy(source)
    capabilities = {}
    for view, old in source['Observation_Capabilities'].items():
        if 'facts' in old:
            capabilities[view] = deepcopy(old)
            continue
        facts = {}
        for legacy, rule in old['queries'].items():
            domain = LEGACY_DOMAINS[legacy]
            fact = {key: deepcopy(rule[key]) for key in ('target_scope', 'target_refs') if key in rule}
            if domain in {'activity', 'appearance'}:
                fact.update(answer_types=['ENTITY_DESCRIPTION_LIST', 'TEXT', 'BOOLEAN'],
                            selections=['SINGLE', 'ALL_MATCHES', 'ANY_MATCH'],
                            operations=['DESCRIBE', 'LOCAL_PREDICATE'])
            else:
                answer, operation = {'people_count': ('NUMBER', 'COUNT'), 'categories': ('STRING_LIST', 'CATEGORIES'),
                                     'existence': ('BOOLEAN', 'EXISTS'), 'text': ('TEXT', 'READ_TEXT')}[domain]
                fact.update(answer_types=[answer], selections=list(ANSWER_SELECTIONS[answer]), operations=[operation])
            facts[domain] = fact
        capabilities[view] = {'location_id': old['location_id'],
                              'visible_regions': ['PEOPLE', 'TABLETOP', 'WALL'], 'facts': facts}
    shared['Observation_Capabilities'] = capabilities
    shared.pop('Observation_Queries', None)
    shared['Observation_Target_Binding'].pop('legacy_query_table', None)
    from observation_targets import REFERENCE_ALIASES
    shared['Observation_Target_Binding']['reference_aliases'] = deepcopy(REFERENCE_ALIASES)
    shared['protocol_version'] = VERSION
    shared['Shared_Protocol']['protocol_version'] = VERSION
    shared['Shared_Protocol']['observation_rule'] = '一次OBSERVE以target、scope和query提出一个当前可见事实问题；query含自然语言question与answer_type。先到视角所属地点，答案形态不自动增加能力。'
    shared['Observation_Query_Contract'] = {
        'answer_selections': deepcopy(ANSWER_SELECTIONS),
        'note': '能力领域用于公开边界声明；模型只输出自然语言问题和答案形态，不选择业务枚举。允许同义问法、明确对象后的省略指代及已声明事实的局部真假判断。',
        'excluded_domains': ['心理与动机', '过去未来推断', '听到或理解', '物品数量', '未声明的物体姿态、门状态与空间关系'],
        'quantity_boundary': '首期NUMBER仅用于人物数量；ALL_MATCHES不直接返回BOOLEAN，量词和跨范围任务条件由规划器基于充分事实判断。',
        'query_consistency': '问题、对象、范围必须一致；保留颜色、身份、单复数和空间限定。未知表达或缺少事实不等于正常否定结果。',
    }
    shared['Skill_Definitions']['OBSERVE'] = {
        'description': '在合法视角回答一个具体的当前可见事实问题；不隐含导航、播报或任务分支决策。',
        'args': {'target': {'ref': '对象或对象集合的非空语言指代', 'selection': 'SINGLE / ALL_MATCHES / ANY_MATCH'},
                 'scope': {'view_id': '合法视角且属于当前位置'},
                 'query': {'question': '根据用户任务生成的具体观察问题，允许同义表达及指代',
                           'answer_type': 'BOOLEAN / NUMBER / TEXT / STRING_LIST / ENTITY_DESCRIPTION_LIST'}},
        'result': {'status': 'SUCCESS', 'data': {'location_id': '实际地点', 'target': '原样回显', 'scope': '原样回显',
                    'query': '原样回显问题及答案形态', 'resolution': 'RESOLVED / NOT_FOUND / AMBIGUOUS',
                    'value': '符合答案形态与选择方式；SINGLE未找到/歧义时为null', 'summary': '忠实说明本次结构化结果'}}}
    shared['Control_Definitions']['ASK']['target_ref_description'] = '当前任务中需要澄清的对象语言指代，可用于观察、跟随和接收者确认；不改变原任务的单一/群体范围。'
    shared['Default_Policies']['D05'] = '群体接收者可由同范围已观察人数大于零支持，不需要姓名。'
    shared['Default_Policies']['D25'] = '同一任务要求多项观察：分别保留每项信息需求，按合法具体问题拆分；不能用人数代替活动，也不能用类别代替物品数量。'
    shared['Reply_Parser_Support']['OBSERVE_PARAMS'] = {
        'fields': ['target', 'scope', 'query'],
        'natural_replies': ['人数', '看看孩子在做什么', '红衣孩子', '书房', '通知卡上的文字'],
        'note': '用户以自然语言说明必要对象、范围或所求内容。软件依据意图形成question、answer_type和selection，不询问技术枚举；多轮补齐且组合合法才成功。'}
    return shared
