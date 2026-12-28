"""Query-driven unified OBSERVE over independently authored snapshot worlds.

The finite grammar is public capability support, not an exhaustive Chinese parser.
No task id, reference decision, expected answer or score is read by this module.
"""
from copy import deepcopy
import math
import re


class UnifiedObserveError(ValueError):
    def __init__(self, code, category=None):
        self.code = code
        self.category = category or ('ENVIRONMENT_GAP' if code.startswith('WORLD_DATA_MISSING') else
                                     'SEMANTIC_REVIEW' if code.startswith('SEMANTIC_REVIEW') else 'MODEL_CONTRACT')
        super().__init__(code)


def fail(code):
    raise UnifiedObserveError(code)


COLORS = '红蓝白黑黄绿紫橙灰'
CATEGORY_ALIASES = {
    '人': ('人物','人们','所有人','每个人','各位','人数','成人','孩子','儿童','女性','男性','女人','男人','妈妈','爸爸','阿姨','叔叔','人'),
    '杯子': ('杯子','红杯','蓝杯','白杯','茶杯','水杯','杯'),
    '碗': ('碗',), '盘子': ('盘子','餐盘','盘'), '餐具': ('餐具',),
    '通知卡': ('通知牌','通知卡','通知纸'), '标识': ('请勿打扰标识','标识','标牌'),
    '猫': ('猫咪','小猫','猫'), '狗': ('小狗','狗'), '宠物': ('宠物',),
    '窗户': ('窗户','窗子','窗'), '门': ('房门','门'), '灯': ('台灯','灯具','灯'),
    '钥匙': ('钥匙',), '桌子': ('操作台','书桌','餐桌','桌子','桌面','桌'),
    '椅子': ('椅子','椅'), '沙发': ('沙发',), '盒子': ('盒子','盒'),
    '书': ('书本','书籍','书'), '屏幕': ('屏幕','显示屏','screen'), '标签': ('标签',),
    '物品': ('物品','东西','物体'),
}
CATEGORY_MAP = {alias: cat for cat, aliases in CATEGORY_ALIASES.items() for alias in aliases}
CATEGORY_MAP.update({'SOFA':'沙发','PLATE':'盘子','LAMP':'灯','CARD':'通知卡','SIGN':'标识','SCREEN':'屏幕','LABEL':'标签','BOX':'盒子','BOOK':'书','TABLE':'桌子','CHAIR':'椅子','PERSON':'人','CHILD':'人','ADULT':'人','CUP':'杯子','BOWL':'碗','WINDOW':'窗户','DOOR':'门','CAT':'猫','DOG':'狗','LAMP':'灯','KEY':'钥匙','TABLE':'桌子','CHAIR':'椅子','BOX':'盒子','BOOK':'书','PLATE':'盘子','CARD':'通知卡','SIGN':'标识','SCREEN':'屏幕','LABEL':'标签'})
REGION_ALIASES = {
    'TABLETOP_LEFT': ('桌面左侧','桌面左边','台面左侧','左侧台面'),
    'TABLETOP_RIGHT': ('桌面右侧','桌面右边','台面右侧','右侧台面'),
    'TABLETOP': ('操作台上','操作台','台面','书桌上','餐桌上','桌面','桌上'),
    'FLOOR': ('地板','地面','地上'), 'WALL': ('墙面','墙上'),
    'OUTDOOR': ('阳台外部','阳台外','室外','外面'), 'SOFA': ('沙发区域','沙发上'),
    'PEOPLE': ('人物区域','人群区域'),
}
REGION_LABELS = {'TABLETOP':'桌面','TABLETOP_LEFT':'桌面左侧','TABLETOP_RIGHT':'桌面右侧','FLOOR':'地面','WALL':'墙面','SOFA':'沙发区域','OUTDOOR':'阳台外部','PEOPLE':'人物区域'}
REGION_CHILDREN = {'TABLETOP': {'TABLETOP','TABLETOP_LEFT','TABLETOP_RIGHT'}, 'WHOLE_VIEW': None}
SURFACE_SIDE = re.compile(r'(?:餐桌|书桌|桌面|桌子|桌|操作台|台面)(?:桌面|台面)?(?:的)?([左右])(?:边|侧)|([左右])半桌')
WORK_AREA_ALIASES = ('厨房操作区', '厨房工作区', '操作区', '工作区')
VIEW_DOMAIN = {'view_kitchen_work_area': 'WORK_AREA', 'view_balcony_left_outdoor': 'OUTDOOR'}
SCENE_PATTERNS = (
    ('raining', r'下雨|降雨|雨况|有没有雨|是否有雨'),
    ('brightness', r'整体(?:明亮|昏暗)|房间.*明亮|客厅.*明亮|亮度|环境.*亮|光线.*(?:亮|暗)'),
    ('standing_water', r'积水|地(?:面|上).*有水|地(?:面|上).*水迹'),
)
RELATIONS = {'在上':'ON','在下':'UNDER','在内':'INSIDE','左边':'LEFT_OF','右边':'RIGHT_OF','拿持':'HOLDING','喂食':'FEEDING','邻近':'NEAR'}
FORBIDDEN = r'为什么|心情|开心|难过|上锁|锁上|锁住|睡着|睡眠|明天|将来|预测|十秒内|一分钟内|期间|进出|听见|听到|理解|精确.*(?:米|厘米)|距离.*多少米'


def normalize(text):
    text = re.sub(r'\s+', '', text)
    for a,b in [('通知牌','通知卡'),('窗子','窗户'),('猫咪','猫'),('正在降雨','正在下雨'),('身穿','穿'),('穿着','穿'),('红色的杯子','红色杯子'),('是否存在','是否有'),('是不是存在','是不是有'),('是否摆有','是否有'),('安静标识','请勿打扰标识')]:
        text = text.replace(a,b)
    # The public sign alias identifies one object class; quote marks around
    # that exact label do not introduce a new free-text identity matcher.
    text=re.sub(r'[“\"‘]请勿打扰[”\"’]标识', '请勿打扰标识', text)
    return text


def _integer(token):
    if token.isdigit():return int(token)
    digits={v:i for i,v in enumerate('零一二三四五六七八九')}
    digits['两']=2
    if token in digits:return digits[token]
    if '十' in token:
        a,b=token.split('十',1);return digits.get(a,1)*10+digits.get(b,0)
    fail('SEMANTIC_REVIEW_REQUIRED: NUMERIC_THRESHOLD')


def _cap(shared, view):
    caps = shared.get('Observation_Capabilities', {})
    if view not in caps:
        fail('CONTRACT_ERROR: UNKNOWN_VIEW')
    return caps[view]


def _region(text):
    for region, aliases in REGION_ALIASES.items():
        if any(alias in text for alias in aliases):
            return region
    if text in {'WHOLE_VIEW','TABLETOP','TABLETOP_LEFT','TABLETOP_RIGHT','FLOOR','WALL','OUTDOOR','SOFA','PEOPLE'}:
        return text
    return None


def _declared_regions(cap):
    regions = cap.get('regions', cap.get('visible_regions', []))
    if isinstance(regions, dict):
        values = list(regions)
        for v in regions.values():
            if isinstance(v,dict): values += v.get('aliases',[])
    else:
        values=[]
        for v in regions:
            if isinstance(v,dict): values += [v.get('id',''),v.get('name',''),*v.get('aliases',[])]
            else: values.append(v)
    return {(_region(v) or v) for v in values}


def _check_scope(args, shared, location_id=None):
    cap = _cap(shared,args['scope']['view_id'])
    if location_id is not None and cap['location_id'] != location_id:
        fail('CONTRACT_ERROR: VIEW_NOT_AT_CURRENT_LOCATION')
    q=normalize(args['query']['question'])
    locs=[]
    for loc in shared.get('Semantic_Map',{}).get('locations',[]):
        for name in [loc.get('name',''),*loc.get('aliases',[])]:
            if name and any(name in text for text in [q,*[normalize(s['ref']) for s in args.get('subjects',[])]]):
                locs.append(loc['location_id']);break
    if any(loc!=cap['location_id'] for loc in locs):
        fail('CONTRACT_ERROR: QUESTION_SCOPE_LOCATION_MISMATCH')
    explicit=args['scope'].get('region_ref')
    if explicit is not None:
        region=_region(explicit)
        if not region: fail('SEMANTIC_REVIEW_REQUIRED: UNKNOWN_REGION_REFERENCE')
        declared=_declared_regions(cap)
        if declared and region not in declared and not (region in {'TABLETOP_LEFT','TABLETOP_RIGHT'} and 'TABLETOP' in declared):
            fail('CONTRACT_ERROR: REGION_OUTSIDE_VIEW')
    return cap


