import tempfile, threading, unittest, json
from pathlib import Path
from mobius.engine import Engine
from mobius.recall import Recall
from mobius.httpd import Server
from examples.backend import Mobius, MobiusError, handle, summarize_one

class Integration(unittest.TestCase):
    def test_existing_backend(self):
        root=self.enterContext(tempfile.TemporaryDirectory())
        db=Engine(Path(root)/'sample.db',Recall({}))
        db.create_space('blue','蓝');db.create_space('red','红')
        with Server(('127.0.0.1',0),db,'test-owner',{'test-backend':'blue'}) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                origin='http://127.0.0.1:'+str(server.server_port)
                client=Mobius('test-backend','blue',origin)
                other=Mobius('test-backend','red',origin)
                with self.assertRaises(MobiusError) as blocked:other.call('batch')
                self.assertEqual(blocked.exception.status,403)
                with self.assertRaises(MobiusError):client.call('memories',title='越界',body='拒绝')
                seen=[]
                def reply(messages,action,readback):
                    seen.append((action,messages))
                    if len(seen)==2:
                        match=readback(find='风筝')['items'][0]
                        rows=readback(id=match['id'])['turns']
                        self.assertEqual(rows[0]['question'],'风筝在哪里？')
                    return '风筝放在阁楼。',{},[dict(title='风筝',body='风筝放在阁楼。')] if len(seen)==1 else []
                first=None
                for i in range(10):
                    agent=['codex','kiro','api'][i%3]
                    r=handle(client,'q'+str(i),agent,'风筝在哪里？',reply,lambda k,t:'delivered',
                        session_id='stable' if agent=='codex' else None,after_receipt_id=first)
                    if agent=='codex':first=r['receipt_id']
                    self.assertEqual(r['seq'],i+1)
                self.assertEqual(seen[3][0],'delta')
                with self.assertRaises(MobiusError) as conflict:client.call('recall',request_id='q0',agent_id='codex',query='风筝在哪里？')
                self.assertEqual(conflict.exception.status,409)
                result=summarize_one(client,lambda guide,turns,previous:{
                    'items':[dict(seq=10,detail='风筝留在阁楼。',brief='风筝位置',core='',replaces=[])]})
                self.assertEqual(result['status'],'done')
                self.assertEqual(db.dashboard('blue')['summaries'][0]['seq'],10)
                self.assertEqual(db.dashboard('red')['stats']['turns'],0)
            finally:server.shutdown()

    def test_batch_protocol_and_space_ownership(self):
        root=self.enterContext(tempfile.TemporaryDirectory())
        engine=Engine(Path(root)/'jobs.db',Recall({}))
        engine.create_space('a','A')
        engine.create_space('b','B')
        engine.import_history('a',dict(turns=[
            dict(id=str(i),user='灯塔',assistant='已记下') for i in range(10)]))
        with Server(('127.0.0.1',0),engine,'owner',{'first':'a','second':'b'}) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                url='http://127.0.0.1:'+str(server.server_port)
                first=Mobius('first','a',url)
                second=Mobius('second','b',url)
                task=first.call('batch/claim')
                keys=dict(job=task['job'],lease=task['lease'])
                self.assertIsNone(first.call('batch/claim')['job'])
                for action in ['batch/fail','summarize']:
                    with self.assertRaises(MobiusError):second.call(action,**keys)
                with self.assertRaises(MobiusError):first.call('summarize',job=keys['job'],items=[])
                with self.assertRaises(MobiusError) as denied:first.call('batch/retry',**keys)
                self.assertEqual(denied.exception.status,403)
                result=first.call('summarize',items=[],memories=[dict(source=1,title='海岸',body='灯塔',
                    evidence=[dict(seq=1,speaker='user',quote='灯塔')])],**keys)
                self.assertEqual(result['status'],'done')
                self.assertTrue(first.call('summarize',items=[],**keys)['duplicate'])
            finally:server.shutdown()

    def test_opt_in_summary_worker_http(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from time import monotonic, sleep
        from mobius import worker
        root=self.enterContext(tempfile.TemporaryDirectory())
        engine=Engine(Path(root)/'worker.db',Recall({}))
        for space in ('main','other'):
            engine.create_space(space,space)
            engine.import_history(space,dict(turns=[dict(id=str(i),user=space,assistant='答') for i in range(10)]))
        packets=[]
        class Adapter(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                packets.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"items":[]}')
        with HTTPServer(('127.0.0.1',0),Adapter) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            stop=worker.start(engine,'http://127.0.0.1:'+str(server.server_port)+'/summarize','')
            try:
                end=monotonic()+5
                while engine.dashboard('main')['stats']['jobs'] and monotonic()<end:sleep(.02)
                self.assertEqual(len(packets),1)
                self.assertEqual(set(packets[0]),{'turns','instructions','previous'})
                self.assertEqual({r['user'] for r in packets[0]['turns']},{'main'})
                self.assertEqual(engine.dashboard('main')['stats']['jobs'],0)
                self.assertEqual(engine.dashboard('other')['stats']['jobs'],1)
            finally:
                stop.set()
                server.shutdown()
