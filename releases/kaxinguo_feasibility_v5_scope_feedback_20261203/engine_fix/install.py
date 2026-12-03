"""Apply/revert the experimental group-activity query fix to a separate kit copy."""
import argparse
import hashlib
import os
from pathlib import Path

REL = Path('handoff/project/01_数据集与评测环境/S00范围适配源/运行代码与说明/unified_observe.py')
OLD = "    q=normalize(query['question'])\n    if re.search(FORBIDDEN,q)"
NEW = """    q=normalize(query['question'])
    # In a list of current activities, 分别 distributes the predicate across
    # the people in the set. It is not a modifier of the entity reference.
    if '分别' in q and query['answer_type'] == 'LIST' and len(subjects) <= 1:
        match = re.fullmatch(
            r'(?:(?P<place>[一-龥]{1,16}?)(?:里|内|中)的)?'
            r'(?P<group>(?:人|孩子|儿童|女性|男性|男孩|女孩|访客)们?)'
            r'分别在(?:做|干|忙)什么[。？?！!]*', q)
        if match:
            room_id = cap['location_id']
            room = next(item for item in shared['Semantic_Map']['locations'] if item['location_id'] == room_id)
            places = {room['name'], *room['aliases'], '当前视野', '当前范围'}
            group = match['group']
            refs = {group} | {place + connector + group for place in places for connector in ('里的', '内的', '中的')}
            subject_ok = not subjects or (subjects[0]['binding'] == 'SET' and subjects[0]['ref'] in refs)
            if subject_ok and (match['place'] is None or match['place'] in places):
                q = q.replace('分别', '各自', 1)
    if re.search(FORBIDDEN,q)"""
BASE = 'e6563e5a2b4fea4626f70f084593f703a77b5e29c1bd83efb488b732bb98c816'
def digest(data):
    return hashlib.sha256(data).hexdigest()
def transform(kit, revert=False):
    path = Path(kit) / REL
    original = path.read_bytes()
    old = OLD.encode()
    new = NEW.encode()
    if digest(original)==BASE:
        if revert:
            return 'frozen'
        if original.count(old) != 1:
            raise ValueError('unsupported source')
        result = original.replace(old, new)
    elif original.count(new)==1 and digest(original.replace(new, old))==BASE:
        if not revert:
            return 'installed'
        result = original.replace(new, old)
    else:
        raise ValueError('unsupported or locally edited compiler; source was preserved')
    tmp=path.with_name(path.name+'.enginefix.tmp')
    with tmp.open('xb') as f:
        f.write(result)
    os.chmod(tmp,path.stat().st_mode)
    os.replace(tmp,path)
    return 'reverted' if revert else 'installed'
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kit',type=Path,required=True)
    parser.add_argument('--revert',action='store_true')
    args=parser.parse_args()
    print(transform(args.kit,args.revert))
