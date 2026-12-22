"""Public fixtures only. No model, photo store or user history needed."""
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import tempfile
import threading
import unittest
from uuid import uuid4

from mobius import batches, compiler, references, window, worker
from mobius.engine import Engine, Problem, ZONE
from mobius.recall import Recall


class Continuity(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.tmp) / 'synthetic.db'
        self.time = datetime.now(ZONE)
        self.app = Engine(self.path, Recall({}), clock=lambda: self.time)
        self.app.create_space('a', 'A')
        self.app.create_space('b', 'B')

    def request(self, q='你好', preview=False, **kw):
        return self.app.recall('a', dict(query=q, agent_id='api', request_id=uuid4().hex, **kw), preview)

    def deliver(self, r, **opts):
        return self.app.commit('a', dict(receipt_id=r['receipt_id'], status='delivered', answer='收到', **opts))

    def seed(self, count=10):
        pairs = [dict(id=str(i), user='花园里的第%d盆植物' % i, assistant='记录好了') for i in range(count)]
        pairs[0].update(user='我在窗边\n种了薄荷', user_parts=['我在窗边','种了薄荷'])
        pairs[1].update(user='水壶水壶', assistant='每周浇水')
        self.app.import_history('a', dict(turns=pairs))

    def test_all_days_and_fading_corrections(self):
        now = date(2026, 1, 31)
        rows = [dict(seq=i+1, day=(now-timedelta(days=age)).isoformat(), detail='详'*500,
                     brief='略'*190, core='核'*95, replaces=[]) for i,age in enumerate([6,5,4,3,2,1]+[0]*80)]
        chosen = compiler.summaries(rows, 100, now)
        self.assertEqual(len({x['day'] for x in chosen}), 7)
        self.assertLessEqual(sum(len(x['text'])+12 for x in chosen), 3600)
        self.assertEqual([x['day'] for x in chosen],sorted(x['day'] for x in chosen))
        rows[1].update(replaces=[1], core='')
        self.assertEqual(compiler.summaries(rows[:2], 2, now), [])
        self.assertEqual(compiler.summaries(rows[:2], 3, now), [])

    def test_api_batch_then_grow_and_prefix(self):
        self.seed(51)
        r = self.request()
        self.assertEqual((r['window']['history_pairs'],r['window']['history_start']), (40,12))
        self.assertTrue(r['window']['history_rolled'])
        self.assertEqual(r['window']['action'],'full')
        self.deliver(r)
        self.app = Engine(self.path, Recall({}))
        next_turn = self.request(preview=True)
        self.assertEqual(next_turn['window']['history_pairs'],41)
        self.assertFalse(next_turn['window']['history_rolled'])
        old = r['window']['breakpoints'][-1]
        self.assertEqual(old['block'], 'history')
        self.assertGreaterEqual(next_turn['window']['stable_prefix_tokens'], old['tokens'])
        self.assertEqual(next_turn['messages'][:old['index']+1],r['messages'][:old['index']+1])
        self.assertLessEqual(len(next_turn['window']['breakpoints']),4)
        for status in ('failed','unknown'):
            failed=self.request()
            self.assertEqual(failed['window'],next_turn['window'])
            self.app.commit('a',dict(status=status,receipt_id=failed['receipt_id']))
        self.assertEqual(self.request()['window'], next_turn['window'])

    def test_api_token_cap_single_pair_and_reset(self):
        pair = dict(question='问', answer='行'*900)
        cost = window.pair_tokens(pair['question'],pair['answer'])
        self.assertEqual(window.api_roll([pair]*4,50,cost*4), ([pair]*4,False))
        self.assertEqual(window.api_roll([pair]*5,50,cost*4), ([pair]*3,True))
        self.assertEqual(window.api_roll([pair]*2,50,cost), ([pair],True))
        self.assertEqual(window.api_roll([pair],50,cost-1), ([],True))
        self.seed(51)
        r = self.request()
        self.app.commit('a',dict(status='failed',receipt_id=r['receipt_id']))
        self.assertTrue(self.request(preview=True)['window']['history_rolled'])
        self.assertEqual(self.request(mode='off')['window']['history_pairs'],0)

    def test_contextual_lookup(self):
        self.app.edit_note('a',dict(title='保温杯',body='保温杯是蓝色的，是小林送的。'))
        self.app.edit_note('a',dict(title='相机',body='相机是白色的，是阿文送的。'))
        for text in ['上次那个相机呢？','不是相机，我说的是保温杯。','嗯','后来呢？']:
            self.deliver(self.request(text))
        r = self.request('它是什么颜色？',preview=True)
        self.assertEqual(r['retrieval']['resolution'],'followup')
        self.assertEqual(r['items'][0]['title'],'保温杯')
        self.assertFalse(any(item['title']=='相机' for item in r['items']))
        self.assertEqual(self.request('那支钢笔呢？',True)['retrieval']['resolution'],'direct')
        self.assertEqual(self.request('只聊本段，它是什么颜色？',True)['sources'],[])

    def test_correction_alias_and_new_topic(self):
        rows = [dict(question='蓝色相机又叫小蓝',answer='也许是雨伞')]
        self.assertEqual(references.resolve('小蓝在哪里？',rows),('小蓝在哪里？','蓝色相机','alias'))
        self.assertEqual(references.resolve('不是相机，是雨伞',rows),('雨伞','','correction'))
        rows.append(dict(question='换个话题'))
        self.assertEqual(references.resolve('它是什么颜色？',rows)[1],'')
        self.assertEqual(references.resolve('你是不是忘了保温杯是蓝色的？',rows)[2],'direct')

    def test_refuse_recall_before_any_provider(self):
        self.seed()
        self.app.selector=Recall({'MOBIUS_LUNA_URL':'https://memory.example/pick',
                                  'MOBIUS_EMBED_URL':'https://memory.example/vectors'},
                                 lambda *args:self.fail('unexpected outbound request'))
        for text in ('别调记忆','别回看，那张呢','不许搜记忆','不要调用记忆'):
            turn=self.request(text,vision=True)
            self.assertEqual(turn['window']['action'],'isolated')
            self.assertIsNone(self.deliver(turn)['seq'])

    def test_reference_sent_to_picker(self):
        seen=[]
        def pick(url,key,body):
            seen.append(json.loads(body['input']))
            return dict(answers=[dict(name=q['name'],type='choice',choice='skip' if i else 'none',
                         confidence=.9) for i,q in enumerate(body['questions'])])
        self.app.selector=Recall({'MOBIUS_LUNA_URL':'https://memory.example/pick'},pick)
        self.app.edit_note('a',dict(title='唱片',body='白色封面。'))
        self.deliver(self.request('你还记得相机吗？'))
        self.deliver(self.request('不是相机，是唱片'))
        self.assertEqual(seen[-1]['当前提问'],'唱片')
        self.assertFalse(seen[-1]['上文'])
        self.assertFalse(self.request('谁送的？')['sources'])
        self.assertEqual(seen[-1]['上文'],{'user':'唱片'})

    def test_followup_keeps_time_scope(self):
        year=self.time.year
        docs=[dict(id='n'+str(i),title='相机',kind='memory',body='相机，朋友送的',
                   stamp=str(year-i)+'-01-01',rev=1) for i in (0,1)]
        history=[dict(question='还记得去年买的相机吗？'),dict(question='嗯')]
        with self.app.db() as db:
            found,_=self.app.selector.select(db,'a','谁送的？',docs,history,'auto')
        self.assertEqual(found[0]['id'],'n1')

    @staticmethod
    def output():
        return dict(items=[], memories=[dict(title='窗台',body='薄荷在窗边，定期浇水。',source=1,
                 evidence=[dict(seq=1,speaker='user',quote='窗边\n种了'),
                           dict(seq=2,speaker='assistant',quote='每周浇水')])])

    def claim(self):
        task = self.app.batch('a', claim=True)
        return dict(job=task['job'], lease=task['lease'])

    def test_split_quotes_readback_and_withdrawal(self):
        self.seed()
        keys = self.claim()
        data = dict(keys, **self.output())
        self.app.summarize('a', data)
        self.assertTrue(self.app.summarize('a', data)['duplicate'])
        note = self.app.dashboard('a')['notes'][0]
        ticket = self.request()['receipt_id']
        opened = self.app.readback('a',dict(id=note['id'],receipt_id=ticket))
        self.assertEqual([(e['seq'],e['part'],e['quote']) for e in opened['evidence']],
                         [(1,1,'窗边'),(1,2,'种了'),(2,1,'每周浇水')])
        self.assertEqual([x['seq'] for x in opened['turns']],[1,2])
        self.assertNotIn('每周浇水',str(self.app.receipt('a',ticket)))
        self.app.withdraw('a',2)
        self.assertFalse(self.app.receipt('a',ticket)['opened'][0]['available'])
        with self.assertRaises(Problem):self.app.readback('a',dict(id=note['id'],receipt_id=ticket))
        note=self.app.dashboard('a')['notes'][0]
        with self.assertRaises(Problem):self.app.edit_note('a',dict(note,active=True))

    def test_quote_validation_is_atomic(self):
        self.seed()
        keys=self.claim()
        for change in [dict(seq=20),dict(quote='窗边种了'),dict(speaker='assistant'),dict(start=3)]:
            data=self.output()
            data['memories'][0]['evidence'][0].update(change)
            with self.assertRaises(Problem):self.app.summarize('a',dict(keys,**data))
            self.assertFalse(self.app.dashboard('a')['notes'])
        data=self.output()
        data['memories'][0]['evidence'].append(dict(seq=2,speaker='user',quote='水壶'))
        with self.assertRaises(Problem):self.app.summarize('a',dict(keys,**data))
        data['memories'][0]['evidence'][-1].update(start=2)
        self.assertEqual(self.app.summarize('a',dict(keys,**data))['status'],'done')

    def test_parts_must_match_and_legacy_batches(self):
        turn=self.request('第一条\n第二条')
        with self.assertRaises(Problem):self.deliver(turn,user_parts=['第一条','第三条'])
        self.assertFalse(self.app.dashboard('a')['turns'])
        self.deliver(turn,user_parts=['第一条','第二条'])
        self.seed(9)
        job=self.app.batch('a')
        self.app.summarize('a',dict(job=job['job'],items=[],memories=[dict(title='旧格式',body='普通卡片',source=1)]))
        self.assertNotIn('evidence', self.app.dashboard('a')['notes'][0])

    def test_current_memories_accept_only_current_evidence(self):
        self.seed()
        r=self.request('新盆栽')
        n=dict(title='绿植',body='新盆栽',evidence=[dict(seq=1,speaker='user',quote='窗边')])
        with self.assertRaises(Problem):self.deliver(r,memories=[n])
        n['evidence']=[dict(speaker='user',quote='新盆栽')]
        self.deliver(r,memories=[n])
        self.assertEqual(self.app.dashboard('a')['notes'][0]['evidence'][0]['seq'],11)

    def test_expiry_shared_queue_and_bounds(self):
        self.seed(20)
        first=self.claim()
        self.assertIsNone(self.app.batch('a',True)['job'])
        self.assertIsNone(self.app.batch('a')['job'])
        with self.assertRaises(Problem):batches.failure(self.app,'b',first)
        self.time+=timedelta(seconds=301)
        self.app=Engine(self.path,Recall({}),clock=lambda:self.time)
        self.assertIsNone(self.app.batch('a',True)['job'])
        self.time+=timedelta(seconds=30)
        second=self.claim()
        self.assertNotEqual(first['lease'],second['lease'])
        with self.assertRaises(Problem):self.app.summarize('a',dict(first,items=[]))
        failed=batches.failure(self.app,'a',second)
        self.assertEqual(failed['retry_at'],int(self.time.timestamp())+180)
        self.time+=timedelta(seconds=180)
        third=self.claim()
        self.assertEqual(batches.failure(self.app,'a',third)['status'],'failed')
        self.assertNotEqual(self.app.batch('a')['job'],first['job'])
        later=self.claim()
        batches.retry(self.app,'a',first)
        self.assertIsNone(self.app.batch('a',True)['job'])
        self.app.summarize('a',dict(later,items=[]))
        self.assertEqual(self.claim()['job'],first['job'])

    def test_worker_callback_failure_recovers_without_blocking_chat(self):
        self.seed()
        def bad(packet):
            self.assertNotIn('lease',packet)
            raise RuntimeError('do not log this')
        stop=threading.Event()
        self.assertEqual(worker.process(self.app,'a',bad,stop)['status'],'retry')
        self.assertNotIn('do not log this',str(self.app.dashboard('a')))
        self.time+=timedelta(seconds=30)
        turn=self.request()
        self.assertEqual(worker.process(self.app,'a',lambda _:self.output(),stop)['status'],'done')
        self.deliver(turn)
        self.assertEqual(self.request()['window']['history_pairs'],11)
        self.assertFalse(self.app.dashboard('a')['batches'])

    def test_withdraw_while_running(self):
        self.seed()
        def withdrawn(packet):
            self.app.withdraw('a',1)
            return self.output()
        self.assertIsNone(worker.process(self.app,'a',withdrawn,threading.Event()))
        self.assertFalse(self.app.dashboard('a')['notes'])
        self.assertIsNone(self.app.batch('a',True)['job'])
