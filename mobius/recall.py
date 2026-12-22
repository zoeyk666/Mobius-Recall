"""Hybrid retrieval. The local fallback never makes a remote request."""
import hashlib
import http.client
import json
import math
import os
import re
import sqlite3
import time
from collections import Counter
from datetime import datetime
from urllib.parse import urlsplit

from . import intent, luna, triggers, references
from .privacy import local_only

OFF = re.compile(r'只聊本段|只看本轮|(?:不(?:要|用|许)?|别)(?:回看|翻旧事|(?:查|调|调用|搜|搜索|翻|读)记忆|记住|记录|存档|保存)|仅本次|阅后即焚|不留痕')
SMALL = re.compile(r'^(?:你好|早上好|晚安|在吗|嗯+|好呀|好|抱抱|哈哈+|谢谢|早安|hi|hello)[呀啊呢！.。?？]*$',re.I)
FILL = re.compile(r'原话|原文|逐字|再读|重读|再给我看|放在哪儿|放在哪里|放哪|在哪儿|在哪里|我们|你们|记不记得|记得|上次|那个|以前|之前|当时|什么|哪里|怎么|多少|知道|是不是|能不能|来着|第一次|问一下|还记|说过|[呀啊呢吗嘛的了我你是]')
def words(text):
    parts=re.findall(r'[a-z0-9]+|[\u3400-\u9fff]+',FILL.sub(' ',text.casefold()))
    tokens=set()
    for part in parts:
        if part.isascii() or len(part)<2:
            if len(part)>1 or part not in '和那这想还去就看在要到说有个给他她它':tokens.add(part)
        else:
            tokens.update(part[i:i+2] for i in range(len(part)-1))
            if len(part)<10:tokens.add(part)
    return tokens

def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()

