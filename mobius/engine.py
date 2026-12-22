"""Möbius memory service for an existing application backend."""
from contextlib import contextmanager
from datetime import datetime,timezone,timedelta
from pathlib import Path
import json, os, re, sqlite3
from uuid import uuid4

from . import compiler, recall, weekly, window
from .privacy import local_only
from .recall import wire,digest,OFF

ZONE=timezone(timedelta(hours=int(os.environ.get('MOBIUS_UTC_OFFSET','8'))))
KINDS={'memory','rule','feel','plan','person','object','anchor'}
SCHEMA="""
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS spaces(id TEXT PRIMARY KEY,name TEXT NOT NULL,revision INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS agents(space TEXT,id TEXT,name TEXT,mode TEXT,persona TEXT,
 high INTEGER,low INTEGER,pairs INTEGER,rev INTEGER,PRIMARY KEY(space,id));
CREATE TABLE IF NOT EXISTS notes(space TEXT,id TEXT PRIMARY KEY,title TEXT,body TEXT,kind TEXT,pinned INTEGER,
 active INTEGER,stamp TEXT,rev INTEGER,source INTEGER,author TEXT);
CREATE INDEX IF NOT EXISTS live_notes ON notes(space,active,stamp);
CREATE TABLE IF NOT EXISTS turns(space TEXT,seq INTEGER,receipt TEXT UNIQUE,writer TEXT,question TEXT,answer TEXT,
 stamp TEXT,hidden INTEGER DEFAULT 0,PRIMARY KEY(space,seq));
CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY,space TEXT,agent TEXT,request_id TEXT,
 stamp TEXT,status TEXT,query TEXT,hash TEXT,policy TEXT,report TEXT,staged TEXT,proof TEXT,seq INTEGER,
 UNIQUE(space,request_id));
CREATE UNIQUE INDEX IF NOT EXISTS one_writer ON receipts(space) WHERE status IN ('preparing','pending');
CREATE TABLE IF NOT EXISTS windows(space TEXT,agent TEXT,state TEXT,PRIMARY KEY(space,agent));
CREATE TABLE IF NOT EXISTS fragments(space TEXT,seq INTEGER,day TEXT,content TEXT,PRIMARY KEY(space,seq));
CREATE TABLE IF NOT EXISTS vectors(space TEXT,model TEXT,hash TEXT,vec TEXT,PRIMARY KEY(space,model,hash));
CREATE TABLE IF NOT EXISTS jobs(space TEXT,job TEXT PRIMARY KEY,first_seq INTEGER,last_seq INTEGER,status TEXT);
"""
class Problem(Exception):
    def __init__(self,status,message,**meta):
        super().__init__(message)
        self.status=status;self.meta=meta

def require(condition,message='请求参数有误',status=400):
    if not condition:raise Problem(status,message)

def identifier(val):
    require(isinstance(val,str) and re.fullmatch(r'[A-Za-z0-9._:-]{1,120}',val),'编号须为 1–120 位字母、数字或 . _ : -')
    return val

def string(value,limit=32000,empty=False):
    require(isinstance(value,str) and len(value)<=limit and '\x00' not in value and (empty or value.strip()),'文字为空或长度不符')
    return value.strip()

def number(v,lo=0,hi=100_000_000):
    require(type(v) is int and lo<=v<=hi,'数值不在允许范围内')
    return v

def now():return datetime.now(ZONE).isoformat(timespec='milliseconds')
def today():return datetime.now(ZONE).date()
def stamp(s):
    dt=datetime.fromisoformat(string(s,48).replace('Z','+00:00'))
    if dt.tzinfo is None:dt=dt.replace(tzinfo=ZONE)
    require(dt<=datetime.now(ZONE)+timedelta(minutes=5),'不接受未来记录')
    return dt.astimezone(ZONE).isoformat(timespec='milliseconds')

def one(db,sql,*args):
    row=db.execute(sql,args).fetchone()
    if row is None:raise Problem(404,'找不到记录')
    return dict(row)

def many(db,sql,*args):return [dict(r) for r in db.execute(sql,args)]
def uid():return uuid4().hex

