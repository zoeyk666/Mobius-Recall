"""Local JSON adapter. Model credentials and CLI processes stay in the caller's backend."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
from pathlib import Path
import hmac, json, sqlite3, secrets, time
from . import pictures, batches
from .engine import Problem, identifier, require

ROOT=Path(__file__).resolve().parents[1]/'web'
FILES={'/':('index.html','text/html; charset=utf-8'),
       '/app.js':('app.js','text/javascript; charset=utf-8'),
       '/app.css':('app.css','text/css; charset=utf-8'),
       '/assets/desk.woff':('assets/desk.woff','font/woff'),
       '/assets/loop.svg':('assets/loop.svg','image/svg+xml'),
       '/assets/FONT-LICENSE.txt':('assets/FONT-LICENSE.txt','text/plain; charset=utf-8')}

class Server(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,address,engine,admin,clients,demo=False,allow=None):
        self.engine=engine
        self.admin=admin
        self.clients=clients
        self.demo=demo
        self.allowed_peers=allow
        self.preview=secrets.token_urlsafe(24) if demo else ''
        super().__init__(address,Handler)
    def service_actions(self):
        if time.monotonic()<getattr(self,'next_check',0):return
        self.next_check=time.monotonic()+5
        try:self.engine.ext.maintain()
        except sqlite3.Error:pass  # claim() also runs the same transactional clock

    def verify_request(self,request,client_address):
        return not self.allowed_peers or client_address[0] in self.allowed_peers

class Handler(BaseHTTPRequestHandler):
    server_version='Mobius'
    sys_version=''
    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_message(self,*args):pass

    def send(self,code,result,mime='application/json; charset=utf-8'):
        body=result if isinstance(result,bytes) else json.dumps(result,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Security-Policy',"default-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'")
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        if self.command!='HEAD':self.wfile.write(body)

    def authorize(self):
        raw=self.headers.get('Authorization','')
        token=raw.removeprefix('Bearer ') if raw.startswith('Bearer ') else ''
        require(bool(token) and token.isascii(),'需要访问令牌',401)
        if hmac.compare_digest(token,self.server.admin):return 'admin',None
        if self.server.demo and hmac.compare_digest(token,self.server.preview):return 'admin',None
        for key,space in self.server.clients.items():
            if hmac.compare_digest(key,token):return 'backend',space
        raise Problem(401,'令牌无效')

    def dispatch(self):
        url=urlsplit(self.path);path=url.path
        require(not url.netloc and not url.scheme,'仅允许本站路径',400)
        read=self.command in ('GET','HEAD')
        if read and path in FILES:
            file,mime=FILES[path]
            data=(ROOT/file).read_bytes()
            if file=='index.html' and self.server.demo:
                data=data.replace(b'content="demo-session"',('content="'+self.server.preview+'"').encode())
            return self.send(200,data,mime)
        scope,allowed=self.authorize()
        data={}
        if not read:
            require(self.headers.get_content_type()=='application/json' and not self.headers.get('Transfer-Encoding'),'仅接受 JSON',415)
            size=int(self.headers.get('Content-Length',0))
            require(0<size<=8*1024*1024,'请求体长度无效',413)
            data=json.loads(self.rfile.read(size))
            require(isinstance(data,dict))
        query=parse_qs(url.query)
        engine=self.server.engine
        if path=='/v1/spaces':
            require(scope=='admin','管理权限不足',403)
            if read:return self.send(200,dict(spaces=engine.index(),demo=self.server.demo))
            return self.send(201,engine.create_space(data.get('id'),data.get('name')))
        space=identifier(query.get('space',['main'])[0] if read else data.get('space','main'))
        require(allowed is None or allowed==space,'无权访问该空间',403)
        if read:
            if path.startswith('/v1/receipts/'):return self.send(200,engine.receipt(space,path.split('/')[-1]))
            if path=='/v1/batch':return self.send(200,engine.batch(space))
            if path.startswith('/v1/turns/'):
                require(scope=='admin','请通过本轮回看接口读取原文',403)
                return self.send(200,engine.source(space,int(path.split('/')[-1])))
            if path=='/v1/dashboard':
                require(scope=='admin','管理权限不足',403)
                return self.send(200,engine.dashboard(space))
        else:
            routes={'/v1/recall':engine.recall,'/v1/readback':engine.readback,
                    '/v1/images/access':lambda s,r:pictures.access(engine,s,r),
                    '/v1/images/link':lambda s,r:pictures.replace(engine,s,r),
                    '/v1/writer':engine.ext.select_writer,
                    '/v1/heartbeat/claim':engine.ext.claim,
                    '/v1/heartbeat/result':engine.ext.beat_result,
                    '/v1/batch/claim':lambda s,r:engine.batch(s,claim=True),
                    '/v1/batch/fail':lambda s,r:batches.failure(engine,s,r),
                    '/v1/commit':engine.commit,'/v1/summarize':engine.summarize,
                    '/v1/preview':lambda s,r:engine.recall(s,r,preview=True)}
            if path in routes:return self.send(200,routes[path](space,data))
            require(scope=='admin','管理权限不足',403)
            if path=='/v1/batch/retry':return self.send(200,batches.retry(engine,space,data))
            if path=='/v1/extensions':return self.send(200,engine.ext.configure(space,data))
            if path=='/v1/agents':return self.send(200,engine.edit_agent(space,data))
            if path=='/v1/memories':return self.send(200,engine.edit_note(space,data))
            if path=='/v1/import':return self.send(200,engine.import_history(space,data))
            if path=='/v1/withdraw':return self.send(200,engine.withdraw(space,data.get('seq')))
        raise Problem(404,'找不到入口')

    def handle_request(self):
        try:self.dispatch()
        except Problem as e:self.send(e.status,dict(error=str(e),**e.meta))
        except (TypeError,ValueError,UnicodeError,OverflowError,RecursionError,KeyError):
            self.send(400,dict(error='输入格式或内容无效'))
        except (BrokenPipeError,ConnectionResetError,TimeoutError):pass
        except sqlite3.Error:self.send(503,dict(error='存储暂时不可用，请核对回执'))
        except Exception:self.send(500,dict(error='处理未完成，请先核对回执'))
    do_GET=do_POST=do_HEAD=handle_request
