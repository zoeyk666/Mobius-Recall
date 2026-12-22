"""Attachment references, never paths or URLs. Content and access checks live in the host."""
import json,re
from .engine import identifier,one,require,number,string,uid
from .privacy import local_only
from .recall import words,wire,OFF

SCHEMA="""
CREATE TABLE IF NOT EXISTS pictures(
 space TEXT,seq INTEGER,id TEXT PRIMARY KEY,asset TEXT,sha256 TEXT,caption TEXT,agents TEXT,
 UNIQUE(space,seq,asset));
CREATE INDEX IF NOT EXISTS picture_space ON pictures(space,seq);
CREATE TABLE IF NOT EXISTS picture_focus(
 space TEXT PRIMARY KEY,receipt TEXT,group_ids TEXT,chosen_ids TEXT);
"""
ASK=re.compile(r'照片|图片|图像|相片|(?:这|那|哪|上|几|一)张|找图|原图|photo|picture|image',re.I)
ORDINAL=re.compile(r'第([0-9]{1,3}|[一二三四五六七八九十两]{1,3})张|最后一张|首张|末张')
RELATIVE=re.compile(r'下一张|上一张|另一张|其他几?张|其余几?张')
DETAIL=re.compile(
    r'^(?:那|所以|你|帮我|请|能不能|可以|能|把|刚才|刚刚|发的|看的|选的|再|接着|仔细|看一下|看看|看|一下|给我|[，, ]){0,6}'
    r'(?:[这那哪]几?张|[这那]幅|原图|大图|放大|拉近|看清|图[里上中]|照片[里上中]|画面|背景|前景|'
    r'(?:再|重新)(?:仔细)?看(?:看|一眼|一下)|[左右][上下]角|[左右]边|中间|上面写|里面有|'
    r'什么颜色|颜色呢|[这那它他她我].{0,8}(?:什么颜色|穿|写着|手里))')
NUMERALS=('','一','二','三','四','五','六','七','八','九','十','十一','十二')


def attach(db,s,seq,writer,images):
    require(isinstance(images,list) and len(images)<=12,'每轮最多关联 12 张图片')
    seen=set()
    for entry in images:
        require(isinstance(entry,dict) and set(entry)<={'asset','caption','sha256','agents'},'只接受附件编号、摘要、说明和可见范围')
        asset=identifier(entry.get('asset'))
        require(re.fullmatch(r'[A-Za-z0-9_-]{1,120}',asset) and asset not in seen,'需要唯一的附件编号，请勿提交路径')
        seen.add(asset)
        sha=string(entry.get('sha256'),64)
        require(re.fullmatch('[a-f0-9]{64}',sha),'需要原图的 SHA-256')
        caption=string(entry.get('caption',''),240,True)
        require(not local_only(caption) and not OFF.search(caption),'图片说明含敏感资料')
        agents=entry.get('agents',[writer])
        require(isinstance(agents,list) and 1<=len(agents)<=32,'请指定可看图的 Agent')
        for agent in agents:
            one(db,'SELECT id FROM agents WHERE space=? AND id=?',s,identifier(agent))
        db.execute('INSERT INTO pictures VALUES(?,?,?,?,?,?,?)',(s,seq,uid(),asset,sha,caption,wire(agents)))


def replace(engine,s,req):
    """Replace the complete list on one visible turn. Old candidates immediately stop resolving."""
    seq=number(req.get('seq'),1)
    with engine.db(True) as db:
        c=engine.ext.cfg(db,s)
        require(c['images'] or req.get('images')==[],'图片找回未启用',409)
        row=one(db,'SELECT writer FROM turns WHERE space=? AND seq=? AND hidden=0',s,seq)
        db.execute('DELETE FROM pictures WHERE space=? AND seq=?',(s,seq))
        attach(db,s,seq,row['writer'],req.get('images'))
        engine.bump(db,s,True)
        return {'seq':seq,'count':len(req['images'])}


def previous(db,s,seq=None):
    # Check the last request BEFORE filtering its status. Off, failed and excluded
    # requests may have no turn, and must not reveal the previous image again.
    row=db.execute("""SELECT f.group_ids,f.chosen_ids FROM picture_focus f
        JOIN turns t ON t.space=f.space AND t.receipt=f.receipt
        WHERE f.space=? AND t.hidden=0 AND t.seq=coalesce(?,(SELECT max(seq) FROM turns WHERE space=?))
        AND f.receipt=(SELECT id FROM receipts WHERE space=? AND status NOT IN ('preparing','pending')
                       ORDER BY rowid DESC LIMIT 1)""",(s,seq,s,s)).fetchone()
    if not row:return [],[]
    return json.loads(row['group_ids']),json.loads(row['chosen_ids'])


def remember(db,s,seq,r,report,attached):
    """Track one delivered group of opaque IDs, never the right to read it."""
    if attached:
        group=[row[0] for row in db.execute('SELECT id FROM pictures WHERE space=? AND seq=? ORDER BY rowid',(s,seq))]
        chosen=group
    else:
        reads=report.get('image_reads',[])
        seen={m['id'] for m in reads}
        group=[m['id'] for m in report.get('images',[]) if m['id'] in seen]
        chosen=[m['id'] for m in reads if m['variant']=='original'] or group
        if group and followup(r['query']):
            prior,_=previous(db,s,seq-1)
            group=prior if set(group)<=set(prior) else []
    if group:
        db.execute('INSERT OR REPLACE INTO picture_focus VALUES(?,?,?,?)',(s,r['id'],wire(group),wire(chosen)))
    else:
        db.execute('DELETE FROM picture_focus WHERE space=?',(s,))


