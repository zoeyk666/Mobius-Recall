"""Local, conservative short-circuit for the automatic recall. No external calls."""
import re
def normalized(s):return re.sub(r"[^a-z0-9一-龥]+","",s.lower())

# Require evidence for the requested attribute as well as the matching object.
CLOCK = re.compile(r'(?:[一二三四五六七八九十两0-9]+点|[0-9]{1,2}:[0-9]{2})')
MEETING = re.compile('见面|碰面|会合|碰头')
FIELDS = (
    (r'颜色|色调', r'[红黄橙绿蓝青紫黑白灰粉棕金银]+色'),
    (r'放哪|放在什么|在哪儿|在哪里', r'(?:放|搁|塞|收|藏)(?:到|在|进|入).{1,18}'),
    (r'谁.*送|哪位.*送', r'[一-鿿]{1,8}送[给我的了]'),
    (r'多少钱|花了多少|花费', r'[零一二三四五六七八九十百千万两0-9]+(?:块|元|美金)'),
    (r'几点|什么时刻', CLOCK),
)
PAST = re.compile(r'上次|上一|上周|之前|以前|当时|原来|最初|第一次|六月|6月|那天|昨天|上个月|去年')
UNCERTAIN = re.compile(r'不确定|大概|可能|好像|还没|不知道|忘了|没想好|没定|没说|没提|不是|不在|没放|不记得|猜的')
FILLERS = re.compile(r'刚才|刚刚|颜色|什么|色调|怎么|放在?哪[里儿]?|放在|哪里|哪儿|谁送|送的|来着|实际花了多少钱|花了多少钱|几点|[我你它他她的那这只件把个条束副本吗呢呀啊是了]')


def explicit_task(text):
    if re.search('翻译|翻成|改写|润色|造句|译成', text) and re.search('[「“‘《"]', text):
        return not re.search('上次|原话|记得|以前|之前', re.sub('「[^」]*」|“[^”]*”|‘[^’]*’|《[^》]*》|"[^"]*"', '', text))
    intro = re.match('^(?:请|麻烦|帮我|给我|解释|讲讲|介绍|一下|科普)*(?:什么是|什么叫|怎么理解)', text)
    return bool(intro and not re.search('我|你|以前|上次|那次|当时|过去|家里|妈妈|爸爸', text[intro.end():]))


def update(text):
    return bool(re.match('^(?:今天|刚刚|刚才|我今天|我刚)', text)
                and not re.search('[?？]|记得|以前|之前|上次|当时|怎么|什么|多少|谁|哪|几[点月号]|吗|呢|找不到|不见了|丢了|原话|想起|说过|约定|帮我查|翻翻', text))


def context_enough(prev, q):
    if not prev or PAST.search(prev+q) or UNCERTAIN.search(prev) or re.search('[?？]',prev+q.rstrip('?？')):
        return False
    if not any(re.search(need,q) and re.search(field,prev) for need,field in FIELDS):
        return False
    subject=FILLERS.sub('',normalized(q))
    if re.search('几点|什么时刻',q):
        if len(CLOCK.findall(prev))!=1:return False
        # Only resolve an unambiguous appointment. Keep names and distinct events.
        if MEETING.search(q):
            if not MEETING.search(prev):return False
            subject=re.sub('^(?:刚)?(?:约定|定好|约好|说好|定|约)', '', MEETING.sub('',subject))
    return not subject or subject in normalized(prev)
