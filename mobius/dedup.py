"""Carry only already delivered records across a warm agent context."""
import json,hashlib,re
EVIDENCE=re.compile('原话|原文|逐字|重读|再读|再翻|再打开|重新查|重新看|再给我看|重新调|看出处|核对一下|哪一句|原句|全文|再念')
FIELDS=(('相关记忆','出处编号','记忆'),('往事，按相关度排列','出处编号','记忆'),
        ('关联感受','编号','感受'),
        ('人和物','项目编号','档案'))
def fingerprint(value):
    encoded=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    return hashlib.sha256(encoded.encode()).hexdigest()

def blocks(packet):
    for label,field,kind in FIELDS:
        for entry in packet.get(label,()):
            if isinstance(entry,dict) and entry.get(field) is not None:
                yield label,entry,kind+'/'+str(entry[field])

def project(packet,seen,question,force=False):
    """Drop unchanged payloads, keeping a short pointer for follow-ups."""
    latest={}
    hits=[]
    repeated=set()
    if not force and not EVIDENCE.search(question):
        for _,entry,key in blocks(packet):
            if seen.get(key)==fingerprint(entry):
                hits.append(key)
                repeated.add(id(entry))
    for _,entry,key in blocks(packet):latest[key]=fingerprint(entry)
    if repeated:
        for label,_,_ in FIELDS:
            if label not in packet:continue
            packet[label]=[row for row in packet[label] if id(row) not in repeated]
            if not packet[label]:del packet[label]
        packet['沿用当前上下文']=hits
    return latest,hits

def from_history(packet,question,force=False):
    """Only consider the final, budgeted pairs, never the full transcript or a prior request."""
    if force or EVIDENCE.search(question):return []
    rows=packet.get('此前可见对话',[])
    if not rows:return []
    message_indexes={}
    for i,row in enumerate(rows):
        text=row.get('content')
        if isinstance(text,str) and len(text.strip())>=8:
            message_indexes[(row.get('role'),text.strip())]=i
    def at(text,role):
        if not isinstance(text,str) or len(text.strip())<8:return None
        return message_indexes.get((role,text.strip()))
    reused=[]
    for field in ('相关记忆','往事，按相关度排列'):
        if not packet.get(field):continue
        cards=[]
        for old in packet[field]:
            card=dict(old)
            hit=False
            i=at(card.get('第一人称回忆'),'assistant')
            if i is not None:
                card.pop('第一人称回忆')
                card['回忆全文见本次对话序号']=i+1
                hit=True
            for name in ('可见原话','相邻问答'):
                if not card.get(name):continue
                pieces=[]
                for line in card[name]:
                    part=dict(line)
                    role={'用户':'user','助手':'assistant'}.get(part.get('说话人'))
                    index=at(part.get('原文'),role) if role else None
                    if index is not None:
                        part.pop('原文')
                        part['原文见本次对话序号']=index+1
                        hit=True
                    pieces.append(part)
                card[name]=pieces
            if hit:reused.append(card.get('出处编号'))
            cards.append(card)
        packet[field]=cards
    return reused

def version(bodies):
    return [hashlib.sha256(s.encode('utf-8')).hexdigest() for s in bodies]

def delta(packet,current,old,new):
    """Removals use previous positions. Insertions and moves use new positions."""
    packet['钉住准则更新']={
        '撤销原序号':[i+1 for i,k in enumerate(old) if k not in new],
        '新增或修订（新序号、正文）':[(i+1,current[i]) for i,k in enumerate(new) if k not in old],
        '保留项（原序号、新序号）':[(old.index(k)+1,i+1) for i,k in enumerate(new) if k in old],
        '当前条数':len(current),'说明':'以此更新当前准则，已撤销的条目不再适用。'}
