"""Resolve short follow-ups from visible user turns. Never use a guessed reply as the subject."""
import re

CORRECTION = re.compile(
    r'(?<!是)不是[^，,。！？!?]{1,40}?[，,。 ]*?(?:我(?:说|指)的)?(?:而是|是指|是)(?!不是)'
    r'|(?:我(?:说|指|问)的(?:是|那个)|我是说|应该是|记错了[，,。 ]|改成了?|换成了?)')
FOLLOW = re.compile(
    r'^(?:那(?:它|他|她|个|件|只|条|本|张|把|次|天|款|家|位|里)?|这[个件只条本张把次款家位]|然后|后来|它|他|她|'
    r'还有呢|具体说说|哪一句|原话|原文|再想想|什么颜色|多少钱|谁送的|在哪里|什么时候|放在哪|谁买的|哪天|几[点月号]|当时呢|继续|再说说)')
# Require a bare pointer or an attribute question. A named new subject
# ("那支钢笔呢") must not inherit an unrelated prior topic.
BARE = re.compile(
    r'^(?:那么?|这)?(?:它|他|她|这个|那个|[个件只条本张把次款家位里天])?(?:的|是|又|后来|当时|现在|到底|还|呢|你)?'
    r'(?:什么颜色|颜色|谁(?:送|买|给)的|谁|多少钱|价格|花了多少|放在哪[里儿]?|在哪[里儿]?|什么时候|哪天|几[点月号]|'
    r'怎么样|怎么说的|说了什么|哪一句|原话|原文|后来|然后|还有|继续|具体说说|再想想|再说说|是谁)?[的呢呀啊吗吧了？?！!。 ]*$')
FILLER = re.compile(r'^(?:嗯+|哦+|啊+|好[吧的呀]?|对[呀的]?|谢谢|明白了|记得了|知道了|再想想|不对|真的吗|是吗|然后呢|后来呢|还有呢|哈哈+)[呀啊吗吧～，。！？!? ]*$')
ANCHOR = re.compile(r'那天|那次|那个|那件|那只|那条|上次|之前|以前|我(?:说|指|问)的|请问|我买的|我的|你还记得|还记得|记不记得|记得|'
                    r'送给我|谁送的|是什么颜色|什么颜色|多少钱|在哪里|放在哪[里儿]?|什么时候|原话|原文|是[谁啥]|你说|你觉得|[\s了呢啊呀吗？?，,。！!]+')
ALIAS = re.compile(r'(?:把|给)?([\w\-]{2,24}?)(?:的?昵称是|的?小名是|又叫|也叫|简称|以后叫|叫作|叫做|取名叫|取名为|起名叫)[「“"]?([\w\-]{2,16})')


def correct(text):
    parts=CORRECTION.split(text)
    return (parts[-1].strip(' ，,。') or text) if len(parts)>1 else text


def resolve(q, history):
    """Return the standalone query, subject cue and route, without changing the actual request."""
    clean = correct(q)
    if clean != q:
        return clean, '', 'correction'
    questions = [correct(r['question'].strip()) for r in history[-6:]]
    if len(clean) <= 48 and FOLLOW.search(clean) and BARE.fullmatch(clean):
        for text in reversed(questions):
            if FILLER.fullmatch(text) or BARE.fullmatch(text) or len(text)>300:
                continue
            cue = ANCHOR.sub('', FOLLOW.sub('', text)).strip()
            if len(cue)<2:
                continue
            if re.search(r'换个话题|说点别的|聊别的',text):
                break
            return clean, text, 'followup'
    for text in reversed(questions):
        for full, short in ALIAS.findall(text[-300:]):
            if short in clean and full not in clean:
                return clean, full, 'alias'
    return clean, '', 'direct'