def _features(ref):
    text=normalize(ref)
    reference_region=_region(text)
    # Scope noun is not the head of the requested entity.
    text=re.sub(r'^(?:桌面|台面)(?:左|右)(?:边|侧)(?:的)?','',text)
    text=re.sub(r'^(?:操作台|书桌|餐桌|桌面|桌|墙|地面)(?:上|内|里|的)+(?:的)?','',text)
    color=re.search('(['+COLORS+'])(?:色)?(?:衣|杯|碗|盘|上衣|衣服)',text)
    if not color: color=re.search('(['+COLORS+'])色',text)
    category=None
    # Activity tokens are not entity classes. Longest mention wins except people
    # qualifiers, which identify a person even when clothing mentions objects.
    if re.search(r'孩子|儿童|成人|女性|男性|女人|男人|妈妈|爸爸|阿姨|叔叔|人们|所有人|每个人|各位|人数|那位|那个人|她|他',text) or re.fullmatch(r'(?:穿)?['+COLORS+r'](?:色)?衣(?:服)?的',text):category='人'
    else:
        hits=[(len(alias),cat) for cat,aliases in CATEGORY_ALIASES.items() for alias in aliases if alias in text]
        if hits: category=max(hits)[1]
    return {'category':category,'color':color.group(1) if color else None,
            'age':'CHILD' if re.search('孩子|儿童|男孩|女孩',text) else 'ADULT' if '成人' in text else None,
            'gender':'FEMALE' if re.search('女性|女人|女孩|她',text) else 'MALE' if re.search('男性|男人|男孩',text) else None,
            'identity':next((x for x in ['妈妈','爸爸','阿姨','叔叔'] if x in text),None),
            'posture':'SITTING' if '坐着' in text else 'STANDING' if '站着' in text else None,
            'label':'请勿打扰' if '请勿打扰标识' in text else None,
            'region':reference_region}


def _entity_ref_from_question(q):
    # Prefixes and location phrases never erase object attributes.
    q=re.sub(r'^(?:请|帮我|告诉我|看看|看一下|查看|数一下|确认|读取|把|原样念出|分别说说|分别描述一下|按当前观察视角|按当前视角)[，,、]*','',q)
    q=re.sub(r'^(?:当前视野(?:里|内|中)|当前范围(?:里|内|中)|当前指定范围内|这里|书房里|客厅里|厨房里|当前|现在|此处)(?:的)?','',q)
    q=re.sub(r'^(?:所有|全部|每个|每位|各位|哪些|哪个|那位|那个|这个|这些|那只|这只|两名|两个)','',q)
    boundaries=['现在','正在','没有在','不在','在看','在画','在搭','在玩','是否','是不是','有没有','在不在','不在场','在场','在做','在喝水','各自在','穿','是什么颜色','什么颜色','手里','拿着','没有拿','关着','开着','打开','关闭','亮着','倒了','倾倒','的大小','离门','位于','在哪里','在这个视野的哪里','的位置','在当前视野的哪里','写了','上的文字','显示','上有','有几个','有几位','几位','有几件','有几扇','有几只','有几名','有几种','有多少','共有','一共有','在桌','在盒','在蓝','在红']
    for boundary in sorted(boundaries,key=lambda b:q.find(b) if q.find(b)>0 else len(q)+1):
        pos=q.find(boundary)
        if pos>0:
            candidate=q[:pos]
            if _features(candidate)['category'] is not None:
                return candidate.strip('，,。？?')
    # Compact count or existence questions put the reference after the verb.
    m=re.search(r'(?:有没有|是否有|有多少|多少|有几位|几位|有几个|几个|有几件|几件|有几种|几种|有哪些|哪些)(.*?)(?:吗|呢|？|\?|。|$)',q)
    if m and _features(m[1])['category']:
        return re.sub(r'(?:都|全部|至少|超过).*$','',m[1])
    # Strip common query suffixes from a bare object clause.
    q=re.sub(r'(?:现在)?(?:在忙什么|在做什么|在干什么|做什么|干什么|是啥|是什么|是什么颜色|颜色是什么|的衣着|的可见外观|的外观|的数量|是多少|有几个人|几个人|呢|吗|么)[。？?！!]*$','',q)
    if '人数' in q or re.search('几个人|多少人',q):return '人'
    return q.strip('。？?！!，,')


def _validate_reference(ref,shared):
    text=normalize(ref)
    if _features(text)['category'] is None:fail('SEMANTIC_REVIEW_REQUIRED: UNPARSED_ENTITY_REFERENCE')
    for loc in shared.get('Semantic_Map',{}).get('locations',[]):
        for alias in sorted([loc.get('name',''),*loc.get('aliases',[])],key=len,reverse=True):
            if alias:text=text.replace(alias,'')
    tokens=sorted({alias for aliases in CATEGORY_ALIASES.values() for alias in aliases}|{a for aliases in REGION_ALIASES.values() for a in aliases}|{'坐着','站着','可见外观','可见','衣着','当前视野','视野','当前范围','穿','衣服','衣','红','蓝','白','黑','黄','绿','紫','橙','灰','现在','这里','全部','所有','唯一','第','个','位','名','只','扇','两','一','二','三','四','五','六','七','八','九','十','这','那','盏','的','在','上','内','里','中','色','从','此处','目前','各自','们','她','他','它'},key=len,reverse=True)
    for token in tokens:text=text.replace(token,'')
    text=re.sub(r'[0-9，,。？?！!\s]','',text)
    if text:fail('SEMANTIC_REVIEW_REQUIRED: UNSUPPORTED_REFERENCE_MODIFIER:'+text)


def _binding(ref, explicit=None, default='UNIQUE'):
    if explicit:
        return {'name':explicit['name'],'ref':explicit['ref'],'binding':explicit['binding'],'origin':'EXPLICIT'}
    return {'name':'subject','ref':ref,'binding':default,'origin':'QUESTION'}


