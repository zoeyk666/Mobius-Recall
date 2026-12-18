"""Attachment references, never paths or URLs. Content and access checks live in the host."""
import json,re
from .engine import identifier,one,many,require,number,string,uid
from .privacy import local_only
from .recall import words,wire,OFF

SCHEMA="""
CREATE TABLE IF NOT EXISTS pictures(
 space TEXT,seq INTEGER,id TEXT PRIMARY KEY,asset TEXT,sha256 TEXT,caption TEXT,agents TEXT,
 UNIQUE(space,seq,asset));
CREATE INDEX IF NOT EXISTS picture_space ON pictures(space,seq);
"""
ASK=re.compile(r'照片|图片|图像|相片|(?:这|那|哪|上|几|一)张|找图|原图|photo|picture|image',re.I)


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


def candidates(db,s,agent,q,refs):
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
