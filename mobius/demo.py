"""Optional fictional data. There is no network activity while seeding."""
from datetime import datetime,timedelta
from .engine import ZONE
from .recall import Recall

PAIRS=[
 ('我最喜欢哪种相机？','可以放进口袋的半格胶片机。'),
 ('周日早上有空吗？','有，去海边之前可以先去早市吃米粉。'),
 ('我喜欢淡一点的茶。','那就泡一壶茉莉花茶，少放一点茶叶。'),
 ('我把新买的植物放在了书架上。','那盆薄荷正好挨着你的画册。'),
 ('打算给新相册取个名字。','不如叫《沿途的光》。'),
 ('那件蓝衬衫磨破了。','用上次买的棉线缝一颗小星星吧。'),
 ('我想下次用黑白胶卷试试。','还有一卷留在抽屉里。'),
 ('那家旧书店叫什么来着？','纸灯书店，在旧街转角。'),
 ('这本书看了一半。','上一次看到第七章。'),
 ('晚上去散个步吧。','河边新修的步道已经开放。'),
 ('我想周六去看海。','那就去青屿湾的白灯塔，傍晚五点在堤岸等日落。'),
 ('给我留一个看海的拍照点。','白灯塔北面的礁石滩，退潮后可以拍倒影。'),
 ('明天别忘记带相机。','记下了，小相机和胶卷一起放在帆布包里。'),
 ('记住，我喜欢有风的小镇。','好，我们下次去找一座靠山的小镇。'),
 ('明天傍晚去哪里看海？','我们约在青屿湾的白灯塔。'),
]

def seed(engine,space='demo'):
    if not engine.create_space(space,'青屿日常')['created']:return
    assert not (engine.selector.embed_url or engine.selector.luna_url)
    ts=datetime.now(ZONE)
    entries=[]
    for i,(q,a) in enumerate(PAIRS[:12]):
        entries.append(dict(id=f'archive-{i}',user=q,assistant=a,agent_id=['codex','kiro','api'][i%3],
            stamp=(ts-timedelta(days=6-i//2,hours=1)).isoformat()))
    engine.import_history(space,{'turns':entries})
    for i,title in enumerate(['口袋里的相机','周日的早市','泡茶习惯','书架上的薄荷','相册的名字','蓝衬衫','黑白胶卷','纸灯书店','阅读进度','河边散步','周六看海的约定','灯塔北面的机位']):
        engine.edit_note(space,dict(title=title,body=PAIRS[i][1],source=i+1,
             kind='object' if i in (0,3,5,6) else 'memory'))
    for title,body,kind in [
        ('老街的花店','回家路上有一家卖洋桔梗的花店。','memory'),
        ('六月的风','第一次在小镇里迷了路，很意外地遇见了一场露天放映。','feel'),
        ('安静的时候','忙的时候，晚一点回复也可以。','rule'),
        ('出发前收拾相机','带上一卷黑白胶卷和备用电池。','plan'),
        ('六月的来信','老朋友寄来一张山间小路的明信片。','person'),
        ('窗边的唱片机','搬家之后，把唱片放在了窗边。','object'),
        ('野餐','在公园的草地上吃了第一次自己做的三明治。','memory'),
        ('回程的车票','周日返程前再确认开车时间。','plan')]:
        engine.edit_note(space,dict(title=title,body=body,kind=kind))
    for i,(q,a) in enumerate(PAIRS[12:]):
        actor=['codex','kiro','api'][i]
        r=engine.recall(space,dict(agent_id=actor,query=q,request_id=f'example-{i}'))
        if i==2 and r['sources']:
            engine.readback(space,dict(receipt_id=r['receipt_id'],id=r['sources'][0]['id']))
        engine.commit(space,dict(receipt_id=r['receipt_id'],answer=a,status='delivered',
            usage={'input_tokens':[4261,3240,6409][i],'cached_tokens':[3072,2048,5120][i],'output_tokens':86+i}))
        with engine.db(True) as db:
            when=(ts-timedelta(minutes=[53,19,3][i])).isoformat()
            db.execute('UPDATE receipts SET stamp=? WHERE id=?',(when,r['receipt_id']))
            db.execute('UPDATE turns SET stamp=? WHERE receipt=?',(when,r['receipt_id']))
