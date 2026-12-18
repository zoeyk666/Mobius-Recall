"""No remote model, browser, external media, or real notification channel."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from hashlib import sha256
import json,tempfile,threading,unittest
from pathlib import Path
from uuid import uuid4

from mobius.engine import Engine,Problem,ZONE
from mobius.httpd import Server
from mobius.recall import Recall
from mobius import pictures
from examples.backend import Mobius,MobiusError
from examples.extensions import heartbeat_once,review_images

RAW=b'fixture-original'
SHA=sha256(RAW).hexdigest()
IMAGE=dict(asset='blue_001',caption='青屿海边的白灯塔',sha256=SHA,agents=['api','kiro'])


class Modules(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.path=Path(folder)/'sample.db'
        self.when=datetime(2026,3,1,13,1,tzinfo=ZONE)
        self.restart()
        self.engine.create_space('blue','青屿')
        self.engine.create_space('green','山间')

    def restart(self):
        self.engine=Engine(self.path,Recall({}),clock=lambda:self.when)
        self.ext=self.engine.ext

    def info(self):
        return self.engine.dashboard('blue')['extensions']

    def configure(self,**flags):
        return self.ext.configure('blue',dict(enabled=flags,rev=self.info()['rev']))

    def ask(self,agent='api',query='上次青屿海边的白灯塔照片呢？',**extra):
        return self.engine.recall('blue',dict(request_id=uuid4().hex,agent_id=agent,query=query,**extra))

    def close(self,r,status='delivered',**extra):
        return self.engine.commit('blue',dict(receipt_id=r['receipt_id'],answer='在海边。',status=status,**extra))

    def claim(self,agent='codex'):
        return self.ext.claim('blue',{'agent_id':agent})['beat']

    def finish(self,b,action):
        return self.ext.beat_result('blue',dict(id=b['id'],agent_id=b['agent_id'],status=action))

    def picture(self):
        self.configure(images=True)
        self.close(self.ask(),images=[IMAGE],memories=[dict(title='白灯塔',body='青屿海边的白灯塔')])
        return self.ask('kiro',vision=True)

    def test_defaults_and_isolation(self):
        self.assertFalse(any(self.info()['enabled'].values()))
        self.assertIsNone(self.claim())
        self.close(self.ask(),images=[IMAGE])
        self.assertEqual(self.info()['image_count'],0)
        self.configure(images=True,drives=True,heartbeat=True)
        self.assertFalse(any(self.engine.dashboard('green')['extensions']['enabled'].values()))
        self.restart()
        self.assertTrue(all(self.info()['enabled'].values()))
        self.assertRaises(Problem,self.ext.configure,'blue',dict(enabled={'drives':False},rev=0))
        self.assertRaises(Problem,self.configure,images=1)

    def test_image_receipt_stages(self):
        r=self.picture()
        item,=r['images']
        self.assertNotIn(IMAGE['asset'],json.dumps(r))
        data=dict(receipt_id=r['receipt_id'],id=item['id'],variant='original')
        self.assertRaises(Problem,pictures.access,self.engine,'blue',data)
        data.update(variant='preview')
        self.assertRaises(Problem,pictures.access,self.engine,'green',data)
        self.assertEqual(pictures.access(self.engine,'blue',data)['asset'],IMAGE['asset'])
        self.assertEqual(self.engine.receipt('blue',r['receipt_id'])['image_reads'],[])
        self.assertRaises(Problem,pictures.access,self.engine,'blue',dict(**data,confirmed_sha256='0'*64))
        data.update(confirmed_sha256=SHA)
        pictures.access(self.engine,'blue',data)
        data.update(variant='original')
        for _ in range(2):pictures.access(self.engine,'blue',data)
        self.assertEqual(len(self.engine.receipt('blue',r['receipt_id'])['image_reads']),2)
        self.close(r)
        self.assertRaises(Problem,pictures.access,self.engine,'blue',data)

    def test_privacy_and_withdraw(self):
        r=self.picture()
        self.close(r)
        for a in [self.ask('codex',vision=True)]:
            self.assertFalse(a['images'])
            self.close(a)
        off=self.ask(query='只聊本段，照片',vision=True)
        self.assertNotIn('images',off)
        self.close(off,images=[IMAGE])
        self.assertEqual(self.info()['image_count'],1)
        self.assertFalse(self.ask(vision=False)['images'])
        self.engine.withdraw('blue',1)
        self.assertEqual(self.info()['image_count'],0)

    def test_live_revocation(self):
        r=self.picture()
        data=dict(receipt_id=r['receipt_id'],id=r['images'][0]['id'],variant='preview')
        pictures.replace(self.engine,'blue',{'seq':1,'images':[]})
        self.assertRaises(Problem,pictures.access,self.engine,'blue',data)
        pictures.replace(self.engine,'blue',{'seq':1,'images':[IMAGE]})
        self.assertRaises(Problem,pictures.access,self.engine,'blue',data)
        self.close(r)
        r=self.ask(vision=True)
        data.update(id=r['images'][0]['id'],receipt_id=r['receipt_id'])
        self.configure(images=False)
        self.configure(images=True)
        self.assertRaises(Problem,pictures.access,self.engine,'blue',data)

    def test_import_scope_and_atomic_rollback(self):
        self.configure(images=True)
        row=dict(id='import-1',user='青屿',assistant='白灯塔',images=[dict(IMAGE,asset='../bad')])
        self.assertRaises(Problem,self.engine.import_history,'blue',dict(turns=[row]))
        self.assertEqual(self.engine.dashboard('blue')['stats']['turns'],0)
        row.update(images=[IMAGE])
        self.engine.import_history('blue',dict(turns=[row]))
        self.assertEqual(self.ask('kiro',vision=True)['images'][0]['seq'],1)

    def test_clock_skip_and_resume(self):
        self.configure(heartbeat=True)
        self.when=self.when.replace(minute=58)
        self.close(self.ask())
        self.assertIn('14:00',self.info()['next_at'])
        self.when=self.when.replace(hour=14,minute=0)
        self.ext.maintain()
        self.assertIsNone(self.claim('api'))
        self.assertEqual(self.info()['recent'][0]['status'],'recent')
        self.assertIn('15:00',self.info()['next_at'])
        self.when+=timedelta(hours=1)
        self.assertIsNone(self.claim('codex'))
        beat=self.claim('api')
        self.assertIsNone(beat['state'])
        self.assertEqual(len(beat['recent']),1)
        self.finish(beat,'quiet')
        self.assertEqual(self.engine.dashboard('blue')['stats']['turns'],1)

    def test_boundary_and_busy(self):
        self.configure(heartbeat=True)
        self.when=self.when.replace(minute=55)
        self.close(self.ask())
        self.when+=timedelta(minutes=5)
        self.assertTrue(self.claim('api'))
        self.when+=timedelta(minutes=45)
        r=self.ask()
        self.when+=timedelta(minutes=15)
        self.assertIsNone(self.claim('api'))
        self.assertEqual(self.info()['recent'][0]['status'],'busy')
        self.close(r)

    def test_chat_interrupt_switch_and_disable(self):
        self.configure(heartbeat=True)
        self.when=self.when.replace(hour=14,minute=0)
        b=self.claim()
        self.close(self.ask())
        self.assertRaises(Problem,self.finish,b,'sending')
        self.when+=timedelta(hours=1)
        b=self.claim('api')
        self.ext.select_writer('blue',dict(agent_id='kiro'))
        self.assertRaises(Problem,self.finish,b,'sending')
        self.when+=timedelta(hours=1)
        b=self.claim('kiro')
        self.configure(heartbeat=False)
        self.assertRaises(Problem,self.finish,b,'sending')
        self.assertIsNone(self.info()['next_at'])

    def test_once_and_expiration(self):
        self.configure(heartbeat=True)
        self.when=self.when.replace(hour=14,minute=0)
        with ThreadPoolExecutor(max_workers=5) as workers:
            claimed=list(filter(None,workers.map(self.claim,['codex']*5)))
        self.assertEqual(len(claimed),1)
        b=claimed[0]
        self.finish(b,'sending')
        self.assertRaises(Problem,self.finish,b,'sending')
        self.finish(b,'delivered')
        self.assertTrue(self.finish(b,'delivered')['duplicate'])
        self.restart()
        self.assertIsNone(self.claim())
        self.when+=timedelta(hours=1)
        b=self.claim()
        self.when+=timedelta(minutes=6)
        self.ext.maintain()
        self.assertRaises(Problem,self.finish,b,'sending')
        self.when+=timedelta(hours=9)
        self.assertIsNone(self.claim())
        self.assertEqual(self.info()['recent'][0]['status'],'missed')

    def test_duty_and_combined_packet(self):
        self.configure(drives=True,heartbeat=True)
        plan=self.engine.edit_note('blue',dict(title='出发',body='去看海',kind='plan',due='2026-03-02'))
        self.assertEqual(self.info()['state']['values']['责任'],71)
        self.when+=timedelta(days=1)
        self.assertEqual(self.info()['state']['values']['责任'],84)
        beat=self.claim()
        self.assertEqual(beat['state']['values']['责任'],84)
        self.assertEqual(beat['plans'][0]['due'],'2026-03-02')
        self.engine.edit_note('blue',dict(**plan,title='完成',body='完成了',kind='plan',active=False))
        self.assertEqual(self.info()['state']['values']['责任'],10)
        self.assertRaises(Problem,self.finish,beat,'sending')

    def test_cross_agent_state_and_no_double_feedback(self):
        self.configure(drives=True)
        before=self.info()['state']
        turn=self.ask()
        self.assertIn('八维状态',json.dumps(turn['messages'],ensure_ascii=False))
        self.assertIn('八维状态',json.dumps(turn['responses_input'],ensure_ascii=False))
        data={'pulse':'curiosity','worked':True}
        self.close(turn,drive_feedback=data)
        after=self.info()['state']
        self.assertGreater(after['values']['好奇'],before['values']['好奇'])
        self.assertTrue(self.close(turn,drive_feedback=data)['duplicate'])
        self.close(self.ask('kiro'),status='failed',drive_feedback=data)
        self.assertEqual(self.info()['state'],after)
        self.assertIsNone(self.claim())
        self.when+=timedelta(hours=2)
        grown=self.info()['state']
        self.assertGreater(grown['values']['想念'],after['values']['想念'])
        self.assertLess(grown['values']['疲劳'],after['values']['疲劳'])
        self.configure(drives=False)
        self.when+=timedelta(hours=5)
        self.assertIsNone(self.info()['state'])
        self.configure(drives=True)
        self.assertEqual(self.info()['state'],grown)
        off=self.ask('codex',mode='off')
        self.assertNotIn('八维状态',json.dumps(off['messages'],ensure_ascii=False))
        self.close(off,drive_feedback=data)
        self.assertEqual(self.info()['state'],grown)

    def test_host_adapters(self):
        with Server(('127.0.0.1',0),self.engine,'owner',{'backend':'blue'}) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                url='http://127.0.0.1:'+str(server.server_port)
                client=Mobius('backend','blue',url)
                with self.assertRaises(MobiusError) as blocked:
                    client.call('extensions',enabled={'images':True},rev=0)
                self.assertEqual(blocked.exception.status,403)
                turn=self.picture()
                check=lambda fetch:review_images(client,turn,fetch,
                    lambda views:views[0]['id'],lambda view:view['image'],lambda data:b'small')
                self.assertIsNone(check(lambda *args:None))
                self.assertIsNone(check(lambda *args:b'changed'))
                self.assertEqual(check(lambda *args:RAW),RAW)
                self.close(turn)
                self.configure(heartbeat=True)
                self.when=self.when.replace(hour=14,minute=0)
                sent=[]
                def post(k,text):
                    sent.append(k)
                    return 'delivered'
                for _ in range(2):heartbeat_once(client,'kiro',lambda _: 'sample',post)
                self.assertEqual(len(sent),1)
            finally:server.shutdown()
