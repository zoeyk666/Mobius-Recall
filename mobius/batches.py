"""Lease one summary batch per space. All scheduling decisions live in SQLite."""
from .engine import identifier, one, require, uid

SCHEMA = """
CREATE TABLE IF NOT EXISTS batch_attempts(
 job TEXT PRIMARY KEY, attempt INTEGER NOT NULL, lease TEXT, due INTEGER NOT NULL, reason TEXT);
CREATE INDEX IF NOT EXISTS queue ON jobs(space,status,first_seq);
"""
LEASE_SECONDS = 300
BACKOFF = (30, 180)


def reschedule(db, job, attempt, now, reason):
    exhausted = attempt > len(BACKOFF)
    due = 0 if exhausted else now + BACKOFF[attempt-1]
    db.execute("UPDATE batch_attempts SET lease=NULL,due=?,reason=? WHERE job=?", (due, reason, job))
    if exhausted:
        db.execute("UPDATE jobs SET status='failed' WHERE job=?", (job,))
    return dict(status='failed' if exhausted else 'retry', attempt=attempt, retry_at=due or None)


def recover(db, s, now):
    for row in db.execute("""SELECT a.* FROM batch_attempts a JOIN jobs j USING(job)
            WHERE j.space=? AND j.status='ready' AND a.lease IS NOT NULL AND a.due<=?""", (s, now)).fetchall():
        reschedule(db, row['job'], row['attempt'], now, 'expired')


def take(db, s, now, claim):
    recover(db, s, now)
    if db.execute("""SELECT 1 FROM batch_attempts JOIN jobs USING(job)
                     WHERE space=? AND lease IS NOT NULL""", (s,)).fetchone():
        return None
    row = db.execute("""SELECT j.*,a.attempt,a.lease,a.due FROM jobs j LEFT JOIN batch_attempts a USING(job)
                     WHERE j.space=? AND j.status='ready' ORDER BY first_seq LIMIT 1""", (s,)).fetchone()
    if not row or row['lease'] or (row['due'] or 0) > now or (not claim and row['attempt']):
        return None
    job = dict(row)
    if claim:
        job.update(attempt=(row['attempt'] or 0)+1, lease=uid(), due=now+LEASE_SECONDS)
        db.execute("INSERT OR REPLACE INTO batch_attempts VALUES(?,?,?,?,NULL)",
                   (row['job'], job['attempt'], job['lease'], job['due']))
    return job


def validate(db, job, data, now):
    require(job['status']=='ready', '原批次已关闭或撤回', 409)
    current = db.execute('SELECT * FROM batch_attempts WHERE job=?', (job['job'],)).fetchone()
    if current or 'lease' in data:
        require(current and current['lease'] and data.get('lease')==current['lease'] and current['due']>now,
                '整理任务已过期或被其他进程领取', 409)
    return current


def failure(engine, space, data):
    with engine.db(True) as db:
        now = engine.ext.time()
        job = one(db, 'SELECT * FROM jobs WHERE job=? AND space=?', identifier(data.get('job')), space)
        if job['status']=='done':
            return dict(status='done', duplicate=True)
        current = validate(db, job, data, now)
        require(current, '缺少整理任务凭据', 409)
        reason = data.get('reason', 'worker')
        require(reason in ('worker', 'format', 'validation'), '失败类型无效')
        return reschedule(db, job['job'], current['attempt'], now, reason)


def retry(engine, space, data):
    with engine.db(True) as db:
        key = identifier(data.get('job'))
        changed = db.execute("UPDATE jobs SET status='ready' WHERE space=? AND job=? AND status='failed'",
                             (space, key)).rowcount
        require(changed, '只能重新排入已失败的批次', 409)
        db.execute('DELETE FROM batch_attempts WHERE job=?', (key,))
    return dict(status='ready')
