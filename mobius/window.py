"""Sliding by complete user/assistant pairs. Budgets are decimal tokens."""
import json,os
from collections import deque
from functools import lru_cache
@lru_cache(maxsize=1)
def codec():
    if os.getenv('MOBIUS_TOKENIZER')=='o200k_base':
        import tiktoken
        return tiktoken.get_encoding('o200k_base')
    return None

def count(text):
    c=codec()
    if c is not None:return len(c.encode_ordinary(text))
    return sum(1 for ch in text if ord(ch)>127)+(sum(ord(ch)<=127 for ch in text)+2)//3

def pair_tokens(question,answer):
    wire=json.dumps([dict(role='user',content=question),dict(role='assistant',content=answer)],
                    ensure_ascii=False,separators=(',',':'))
    return count(wire[1:-1]+',')

API_HISTORY_TOKENS = 32_768

def api_history(rows,pairs,limit=API_HISTORY_TOKENS):
    total=0
    keep=0
    for r in reversed(rows[-pairs:]):
        cost=pair_tokens(r['question'],r['answer'])
        if total+cost>limit:break
        keep+=1
        total+=cost
    return (rows[-keep:] if keep else []),total

def slide(rows,high,low,question,cut=None):
    """The cursor names the last *removed* exchange, never a mutable array offset."""
    if cut:
        key,stamp=cut
        match=next((i for i,r in enumerate(rows) if r.get('pair_id')==key),None)
        if match is not None:
            rows=rows[match+1:]
        else:
            # A hidden/deleted record or a shorter archive read may no longer contain the cursor.
            rows=[r for r in rows if r.get('stamp','')>stamp]
    # Replaying a history without a stored cursor (first launch, restored
    # backup) must give the same result as processing those turns one by one.
    costs=deque()
    used=0
    current=count(question)
    for i,pair in enumerate(rows):
        price=pair_tokens(pair['question'],pair['answer'])
        costs.append(price)
        used+=price
        extra=current if i==len(rows)-1 else 0
        if used+extra>=high:
            while costs and used+extra>low:
                used-=costs.popleft()
            removed=rows[i-len(costs)]
            if 'pair_id' in removed:cut=(removed['pair_id'],removed['stamp'])
    return (rows[-len(costs):] if costs else []),cut,used

def dialogue(rows):
    return [dict(role=role,content=row[key]) for row in rows
            for role,key in (('user','question'),('assistant','answer'))]

LONG='12h'
SHORT='30m'

def block(role,text,ttl=None):
    content=dict(type='input_text',text=text)
    if ttl:content['prompt_cache_breakpoint']={'mode':'explicit','ttl':ttl}
    return dict(role=role,content=[content])


def api_roll(rows, pairs, limit=API_HISTORY_TOKENS):
    """The caller supplies history starting at the last acknowledged edge."""
    tail, total = api_history(rows, pairs, limit)
    if len(tail) == len(rows):
        return tail, False
    # Make room for another batch. Keep one oversized pair only if it fits
    # under the hard limit. Never clip a message or drop the current request.
    first = 0
    while len(tail) - first > 1 and (len(tail) - first > pairs * 4 // 5 or total > limit * 3 // 4):
        row = tail[first]
        total -= pair_tokens(row['question'], row['answer'])
        first += 1
    return tail[first:], True