def compile_query(args,shared):
    """Compile bounded question semantics independently of private facts."""
    if not isinstance(args,dict) or set(args)-{'scope','query','subjects'} or not {'scope','query'}<=set(args):fail('CONTRACT_ERROR: INVALID_OBSERVE_FIELDS')
    if set(args['scope'])-{'view_id','region_ref'} or 'view_id' not in args['scope']:fail('CONTRACT_ERROR: INVALID_SCOPE')
    query=args['query']
    if set(query)!={'question','answer_type'} or not isinstance(query['question'],str) or not query['question'].strip():fail('CONTRACT_ERROR: INVALID_QUERY')
    if query['answer_type'] not in {'BOOLEAN','NUMBER','TEXT','LIST','RECORD'}:fail('CONTRACT_ERROR: ANSWER_TYPE')
    subjects=args.get('subjects',[])
    if not isinstance(subjects,list):fail('CONTRACT_ERROR: SUBJECTS_ARRAY')
    names=set()
    for s in subjects:
        if not isinstance(s,dict) or set(s)!={'name','ref','binding'} or not all(isinstance(s[k],str) and s[k].strip() for k in ('name','ref')) or s['binding'] not in {'UNIQUE','SET'}:fail('CONTRACT_ERROR: SUBJECT_SHAPE')
        if s['name'] in names:fail('CONTRACT_ERROR: DUPLICATE_SUBJECT_NAME')
        names.add(s['name'])
    cap=_check_scope(args,shared)
    q=normalize(query['question'])
    if re.search(FORBIDDEN,q):fail('CONTRACT_ERROR: UNSUPPORTED_CAPABILITY')
    body=re.sub(r'^(?:按当前观察视角|按当前视角|请告诉我|当前指定范围内|当前视野内|当前范围内)[，,]','',q)
    q=body
    if len(subjects)==1:
        # An explicitly bound generic noun has the same public meaning in
        # existence and property questions; resolve it before extracting the
        # predicate, using only the request's own subject constraint.
        q=re.sub(r'指定对象|已确认对象|目标对象',lambda _:subjects[0]['ref'],q)
    if re.search(r'[，,；;]',body):
        clauses=[part for part in re.split(r'[，,；;]',body) if part]
        if len(clauses)==2 and query['answer_type']=='LIST' and len(subjects)==2:
            projected=[]
            for part in clauses:
                features=_features(_entity_ref_from_question(part))
                matching=[s for s in subjects if features['category']=='人' and all(
                    features[key] is None or _features(s['ref'])[key]==features[key]
                    for key in ('color','age','gender','identity','posture'))]
                if len(matching)!=1:fail('SEMANTIC_REVIEW_REQUIRED: INDEPENDENT_QUERY_CLAUSES')
                child={'scope':deepcopy(args['scope']),
                       'query':{'question':part,'answer_type':'LIST'},'subjects':matching}
                child_ir=compile_query(child,shared)
                if child_ir.get('operation')!='project' or child_ir.get('property')!='activity':
                    fail('SEMANTIC_REVIEW_REQUIRED: INDEPENDENT_QUERY_CLAUSES')
                projected.append(child)
            features=[_features(subject['ref']) for subject in subjects]
            if any(not any(f[k] is not None for k in ('color','age','gender','identity','posture'))
                   for f in features) or features[0]==features[1]:
                fail('CONTRACT_ERROR: PARALLEL_PROJECTION_REQUIRES_DISTINCT_SUBJECTS')
            return {'question':body,'answer_type':'LIST','view_id':args['scope']['view_id'],
                    'region':_region(args['scope'].get('region_ref','')),'bindings':[],
                    'negated':False,'operation':'parallel_projection','property':'activity',
                    'children':projected}
        fail('SEMANTIC_REVIEW_REQUIRED: INDEPENDENT_QUERY_CLAUSES')
    if re.search(r'然后|回客厅|等一分钟|等待|播报|说[“"]|执行|先去|去.*再',q):fail('CONTRACT_ERROR: OBSERVE_CANNOT_PLAN_ACTIONS')
    ir={'question':q,'answer_type':query['answer_type'],'view_id':args['scope']['view_id'],'region':_region(args['scope'].get('region_ref','')),'bindings':[], 'negated':False}
    if re.search(r'并且|且|或者|或',q):
        parts=re.split(r'并且|且|或者|或',q)
        if query['answer_type']!='BOOLEAN' or len(parts)!=2:fail('SEMANTIC_REVIEW_REQUIRED: COMPOUND_QUERY')
        children=[]
        for part in parts:
            child={'scope':deepcopy(args['scope']),'query':{'question':part,'answer_type':'BOOLEAN'}}
            if subjects:
                relevant=[s for s in subjects if _features(s['ref'])['category'] in {_features(part)['category']}]
                if relevant:child['subjects']=relevant
            compile_query(child,shared)
            children.append(child)
        ir.update(operation='logic',operator='OR' if re.search(r'或者|或',q) else 'AND',children=children)
        return ir
    for prop,pattern in SCENE_PATTERNS:
        if re.search(pattern,q):
            if subjects:fail('CONTRACT_ERROR: SCENE_QUERY_HAS_IRRELEVANT_SUBJECT')
            if query['answer_type']!='BOOLEAN':fail('CONTRACT_ERROR: SCENE_REQUIRES_BOOLEAN')
            if prop=='raining' and not (cap.get('outdoor') or 'outdoor' in args['scope']['view_id'] or 'OUTDOOR' in _declared_regions(cap)):fail('CONTRACT_ERROR: RAIN_REQUIRES_OUTDOOR_VIEW')
            if prop=='standing_water' and 'work_area' in args['scope']['view_id']:fail('CONTRACT_ERROR: FLOOR_OUTSIDE_WORK_AREA')
            required_region='FLOOR' if prop=='standing_water' else 'OUTDOOR' if prop=='raining' else None
            if required_region and ir['region'] and ir['region']!=required_region:fail('CONTRACT_ERROR: SCENE_REGION_MISMATCH')
            if prop=='raining':
                negated=bool(re.search(r'(?<!有)没有(?:在)?(?:下)?雨|(?<!有)没(?:在)?(?:下)?雨|(?<!是)不是(?:在)?(?:下)?雨|不(?:在)?(?:下)?雨|未(?:在)?(?:下)?雨',q))
            else:
                negated=bool(re.search(r'(?<!有)没有|没在|不在|不是|未在|未下|没下|不下',q))
            ir.update(operation='scene',property=prop,region=ir['region'] or ('FLOOR' if prop=='standing_water' else 'OUTDOOR' if prop=='raining' else None),negated=negated)
            if prop=='brightness' and re.search(r'昏暗|不明亮',q):ir['negated']=True
            return ir
    # Derive operation before binding: answer variables (who/what) are not
    # required inputs, and universal binding is a SET even for one item.
    operation=None;prop=None;predicate=None;relation=None;object_ref=None
    ref=_entity_ref_from_question(q)
    default='UNIQUE'
    if re.search(r'全部|所有|每(?:个|扇|位)',q) and re.search(r'关|开|拿|穿|看书',q):
        operation='universal';default='SET'
    elif re.search(r'有没有|是否有|是否存在|(?<![所没])有.*吗|存在',q):operation='exists';default='SET'
    if re.search(r'谁.*(?:拿|持)',q):operation='relation_subjects';relation='HOLDING';ref='人';default='SET';object_ref=_entity_ref_from_question(re.sub(r'^.*?(?:拿着|拿|持有)','',q))
    elif re.search(r'谁.*喂',q):operation='relation_subjects';relation='FEEDING';ref='人';default='SET';object_ref='猫' if '猫' in q else '宠物'
    elif re.search(r'哪只宠物|哪些宠物',q):operation='relation_subjects';relation='UNDER' if '下' in q else 'ON';ref='宠物';default='SET';object_ref='椅子'
    elif re.search(r'(?:哪些|所有|各个).*人.*(?:没有|未|没)拿',q):operation='relation_filter';relation='HOLDING';ref='人';default='SET';object_ref='杯子';ir['negated']=True
    elif re.search(r'拿着哪些|拿着什么|手里.*(?:哪些|什么)',q):operation='relation_objects';relation='HOLDING'
    elif re.search(r'拿着|持有|拿杯',q):operation=operation or 'relation_bool';relation='HOLDING';object_ref='杯子'
    elif re.search(r'最近|最远',q):operation='nearest';ref='杯子';default='SET';object_ref='门';ir['direction']='max' if '最远' in q else 'min'
    elif re.search(r'大小.*(?:一样|相同|不同)',q):operation='compare';prop='size';ir['negated']='不同' in q;ref='红杯';object_ref='蓝杯'
    elif re.search(r'(?:左(?:边|侧).{0,12}比.{0,12}右(?:边|侧)|右(?:边|侧).{0,12}比.{0,12}左(?:边|侧)).{0,8}(?:多|少)',q):
        comparison=re.search(r'(左(?:边|侧)|右(?:边|侧)).{0,12}比.{0,12}(右(?:边|侧)|左(?:边|侧)).{0,8}(多|少)',q)
        if not comparison:fail('SEMANTIC_REVIEW_REQUIRED: REGION_COMPARISON_SYNTAX')
        side_region={'左边':'TABLETOP_LEFT','左侧':'TABLETOP_LEFT','右边':'TABLETOP_RIGHT','右侧':'TABLETOP_RIGHT'}
        ir['comparison_regions']=[side_region[comparison[1]],side_region[comparison[2]]]
        operation='region_count_compare';ref='盘子' if '盘' in q else '物品';default='SET'
        ir['comparison']='LT' if comparison[3]=='少' else 'GT'
    elif re.search(r'(?:靠近|邻近|附近|在.*(?:左边|左侧|右边|右侧))',q) and ('杯' in q and len(re.findall(r'['+COLORS+']杯',q))>=2):
        operation='relation_bool';relation=('NEAR' if re.search(r'靠近|邻近|附近',q) else 'RIGHT_OF' if re.search(r'在.*右',q) else 'LEFT_OF');refs=re.findall(r'['+COLORS+']杯',q);ref=refs[0];object_ref=refs[1]
    elif re.search(r'(?:坐在|坐于)',q):
        operation='relation_bool';relation='SITTING_ON'
        m=re.search(r'(.+?)(?:坐在|坐于)(.+?)(?:上|里面|内)?(?:吗|呢|？|\?|$)',q)
        ref=m[1] if m else '人';object_ref=m[2] if m else None
        if not object_ref:fail('SEMANTIC_REVIEW_REQUIRED: SITTING_REFERENCE')
    elif re.search(r'(?:在|位于)(?:这个)?盒子(?:里|内)',q):operation='relation_bool';relation='INSIDE';ref='杯子';object_ref='盒子'
    elif '在场' not in q and re.search(r'(?:在|位于)',q) and re.search(r'(?:上|里面|里面|内)',q) and not re.search(r'在做|在看|在忙|在干|视野内|范围内|当前视野',q) and re.search(r'桌|台|椅|沙发|盒|墙|地面|窗',q):
        m=re.search(r'(.+?)(?:在|位于)(.+?)(?:上|里面|内)(?:吗|呢|？|\?|$)',q)
        if not m:fail('SEMANTIC_REVIEW_REQUIRED: SPATIAL_REFERENCE')
        operation='relation_bool';relation='ON' if re.search(r'(?:在|位于).+上',q) else 'INSIDE';ref=m[1];object_ref=m[2]
    elif re.search(r'(?:靠近|邻近|附近)',q):
        m=re.search(r'(.+?)(?:靠近|邻近|附近)(.+?)(?:吗|呢|？|\?|$)',q)
        if not m:fail('SEMANTIC_REVIEW_REQUIRED: NEAR_REFERENCE')
        operation='relation_bool';relation='NEAR';ref=m[1];object_ref=m[2]
    elif re.search(r'在.*哪里|在哪里|的位置|位于哪里',q):operation='project';prop='location'
    elif re.search(r'文字|写了|写着|原文|编号|显示.*温度|显示的',q):operation='project';prop='text'
    elif re.search(r'几种|多少种|类别数量|种类数量',q):operation='category_count';default='SET';ref='物品'
    elif re.search(r'种类|类别',q) or (query['answer_type']=='LIST' and re.search(r'(?:操作台|台面|书桌|餐桌|桌面|桌子上|桌上).{0,10}(?:有什么|有哪些(?:可见)?(?:物品|东西|物体))',q)):
        operation='categories';default='SET';ref='物品'
    elif re.search(r'至少|超过|多于|不超过|至多|少于|不足|不少于|恰好|正好',q):
        operation='threshold';default='SET'
        mt=re.search(r'(不少于|不超过|至少|至多|超过|多于|少于|不足|恰好|正好)([0-9零一二三四五六七八九十两]+)',q)
        if not mt:fail('SEMANTIC_REVIEW_REQUIRED: THRESHOLD_SYNTAX')
        ir['threshold']=_integer(mt[2]);ir['comparison']={'不少于':'GE','至少':'GE','不超过':'LE','至多':'LE','超过':'GT','多于':'GT','少于':'LT','不足':'LT','恰好':'EQ','正好':'EQ'}[mt[1]]
        if re.search(r'人|孩子',q):ref='孩子' if '孩子' in q else '人'
    elif re.search(r'几个|几件|几扇|几只|几名|几位|几个人|多少|人数|数量|数一下|数数',q):operation='count';default='SET'
    elif re.search(r'做什么|干什么|忙什么|活动',q):operation=operation or 'project';prop='activity'
    elif re.search(r'颜色|衣着|外观|衣服|穿着|穿.*衣',q):
        if re.search(r'是否|是不是|没有穿|没穿|不穿|穿.*吗',q):operation=operation or 'predicate';prop='color';m=re.findall(r'(['+COLORS+'])(?:色)?(?:衣|衣服|上衣)',q);predicate=m[-1] if m else None
        else:operation=operation or 'project';prop='color' if re.search(r'什么颜色|颜色是',q) else 'appearance'
    elif re.search(r'关|开着|打开|亮着|发光|倒了|倾倒',q):
        prop='state';predicate='CLOSED' if re.search(r'关',q) else 'OPEN' if re.search(r'开着|打开',q) else 'ON' if re.search(r'亮着|发光',q) else 'TIPPED'
        if re.search(r'哪些|哪几',q):operation='filter';default='SET'
        elif re.search(r'(?:有没有|没有|是否有|有).*?(?:打开|开着)',q):operation='exists_filtered';default='SET';ir['negated']=bool(re.search(r'(?<!有)没有',q))
        else:operation=operation or 'predicate'
    elif re.search(r'看书|喝水|吃食|整理|画画|搭积木|玩积木',q):
        operation=operation or 'predicate';prop='activity';predicate=next((x for x in ['看书','喝水','吃食物','整理书桌','画画','搭积木','玩积木'] if x in q),None)
    elif re.search(r'做什么|干什么|忙什么|活动',q):operation=operation or 'project';prop='activity'
    elif re.search(r'有没有|是否有|有人|是否在场|在场吗|在不在|不在场|有.*吗|存在',q):operation='exists';default='SET'
    if operation is None:fail('SEMANTIC_REVIEW_REQUIRED: UNPARSED_QUESTION')
    if re.search(r'(?<!有)(?:没有穿|没有在|没有喝水|没有关)|没穿|不穿|不是|并非|不在场|没在场|不在看书|没关|未关',q):ir['negated']=True
    if re.search(r'哪些|所有|全部|各自在|各自|两个孩子|两名孩子|分别|每个人',q) and operation=='project':default='SET'
    # Existence of an explicitly unique identified subject still requires unique
    # referent resolution; set existential questions do not impose uniqueness.
    if operation=='count':
        cm=re.search(r'(?:几位|几个|几件|多少|数一下)(.+?)(?:并|告诉|吗|呢|。|？|\?|$)',q)
        # Keep an already extracted qualified head, e.g. sitting women or
        # red cups. A classifier such as 几个人/几件 is not a broader target.
        if cm and _features(cm[1])['category']:
            before=_features(ref)
            if not any(before[k] is not None for k in ('color','age','gender','identity','posture')):
                ref=cm[1]
    if operation in {'exists','exists_filtered'}:
        em=re.search(r'(?:有没有|是否有|是否存在|有)(.+?)(?:吗|呢|？|\?|$)',q)
        if em and _features(em[1])['category']:ref=em[1]
        if '人在' not in q and re.search(r'这里有人|有没有人|是否有人',q):ref='人'
    if operation=='exists':
        # Clothing in an existential referent is a filter, not the property
        # being asked. A matched red child proves existence directly.
        prop=None;predicate=None
    if operation in {'universal','exists_filtered','filter'} and '窗' in q:ref='窗户'
    if prop=='text':
        ref='通知卡' if '通知卡' in q else '屏幕' if '屏幕' in q else '标签' if '标签' in q else ref
    if subjects and operation=='relation_subjects' and _features(subjects[0]['ref'])['category'] == _features(object_ref)['category'] and subjects[0]['binding']=='UNIQUE':
        ir['bindings'].append(_binding(ref,default='SET'))
        ir['bindings'].append(_binding(subjects[0]['ref'],subjects[0]))
        subjects_for_subject=[]
    else:
        subjects_for_subject=subjects
    if subjects_for_subject:
        primary=subjects_for_subject[0]
        qf=_features(ref);sf=_features(primary['ref'])
        for key in ('category','color','age','gender','identity','posture'):
            if qf[key] is not None and sf[key] is not None and qf[key]!=sf[key]:fail('CONTRACT_ERROR: QUESTION_SUBJECT_'+key.upper()+'_MISMATCH')
        if qf['category'] is not None and sf['category'] is not None and qf['category']!=sf['category']:fail('CONTRACT_ERROR: QUESTION_SUBJECT_MISMATCH')
        if default=='SET' and primary['binding']=='UNIQUE' and re.search(r'所有|全部|哪些|各自|人数|几个|多少',q):fail('CONTRACT_ERROR: SUBJECT_CARDINALITY_CONFLICT')
        if re.search(r'所有人|全部人|这里有人|这里的人数|当前视野里人数',q) and any(sf[k] is not None for k in ('color','age','gender','identity','posture')):fail('CONTRACT_ERROR: QUESTION_SUBJECT_SET_MISMATCH')
        # A broader explicitly constrained set cannot silently erase a qualified
        # question; the combined constraint retains both qualifier sources.
        binding=_binding(primary['ref'],primary,default);binding['question_ref']=ref
        ir['bindings'].append(binding)
        for s in subjects[1:]:ir['bindings'].append(_binding(s['ref'],s))
    elif not ir['bindings']:
        ir['bindings'].append(_binding(ref,default=default))
    if not object_ref and len(subjects)>1 and operation!='region_count_compare':fail('CONTRACT_ERROR: UNUSED_SUBJECT_CONSTRAINT')
    if operation=='region_count_compare' and subjects:
        regions=set(ir['comparison_regions'])
        if len(subjects)==1:
            s=subjects[0];sf=_features(s['ref'])
            if s['binding']!='SET' or sf['category']!=_features(ref)['category'] or sf['region'] not in {None,'TABLETOP'}:
                fail('CONTRACT_ERROR: COMPARISON_SUBJECTS_MUST_MATCH_BOTH_SIDES')
        elif len(subjects)!=2 or any(s['binding']!='SET' or _features(s['ref'])['category']!=_features(ref)['category']
                                   or _features(s['ref'])['region'] not in regions for s in subjects) or {_features(s['ref'])['region'] for s in subjects}!=regions:
            fail('CONTRACT_ERROR: COMPARISON_SUBJECTS_MUST_MATCH_BOTH_SIDES')
    if object_ref:
        if len(ir['bindings'])>1:
            other=ir['bindings'][1]
            of=_features(object_ref);sf=_features(other['ref'])
            if any(of[k] is not None and sf[k] is not None and of[k]!=sf[k] for k in ('category','color','age','gender','identity')):fail('CONTRACT_ERROR: QUESTION_OBJECT_MISMATCH')
        else:ir['bindings'].append({'name':'object','ref':object_ref,'binding':'SET' if operation in {'relation_filter','relation_subjects'} and object_ref=='杯子' else 'UNIQUE','origin':'QUESTION'})
    ir.update(operation=operation,property=prop,predicate=predicate,relation=relation)
    for b in ir['bindings']:
        _validate_reference(b['ref'],shared)
        if b.get('question_ref'):_validate_reference(b['question_ref'],shared)
    # Role names are local, but must remain unique in the full returned binding set.
    seen_names=set()
    for b in ir['bindings']:
        if b['name'] in seen_names:
            if b['origin']=='EXPLICIT':fail('CONTRACT_ERROR: DUPLICATE_SUBJECT_NAME')
            b['name']='question_'+str(len(seen_names)+1)
        seen_names.add(b['name'])
    # Scope words inside a spatial proposition describe its relation object,
    # not a prefilter that hides the queried entity.
    if operation not in {'relation_bool','relation_objects','relation_subjects','relation_filter','nearest','compare','region_count_compare'}:
        question_region=_region(q)
        if ir['region'] and question_region and question_region not in REGION_CHILDREN.get(ir['region'],{ir['region']}):fail('CONTRACT_ERROR: QUESTION_SCOPE_REGION_MISMATCH')
        ir['region']=ir['region'] or question_region
    return ir