def followup(q):
    if '放大招' in q:return False
    # Explicit descriptions start a fresh lookup even when introduced by “那张”.
    noun=re.search(r'照片|相片|图片|图像',q)
    if noun:
        prefix=ORDINAL.sub('',RELATIVE.sub('',q[:noun.start()]))
        if re.sub(r'请|帮我|再|仔细|看看|看|刚才|刚刚|上面|之前选的|这|那|哪|几|一|张|[，, ]','',prefix):
            return False
    return ORDINAL.search(q) or RELATIVE.search(q) or DETAIL.search(q.strip())


def continued(db,s,agent,q):
    group,chosen=previous(db,s)
    if not group:return []
    target=chosen
    order=ORDINAL.search(q)
    relative=RELATIVE.search(q)
    if order:
        word=order[1]
        if not word:n=1 if order[0]=='首张' else len(group)
        elif word.isdecimal():n=int(word)
        elif word=='两':n=2
        elif word in NUMERALS:n=NUMERALS.index(word)
        else:return []
        if not 1<=n<=len(group):return []
        target=[group[n-1]]
    elif relative:
        if relative[0] in ('上一张','下一张'):
            if len(chosen)!=1:return []
            pos=group.index(chosen[0])+(1 if relative[0]=='下一张' else -1)
            if not 0<=pos<len(group):return []
            target=[group[pos]]
        else:target=[key for key in group if key not in chosen]
    elif re.search('[这那哪]几张|哪张',q):
        target=group
    result=[]
    for key in target:
        row=db.execute("""SELECT p.id,p.seq,p.agents,t.stamp FROM pictures p
                JOIN turns t ON t.space=p.space AND t.seq=p.seq
                WHERE p.space=? AND p.id=? AND t.hidden=0""",(s,key)).fetchone()
        if row and agent in json.loads(row['agents']):
            result.append(dict(id=row['id'],seq=row['seq'],stamp=row['stamp']))
    return result[:6]


def candidates(db,s,agent,q,refs):
    if followup(q):return continued(db,s,agent,q)
    linked={m['source'] for m in refs if m.get('source')}
    explicit=ASK.search(q)
    if not linked and not explicit:return []
    terms=words(ASK.sub('',q))
    found=[]
    for row in db.execute("""SELECT p.id,p.seq,p.agents,p.caption,t.question,t.answer,t.stamp
            FROM pictures p JOIN turns t ON t.space=p.space AND t.seq=p.seq
            WHERE p.space=? AND t.hidden=0 ORDER BY p.seq DESC,p.rowid""",(s,)):
        if agent not in json.loads(row['agents']):continue
        hit=row['seq'] in linked
        if not hit and not explicit:continue
        score=12*int(hit)+3*len(terms & words(row['caption']))
        score+=len(terms & words(row['question'][:600]+' '+row['answer'][:600]))
        found.append((score,dict(id=row['id'],seq=row['seq'],stamp=row['stamp'])))
    found.sort(key=lambda x:-x[0])
    if not found:return []
    if found[0][0]>0:
        return [v for score,v in found if score>0][:6]
    # An explicit request with no descriptive match can inspect the last set.
    return [v for _,v in found if v['seq']==found[0][1]['seq']][:6]


def access(engine,s,req):
    """Issue a server-side locator to the backend. Count only successful acknowledgements."""
    ticket=identifier(req.get('receipt_id'))
    target=identifier(req.get('id'))
    variant=req.get('variant')
    require(variant in ('preview','original'))
    with engine.db(True) as db:
        engine._expire(db,s)
        r=one(db,'SELECT * FROM receipts WHERE space=? AND id=?',s,ticket)
        info=json.loads(r['report'])
        require(engine.ext.cfg(db,s)['images'] and r['status']=='pending' and r['policy']!='off'
                and not info.get('images_revoked'),'本轮已关闭图片回看',409)
        item=next((x for x in info.get('images',[]) if x['id']==target),None)
        require(item,'本轮没有这张候选图',404)
        if followup(r['query']):
            require(target in previous(db,s)[0],'追问来源已失效',409)
        row=one(db,"""SELECT p.* FROM pictures p JOIN turns t ON t.space=p.space AND t.seq=p.seq
                    WHERE p.id=? AND p.space=? AND p.seq=? AND t.hidden=0""",target,s,item['seq'])
        require(r['agent'] in json.loads(row['agents']),'无权访问该图片',403)
        log=info.setdefault('image_reads',[])
        mark={**item,'variant':variant}
        if variant=='original':
            require({**item,'variant':'preview'} in log,'请先核对缩略图',409)
        if 'confirmed_sha256' not in req:
            return dict(**item,variant=variant,agent_id=r['agent'],asset=row['asset'],sha256=row['sha256'])
        require(req['confirmed_sha256']==row['sha256'],'图片内容已变化',409)
        if mark not in log:
            log.append(mark)
            db.execute('UPDATE receipts SET report=? WHERE id=?',(wire(info),ticket))
        return {'confirmed':True,**mark}
