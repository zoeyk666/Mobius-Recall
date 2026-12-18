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