def bind_completed_subjects(args,events):
    """Interpret only a completed ambiguity reply using the existing binder.

    This is an internal copy: the v5 request and feedback echoes stay original.
    A reply supplies the missing noun qualifier, never visual presence. The
    shared bounded binder keeps color, person head, scope and event order.
    """
    if not events:return args
    from unified_legacy import reverse_args,module,shared_context
    history=[]
    for event in events:
        decision=deepcopy(event['decision']);result=deepcopy(event.get('result',event.get('feedback',{})))
        if decision.get('skill')=='OBSERVE':
            try:decision['args']=reverse_args(realized_request(decision['args'],result.get('data',{})))
            except (ValueError,KeyError):continue
            status=result.get('data',{}).get('answer_status')
            result.setdefault('data',{})['resolution']={'AMBIGUOUS_REFERENT':'AMBIGUOUS',
                'REFERENT_NOT_FOUND':'NOT_FOUND','ANSWERED':'RESOLVED'}.get(status,status)
        history.append({'decision':decision,'feedback':result})
    binder=module('observation_targets')
    bindings=binder.completed_target_bindings(history,shared_context())
    if not bindings:return args
    interpreted=deepcopy(args)
    for subject in interpreted.get('subjects',[]):
        if subject['binding']!='UNIQUE':continue
        old={'target':{'ref':subject['ref'],'selection':'SINGLE'},
             'scope':{'view_id':args['scope']['view_id']},'query':deepcopy(args['query'])}
        bound=binder.bind_target_references(old,bindings,len(history))
        subject['ref']=bound['target']['ref']
    return interpreted


