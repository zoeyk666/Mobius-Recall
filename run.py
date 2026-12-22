"""Möbius recall service. No network dependencies in local mode."""
from pathlib import Path
import argparse,json,os,secrets
from mobius.engine import Engine,identifier
from mobius.recall import Recall
from mobius.httpd import Server
from mobius.demo import seed

def secret(folder,name):
    path=folder/name
    if not path.exists():
        with path.open('x',encoding='ascii') as f:f.write(secrets.token_urlsafe(32)+'\n')
    path.chmod(0o600)
    return path.read_text(encoding='ascii').strip()

def main():
    config=argparse.ArgumentParser()
    config.add_argument('--port',type=int,default=8765)
    config.add_argument('--demo',action='store_true',help='use separate sample data and disable outbound retrieval')
    config.add_argument('--data',type=Path,default=Path.home()/'.mobius-recall')
    opts=config.parse_args()
    os.umask(0o077)
    directory=opts.data/('demo' if opts.demo else 'local')
    directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    directory.chmod(0o700)
    engine=Engine(directory/'recall.sqlite3',Recall({}) if opts.demo else Recall())
    if opts.demo:seed(engine)
    else:engine.create_space('main','我的记忆空间')
    admin=secret(directory,'admin.key')
    backend=secret(directory,'backend.key')
    clients={backend:'demo' if opts.demo else 'main'}
    if not opts.demo:
        for space,key in json.loads(os.environ.get('MOBIUS_SPACE_KEYS','{}')).items():
            if not isinstance(key,str) or len(key)<24 or not key.isascii() or key in clients or key==admin:
                raise SystemExit('需要独立的空间令牌，至少 24 个 ASCII 字符')
            clients[key]=identifier(space)
            engine.create_space(space,space)
    with Server(('127.0.0.1',opts.port),engine,admin,clients,opts.demo) as server:
        print('控制台  http://127.0.0.1:'+str(server.server_port),flush=True)
        print('令牌目录 ',directory,'  admin.key 用于管理，backend.key 用于现有后端。',flush=True)
        if opts.demo:print('演示模式，自动登录。请勿填写真实资料。',flush=True)
        stop=None
        if not opts.demo and os.environ.get('MOBIUS_SUMMARY_URL'):
            from mobius import worker
            stop=worker.start(engine,os.environ['MOBIUS_SUMMARY_URL'],os.environ.get('MOBIUS_SUMMARY_KEY',''))
        try:server.serve_forever()
        except KeyboardInterrupt:pass
        finally:
            if stop:stop.set()

if __name__=='__main__':main()
