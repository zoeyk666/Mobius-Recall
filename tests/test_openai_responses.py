"""Exercise public Responses request construction with synthetic turns and no API key."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import json
import unittest
from uuid import uuid4

from examples.backend import Mobius, handle
from examples.extensions import heartbeat_once
from examples.openai_cache import generate_with
from mobius.engine import Engine, Problem, ZONE
from mobius.httpd import Server
from mobius.recall import Recall
from mobius.openai_responses import DYNAMIC

OPTIONS = {'model': 'gpt-5.6-sol'}


def text(item):
    content = item['content']
    return content if isinstance(content, str) else content[0]['text']


def marks(body):
    result = []
    for i, item in enumerate(body['input']):
        if item['role'] == 'assistant':
            assert isinstance(item['content'], str)
            continue
        for block in item['content']:
            if 'prompt_cache_breakpoint' in block:
                result.append((i, block['prompt_cache_breakpoint']['ttl']))
    return result


def prefix(body, end):
    return [(m['role'], text(m)) for m in body['input'][:end+1]]


class Responses(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.path = Path(temp)/'test.sqlite3'
        self.now = datetime(2026, 1, 1, 12, 5, tzinfo=ZONE)
        self.restart()
        self.app.create_space('blue','海湾')
        self.app.create_space('green','树林')

    def restart(self):
        self.app = Engine(self.path, Recall({}), clock=lambda:self.now)

    def ask(self, q='你好', opts=OPTIONS, agent='api', space='blue', preview=False, **kwargs):
        args = dict(request_id=uuid4().hex, agent_id=agent, query=q, **kwargs)
        if opts is not None:
            args['openai'] = opts
        return self.app.recall(space,args,preview=preview)

    def deliver(self, turn, status='delivered', **kwargs):
        return self.app.commit(turn['space'],dict(receipt_id=turn['receipt_id'],status=status,answer='答复',**kwargs))

    def pin(self, n=1):
        return self.app.edit_note('blue',dict(kind='rule',title='规则',body='条目'+str(n)))

    def test_dual_questions_dynamic_suffix_and_repeated_text(self):
        self.pin()
        self.app.edit_note('blue',dict(title='灯塔',body='海湾北面的灯塔。'))
        prev = None
        for i in range(5):
            t = self.ask('灯塔在哪里？', mode='force')
            body = t['openai_request']
            self.assertFalse(body['store'])
            self.assertEqual(body['prompt_cache_options'],dict(mode='explicit',ttl='30m'))
            self.assertEqual([v for k,v in marks(body)],['12h','12h']+['30m']*(2 if i else 1))
            self.assertEqual(t['messages'][-1]['content'],'灯塔在哪里？')
            self.assertTrue(text(body['input'][-1]).startswith(DYNAMIC))
            self.assertIn('海湾北面',text(body['input'][-1]))
            self.assertNotIn('prompt_cache_breakpoint',body['input'][-1]['content'][0])
            layout=t['window']['openai']
            self.assertEqual([(m['index'],m['ttl']) for m in layout['breakpoints']],marks(body))
            self.assertEqual(sum(text(m)=='灯塔在哪里？' for m in body['input']),i+1)
            if prev:
                at=marks(body)[-2][0]
                self.assertEqual(at,marks(prev)[-1][0])
                self.assertEqual(prefix(body,at),prefix(prev,at))
                self.assertEqual(layout['stable_prefix_tokens'],layout['breakpoints'][-2]['tokens'])
            self.deliver(t)
            with self.app.db() as db:
                row=db.execute('SELECT report,staged FROM receipts WHERE id=?',(t['receipt_id'],)).fetchone()
                self.assertIsNone(row['staged'])
                self.assertNotIn('海湾北面',row['report'])
                self.assertNotIn('openai_request',row['report'])
            prev=body

    def test_restart_and_interleaved_cli_use_the_true_previous_api_question(self):
        self.deliver(self.ask('第一次'))
        self.deliver(self.ask('从其他端补进来的话',opts=None,agent='codex'))
        self.restart()
        turn=self.ask('第二次')
        body=turn['openai_request']
        self.assertEqual([text(body['input'][i]) for i,ttl in marks(body) if ttl=='30m'],['第一次','第二次'])
        self.assertIn('从其他端补进来的话',str(body))
        self.assertNotIn(turn['receipt_id'],str(body))

    def test_rolling_budget_and_changes_invalidate_obsolete_marks(self):
        self.app.import_history('blue',dict(turns=[dict(id=str(i),user='旧问'+str(i),assistant='答') for i in range(50)]))
        first=self.ask('第一问')
        self.deliver(first)
        rotated=self.ask('第二问')
        self.assertEqual(rotated['window']['history_pairs'],40)
        self.assertEqual([ttl for _,ttl in marks(rotated['openai_request'])],['12h','30m'])
        self.deliver(rotated)
        self.assertEqual(len(marks(self.ask('继续',preview=True)['openai_request'])),3)
        self.pin()
        self.assertEqual(len(marks(self.ask('继续',preview=True)['openai_request'])),3)
        self.app.withdraw('blue',52)
        t=self.ask('继续')
        self.assertNotIn('第二问',str(t['openai_request']))
        self.assertEqual([m['block'] for m in t['window']['openai']['breakpoints']],['persona','pins','question'])

    def test_no_promotion_on_failure_model_switch_preview_or_isolation(self):
        self.deliver(self.ask('已送达'))
        for status in ('failed','unknown'):
            t=self.ask('丢弃')
            self.deliver(t,status)
        self.ask('仅预览',preview=True)
        other=self.ask('切换',opts=dict(model='gpt-6.2-sol'),preview=True)
        self.assertEqual(other['window']['openai']['stable_prefix_tokens'],0)
        isolated=self.ask('别回看')
        self.assertIsNone(isolated['openai_request'])
        self.assertNotIn('prompt_cache',str(isolated))
        self.deliver(isolated)
        t=self.ask('再来')
        self.assertNotIn('丢弃',str(t['openai_request']))
        self.assertEqual([m['block'] for m in t['window']['openai']['breakpoints']],['persona','previous_question','question'])

    def test_implicit_and_no_adapter(self):
        for model in ['gpt-5.5','gpt-4.1','my-deployment','gpt-6-luna']:
            body=self.ask(opts=dict(model=model),preview=True)['openai_request']
            self.assertNotIn('prompt_cache',str(body))
        self.assertNotIn('prompt_cache',str(self.ask(opts=dict(OPTIONS,cache='implicit'),preview=True)['openai_request']))
        self.assertNotIn('openai_request',self.ask(opts=None,preview=True))
        for opts in [dict(OPTIONS,key='do-not-forward'),{},dict(model='bad model'),dict(OPTIONS,cache='wrong'),
                     dict(model='gpt-5.5',cache='explicit')]:
            with self.assertRaises(Problem):self.ask(opts=opts)
        with self.assertRaises(Problem):self.ask(agent='kiro')
        self.assertFalse(self.app.dashboard('blue')['receipts'])
        body=self.ask(opts=dict(model='my-deployment',cache='explicit',max_output_tokens=512))['openai_request']
        self.assertEqual(body['max_output_tokens'],512)
        self.assertEqual(marks(body),[(0,'12h'),(1,'30m')])

    def test_heartbeat_shares_order_and_roles_with_many_pins(self):
        for i in range(18):self.pin(i)
        self.app.ext.configure('blue',dict(rev=0,enabled=dict(heartbeat=True),agent_id='api'))
        turn=self.ask()
        self.deliver(turn)
        self.now+=timedelta(minutes=55)
        beat=self.app.ext.claim('blue',dict(agent_id='api',openai=OPTIONS))['beat']
        a,b=turn['openai_request'],beat['openai_request']
        self.assertEqual(a['input'][:2],b['input'][:2])
        self.assertEqual(a['prompt_cache_key'],b['prompt_cache_key'])
        self.assertEqual(len(json.loads(text(b['input'][1]))['钉住准则']),18)
        self.assertEqual(marks(b),[(0,'12h'),(1,'12h')])
        self.assertNotIn(beat['id'],str(b))
        self.assertIn('后台心跳',text(b['input'][2]))
        self.assertIsNone(self.app.ext.claim('blue',dict(agent_id='api',openai=OPTIONS))['beat'])
        self.assertNotEqual(a['prompt_cache_key'],self.ask(space='green')['openai_request']['prompt_cache_key'])

    def test_python_host_roundtrip_and_quiet_beat(self):
        self.app.ext.configure('blue',dict(rev=0,enabled=dict(heartbeat=True),agent_id='api'))
        requests=[]
        def create(**body):
            requests.append(body)
            usage=dict(input_tokens=1500,output_tokens=5,input_tokens_details=dict(
                cached_tokens=1200,cache_write_tokens=100,
                cache_write_tokens_details=dict(ttl_30m_tokens=100,ttl_12h_tokens=0)))
            return SimpleNamespace(status='completed',output_text='来自样例',
                                   usage=SimpleNamespace(model_dump=lambda **kw:usage))
        generate=generate_with(SimpleNamespace(responses=SimpleNamespace(create=create)))
        with self.assertRaises(ValueError):generate(None,'isolated',None)
        self.assertFalse(requests)
        with Server(('127.0.0.1',0),self.app,'admin',{'backend':'blue'}) as server:
            Thread(target=server.serve_forever,daemon=True).start()
            try:
                memory=Mobius('backend','blue','http://127.0.0.1:'+str(server.server_port))
                for i in range(2):
                    result=handle(memory,'test'+str(i),'api','提问'+str(i),generate,lambda *_:'delivered',openai=OPTIONS)
                receipt=memory.call('receipts/'+result['receipt_id'])
                self.assertEqual(receipt['usage_main']['ttl_12h_tokens'],0)
                self.assertEqual(receipt['usage_main']['cached_tokens'],1200)
                self.assertEqual(len(marks(requests[-1])),3)
                self.now+=timedelta(minutes=55)
                def quiet(beat):
                    self.assertEqual(beat['openai_request']['input'][0],requests[-1]['input'][0])
                    return None
                answer=heartbeat_once(memory,'api',quiet,lambda *_:self.fail('unexpected send'),openai=OPTIONS)
                self.assertEqual(answer['status'],'quiet')
            finally:server.shutdown()
