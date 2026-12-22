"""Drop-in backend hooks. No SDK, model key or frontend code is required."""
from pathlib import Path
import os,json,http.client
from urllib.parse import urlsplit

class MobiusError(Exception):
    def __init__(self,status,info):
        super().__init__(info.get('error','Möbius request failed'))
        self.status,self.info=status,info

class Mobius:
    def __init__(self,key,space='main',url='http://127.0.0.1:8765'):
        self.key,self.space,self.url=key,space,urlsplit(url)
        if self.url.scheme!='https' and not (self.url.scheme=='http' and self.url.hostname in ('localhost','127.0.0.1','::1')):
            raise ValueError('Use HTTPS or a loopback address')

    def call(self,name,**fields):
        conn=(http.client.HTTPSConnection if self.url.scheme=='https' else http.client.HTTPConnection)(
            self.url.hostname,self.url.port,timeout=45)
        try:
            read=name=='batch' or name.startswith('receipts/')
            path='/v1/'+name+('?space='+self.space if read else '')
            body=None if read else json.dumps(dict(fields,space=self.space),ensure_ascii=False).encode()
            conn.request('GET' if read else 'POST',path,body,{
                'Content-Type':'application/json','Authorization':'Bearer '+self.key})
            reply=conn.getresponse()
            result=json.loads(reply.read())
            if reply.status>=400:raise MobiusError(reply.status,result)
            return result
        finally:conn.close()

def handle(memory,request_id,agent_id,query,generate,deliver,session_id=None,after_receipt_id=None,*,images=None,drive_feedback=None,review=None,openai=None):
    """Call with the existing backend's own generate() and deliver() callbacks.

    generate(messages, action, open_source) returns answer, usage, records.
    With openai={...}, generate receives the Responses body instead of messages.
    Isolated turns pass None. Handle them locally or decline generation.
    deliver(request_id, answer) returns delivered, failed or unknown.
    The caller must retain the completed commit payload for transport retries.
    """
    turn=memory.call('recall',request_id=request_id,agent_id=agent_id,query=query,
                     session_id=session_id,after_receipt_id=after_receipt_id,vision=review is not None,
                     **({'openai':openai} if openai is not None else {}))
    token=turn['receipt_id']
    def open_source(**request):
        return memory.call('readback',receipt_id=token,**request)
    try:
        payload=turn['openai_request'] if openai is not None else turn['messages']
        args=(payload,turn['window']['action'],open_source)
        answer,usage,records=generate(*args,review(turn)) if review else generate(*args)
    except Exception:
        memory.call('commit',receipt_id=token,status='failed')
        raise
    try:state=deliver(request_id,answer)
    except Exception:
        memory.call('commit',receipt_id=token,status='unknown',usage=usage)
        raise
    payload=dict(receipt_id=token,status=state,usage=usage)
    if state=='delivered':payload.update(answer=answer,memories=records)
    if state=='delivered' and images:payload['images']=images
    if state=='delivered' and drive_feedback:payload['drive_feedback']=drive_feedback
    return memory.call('commit',**payload)

def summarize_one(memory,summarizer):
    """Use the caller's own summary agent. The callback returns items and optional memories."""
    batch=memory.call('batch')
    if batch.get('job'):
        output=summarizer(batch['instructions'],batch['turns'],batch['previous'])
        return memory.call('summarize',job=batch['job'],items=output['items'],memories=output.get('memories',[]))

if __name__=='__main__':
    # An isolated example with a stub generator. Only the demo database is addressed.
    from uuid import uuid4
    client=Mobius((Path.home()/'.mobius-recall/demo/backend.key').read_text().strip(),space='demo')
    def sample(messages,action,open_source):
        return '去白灯塔看日落。',{},[]
    result=handle(client,uuid4().hex,'api','我们上次约定去哪里看海？',sample,lambda key,text:'delivered')
    print('receipt',result['receipt_id'],result['status'])
