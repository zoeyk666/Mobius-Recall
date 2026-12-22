// Node.js backend only. The host owns storage permissions and the provider.
import {createHash} from 'node:crypto';

export async function reviewImages(request, turn, {readAllowed, thumbnail, choose, inspect}) {
  if (!turn.receipt_id || turn.policy==='off') return null;
  async function load(id,variant) {
    const binding={receipt_id:turn.receipt_id,id,variant};
    const ref=await request('images/access',binding);
    if (ref.agent_id!==turn.agent_id) throw Error('wrong agent');
    const raw=await readAllowed(turn.space,ref.agent_id,ref.asset,variant);
    if (!raw || createHash('sha256').update(raw).digest('hex')!==ref.sha256) return null;
    const image=variant==='preview'?await thumbnail(raw):raw;
    const current=await request('images/access',binding);
    if (current.asset!==ref.asset||current.sha256!==ref.sha256) return null;
    return {view:{id,seq:ref.seq,stamp:ref.stamp,image},
      confirm:()=>request('images/access',{...binding,confirmed_sha256:ref.sha256})};
  }
  const candidates=new Map();
  for (const {id} of turn.images||[]) {
    const item=await load(id,'preview');
    if (item) candidates.set(id,item);
  }
  if (!candidates.size) return null;
  const id=await choose([...candidates.values()].map(r=>r.view));
  for (const r of candidates.values()) await r.confirm();
  if (!id) return null;
  if (!candidates.has(id)) throw Error('not a candidate');
  const item=await load(id,'original');
  if (!item) return null;
  const result=await inspect(item.view);
  await item.confirm();
  return result;
}

// Call every 15 seconds in the existing host worker. Every agent may poll.
export async function heartbeatOnce(request,agent_id,decide,deliver,openai) {
  const {beat}=await request('heartbeat/claim',{agent_id,openai});
  if (!beat) return null;
  const finish=status=>request('heartbeat/result',{id:beat.id,agent_id,status});
  let text;
  try {
    text=await decide(beat);
    if (text!=null && typeof text!=='string') throw Error('expected text or null');
  } catch (err) {await finish('failed');throw err}
  if (!text?.trim()) return finish('quiet');
  await finish('sending');
  let status;
  try {status=await deliver(beat.id,text)}
  catch (err) {await finish('unknown');throw err}
  return finish(['delivered','failed'].includes(status)?status:'unknown');
}