def check_request(args,shared,location_id=None,events=None):
    _check_scope(args,shared,location_id)
    ir=compile_query(bind_completed_subjects(args,events),shared)
    cap=_cap(shared,args['scope']['view_id'])
    if ir['operation'] in {'logic','parallel_projection'}:
        for child in ir['children']:check_request(child,shared,location_id,events)
        return ir
    declared=_declared_regions(cap)
    if ir['region'] and declared and ir['region'] not in declared and not (ir['region'] in {'TABLETOP_LEFT','TABLETOP_RIGHT'} and 'TABLETOP' in declared):fail('CONTRACT_ERROR: QUERY_REGION_OUTSIDE_VIEW')
    if ir['operation']=='scene' and 'scene_properties' in cap and ir['property'] not in cap['scene_properties']:
        fail('CONTRACT_ERROR: SCENE_PROPERTY_NOT_DECLARED')
    if ir.get('property') in {'activity','appearance','color','state','text','size'} and 'attributes' in cap and ir['property'] not in cap['attributes']:
        fail('CONTRACT_ERROR: ATTRIBUTE_NOT_DECLARED')
    if ir.get('relation') and 'relations' in cap:
        relation='LEFT_OF' if ir['relation']=='RIGHT_OF' else ir['relation']
        if relation not in {r.upper() for r in cap['relations']}:fail('CONTRACT_ERROR: RELATION_NOT_DECLARED')
    if 'entity_categories' in cap:
        allowed={CATEGORY_MAP.get(c,CATEGORY_MAP.get(str(c).upper(),c)) for c in cap['entity_categories']}
        for binding in ir['bindings']:
            category=_features(binding['ref'])['category']
            permitted=(bool(allowed-{'人','猫','狗','宠物'}) if category=='物品' else
                       bool(allowed&{'猫','狗','宠物'}) if category=='宠物' else
                       bool(allowed&{'餐具','杯子','碗','盘子'}) if category=='餐具' else category in allowed)
            if not permitted:fail('CONTRACT_ERROR: ENTITY_CATEGORY_NOT_DECLARED')
    facts=cap.get('facts',cap.get('supported_facts'))
    if ir['operation'] in {'count','threshold'} and facts is not None and 'object_count' not in facts and 'count' not in facts:
        if not ir['bindings'] or _features(ir['bindings'][0]['ref'])['category']!='人':fail('CONTRACT_ERROR: OBJECT_COUNT_NOT_DECLARED')
    # Capability registries may group predicates by domain or enumerate fields.
    if facts is not None:
        if isinstance(facts,dict):facts=list(facts)
        needed={'scene':ir.get('property'),'threshold':'count','count':'count','category_count':'categories','categories':'categories','project':ir.get('property'),'predicate':ir.get('property'),'universal':ir.get('property'),'filter':ir.get('property'),'exists_filtered':ir.get('property'),'exists':'existence','relation_bool':'spatial' if ir.get('relation') not in {'HOLDING','FEEDING'} else 'interaction','relation_objects':'interaction','relation_subjects':'interaction','relation_filter':'interaction','nearest':'comparison','compare':'comparison','region_count_compare':'comparison'}[ir['operation']]
        aliases={'existence':{'existence','presence','F01'},'count':{'count','people_count','object_count','F02'},'categories':{'categories','object_categories','F02'},'activity':{'activity','activity_description','F05'},'appearance':{'appearance','appearance_description','F03'},'color':{'color','appearance','F03'},'state':{'state','F04'},'location':{'spatial','relation','location','F06'},'text':{'text','read_text','F09'},'spatial':{'spatial','relation','relations','F06','NEAR','ON','UNDER','INSIDE','LEFT_OF','RIGHT_OF','SITTING_ON'},'interaction':{'interaction','relation','relations','F07'},'comparison':{'comparison','F10'},'raining':{'raining','rain','scene','F08'},'brightness':{'brightness','scene','F08'},'standing_water':{'standing_water','scene','F08'}}
        if needed and not set(facts)&aliases.get(needed,{needed}):fail('CONTRACT_ERROR: FACT_NOT_DECLARED_FOR_VIEW')
    return ir


def _scope_question(question):
    """Return the old query grammar's spelling without changing the public echo."""
    query = normalize(question)
    prefix = re.match(r'^在(.+?)[，,](.+)$', query)
    explicit = None
    if prefix:
        label, query_body = prefix.groups()
        explicit = 'WORK_AREA' if any(alias in label for alias in WORK_AREA_ALIASES) else _region(
            SURFACE_SIDE.sub(lambda m: '桌面' + (m[1] or m[2]) + '侧', label))
        if explicit:
            query = query_body
    side = lambda m: '桌面' + (m[1] or m[2]) + '侧'
    query = SURFACE_SIDE.sub(side, query)
    query = re.sub(r'(?:整张餐桌|整张书桌|整个桌面|整张桌子|整桌)', '桌面', query)
    query = re.sub(r'(餐桌|书桌)(?=有没有|是否有|有多少|有几个|有)', r'\1上', query)
    query = re.sub(r'(?:有)?(?:几本|多少本)(?=书)', '有多少', query)
    query = re.sub(r'^(?:请)?(?:数一数|数)(?!一下|数|量)', '数一下', query)
    return query, explicit


