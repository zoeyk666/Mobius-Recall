"""Rank relevant memories by the time the question concerns. No destructive decay."""
from datetime import date,datetime,timezone,timedelta
from functools import lru_cache
import re
CN=timezone(timedelta(hours=8))
HISTORY=re.compile('最初|头一回|首次|当初|最早|第一次|当年|那天|当时|原来|当时|那年|曾经|原话|哪天|哪一年|什么时候|前因后果|原本|从前')
PRESENT=re.compile('最近|上次|现在|目前|如今|眼下|这几天|这阵子|近来|最新|现状|后来呢|最后一次|最后决定|这段时间|还在|还戴|還在|還戴|现在用|还用|改成|有没有变')
MONTH=re.compile(r'(?:\d{1,2}|[一二三四五六七八九十]{1,2})月')
@lru_cache(maxsize=2000)
def day(s):
    try:return date.fromisoformat(s[:10])
    except (TypeError,ValueError):return None

class Intent:
    def __init__(self,q,now=None):
        self.now=now or datetime.now(CN).date()
        self.start=self.end=None
        self.current=False
        self.recent=False
        self.historical=bool(HISTORY.search(q))
        y=re.search(r'(?<!\d)(20\d\d)(?:年|[-./]\d)',q)
        self.year=int(y[1]) if y else self.now.year-1 if '去年' in q else None
        explicit=MONTH.search(q) or re.search(r'(?<!\d)\d{1,2}[-./]\d{1,2}(?!\d)',q)
        if not explicit:
            if '上个月' in q or '上月' in q:
                self.end=self.now.replace(day=1)-timedelta(days=1)
                self.start=self.end.replace(day=1)
            elif '这个月' in q or '本月' in q:
                self.start,self.end=self.now.replace(day=1),self.now
            elif '上周' in q or '上星期' in q:
                self.end=self.now-timedelta(days=self.now.weekday()+1)
                self.start=self.end-timedelta(days=6)
            elif '这周' in q or '本周' in q:
                self.start,self.end=self.now-timedelta(days=self.now.weekday()),self.now
            else:
                for text,n in [('前天',2),('昨天',1),('昨日',1),('今天',0),('今日',0)]:
                    if text in q:
                        self.start=self.end=self.now-timedelta(days=n)
                        break
        if not (explicit or self.year or self.start):
            self.current=bool(PRESENT.search(q)) and not re.search('最初|当初|第一次|最早|首次|当年|原话',q)
            self.recent=self.current or not self.historical
        self.feeling=bool(re.search('感受|心情|当时怎么想|当时什么感觉|feel|想起.*感觉',q,re.I))

    def score(self,stamp,importance=False,feeling=False):
        d=day(stamp)
        hint=(.016 if importance else 0)+((.055 if self.feeling else .009) if feeling else 0)
        if d is None:return hint
        if self.year and d.year!=self.year:return hint-.27
        if self.start:return hint+(.20 if self.start<=d<=self.end else -.15)
        if not self.recent:return hint
        age=(self.now-d).days
        if age<0:return hint
        return hint+(.16 if self.current else .024)*2**(-age/(18 if self.current else 45))