def wire(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'),sort_keys=True)

def post(url,key,body,timeout=12):
    url=urlsplit(url)
    if not url.hostname or url.username or url.password or url.fragment:
        raise ValueError('Invalid service URL')
    local=url.hostname in ('127.0.0.1','::1','localhost')
    if url.scheme!='https' and not (local and url.scheme=='http'):
        raise ValueError('Use HTTPS or local HTTP')
    conn=(http.client.HTTPSConnection if url.scheme=='https' else http.client.HTTPConnection)(
        url.hostname,url.port,timeout=timeout)
    try:
        headers={'Content-Type':'application/json'}
        if key:headers['Authorization']='Bearer '+key
        conn.request('POST',url.path or '/',wire(body).encode(),headers)
        reply=conn.getresponse()
        if reply.status!=200:raise ConnectionError('Provider rejected request')
        result=json.loads(reply.read(12*1024*1024))
        if not isinstance(result,dict):raise ValueError('Invalid response')
        return result
    finally:
        conn.close()

def normalize(values):
    if not isinstance(values,list) or not 1<=len(values)<=8192:raise ValueError('Embedding shape')
    norm=math.sqrt(sum(v*v for v in values))
    if not math.isfinite(norm) or norm<1e-9:raise ValueError('Invalid vector')
    return [v/norm for v in values]

class Recall:
    def __init__(self,env=None,transport=post):
        env=os.environ if env is None else env
        self.send=transport
        self.luna_url=env.get('MOBIUS_LUNA_URL','')
        self.luna_key=env.get('MOBIUS_LUNA_KEY','')
        self.embed_url=env.get('MOBIUS_EMBED_URL','')
        self.model=env.get('MOBIUS_EMBED_MODEL','text-embedding-3-large')
        self.embed_key=env.get('MOBIUS_EMBED_KEY','')

    def vectors(self,db,space,query,docs):
        # Cache by space, endpoint, model and content. Never use an old index across spaces.
        scope=digest(self.embed_url+'|'+self.model)
        keys=[digest(doc) for doc in docs]
        cache={k:json.loads(v) for k,v in db.execute('SELECT hash,vec FROM vectors WHERE space=? AND model=?',(space,scope))}
        missing={k:v for k,v in zip(keys,docs) if k not in cache}
        todo=[(None,query)]+list(missing.items())
        # Avoid accidentally embedding a large imported library in one turn.
        if len(todo)>65:todo=todo[:65]
        reply=self.send(self.embed_url,self.embed_key,{'model':self.model,'input':[v for _,v in todo],'encoding_format':'float'})
        data=sorted(reply['data'],key=lambda r:r['index'])
        if [r['index'] for r in data]!=list(range(len(todo))):raise ValueError('Incomplete batch')
        vecs=[normalize(r['embedding']) for r in data]
        q=vecs[0]
        if any(len(v)!=len(q) for v in vecs):raise ValueError('Mixed dimensions')
        for (key,_),v in zip(todo[1:],vecs[1:]):
            db.execute('INSERT OR REPLACE INTO vectors VALUES(?,?,?,?)',(space,scope,key,wire(v)))
            cache[key]=v
        return [sum(a*b for a,b in zip(q,cache[k])) if k in cache and len(cache[k])==len(q) else None for k in keys]

    def select(self,db,space,q,docs,history,mode):
        """Return candidate IDs and scores but only release the selected records to an agent."""
        start=time.monotonic()
        report={'route':'local','candidates':[],'usage':{},'degraded':[]}
        def finish(items,route=None):
            if route:report['route']=route
            report['ms']=round(1000*(time.monotonic()-start))
            return items,report
        if mode=='off' or OFF.search(q) or local_only(q):return finish([],'off')
        history=[r for r in history[-6:] if not (OFF.search(r['question']) or local_only(r['question']))]
        prev=history[-1] if history else {}
        clean,prior,relation=references.resolve(q,history)
        report['resolution']=relation
        last=prev.get('question','')
        if mode=='auto' and (SMALL.fullmatch(q.strip()) or triggers.explicit_task(q) or
                (relation!='correction' and (triggers.context_enough(last,q) or
                  (triggers.update(q) and not references.FOLLOW.search(q))))):
            return finish([],'context')
        if not docs:return finish([],'empty')
        lookup=(prior+' '+clean).strip()[:1000]
        if local_only(lookup):return finish([],'off')
        keys=words(lookup);intent_hint=intent.Intent(lookup)
        cues=words(prior)
        texts=[x['title']+' '+x['body'][:1800] for x in docs]
        sets=[words(s) for s in texts]
        df=Counter(k for group in sets for k in group)
        weights={k:1+math.log((len(sets)+1)/(1+df[k])) for k in keys}
        total=sum(weights.values()) or 1
        vec=[None]*len(docs)
        if self.embed_url:
            try:
                vec=self.vectors(db,space,lookup,texts)
                report['route']='hybrid'
                report['indexed']=sum(v is not None for v in vec)
            except (KeyError,TypeError,ValueError,IndexError,ArithmeticError,OSError,http.client.HTTPException):
                report['degraded'].append('embedding')
        ranked=[]
        for i,note in enumerate(docs):
            common=keys & sets[i]
            score=sum(weights[k] for k in common)/total
            if common & words(note['title']):score+=.12
            if note['kind']=='turn' and re.search('吗|哪|[?？]',note['title']):score*=.52
            semantic=vec[i]
            relevance=score if semantic is None else .52*score+.48*max(0,semantic)
            # A matching attribute (such as a colour) alone is weak evidence
            # when the subject came from a different turn.
            if cues and not cues.intersection(common):relevance*=.20
            weight=intent_hint.score(note['stamp'],False,note['kind']=='feel')
            ranked.append((relevance+weight,i,score))
        ranked.sort(key=lambda x:(-x[0],x[1]))
        # Reserve semantic top five before filling the 15 slots with the hybrid ranking.
        chosen=set(sorted((i for i,v in enumerate(vec) if v is not None),key=lambda i:-vec[i])[:5])
        for _,i,_ in ranked:
            if len(chosen)>=luna.LIMIT:break
            chosen.add(i)
        pool=[x for x in ranked if x[1] in chosen]
        report['candidates']=[{'id':docs[i]['id'],'rev':docs[i]['rev'],'score':round(v,4)} for v,i,_ in pool]
        selected=None
        if self.luna_url:
            try:
                rows=[(docs[i]['stamp'][:19],docs[i]['title'],docs[i]['body'][:1400]) for _,i,_ in pool]
                context={'user':last[-500:],'assistant':prev.get('answer','')[-700:]} if last else ''
                if relation=='correction':context=''
                elif prior:context={'user':prior}
                body=luna.payload(clean[:1600],rows,context)
                decision=luna.decide(body,lambda b:self.send(self.luna_url,self.luna_key,b))
                report['usage']=decision['usage']
                report['route']+='+luna'
                selected=[pool[j][1] for j in decision['picks']]
            except (KeyError,TypeError,ValueError,IndexError,ArithmeticError,OSError,http.client.HTTPException):
                report['degraded'].append('luna')
        if selected is None:
            eligible=[(v,i) for v,i,lex in pool if
                      (lex>=.15 and v>=.12 and (not cues or cues & sets[i])) or (vec[i] or 0)>=.66]
            selected=[i for v,i in eligible if v>=eligible[0][0]*.56][:3]
        return finish([docs[i] for i in selected])