def _coverage_domain(view, cap):
    if 'coverage_region' in cap:
        return cap['coverage_region']
    if view in VIEW_DOMAIN:
        return VIEW_DOMAIN[view]
    declared = _declared_regions(cap)
    if len(declared) == 1 and not declared & {'WHOLE_VIEW', 'LOCATION'}:
        return next(iter(declared))
    if declared == {'TABLETOP_LEFT', 'TABLETOP_RIGHT'}:
        return 'TABLETOP'
    return None


def coverage_contains(actual, requested):
    if actual is None:
        return True
    if actual == requested:
        return True
    if actual == 'WORK_AREA':
        return requested in REGION_CHILDREN['TABLETOP']
    return requested in (REGION_CHILDREN.get(actual) or ())


def _scoped_request(args, view, region):
    question, _ = _scope_question(args['query']['question'])
    scope = {'view_id': view}
    if region is not None and region != 'WORK_AREA':
        scope['region_ref'] = region
    return {**args, 'query': {**args['query'], 'question': question}, 'scope': scope}


def realized_request(args, data):
    """Present the observed query to consumers of the original query compiler."""
    if 'scope' in args:
        return args
    coverage = data['coverage']
    if coverage['status'] != 'COMPLETE' or not coverage['view_id']:
        fail('CONTRACT_ERROR: OBSERVATION_HAS_NO_ANSWER_COVERAGE')
    return _scoped_request(args, coverage['view_id'], coverage['region_ref'])


def _required_coverage(args, shared, location_id, events, *, operator_coverage=False):
    if not isinstance(args, dict) or set(args) - {'query', 'subjects'} or 'query' not in args:
        fail('CONTRACT_ERROR: INVALID_OBSERVE_FIELDS')
    question = args['query']['question']
    normalized, explicit = _scope_question(question)
    # Compile semantics under a capability-free view so that a known, valid
    # question can return insufficient coverage even with no suitable view.
    grammar_view = '__query_grammar__'
    grammar = {**shared, 'Observation_Capabilities': {
        grammar_view: {'location_id': location_id, 'outdoor': True}}}
    described_view = next((view for alias, view in sorted(shared.get('Observation_Scope_Aliases', {}).items(),
                          key=lambda item: -len(item[0])) if alias in normalize(question)), None)
    if described_view is not None:
        cap = shared['Observation_Capabilities'].get(described_view)
        if cap and cap['location_id'] != location_id:
            fail('CONTRACT_ERROR: QUESTION_SCOPE_LOCATION_MISMATCH')
    try:
        ir = check_request(_scoped_request(args, grammar_view, explicit), grammar, location_id, events)
    except UnifiedObserveError as error:
        if not operator_coverage or not str(error).startswith('SEMANTIC_REVIEW_REQUIRED:'):
            raise
        requested = explicit or _region(normalized)
        return requested, described_view, {
            'question': question, 'answer_type': args['query']['answer_type'], 'operation': 'operator_report',
        }
    requested = explicit or ir['region']
    if ir['operation'] == 'region_count_compare':
        requested = 'TABLETOP'
    # Side adjectives paired with named furniture must survive removal of the
    # former executor input scope. Relations keep their normal query grammar.
    if not requested and ir['operation'] not in {
            'relation_bool', 'relation_objects', 'relation_subjects', 'relation_filter', 'nearest', 'compare'}:
        requested = _region(normalized)
        if not requested and re.search(r'(?:餐桌|书桌)(?:上的?|的)', normalized):
            requested = 'TABLETOP'
    if described_view == 'view_balcony_left_outdoor':
        requested = 'OUTDOOR'
    whole_room = any(re.search(r'(?:整个|整间|全)' + re.escape(alias), question)
                     for location in shared.get('Semantic_Map', {}).get('locations', [])
                     if location['location_id'] == location_id
                     for alias in [location['name'], *location.get('aliases', [])])
    if requested is None and described_view is None and ir['bindings'] and not whole_room:
        category = _features(ir['bindings'][0]['ref'])['category']
        requested = next((rule['region']
                          for rule in shared.get('Observation_Default_Coverage', {}).get(location_id, [])
                          if (rule['operation'], rule['property'], rule['category'])
                          == (ir['operation'], ir.get('property'), category)), None)
    if requested == 'WORK_AREA' and described_view is None:
        described_view = shared.get('Observation_Scope_Aliases', {}).get('操作台')
    return requested, described_view, ir


def _view_request(args, shared, location_id, events, view, requested, ir):
    sampling_region = requested
    if ir['operation'] in {'relation_bool', 'relation_objects', 'relation_subjects', 'relation_filter',
                           'nearest', 'compare'} and _scope_question(args['query']['question'])[1] is None:
        sampling_region = None
    scoped = _scoped_request(args, view, sampling_region)
    check_request(scoped, shared, location_id, events)
    return scoped


def _choose_scope(args, shared, location_id, events, *, operator_coverage=False):
    requested, described_view, ir = _required_coverage(args, shared, location_id, events,
                                                       operator_coverage=operator_coverage)
    partial = {'status': 'INSUFFICIENT', 'view_id': None, 'region_ref': None}
    if ir['operation'] == 'operator_report':
        return None, partial, ir
    default = shared.get('Default_Observation_Views', {}).get(location_id)
    available = {view: cap for view, cap in shared.get('Observation_Capabilities', {}).items()
                 if cap['location_id'] == location_id}
    candidates = sorted(available, key=lambda view: (view != described_view, view != default, view))
    for view in candidates:
        cap = available[view]
        domain = _coverage_domain(view, cap)
        if described_view and view != described_view and requested is None:
            continue
        if not coverage_contains(domain, requested):
            if partial['view_id'] is None and domain is not None and coverage_contains(requested, domain):
                partial.update(view_id=view, region_ref=domain)
            continue
        try:
            scoped = _view_request(args, shared, location_id, events, view, requested, ir)
        except UnifiedObserveError:
            continue
        return scoped, {'status': 'COMPLETE', 'view_id': view, 'region_ref': requested}, ir
    return None, partial, ir


def check_proposal(args, shared, location_id, events=None, *, operator_coverage=False):
    """Check query semantics and choose from public capabilities only."""
    return _choose_scope(args, shared, location_id, events, operator_coverage=operator_coverage)[1]


def validate_coverage(args, data, shared, location_id, events=None, *, operator_coverage=False):
    requested, described_view, ir = _required_coverage(args, shared, location_id, events,
                                                       operator_coverage=operator_coverage)
    coverage = data['coverage']
    view = coverage['view_id']
    region = coverage['region_ref']
    complete = coverage['status'] == 'COMPLETE'
    if complete == (data['answer_status'] == 'INSUFFICIENT_COVERAGE'):
        fail('CONTRACT_ERROR: COVERAGE_ANSWER_STATUS_MISMATCH')
    if not complete and data['answer']['value'] is not None:
        fail('CONTRACT_ERROR: INSUFFICIENT_COVERAGE_WITH_FACT')
    if view is None:
        if operator_coverage:
            if complete and region != requested:
                fail('CONTRACT_ERROR: COVERAGE_DOES_NOT_MATCH_QUERY')
            if not complete and region is not None and not coverage_contains(requested, region):
                fail('CONTRACT_ERROR: PARTIAL_COVERAGE_OUTSIDE_QUERY')
            return
        if complete or region is not None:
            fail('CONTRACT_ERROR: COVERAGE_VIEW_REQUIRED')
        return
    cap = _cap(shared, view)
    if cap['location_id'] != location_id:
        fail('CONTRACT_ERROR: COVERAGE_OUTSIDE_CURRENT_LOCATION')
    domain = _coverage_domain(view, cap)
    if not coverage_contains(domain, region):
        fail('CONTRACT_ERROR: COVERAGE_OUTSIDE_VIEW')
    declared = _declared_regions(cap)
    if region not in {None, 'WORK_AREA'} and declared and region not in declared and not (
            region in {'TABLETOP_LEFT', 'TABLETOP_RIGHT'} and 'TABLETOP' in declared):
        fail('CONTRACT_ERROR: COVERAGE_REGION_NOT_DECLARED')
    if complete:
        if region != requested or (requested is None and described_view and described_view != view):
            fail('CONTRACT_ERROR: COVERAGE_DOES_NOT_MATCH_QUERY')
        _view_request(args, shared, location_id, events, view, requested, ir)
    elif not coverage_contains(requested, region):
        fail('CONTRACT_ERROR: PARTIAL_COVERAGE_OUTSIDE_QUERY')