def metric(usage):
    require(isinstance(usage,dict),'usage 需要对象')
    result={k:number(usage[k]) for k in ['input_tokens','output_tokens','cached_tokens','cache_write_tokens'] if k in usage}
    if 'cached_tokens' in result:require('input_tokens' in result and result['cached_tokens']<=result['input_tokens'],'缓存读入必须包含在输入总数中')
    if 'cost' in usage:
        v=usage['cost']
        require(type(v) in (int,float) and 0<=v<1e8,'费用无效')
        result['cost']=v
    return result

class Engine:
    def __init__(self,path,selector=None,*,clock=None):
        self.path=Path(path)
        self.path.parent.mkdir(exist_ok=True,parents=True,mode=0o700)
        self.selector=selector or recall.Recall()
        from . import evidence, batches
        with self.db() as c:
            c.execute('PRAGMA journal_mode=WAL')
            c.executescript(SCHEMA+evidence.SCHEMA+batches.SCHEMA)
        from .extensions import Modules
        self.ext=Modules(self,clock)
        self.path.chmod(0o600)

    @contextmanager
    def db(self,write=False):
        c=sqlite3.connect(self.path,timeout=12)
        c.row_factory=sqlite3.Row
        try:
            if write:c.execute('BEGIN IMMEDIATE')
            yield c
            c.commit()
        except BaseException:
            c.rollback();raise
        finally:c.close()

    def create_space(self,space,name):
        space=identifier(space)
        with self.db(True) as db:
            created=db.execute('INSERT OR IGNORE INTO spaces(id,name) VALUES(?,?)',(space,string(name,60))).rowcount
            if created:
                for key,label,mode,high,low in [('codex','Codex CLI','persistent',600000,500000),
                        ('kiro','Kiro CLI','persistent',250000,200000),('api','API','stateless',128000,32768)]:
                    db.execute('INSERT INTO agents VALUES(?,?,?,?,?,?,?,?,1)',(space,key,label,mode,'',high,low,50))
            self.ext.cfg(db,space)
        return {'id':space,'created':bool(created)}

    def index(self):
        with self.db() as db:return many(db,'SELECT id,name FROM spaces ORDER BY rowid')

    def bump(self,db,s,reset=False):
        self.ext.interrupt(db,s)
        db.execute('UPDATE spaces SET revision=revision+1 WHERE id=?',(s,))
        if reset:
            db.execute('DELETE FROM windows WHERE space=?',(s,))
            db.execute("UPDATE receipts SET staged=NULL WHERE space=? AND status='pending'",(s,))

    def edit_agent(self,s,data):
        key=identifier(data.get('id'));mode=data.get('mode')
        require(mode in ('persistent','stateless'))
        high=number(data.get('high'),128,4000000);low=number(data.get('low'),64,high-1)
        pairs=number(data.get('pairs',50),1,5000)
        name=string(data.get('name'),60);persona=string(data.get('persona',''),16000,True)
        require(not local_only(persona),'请勿在角色中填写密钥、地址等敏感资料')
        with self.db(True) as db:
            one(db,'SELECT id FROM spaces WHERE id=?',s)
            old=db.execute('SELECT rev FROM agents WHERE space=? AND id=?',(s,key)).fetchone()
            rev=old[0] if old else 0
            require(data.get('rev',0)==rev,'版本已变，请刷新',409)
            db.execute('INSERT OR REPLACE INTO agents VALUES(?,?,?,?,?,?,?,?,?)',(s,key,name,mode,persona,high,low,pairs,rev+1))
            self.bump(db,s)
        return {'id':key,'rev':rev+1}

    def put_note(self,db,s,n,source=None,author='owner'):
        require(isinstance(n,dict))
        kind=n.get('kind','memory');require(kind in KINDS,'记忆类别无效')
        title=string(n.get('title'),120);body=string(n.get('body'),4000)
        require(not local_only(title+'\n'+body) and not OFF.search(body),'记录含有敏感字段或不记录要求')
        pin=n.get('pinned',False);require(type(pin) is bool)
        if source is not None:
            at=one(db,'SELECT stamp FROM turns WHERE space=? AND seq=? AND hidden=0',s,number(source,1))['stamp']
        if 'id' in n:
            old=one(db,'SELECT * FROM notes WHERE space=? AND id=?',s,identifier(n['id']))
            require(old['rev']==n.get('rev'),'版本已变，请刷新',409)
            key=old['id'];rev=old['rev']+1;source=old['source'];ts=old['stamp']
            if source is not None:one(db,'SELECT seq FROM turns WHERE space=? AND seq=? AND hidden=0',s,source)
            if n.get('active',True):
                require(not db.execute('''SELECT 1 FROM citations c JOIN turns t ON t.space=c.space AND t.seq=c.seq
                            WHERE c.space=? AND c.note=? AND t.hidden=1''',(s,key)).fetchone(),'关联引文已撤回',409)
            if old['body']!=body or old['title']!=title or not n.get('active',True):db.execute('DELETE FROM vectors WHERE space=?',(s,))
        else:key=uid();rev=1;ts=at if source is not None else now()
        active=n.get('active',True);require(type(active) is bool)
        db.execute('INSERT OR REPLACE INTO notes VALUES(?,?,?,?,?,?,?,?,?,?,?)',
            (s,key,title,body,kind,int(pin or kind=='rule'),int(active),ts,rev,source,author))
        if kind!='plan' or 'due' in n:
            db.execute('DELETE FROM deadlines WHERE space=? AND id=?',(s,key))
            if kind=='plan' and n.get('due'):
                from datetime import date
                day=string(n['due'],10)
                try:valid=date.fromisoformat(day).isoformat()==day
                except ValueError:valid=False
                require(valid,'截止日期格式应为 YYYY-MM-DD')
                db.execute('INSERT INTO deadlines VALUES(?,?,?)',(s,key,day))
        self.bump(db,s,reset=bool('id' in n and kind!='rule') or not active)
        return {'id':key,'rev':rev}

    def edit_note(self,s,n):
        require('evidence' not in n,'请通过整理或送达接口绑定引文')
        with self.db(True) as db:
            one(db,'SELECT id FROM spaces WHERE id=?',s)
            return self.put_note(db,s,n,n.get('source'))

    def _window(self,db,s,a):
        row=db.execute('SELECT state FROM windows WHERE space=? AND agent=?',(s,a)).fetchone()
        return json.loads(row[0]) if row else None

    @staticmethod
    def _notes(db,s):
        return many(db,"""SELECT n.*,d.day AS due FROM notes n LEFT JOIN deadlines d
                  ON n.space=d.space AND n.id=d.id WHERE n.space=? AND n.active=1 ORDER BY n.stamp,n.rowid""",s)

    @staticmethod
    def _turns(db,s):
        return many(db,'SELECT seq,receipt AS pair_id,writer,question,answer,stamp FROM turns WHERE space=? AND hidden=0 ORDER BY seq',s)

    @staticmethod
    def _summaries(db,s):
        floor=(today()-timedelta(days=6)).isoformat()
        return [json.loads(r[0]) for r in db.execute('SELECT content FROM fragments WHERE space=? AND day>=? ORDER BY seq',(s,floor))]

    @staticmethod
    def _expire(db,s):
        db.execute("""UPDATE receipts SET status='expired',query=NULL,staged=NULL
                WHERE space=? AND status IN ('preparing','pending') AND julianday(stamp)<julianday('now')-15./1440""",(s,))

    @staticmethod
    def _docs(notes,rows):
        # A saved note supersedes the same source turn in the search pool.
        sources={r['source'] for r in notes if r['source']}
        docs=[dict(n) for n in reversed(notes) if not n['pinned'] and n['kind']!='plan']
        for r in reversed(rows):
            if r['seq'] in sources:continue
            docs.append(dict(id='t'+str(r['seq']),kind='turn',title=r['question'][:70],
                body='用户：'+r['question'][:1000]+'\n助手：'+r['answer'][:1000],
                source=r['seq'],stamp=r['stamp'],rev=1))
        return docs

    def recall(self,s,req,preview=False):
        """Issue one receipt before generation. No database write lock during remote scoring."""
        q=string(req.get('query'))
        a=identifier(req.get('agent_id'));request_id=uid() if preview else identifier(req.get('request_id'))
        policy=req.get('mode','auto');require(policy in ('auto','force','off'))
        if OFF.search(q) or local_only(q):policy='off'
        session=identifier(req['session_id']) if req.get('session_id') else ''
        after=identifier(req['after_receipt_id']) if req.get('after_receipt_id') else ''
        ticket=uid()
        with self.db(True) as db:
            revision=one(db,'SELECT revision FROM spaces WHERE id=?',s)['revision']
            agent=one(db,'SELECT * FROM agents WHERE space=? AND id=?',s,a)
            if not preview:
                self._expire(db,s)
                prior_request=db.execute('SELECT id,status FROM receipts WHERE space=? AND request_id=?',(s,request_id)).fetchone()
                if prior_request:raise Problem(409,'请求已受理，请查回执，不要再次生成',receipt_id=prior_request[0],receipt_status=prior_request[1])
                if db.execute("SELECT 1 FROM receipts WHERE space=? AND status IN ('preparing','pending')",(s,)).fetchone():
                    raise Problem(409,'这一条主线已有回复在途')
                db.execute("INSERT INTO receipts VALUES(?,?,?,?,?,'preparing',?,?,?,'{}',NULL,NULL,NULL)",
                    (ticket,s,a,request_id,now(),q if policy!='off' else None,digest(q),policy))
                self.ext.chat(db,s,a)
            flags=self.ext.cfg(db,s)
            notes=self._notes(db,s) if policy!='off' else []
            rows=self._turns(db,s) if policy!='off' else []
            prior=self._window(db,s,a)
            summary=self._summaries(db,s) if policy!='off' else []
        try:
            docs=self._docs(notes,rows)
            with self.db() as db:
                selected,report=self.selector.select(db,s,q,docs,rows[-6:],policy)
                extra,images=self.ext.prepare(db,s,a,req,selected,preview) if policy!='off' else ({},[])
            msgs,explicit,stats,state=compiler.compile_turn(agent,q,rows,notes,summary,selected,prior,session,after,policy,today(),extra)
            if policy!='off':
                if flags['images']:report.update(images_enabled=True,images=images,image_reads=[])
                if flags['drives']:report['drives_enabled']=True
            lookup={m['id']:m for m in docs}
            refs=[{'id':m['id'],'rev':m['rev'],'source':m['source'],'reused':'记忆/'+m['id'] in stats['reused']} for m in selected]
            report.update(window=stats,selected=refs,opened=[])
            with self.db(True) as db:
                require(revision==one(db,'SELECT revision FROM spaces WHERE id=?',s)['revision'],'资料已变化，请重新发起召回',409)
                if not preview:
                    changed=db.execute("UPDATE receipts SET report=?,staged=?,status='pending' WHERE id=? AND status='preparing'",
                                       (wire(report),wire(state),ticket)).rowcount
                    require(changed==1,'回执已过期',409)
            return {'receipt_id':None if preview else ticket,'space':s,'agent_id':a,'policy':policy,
                    'messages':msgs,'responses_input':explicit,'window':stats,
                    **({'images':images} if flags['images'] and policy!='off' else {}),
                    'sources':[dict(r,title=lookup[r['id']]['title']) for r in refs],
                    'retrieval':{**{k:report[k] for k in ('route','usage','degraded','ms')},
                                 'resolution':report.get('resolution','direct'),'candidate_count':len(report['candidates']),'selected_count':len(selected)},
                    **({'items':[dict(id=x['id'],title=x['title'],body=x['body'],source=x.get('source')) for x in selected]} if preview else {})}
        except BaseException:
            if not preview:
                with self.db(True) as db:db.execute("UPDATE receipts SET status='failed',query=NULL,staged=NULL WHERE id=? AND status='preparing'",(ticket,))
            raise

    def _receipt(self,db,s,ticket):
        r=one(db,"SELECT * FROM receipts WHERE space=? AND id=?",s,identifier(ticket))
        report=json.loads(r['report'])
        for row in report.get('selected',[])+report.get('candidates',[])+report.get('opened',[]):
            id_=row['id']
            if id_.startswith('t'):
                source=db.execute('SELECT question FROM turns WHERE space=? AND seq=? AND hidden=0',(s,int(id_[1:]))).fetchone()
            else:
                source=db.execute('SELECT title FROM notes WHERE space=? AND id=? AND rev=? AND active=1',(s,id_,row['rev'])).fetchone()
            row.update(title=source[0][:80] if source else '来源已撤回或更新',available=bool(source))
        return dict(receipt_id=ticket,query=r['query'],agent_id=r['agent'],stamp=r['stamp'],status=r['status'],
                    request_id=r['request_id'],mode=r['policy'],seq=r['seq'],**report)

    def receipt(self,s,ticket):
        with self.db(True) as db:
            self._expire(db,s)
            return self._receipt(db,s,ticket)

    def readback(self,s,req):
        ticket=identifier(req.get('receipt_id'))
        with self.db(True) as db:
            self._expire(db,s)
            r=one(db,'SELECT * FROM receipts WHERE space=? AND id=?',s,ticket)
            require(r['status']=='pending' and r['policy']!='off','不允许回看',409)
            result=json.loads(r['report'])
            if 'find' in req:
                term=string(req['find'],120).casefold()
                cards=self._docs(self._notes(db,s),self._turns(db,s))
                return {'items':[{k:x[k] for k in ('id','title','rev','stamp')} for x in cards
                                    if term in (x['body']+x['title']).casefold()][:20]}
            ident=identifier(req.get('id'))
            old=next((it for it in result['candidates'] if it['id']==ident),{})
            if ident.startswith('t') and ident[1:].isdecimal() and len(ident)<16:
                item={'id':ident,'rev':1,'source':int(ident[1:])}
            else:
                item=one(db,'SELECT id,rev,title,body,source FROM notes WHERE space=? AND id=? AND active=1',s,ident)
            require(req.get('rev',old.get('rev',item['rev']))==item['rev'] and old.get('rev',item['rev'])==item['rev'],'来源已更新',409)
            from . import evidence
            citations=evidence.read(db,s,ident)
            seq=item['source'];rows=[]
            if seq:
                lo=seq-number(req.get('before',0),0,8);hi=seq+number(req.get('after',0),0,8)
                rows=many(db,'SELECT seq,stamp,writer,question,answer FROM turns WHERE space=? AND seq BETWEEN ? AND ? AND hidden=0 ORDER BY seq',s,lo,hi)
                require(any(x['seq']==seq for x in rows),'原文已不可见',404)
                extra={x['seq'] for x in citations}-{r['seq'] for r in rows}
                for key in sorted(extra):
                    rows.append(one(db,'SELECT seq,stamp,writer,question,answer FROM turns WHERE space=? AND seq=? AND hidden=0',s,key))
                rows.sort(key=lambda r:r['seq'])
            elif ident.startswith('t'):raise Problem(404,'原文已不可见')
            mark={'id':ident,'rev':item['rev'],'source':seq,'seqs':[x['seq'] for x in rows]}
            if mark not in result['opened']:
                require(len(result['opened'])<12,'本轮回看数量已达上限')
                result['opened'].append(mark)
            db.execute('UPDATE receipts SET report=? WHERE id=?',(wire(result),ticket))
            return {'item':item,'turns':rows,'evidence':citations}


    def _append(self,db,s,ticket,a,q,answer,ts,data):
        seq=db.execute('SELECT coalesce(max(seq),0)+1 FROM turns WHERE space=?',(s,)).fetchone()[0]
        db.execute('INSERT INTO turns VALUES(?,?,?,?,?,?,?,0)',(s,seq,ticket,a,q,answer,ts))
        from . import evidence
        evidence.boundaries(db,s,seq,data,q,answer)
        self.bump(db,s)
        self._collect(db,s)
        return seq

    def _collect(self,db,s):
        """Close each batch once. Local extracts are usable until a backend returns its summaries."""
        last=db.execute('SELECT coalesce(max(last_seq),0) FROM jobs WHERE space=?',(s,)).fetchone()[0]
        rows=many(db,'SELECT seq,stamp,question,answer FROM turns WHERE space=? AND seq>? AND hidden=0 ORDER BY seq LIMIT 10',s,last)
        if len(rows)<10:return
        db.execute("INSERT INTO jobs VALUES(?,?,?,?,'ready')",(s,uid(),rows[0]['seq'],rows[-1]['seq']))
        for r in rows:
            if not r['question'] or recall.SMALL.fullmatch(r['question']):continue
            seq=r['seq'];day=r['stamp'][:10]
            entry=dict(seq=seq,day=day,detail=r['question'][:100]+' / '+r['answer'][:140],
                       brief=r['question'][:70],core='',replaces=[],origin='extract')
            db.execute('INSERT INTO fragments VALUES(?,?,?,?)',(s,seq,day,wire(entry)))

    def import_history(self,s,data):
        source=data.get('turns')
        require(isinstance(source,list) and 1<=len(source)<=2000,'一次导入 1–2000 组完整问答')
        count=skipped=0
        with self.db(True) as db:
            one(db,'SELECT id FROM spaces WHERE id=?',s)
            self._expire(db,s)
            require(not db.execute("SELECT 1 FROM receipts WHERE space=? AND status IN ('preparing','pending')",(s,)).fetchone(),'请等当前回复完成',409)
            for pair in source:
                require(isinstance(pair,dict))
                q=string(pair.get('user'));ans=string(pair.get('assistant'),100000)
                if OFF.search(q) or local_only(q+'\n'+ans) or pair.get('private'):
                    skipped+=1;continue
                key='import:'+digest(wire([s,identifier(pair.get('id'))]))
                old=db.execute('SELECT question,answer,hidden FROM turns WHERE receipt=?',(key,)).fetchone()
                if old:
                    require(old[2] or tuple(old[:2])==(q,ans),'来源编号重复且内容有变化',409)
                    skipped+=1;continue
                writer=identifier(pair.get('agent_id','import'))
                seq=self._append(db,s,key,writer,q,ans,stamp(pair.get('stamp',now())),pair)
                if pair.get('images'):
                    from . import pictures
                    require(self.ext.cfg(db,s)['images'],'导入图片前请先启用图片找回',409)
                    pictures.attach(db,s,seq,writer,pair['images'])
                count+=1
            if count:self.bump(db,s,True)
        return {'imported':count,'skipped':skipped}

    def batch(self,s,claim=False):
        from . import batches
        with self.db(True) as db:
            job=batches.take(db,s,self.ext.time(),claim)
            if not job:return {'job':None}
            rows=many(db,'SELECT seq,stamp AS at,question AS user,answer AS assistant FROM turns WHERE space=? AND seq BETWEEN ? AND ? AND hidden=0 ORDER BY seq',s,job['first_seq'],job['last_seq'])
            earlier=[x for x in self._summaries(db,s) if x['seq']<job['first_seq']]
            guide=weekly.GUIDE.replace('北京时间',datetime.now(ZONE).strftime('UTC%z'))
            result=dict(job=job['job'],turns=rows,previous=earlier,instructions=guide)
            if claim:
                result.update(lease=job['lease'],attempt=job['attempt'],expires_at=job['due'])
                result['instructions']+=' 可在同一个对象内提供 memories 数组。每条包含 kind（memory、person 或 object）、title、body、source（本批主轮号）、evidence（引文列表）。每段引文只含 seq、speaker（user 或 assistant）、quote（逐字原文），重复出现时加从零开始的字符偏移 start。主轮也须引用。不要把助手推测当成用户事实。'
            return result

    def summarize(self,s,data):
        key=identifier(data.get('job'))
        with self.db(True) as db:
            j=one(db,'SELECT * FROM jobs WHERE job=? AND space=?',key,s)
            if j['status']=='done':return {'status':'done','duplicate':True}
            from . import batches,evidence
            current=batches.validate(db,j,data,self.ext.time())
            self._expire(db,s)
            if db.execute("SELECT 1 FROM receipts WHERE space=? AND status='preparing'",(s,)).fetchone():
                raise Problem(409,'正在召回，请稍后提交同一结果',busy=True)
            rows=many(db,'SELECT seq,stamp AS at,question AS user,answer AS assistant FROM turns WHERE space=? AND seq BETWEEN ? AND ? AND hidden=0',s,j['first_seq'],j['last_seq'])
            require(len(rows)==10,'缺少可见原文',409)
            prior=[x for x in self._summaries(db,s) if x['seq']<j['first_seq']]
            raw=weekly.encode({'items':data.get('items')},{'turns':rows,'previous':prior})
            db.execute('DELETE FROM fragments WHERE space=? AND seq BETWEEN ? AND ?',(s,j['first_seq'],j['last_seq']))
            for seq,day,tiers,replaces in json.loads(raw[3:]):
                entry=dict(zip(weekly.FIELDS,tiers),seq=seq,day=day,replaces=replaces,origin='summary')
                db.execute('INSERT INTO fragments VALUES(?,?,?,?)',(s,seq,day,wire(entry)))
            turns={r['seq']:r for r in rows}
            changes=data.get('memories',[])
            require(isinstance(changes,list) and len(changes)<=10)
            for n in changes:
                require(isinstance(n,dict) and 'id' not in n and n.get('kind','memory') in ('memory','person','object') and not n.get('pinned'))
                require(n.get('source') in [row['seq'] for row in rows],'缺少批内来源')
                note=self.put_note(db,s,n,n['source'],'summary')
                if current or 'evidence' in n:
                    evidence.bind(db,s,note['id'],n['source'],n.get('evidence'),turns)
            db.execute("UPDATE jobs SET status='done' WHERE job=?",(key,))
            db.execute('DELETE FROM batch_attempts WHERE job=?',(key,))
            # Compilation rechecks the week hash. Keep the delivered API cut.
            self.bump(db,s)
        return {'status':'done','duplicate':False}

    def commit(self,s,req):
        ticket=identifier(req.get('receipt_id'));status=req.get('status')
        require(status in ('delivered','failed','unknown'),'需要明确交付状态')
        proof=digest(wire(req))
        with self.db(True) as db:
            self._expire(db,s)
            r=one(db,'SELECT * FROM receipts WHERE id=? AND space=?',ticket,s)
            if r['proof']==proof:return {'duplicate':True,'receipt_id':ticket,'seq':r['seq'],'status':r['status']}
            require(r['status']=='pending','该回执已结束或过期',409)
            report=json.loads(r['report'])
            usage=metric(req.get('usage',{}))
            report['usage_main']=usage
            seq=None;question=None
            if status=='delivered':
                answer=string(req.get('answer'),100000)
                db.execute('UPDATE extensions SET last_chat=? WHERE space=?',(self.ext.time(),s))
                if r['policy']!='off' and not local_only(answer):
                    question=r['query']
                    seq=self._append(db,s,ticket,r['agent'],question,answer,r['stamp'],req)
                    self.ext.delivered(db,s,seq,r,req,report)
                    state=json.loads(r['staged'] or '{}')
                    estimate=report['window']['estimated_input']
                    state.update(receipt=ticket,seq=seq,used=max(estimate,usage.get('input_tokens',0))+
                                 usage.get('output_tokens',window.count(answer)+8))
                    if r['staged']:
                        db.execute('INSERT OR REPLACE INTO windows VALUES(?,?,?)',(s,r['agent'],wire(state)))
                    actions=req.get('memories',[])
                    require(isinstance(actions,list) and len(actions)<=12)
                    for n in actions:
                        require(isinstance(n,dict))
                        require('evidence' not in n or 'id' not in n,'仅新建记忆可绑定当轮引文')
                        note=self.put_note(db,s,n,seq,r['agent'])
                        if 'evidence' in n:
                            from . import evidence
                            evidence.bind(db,s,note['id'],seq,n['evidence'],{seq:dict(user=question,assistant=answer)},current=True)
                    if not actions and re.match('^(?:请|帮我|麻烦你)?(?:记住|记下|记得保存)[，,:： ]?',question):
                        self.put_note(db,s,dict(title=question[:36],body=question),seq,r['agent'])
                else:
                    report['excluded']=True
            if not seq:
                # A CLI may have seen uncommitted text. Independent API calls
                # can still resume the last delivered edge and prefix.
                db.execute("""DELETE FROM windows WHERE space=? AND agent=?
                              AND json_type(state,'$.api') IS NULL""",(s,r['agent']))
            db.execute('UPDATE receipts SET status=?,query=?,report=?,staged=NULL,proof=?,seq=? WHERE id=?',
                       (status,question,wire(report),proof,seq,ticket))
        return {'receipt_id':ticket,'status':status,'duplicate':False,'seq':seq}

    def withdraw(self,s,seq):
        number(seq,1)
        with self.db(True) as db:
            row=one(db,'SELECT * FROM turns WHERE space=? AND seq=?',s,seq)
            if not row['hidden']:
                db.execute("UPDATE turns SET hidden=1,question='',answer='' WHERE space=? AND seq=?",(s,seq))
                db.execute('UPDATE notes SET active=0,rev=rev+1 WHERE space=? AND source=?',(s,seq))
                db.execute('''UPDATE notes SET active=0,rev=rev+1 WHERE space=? AND active=1 AND id IN
                            (SELECT note FROM citations WHERE space=? AND seq=?)''',(s,s,seq))
                db.execute('DELETE FROM bubbles WHERE space=? AND seq=?',(s,seq))
                db.execute('DELETE FROM pictures WHERE space=? AND seq=?',(s,seq))
                db.execute("UPDATE receipts SET query=NULL WHERE id=?",(row['receipt'],))
                job=db.execute('SELECT first_seq,last_seq,job FROM jobs WHERE space=? AND ? BETWEEN first_seq AND last_seq',(s,seq)).fetchone()
                if job:
                    db.execute('DELETE FROM fragments WHERE space=? AND seq BETWEEN ? AND ?',(s,job[0],job[1]))
                    db.execute('DELETE FROM batch_attempts WHERE job=?',(job[2],))
                    db.execute("UPDATE jobs SET status='withdrawn' WHERE job=?",(job[2],))
                    db.execute("UPDATE notes SET active=0,rev=rev+1 WHERE author='summary' AND space=? AND source BETWEEN ? AND ? AND active=1",(s,job[0],job[1]))
                db.execute("DELETE FROM vectors WHERE space=?",(s,))
                self.bump(db,s,True)
        return {'withdrawn':seq}

    def dashboard(self,s):
        with self.db(True) as db:
            self._expire(db,s)
            info=one(db,'SELECT id,name FROM spaces WHERE id=?',s)
            agents=many(db,'SELECT * FROM agents WHERE space=? ORDER BY rowid',s)
            recent=many(db,'SELECT id,agent,stamp,status,query,seq,policy,report FROM receipts WHERE space=? ORDER BY rowid DESC LIMIT 100',s)
            for x in recent:
                report=json.loads(x.pop('report'))
                x.update(pool=len(report.get('candidates',[])),picked=len(report.get('selected',[])),opened=len(report.get('opened',[])),
                         route=report.get('route',''),ms=report.get('ms',0),usage=report.get('usage_main',{}),
                         action=report.get('window',{}).get('action',''))
            notes=many(db,'SELECT * FROM notes WHERE space=? ORDER BY active DESC,pinned DESC,stamp DESC,rowid DESC',s)
            cited={}
            for n_id,seq,speaker,part,start,end in db.execute('''SELECT c.note,c.seq,c.speaker,c.part,c.start,c.end
                    FROM citations c JOIN notes n ON n.id=c.note AND n.space=c.space
                    WHERE c.space=? AND n.active=1 ORDER BY c.seq,c.speaker DESC,c.start''',(s,)):
                cited.setdefault(n_id,[]).append(dict(seq=seq,speaker=speaker,part=part,start=start,end=end))
            deadlines=dict(db.execute('SELECT id,day FROM deadlines WHERE space=?',(s,)))
            for n in notes:
                if n['id'] in cited:n['evidence']=cited[n['id']]
                if n['id'] in deadlines:n['due']=deadlines[n['id']]
            turns=many(db,'SELECT seq,writer,question,answer,stamp FROM turns WHERE space=? AND hidden=0 ORDER BY seq DESC LIMIT 100',s)
            for a in agents:
                state=self._window(db,s,a['id'])
                a['usage']=state['used'] if state else None
                a['seq']=state['seq'] if state else None
            totals=one(db,"""SELECT count(*) AS replies,
                      sum(CASE WHEN json_extract(report,'$.usage_main.cached_tokens') IS NOT NULL THEN json_extract(report,'$.usage_main.input_tokens') END) AS measured,
                      sum(json_extract(report,'$.usage_main.cached_tokens')) AS cached,
                      sum(json_extract(report,'$.usage_main.cost')) AS cost
                      FROM receipts WHERE space=? AND status='delivered'""",s)
            totals['turns']=db.execute('SELECT count(*) FROM turns WHERE space=? AND hidden=0',(s,)).fetchone()[0]
            from . import batches
            batches.recover(db,s,self.ext.time())
            totals['jobs']=db.execute("SELECT count(*) FROM jobs WHERE space=? AND status='ready'",(s,)).fetchone()[0]
            queue=many(db,"""SELECT job,first_seq,last_seq,status,attempt,due,reason,lease IS NOT NULL AS running
                          FROM jobs JOIN batch_attempts USING(job) WHERE space=? ORDER BY first_seq""",s)
            return dict(space=info,agents=agents,batches=queue,notes=notes,turns=turns,receipts=recent,stats=totals,
                        extensions=self.ext.report(db,s),
                        summaries=compiler.summaries(self._summaries(db,s),10**12,today()),luna=bool(self.selector.luna_url),
                        vectors=bool(self.selector.embed_url),tokenizer='o200k_base' if window.codec() else 'estimate')

    def source(self,s,seq):
        with self.db() as db:
            return one(db,'SELECT seq,writer,question,answer,stamp FROM turns WHERE space=? AND seq=? AND hidden=0',s,number(seq,1))
