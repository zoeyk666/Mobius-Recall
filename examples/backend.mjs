// Node.js 18+. Keep the token in the existing backend.
export function mobius({token,space="main",url="http://127.0.0.1:8765"}) {
  const base = new URL(url);
  if (base.protocol !== "https:" && !(base.protocol === "http:" && ["127.0.0.1","localhost","[::1]"].includes(base.hostname))) {
    throw new Error("Use HTTPS or a loopback address");
  }
  return async function request(action,data={}) {
    const get = action === "batch" || action.startsWith("receipts/");
    const endpoint = new URL("/v1/"+action,base);
    if (get) endpoint.searchParams.set("space",space);
    const r = await fetch(endpoint,{
      method:get?"GET":"POST", redirect:"error", signal:AbortSignal.timeout(45000),
      headers:{"Content-Type":"application/json","Authorization":"Bearer "+token},
      body:get?undefined:JSON.stringify({...data,space})
    });
    const result=await r.json();
    if (!r.ok)throw Object.assign(new Error(result.error),{status:r.status,info:result});
    return result;
  }
}

// invoke() and deliver() are the host's existing model and delivery functions.
// Store the final commit body in your existing outbox before retrying it.
export async function handle(request,input,invoke,deliver) {
  const turn=await request("recall",input);
  const receipt_id=turn.receipt_id;
  let answer;
  try {
    answer=await invoke({
      turn, messages:turn.messages, action:turn.window.action, sources:turn.sources,
      readback:fields=>request("readback",{...fields,receipt_id})
    });
  } catch(e) {
    await request("commit",{receipt_id,status:"failed"});
    throw e;
  }
  let status;
  try {status=await deliver(input.request_id,answer.text)}
  catch(e) {
    await request("commit",{receipt_id,status:"unknown",usage:answer.usage||{}});
    throw e;
  }
  return request("commit",{receipt_id,status,usage:answer.usage||{},
    ...(status==="delivered"?{answer:answer.text,memories:answer.memories||[],images:answer.images,drive_feedback:answer.drive_feedback}:{})});
}