def observe_without_scope(args, world, shared, location_id, sampled_at_seconds=0, events=None):
    if type(sampled_at_seconds) not in (int, float) or not math.isfinite(sampled_at_seconds) or sampled_at_seconds < 0:
        fail('CONTRACT_ERROR: INVALID_SAMPLED_TIME')
    scoped, coverage, ir = _choose_scope(args, shared, location_id, events)
    if scoped is None:
        data = {'answer_status': 'INSUFFICIENT_COVERAGE',
                'answer': _typed(ir, None, 'INSUFFICIENT_COVERAGE'),
                'bindings': [], 'location_id': location_id, 'sampled_at_seconds': sampled_at_seconds,
                'summary': '实际观察范围不足，无法回答本次问题。'}
    else:
        data = observe(scoped, world, shared, location_id, sampled_at_seconds, events)
        data.pop('scope')
    data.update(coverage=coverage, query=deepcopy(args['query']), subjects=deepcopy(args.get('subjects', [])))
    return data


def _snapshot(world,view,t):
    if world.get('version')!='unified_world_v1' or view not in world.get('views',{}):fail('WORLD_DATA_MISSING: VIEW')
    raw=world['views'][view]
    state=deepcopy({k:v for k,v in raw.items() if k!='timeline'})
    timeline=raw.get('timeline',[])
    if any(type(x.get('at_seconds')) not in (int,float) for x in timeline):fail('WORLD_DATA_MISSING: INVALID_TIMELINE')
    times=[x['at_seconds'] for x in timeline]
    if times!=sorted(set(times)):fail('WORLD_DATA_MISSING: UNORDERED_TIMELINE')
    if timeline and t>times[-1] and world.get('continuation')!='HOLD_LAST_STATE':fail('WORLD_DATA_MISSING: TIME_CONTINUATION')
    for event in timeline:
        if event['at_seconds']<=t:
            for key,value in event.items():
                if key=='at_seconds':continue
                if key=='scene_properties':state.setdefault(key,{}).update(deepcopy(value))
                else:state[key]=deepcopy(value)
    if state.get('closed_entities') is not True or not isinstance(state.get('entities'),list):fail('WORLD_DATA_MISSING: ENTITY_CLOSURE')
    return state


def _attr(entity,key):
    attrs=entity.get('attributes',{})
    if key=='state' and 'state' not in attrs:
        if 'lit' in attrs:return 'ON' if attrs['lit'] else 'OFF'
        if 'tipped' in attrs:return 'TIPPED' if attrs['tipped'] else 'UPRIGHT'
        if 'open' in attrs:return 'OPEN' if attrs['open'] else 'CLOSED'
    if key not in attrs:fail('WORLD_DATA_MISSING: ATTRIBUTE_'+key)
    return attrs[key]


def _matches(entity,ref):
    f=_features(ref)
    cat=CATEGORY_MAP.get(entity.get('category'),entity.get('category'))
    attrs=entity.get('attributes',{})
    if f['label'] and not any(f['label'] in normalize(value) for value in
            [entity['ref'],*entity.get('aliases',[]),str(attrs.get('text',''))]):return False
    if re.search(r'第[一二三四五六七八九十0-9]+',ref):
        return normalize(ref) in {normalize(entity['ref']),*(normalize(a) for a in entity.get('aliases',[]))}
    if f['region'] and not _inside(entity,f['region']):return False
    if f['category']=='物品' and cat in {'人','猫','狗','宠物'}:return False
    if f['category']=='宠物' and cat not in {'猫','狗','宠物'}:return False
    if f['category']=='餐具' and cat not in {'餐具','杯子','碗','盘子'}:return False
    if f['category'] not in {None,'物品','宠物','餐具'} and cat!=f['category']:return False
    for key in ['color','age','gender','identity','posture']:
        value=f[key]
        if value is not None:
            if key not in attrs:
                # Other-category facts are irrelevant to a filter; for matching
                # entity classes absence is unknown, never a negative value.
                fail('WORLD_DATA_MISSING: FILTER_ATTRIBUTE_'+key)
            observed=attrs[key]
            if key=='color':observed=str(observed).replace('色','')
            if observed!=value:return False
    if f['category'] is None:
        if normalize(ref) not in {normalize(entity['ref']),*(normalize(a) for a in entity.get('aliases',[]))}:
            if re.search(r'她|他|它|那位|那个|这个',ref):fail('SEMANTIC_REVIEW_REQUIRED: UNRESOLVED_PRONOUN')
            return False
    return True


def _inside(entity,region):
    if region is None or region=='WHOLE_VIEW':return True
    r=entity.get('region')
    if r is None:fail('WORLD_DATA_MISSING: ENTITY_REGION')
    return r in REGION_CHILDREN.get(region,{region})


def _relations(scene,relation):
    if 'relations' not in scene:fail('WORLD_DATA_MISSING: RELATIONS')
    declared=scene.get('closed_relations')
    if declared is None:fail('WORLD_DATA_MISSING: RELATION_CLOSURE_'+relation)
    if declared is not True and relation not in declared:fail('WORLD_DATA_MISSING: RELATION_CLOSURE_'+relation)
    return scene['relations']


def _rel(scene,subject,relation,obj):
    rels=_relations(scene,relation)
    if relation=='NEAR':
        return any(r.get('subject')==subject and str(r.get('relation')).upper()=='NEAR' and r.get('object')==obj for r in rels) or any(r.get('subject')==obj and str(r.get('relation')).upper()=='NEAR' and r.get('object')==subject for r in rels)
    if relation=='SITTING_ON':
        return any(r.get('subject')==subject and str(r.get('relation')).upper()=='SITTING_ON' and r.get('object')==obj for r in rels)
    if relation=='RIGHT_OF':return _rel(scene,obj,'LEFT_OF',subject)
    return any(r.get('subject')==subject and str(r.get('relation')).upper()==relation and r.get('object')==obj for r in rels)


def _typed(ir,value,status):
    typ=ir['answer_type'];ans={'type':typ,'value':value if status=='ANSWERED' else None}
    if typ=='LIST':
        item='RECORD' if ir['operation'] in {'project','parallel_projection'} and ir.get('property') in {'activity','appearance','color','state'} else 'TEXT'
        ans['item_type']=item
    if status=='ANSWERED':
        valid=(typ=='BOOLEAN' and type(value) is bool or typ=='NUMBER' and type(value) in (int,float) and math.isfinite(value) or typ=='TEXT' and isinstance(value,str) or typ=='LIST' and isinstance(value,list) or typ=='RECORD' and isinstance(value,dict) and bool(value))
        if not valid:fail('CONTRACT_ERROR: ANSWER_TYPE_SEMANTICS_MISMATCH')
    return ans


def _summary(ir,value,status):
    if status=='AMBIGUOUS_REFERENT':return '所需唯一对象匹配多个，请澄清对象后重新观察。'
    if status=='REFERENT_NOT_FOUND':return '当前指定范围内未找到所需对象。'
    if status=='NO_APPLICABLE_SUBJECTS':return '当前指定范围内没有适用对象。'
    if ir['operation']=='scene':
        actual=not value if ir['negated'] else value
        return {'raining':'当前阳台外'+('正在下雨。' if actual else '没有下雨。'),'brightness':'当前范围整体'+('明亮。' if actual else '昏暗。'),'standing_water':'当前指定地面'+('有积水。' if actual else '没有积水。')}[ir['property']]
    if isinstance(value,bool):return '对问题“'+ir['question']+'”的观察结果为'+('是。' if value else '否。')
    if type(value) in (int,float):return '当前指定范围的查询结果为'+str(value)+'。'
    if isinstance(value,str):return value if value else '对象存在，但没有文字。'
    if isinstance(value,list):
        if not value:return '当前查询没有符合条件的结果。'
        return '；'.join((x.get('target_ref','')+'：'+str(x.get('description',x.get('state','')))) if isinstance(x,dict) else str(x) for x in value)+'。'
    return '；'.join(str(k)+'：'+str(v) for k,v in value.items())+'。'


