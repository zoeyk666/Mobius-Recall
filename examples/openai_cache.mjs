// Text-only adapter for the host's configured Responses client.
// Pass generateWith(client) as the invoke callback of examples/backend.mjs.
export function generateWith(client) {
  return async ({turn,action}) => {
    if (!turn.openai_request || action==='isolated') throw Error('请在原应用中本地处理本次请求');
    const response=await client.responses.create(turn.openai_request);
    if (response.status!=='completed' || !response.output_text?.trim()) {
      throw Error('本轮没有完整的文字回复');
    }
    return {text:response.output_text,usage:response.usage??{}};
  };
}
