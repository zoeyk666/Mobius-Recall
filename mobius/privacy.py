"""Local classification for secondary use. Never change the stored text."""
from datetime import date
import re
import unicodedata

# Use explicit private requests and recognizable values. Words like 密码 and token
# by themselves also occur in ordinary instructions, technical notes and budgets.
LOCAL=re.compile(r'仅限?本地(?:保存|可见|保留|留存|使用)|只(?:留|存在|保存在)本地|仅本地[。！\s]*$|不要外发|禁止外发|仅自己可见')
VALUE=re.compile(
    r'(?:-----)?BEGIN [^\n-]{0,40}PRIVATE KEY(?:-----)?|(?<![a-z0-9])(?:sk-|github_pat_|gh[pousr]_|xox[baprs]-)[a-z0-9_-]{6,}'
    r'|AKIA[A-Z0-9]{16}|eyJ[a-z0-9_-]{6,}\.[a-z0-9_-]{6,}\.[a-z0-9_-]+'
    r'|(?:https?|ssh|ftp)://[^\s<>]+'
    r'|(?:\d{1,3}\.){3}\d{1,3}|(?<!\d)1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?!\d)'
    r'|(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)',re.I)
EMAIL=re.compile(r'[\w.+-]{1,128}@[\w.-]{1,190}\.[a-z]{2,}',re.I)
PRIVATE_PATH=re.compile(
    r'(?:^|[/\\])(?:\.ssh|\.aws|\.gnupg|\.kube|\.secrets?|secrets?|credentials?)(?=[/\\\s]|$)'
    r'|(?:^|[/\\])(?:\.env(?:\.[\w-]+)?|\.netrc|id_(?:rsa|ed25519|ecdsa)|auth\.json|tokens?\.json|'
    r'[^/\\\s]{1,120}\.(?:pem|p12|pfx|key|kdbx))(?=$|[\s\x60。！？?,;，；/\\])'
    r'|/私密相册/[^/\s\x60，。]+(?:/[^/\s\x60，。]+)*\.[a-z0-9]{2,6}',re.I)
LABEL=r'(?:密[码碼钥鑰]|金鑰|口令|令牌|私[钥鑰]|助[记記][词詞]|[验驗][证證][码碼]|' \
      r'身[份分][证證][号號]?|[证證]件[号號]|[银銀]行卡[号號]?|信用卡[号號]?|手机[号號](?:码)?|手機號(?:碼)?|' \
      r'登[录錄](?:凭据|憑據|地址)|住址|(?<![a-z0-9])(?:(?:access[_ -]?|refresh[_ -]?|auth[_ -]?)?token|api[_ -]?key|' \
      r'pass(?:word|wd|phrase)|secret|authorization|bearer|otp|pin|verification code)(?![a-z])|安全码|cvv)'
ASSIGNED=re.compile(
    LABEL+r"""["'\x60”」】]?\s*(?:(?:修改|更改|更换|改|设|设置|换)(?:成|为|為)|is\s+|就是|叫(?!什么|啥)|是(?!否|不是|什么|啥|怎么|用来|自己在|在本地|在本机|由本人|不能|不应该)|[为為](?!什么|啥|何)|[:=→])"""
          r"""\s*["'\x60“「【]*[^\s"'，。;；、？?!！\x60]""",re.I)
# Protect an adjacent unquoted value too, e.g. "密码 1234" or "Bearer abc.def".
QUOTED=re.compile(LABEL+r"""\s*[「『“"'\x60【][^」』”"'\x60】\n]+[」』”"'\x60】]""",re.I)
NAMED=re.compile(r'(?:密码|密碼|助记词|助記詞|口令|私钥|密钥|金鑰)\s+[\u4e00-\u9fff]{2,}(?=[。；，\s]|$)')
ADDRESS=re.compile(r"(?:住址|收货地址|家庭地址|通讯地址|聯絡地址)\s*(?:在|是|为|[:=])?\s*[\u4e00-\u9fff\d]{2,35}(?:省|区|市|路|街|小区|栋|号|室)")
INLINE=re.compile(LABEL+r'\s*(?P<value>[a-z0-9_~!@#$%+*/.=-]+)',re.I)
OPAQUE=re.compile(r'(?<![A-Za-z0-9_+./=-])[A-Za-z0-9_+=-]{30,}(?![A-Za-z0-9_+./=-])')
NUMBER=re.compile(r'\d{6,}')
UNIT=re.compile(r'\s*(?:tokens?(?![a-z])|个\s*token|字节|字数|字符|字|条|轮|次|上下文|元|金币|点数|像素|毫秒|秒|分钟|小时|[kmgt]?b\b)',re.I)

def local_only(text):
    text=unicodedata.normalize('NFKC',text).translate({0x200b:None,0x200c:None,0x200d:None,0xfeff:None})
    if '@' in text and EMAIL.search(text):return True
    if any(p.search(text) for p in (LOCAL,VALUE,PRIVATE_PATH,ASSIGNED,ADDRESS,QUOTED,NAMED)):return True
    for m in INLINE.finditer(text):
        v=m['value']
        if v.lower().rstrip('.') in ('manager','management','rotation','reset','budget','cost','count','limit','usage','price','field','cache','api','ttl','id','ui','sdk','s'):continue
        if v.isdigit() and 'token' in m[0].lower() and UNIT.match(text,m.end()):continue
        if len(v)>=3 and re.search(r'[a-z0-9]',v,re.I):return True
    for m in NUMBER.finditer(text):
        num=m[0]
        if len(num)==8 and num.startswith(('19','20')):
            try:date.fromisoformat(num)
            except ValueError:pass
            else:continue
        if len(num)<=10 and (UNIT.match(text,m.end()) or re.search(r'(?:token\s*(?:用量|总量|预算|数量|上限)|上下文上限)\s*[:=]?\s*$',text[max(0,m.start()-28):m.start()],re.I)):continue
        return True
    return any(re.search('[A-Za-z]',m[0]) for m in OPAQUE.finditer(text))