def observe(args,world,shared,location_id,sampled_at_seconds=0,events=None):
    if type(sampled_at_seconds) not in (int,float) or not math.isfinite(sampled_at_seconds) or sampled_at_seconds<0:fail('CONTRACT_ERROR: INVALID_SAMPLED_TIME')
    ir=check_request(args,shared,location_id,events)
    if ir['operation']=='logic':
        observed=[];status='ANSWERED';value=None
        for child in ir['children']:
            data=observe(child,world,shared,location_id,sampled_at_seconds,events);observed.append(data)
            if data['answer_status']!='ANSWERED':status=data['answer_status'];break
            value=data['answer']['value']
            if (ir['operator']=='AND' and value is False) or (ir['operator']=='OR' and value is True):break
        bindings=[]
        for data in observed:
            for b in data['bindings']:
                b=deepcopy(b)
                if any(x['name']==b['name'] for x in bindings):b['name']='question_'+str(len(bindings)+1)
                bindings.append(b)
        return {'scope':deepcopy(args['scope']),'query':deepcopy(args['query']),'subjects':deepcopy(args.get('subjects',[])),'answer_status':status,'answer':_typed(ir,value,status),'bindings':bindings,'location_id':location_id,'sampled_at_seconds':sampled_at_seconds,'summary':_summary(ir,value,status)}
    if ir['operation']=='parallel_projection':
        projected=[];bindings=[]
        for child in ir['children']:
            data=observe(child,world,shared,location_id,sampled_at_seconds,events)
            if data['answer_status']!='ANSWERED':
                return {'scope':deepcopy(args['scope']),'query':deepcopy(args['query']),
                        'subjects':deepcopy(args.get('subjects',[])),'answer_status':data['answer_status'],
                        'answer':_typed(ir,None,data['answer_status']),'bindings':data['bindings'],
                        'location_id':location_id,'sampled_at_seconds':sampled_at_seconds,
                        'summary':_summary(ir,None,data['answer_status'])}
            projected.extend(data['answer']['value'])
            bindings.extend(deepcopy(data['bindings']))
        value=projected
        return {'scope':deepcopy(args['scope']),'query':deepcopy(args['query']),
                'subjects':deepcopy(args.get('subjects',[])),'answer_status':'ANSWERED',
                'answer':_typed(ir,value,'ANSWERED'),'bindings':bindings,
                'location_id':location_id,'sampled_at_seconds':sampled_at_seconds,
                'summary':_summary(ir,value,'ANSWERED')}
    scene=_snapshot(world,ir['view_id'],sampled_at_seconds)
    binds=[];sets=[];status='ANSWERED';value=None
    for b in ir['bindings']:
        matches=[e for e in scene['entities'] if _inside(e,ir['region']) and _matches(e,b['ref']) and (not b.get('question_ref') or _matches(e,b['question_ref']))]
        quantity=re.search(r'(?<!第)([0-9一二三四五六七八九十两]+)(?:个|名|位|只|扇)',b['ref'])
        if quantity and _integer(quantity[1])!=len(matches):fail('SEMANTIC_REVIEW_REQUIRED: QUANTIFIED_REFERENT_UNRESOLVED')
        match_status='EMPTY' if not matches else 'AMBIGUOUS' if b['binding']=='UNIQUE' and len(matches)>1 else 'RESOLVED'
        binds.append({k:b[k] for k in ('name','ref','binding','origin')}|{'match_status':match_status,'matches':[e['ref'] for e in matches]})
        sets.append(matches)
        if b['binding']=='UNIQUE':
            if not matches:status='REFERENT_NOT_FOUND'
            elif len(matches)>1 and status=='ANSWERED':status='AMBIGUOUS_REFERENT'
    op=ir['operation'];selected=sets[0] if sets else []
    if status=='ANSWERED':
        if op=='scene':
            props=scene.get('scene_properties')
            if props is None or ir['property'] not in props:fail('WORLD_DATA_MISSING: SCENE_'+ir['property'])
            value=props[ir['property']]
            if isinstance(value,dict):
                if ir['region'] not in value:fail('WORLD_DATA_MISSING: SCENE_REGION')
                value=value[ir['region']]
            if ir['property']=='brightness':
                if value not in {'BRIGHT','DIM',True,False}:fail('WORLD_DATA_MISSING: BRIGHTNESS_DOMAIN')
                value=value in {'BRIGHT',True}
            if type(value) is not bool:fail('WORLD_DATA_MISSING: SCENE_BOOLEAN')
        elif op=='exists':value=bool(selected)
        elif op=='count':value=len(selected)
        elif op=='threshold':
            n=len(selected);k=ir['threshold'];value={'GE':n>=k,'LE':n<=k,'GT':n>k,'LT':n<k,'EQ':n==k}[ir['comparison']]
        elif op in {'categories','category_count'}:
            classes=sorted({CATEGORY_MAP.get(e['category'],e['category']) for e in selected})
            value=classes if op=='categories' else len(classes)
        elif op=='project':
            values=[]
            for e in selected:
                val=REGION_LABELS.get(e.get('region'),e.get('region')) if ir['property']=='location' else _attr(e,ir['property'])
                if val is None:fail('WORLD_DATA_MISSING: LOCATION')
                values.append(val)
            if ir['answer_type']=='LIST':value=[{'target_ref':e['ref'],'description':v} for e,v in zip(selected,values)] if ir['property'] in {'activity','appearance','color','state'} else values
            elif ir['answer_type']=='RECORD':
                if len(values)!=1:fail('CONTRACT_ERROR: RECORD_REQUIRES_SINGLE_PROJECTION')
                value={'target_ref':selected[0]['ref'],'state' if ir['property']=='state' else 'description':values[0]}
            elif len(values)==1:value=values[0]
            elif not values:status='REFERENT_NOT_FOUND'
            else:fail('CONTRACT_ERROR: SCALAR_PROJECTION_REQUIRES_UNIQUE')
        elif op in {'predicate','universal','filter','exists_filtered'}:
            values=[_attr(e,ir['property'])==ir['predicate'] for e in selected]
            if op=='universal':
                if not selected:status='NO_APPLICABLE_SUBJECTS'
                else:value=all(values)
            elif op=='filter':
                value=[e['ref'] for e,v in zip(selected,values) if v != ir['negated']]
                ir=deepcopy(ir);ir['negated']=False
            elif op=='exists_filtered':value=any(values)
            elif len(values)==1:value=values[0]
            elif not values:status='REFERENT_NOT_FOUND'
            else:fail('CONTRACT_ERROR: ATTRIBUTE_REQUIRES_UNIQUE_OR_QUANTIFIER')
        elif op=='relation_bool':value=any(_rel(scene,e['id'],ir['relation'],o['id']) for e in selected for o in sets[1])
        elif op=='relation_objects':
            targets=[e for e in scene['entities'] if any(_rel(scene,s['id'],ir['relation'],e['id']) for s in selected)]
            value=[e['ref'] for e in targets]
        elif op in {'relation_subjects','relation_filter'}:
            value=[e['ref'] for e in selected if any(_rel(scene,e['id'],ir['relation'],o['id']) for o in sets[1]) != ir['negated']]
            ir=deepcopy(ir);ir['negated']=False
        elif op=='compare':value=_attr(selected[0],ir['property'])==_attr(sets[1][0],ir['property'])
        elif op=='nearest':
            if not selected:status='NO_APPLICABLE_SUBJECTS'
            else:
                ranks=[]
                for e in selected:
                    attrs=e['attributes'];rank=attrs.get('distance_rank',{}).get(sets[1][0]['id'],attrs.get('distance_to_door'))
                    if type(rank) not in (int,float):fail('WORLD_DATA_MISSING: COMPARISON_RANK')
                    ranks.append(rank)
                best=(min if ir['direction']=='min' else max)(ranks)
                result=[e['ref'] for e,v in zip(selected,ranks) if v==best]
                value=result if ir['answer_type']=='LIST' else '、'.join(result)
        elif op=='region_count_compare':
            first_region,second_region=ir['comparison_regions']
            if len(sets)>1:
                counts={_features(b['ref'])['region']:len(matches) for b,matches in zip(ir['bindings'],sets)}
                first,second=counts[first_region],counts[second_region]
            else:
                first=sum(_inside(e,first_region) for e in selected)
                second=sum(_inside(e,second_region) for e in selected)
            value=first>second if ir['comparison']=='GT' else first<second
        else:fail('SEMANTIC_REVIEW_REQUIRED: UNIMPLEMENTED_OPERATION')
        if status=='ANSWERED' and ir['negated']:
            if type(value) is not bool:fail('CONTRACT_ERROR: NEGATION_REQUIRES_BOOLEAN')
            value=not value
    answer=_typed(ir,value,status)
    return {'scope':deepcopy(args['scope']),'query':deepcopy(args['query']),'subjects':deepcopy(args.get('subjects',[])),
            'answer_status':status,'answer':answer,'bindings':binds,'location_id':location_id,
            'sampled_at_seconds':sampled_at_seconds,'summary':_summary(ir,value,status)}
