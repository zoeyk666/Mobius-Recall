"""Backend adapters. Never expose an asset locator or a backend key to a model."""
from hashlib import sha256
from io import BytesIO
import time


def thumbnail(raw):
    """Optional Pillow implementation. A host with thumbnails may pass its own render function."""
    from PIL import Image, ImageOps
    with Image.open(BytesIO(raw),formats=['JPEG','PNG','WEBP']) as source:
        if source.width*source.height>25_000_000:
            raise ValueError('image too large')
        source.thumbnail((384,384))
        image=ImageOps.exif_transpose(source).convert('RGB')
        result=BytesIO()
        image.save(result,format='JPEG',quality=82)
        return result.getvalue()


def review_images(memory,turn,read_allowed,choose,inspect,render=thumbnail):
    """Use before commit. Only read_allowed can access the host's own attachment store.

    read_allowed(space, agent_id, asset, variant) checks current permission and returns
    original bytes or None. choose(previews) and inspect(original) are the host's vision
    calls. Each receives only id, seq, stamp and image bytes. Only confirmed reads count.
    """
    ticket=turn['receipt_id']
    if not ticket or turn['space']!=memory.space or turn.get('policy')=='off':return None
    def load(item,variant):
        args=dict(receipt_id=ticket,id=item['id'],variant=variant)
        ref=memory.call('images/access',**args)
        if ref['agent_id']!=turn['agent_id']:raise ValueError('wrong agent')
        raw=read_allowed(memory.space,ref['agent_id'],ref['asset'],variant)
        if not raw or sha256(raw).hexdigest()!=ref['sha256']:return None
        image=render(raw) if variant=='preview' else raw
        # Recheck the live binding after resolving a potentially slow asset.
        checked=memory.call('images/access',**args)
        if checked!=ref:return None
        return (dict(id=ref['id'],seq=ref['seq'],stamp=ref['stamp'],image=image),
                dict(**args,confirmed_sha256=ref['sha256']))
    candidates={}
    for item in turn.get('images',[]):
        value=load(item,'preview')
        if value:candidates[item['id']]=value
    if not candidates:return None
    selection=choose([v[0] for v in candidates.values()])
    for _,ack in candidates.values():memory.call('images/access',**ack)
    if not selection:return None
    if selection not in candidates:raise ValueError('not a candidate')
    pair=load(candidates[selection][0],'original')
    if not pair:return None
    result=inspect(pair[0])
    memory.call('images/access',**pair[1])
    return result


def heartbeat_once(memory,agent_id,decide,deliver,*,openai=None):
    """Run from the existing worker. Never retry model generation after a timeout."""
    beat=memory.call('heartbeat/claim',agent_id=agent_id,
                     **({'openai':openai} if openai is not None else {}))['beat']
    if not beat:return None
    def finish(status,**data):
        return memory.call('heartbeat/result',id=beat['id'],agent_id=agent_id,status=status,**data)
    try:
        text=decide(beat)
        if text is not None and not isinstance(text,str):raise ValueError('expected text or None')
    except Exception:
        finish('failed')
        raise
    if not text or not text.strip():return finish('quiet')
    # This can return 409 if a real conversation arrived during generation.
    finish('sending')
    try:
        status=deliver(beat['id'],text)
    except Exception:
        finish('unknown')
        raise
    return finish(status if status in ('delivered','failed') else 'unknown')


def poll(memory,current_agent,decide,deliver,on_error,interval=15):
    """Run in a background worker. Deliver must use beat id as a unique idempotency key."""
    while True:
        try:heartbeat_once(memory,current_agent(),decide,deliver)
        except Exception as exc:on_error(exc)
        time.sleep(interval)
