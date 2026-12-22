"""Optional summary runner. Keep the lease local and the network call outside transactions."""
import sqlite3
import threading
from . import batches
from .engine import Problem
from .recall import post


def process(engine, space, summarize, stop):
    task = engine.batch(space, claim=True)
    if not task['job']:
        return None
    keys = dict(job=task['job'], lease=task['lease'])
    phase = 'worker'
    try:
        packet = {k: task[k] for k in ('instructions', 'turns', 'previous')}
        output = summarize(packet)
        phase = 'format'
        if not isinstance(output, dict) or not isinstance(output.get('items'), list):
            raise ValueError('summary format')
        payload = dict(keys, items=output['items'], memories=output.get('memories', []))
        phase = 'validation'
        while True:
            try:
                return engine.summarize(space, payload)
            except Problem as exc:
                if not exc.meta.get('busy'):
                    raise
                if stop.wait(1):
                    return None
    except Exception:
        # Never log prompts, model output, endpoint credentials or raw errors.
        try:
            return batches.failure(engine, space, dict(keys, reason=phase))
        except Problem:
            return None  # withdrawn, expired or another owner already finished


def start(engine, url, key):
    """Only the default space is eligible. Additional spaces use their own backend."""
    stop = threading.Event()
    def fetch(packet):
        return post(url, key, packet, timeout=120)
    def run():
        while not stop.is_set():
            try:
                result = process(engine, 'main', fetch, stop)
            except (sqlite3.Error, Problem):
                result = None
            stop.wait(1 if result else 5)
    threading.Thread(target=run, name='mobius-summary', daemon=True).start()
    return stop
