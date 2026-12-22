"""Bind literal quotations to visible messages using Unicode code point offsets."""
from .engine import require, number

SCHEMA = """
CREATE TABLE IF NOT EXISTS bubbles(
 space TEXT, seq INTEGER, speaker TEXT, part INTEGER, start INTEGER, end INTEGER,
 PRIMARY KEY(space,seq,speaker,part));
CREATE TABLE IF NOT EXISTS citations(
 space TEXT, note TEXT, seq INTEGER, speaker TEXT, part INTEGER, start INTEGER, end INTEGER,
 PRIMARY KEY(space,note,seq,speaker,part,start,end));
CREATE INDEX IF NOT EXISTS by_origin ON citations(space,seq);
"""


def boundaries(db, space, seq, data, user, assistant):
    for speaker, text in [('user', user), ('assistant', assistant)]:
        key = speaker + '_parts'
        if key not in data:
            continue
        parts = data[key]
        require(isinstance(parts, list) and 1 <= len(parts) <= 100 and
                all(isinstance(p, str) and p.strip() for p in parts) and '\n'.join(parts) == text,
                '消息分段必须用换行拼回该方的完整原文')
        start = 0
        for part, body in enumerate(parts, 1):
            end = start + len(body)
            db.execute('INSERT INTO bubbles VALUES(?,?,?,?,?,?)', (space, seq, speaker, part, start, end))
            start = end + 1


def bind(db, space, note, source, evidence, turns, *, current=False):
    """Multiple turns and speakers need separate quotes. A quote may span joined bubbles."""
    require(isinstance(evidence, list) and 1 <= len(evidence) <= 24, '请提供 1–24 段原文引文')
    covered = set()
    for item in evidence:
        require(isinstance(item, dict) and set(item) <= {'seq','speaker','quote','start'})
        seq = number(item.get('seq', source if current else None), 1)
        speaker, quote = item.get('speaker'), item.get('quote')
        require(seq in turns and speaker in ('user', 'assistant'), '引文须来自本批对应的说话人')
        require(isinstance(quote, str) and quote.strip() and len(quote) <= 4000, '引文长度不符')
        raw = turns[seq][speaker]
        if 'start' in item:
            lo = number(item['start'], 0, len(raw))
        else:
            lo = raw.find(quote)
            require(lo >= 0 and raw.find(quote, lo+1) < 0, '引文不存在或存在多处，请核对原文和起点')
        hi = lo + len(quote)
        require(raw[lo:hi] == quote, '引文与原文不一致')
        parts = db.execute('SELECT part,start,end FROM bubbles WHERE space=? AND seq=? AND speaker=?',
                           (space, seq, speaker)).fetchall() or [(1, 0, len(raw))]
        for part, start, end in parts:
            left, right = max(lo, start), min(hi, end)
            if left < right and raw[left:right].strip():
                db.execute('INSERT OR IGNORE INTO citations VALUES(?,?,?,?,?,?,?)',
                           (space, note, seq, speaker, part, left, right))
                covered.add(seq)
    require(source in covered, '主来源必须有对应原文')


def read(db, space, note):
    rows = db.execute("""SELECT c.seq,c.speaker,c.part,c.start,c.end,
            CASE c.speaker WHEN 'user' THEN t.question ELSE t.answer END AS body
        FROM citations c JOIN turns t ON t.space=c.space AND t.seq=c.seq
        WHERE c.space=? AND c.note=? AND t.hidden=0
        ORDER BY c.seq,c.speaker DESC,c.start""", (space, note))
    return [dict(seq=seq, speaker=speaker, part=part, start=start, end=end, quote=body[start:end])
            for seq, speaker, part, start, end, body in rows]
