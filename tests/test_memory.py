from pathlib import Path
import json, tempfile, unittest
from uuid import uuid4
from mobius.engine import Engine,Problem
from mobius.recall import Recall
from mobius import demo,weekly
from datetime import date,timedelta

class Memory(unittest.TestCase):
    def setUp(self):
        self.tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.app=Engine(Path(self.tmp)/'memory.db',Recall({}))
        self.app.create_space('a','蓝')
        self.app.create_space('b','绿')
    def ask(self,q,agent='codex',**kw):
        return self.app.recall('a',dict(agent_id=agent,query=q,request_id=uuid4().hex,**kw))
    def send(self,r,text='收到',**kw):
        return self.app.commit('a',dict(receipt_id=r['receipt_id'],status='delivered',answer=text,**kw))
    def test_switch_and_dedup(self):
        self.app.edit_note('a',dict(title='蓝盒子',body='备用钥匙放在蓝盒子里。'))
        a=self.ask('钥匙在哪儿？',session_id='c');self.assertEqual(len(a['sources']),1)
        self.send(a,'在蓝盒子里。')
        b=self.ask('下一步呢？','kiro',session_id='k')
        self.assertEqual(b['window']['history_pairs'],1);self.send(b,'拿上书。')
        c=self.ask('看书','api');self.assertEqual(c['window']['history_pairs'],2);self.send(c,'下午出门。')
        d=self.ask('钥匙在哪儿？',session_id='c',after_receipt_id=a['receipt_id'])
        self.assertEqual(d['window']['action'],'delta')
        self.assertEqual(d['window']['history_pairs'],2)
        self.assertNotIn('备用钥匙放在蓝盒子里。',json.dumps(d['messages'],ensure_ascii=False))
        self.assertTrue(d['sources'][0]['reused'])
        self.send(d)
        e=self.ask('钥匙原文呢',session_id='c',after_receipt_id=d['receipt_id'],mode='force')
        self.assertIn('备用钥匙放在蓝盒子里。',json.dumps(e['messages'],ensure_ascii=False))
    def test_no_cross_space_and_retry(self):
        r=self.ask('蓝鲸')
        with self.assertRaises(Problem):self.ask('插话')
        self.assertFalse(self.send(r)['duplicate']);self.assertTrue(self.send(r)['duplicate'])
        self.assertEqual(self.app.dashboard('b')['turns'],[])
        with self.assertRaises(Problem):self.app.receipt('b',r['receipt_id'])
        with self.assertRaises(Problem):self.send(r,'another')
        self.assertEqual(len(self.app.dashboard('a')['turns']),1)
    def test_private_and_unconfirmed(self):
        self.app.edit_note('a',dict(title='规则',body='工作中保持安静',kind='rule'))
        for text in ['只聊本段，别回看','验证码为 123456']:
            r=self.ask(text);self.assertEqual(r['policy'],'off')
            self.assertNotIn('工作中',str(r));self.send(r,'保密')
            self.assertNotIn('保密',str(self.app.dashboard('a')))
        r=self.ask('工作中？')
        self.app.commit('a',{'receipt_id':r['receipt_id'],'status':'unknown'})
        self.assertEqual(self.app.dashboard('a')['turns'],[])
    def test_rotation(self):
        self.app.edit_agent('a',dict(id='p',name='Test',mode='persistent',high=650,low=320))
        r=self.ask('第一句','p',session_id='xyz')
        self.send(r,'晚风',usage={'input_tokens':640,'output_tokens':21})
        out=self.ask('第二句','p',session_id='xyz',after_receipt_id=r['receipt_id'])
        self.assertEqual(out['window']['action'],'rotate')
        self.assertLessEqual(out['window']['estimated_input'],320)
        self.assertEqual(out['window']['history_pairs'],1)
        self.assertEqual(self.app.dashboard('a')['stats']['turns'],1)
    def test_history_and_backread(self):
        self.send(self.ask('纸船落在绿桥。'),'绿桥旁有一棵槐树。')
        r=self.ask('绿桥是哪座桥？',mode='force')
        self.assertTrue(r['sources'])
        read=dict(receipt_id=r['receipt_id'],id=r['sources'][0]['id'])
        self.assertEqual(self.app.readback('a',read)['turns'][0]['question'],'纸船落在绿桥。')
        self.send(r)
        self.assertEqual(self.app.receipt('a',r['receipt_id'])['opened'][0]['seqs'],[1])
        self.app.withdraw('a',1)
        self.assertFalse(self.app.receipt('a',r['receipt_id'])['opened'][0]['available'])
        with self.assertRaises(Problem):self.app.source('a',1)
    def test_summary(self):
        rows=[dict(id=str(n),user='捡了一只贝壳',assistant='海边的贝壳。') for n in range(10)]
        self.app.import_history('a',dict(turns=rows))
        self.assertEqual(self.app.import_history('a',dict(turns=rows))['skipped'],10)
        job=self.app.batch('a')
        self.assertEqual(len(job['turns']),10)
        answer=dict(job=job['job'],items=[dict(seq=10,detail='在海边捡了贝壳。',brief='海边的贝壳。',core='贝壳。',replaces=[])])
        self.app.summarize('a',answer)
        self.assertEqual(self.app.dashboard('a')['summaries'][0]['text'],'在海边捡了贝壳。')
        self.assertTrue(self.app.summarize('a',answer)['duplicate'])
        self.app.withdraw('a',6)
        self.assertEqual(self.app.dashboard('a')['summaries'],[])
        now=date.today()
        self.assertEqual([weekly.level(now-timedelta(days=x),now) for x in range(8)],[0,0,1,1,2,2,2,None])
    def test_luna_empty_final(self):
        demo.seed(self.app)
        calls=[]
        def provider(url,key,body):
            calls.append(body)
            self.assertEqual(len(body['questions']),16)
            return dict(answers=[dict(name=q['name'],type='choice',choice='none' if i==0 else 'skip',confidence=.9) for i,q in enumerate(body['questions'])])
        self.app.selector=Recall(dict(MOBIUS_LUNA_URL='https://memory.example/decisions'),provider)
        r=self.app.recall('demo',dict(query='去哪里看海？',request_id='dry',agent_id='api'))
        self.assertEqual(len(calls),1)
        self.assertEqual(r['sources'],[])
        self.assertEqual(r['retrieval']['candidate_count'],15)
    def test_breakpoints(self):
        self.app.edit_note('a',dict(kind='rule',title='称呼',body='使用昵称。'))
        r=self.ask('你好','api')
        self.assertEqual([m['ttl'] for m in r['window']['breakpoints']],['12h','12h'])
        self.send(r,usage=dict(input_tokens=1200,cached_tokens=1000,output_tokens=20))
        v=self.ask('早安','api')
        self.assertGreater(v['window']['stable_prefix_tokens'],0)
        self.assertEqual(self.app.dashboard('a')['stats']['cached'],1000)
    def test_pins_delta(self):
        a=self.ask('好的',session_id='c');self.send(a,memories=[dict(kind='rule',title='日常',body='喜欢手写卡片。')])
        b=self.ask('好的',session_id='c',after_receipt_id=a['receipt_id'])
        self.assertIn('钉住准则更新',str(b['messages']))
        self.assertNotIn('喜欢手写卡片。',str(self.app.dashboard('b')))
