# 在 OpenAI Responses 中复用对话前缀

Möbius Recall v0.3.0 增加可选的 Responses 请求体。聊天后端继续管理模型凭据、调用、输出和投递。记忆服务只组装 JSON，不会因打开这个选项而替你调用聊天模型。

## 先看两个请求

运行 `python3 -B examples/openai_cache.py`。这个例子只用临时库和虚构问答，不需要网络、API 密钥或 SDK。

假设第一轮问「相机放在哪里」，第二轮问「它是什么颜色」。第一轮召回相机的位置，第二轮召回相机的颜色。把这两份不同的材料放在问题前面，会让两次请求更早出现差异。这里把材料放在提问之后，并在固定说明中告诉模型资料的用途。

| 顺序 | 第一次请求 | 第二次请求 |
| --- | --- | --- |
| 1 | 角色、共用说明 · 12h | 角色、共用说明 · 12h |
| 2 | 钉住准则 · 12h | 钉住准则 · 12h |
| 3 | 相机放在哪里？ · 30m | 相机放在哪里？ · 30m |
| 4 | 本轮参考资料，含位置 | 在书架上。 |
| 5 | | 它是什么颜色？ · 30m |
| 6 | | 本轮参考资料，含颜色 |

第二轮可以尝试复用到第一问为止。收到答复后，历史中保留原问题和实际送达的答复。上次临时召回的段落不会作为新消息写回历史。第三轮的短期断点随之移动到第二问和第三问。

有七日前情和计划时，它们放在钉住准则与历史之间。只要这些内容改变，后面的前缀也会改变。两次请求中的模型、工具和其他影响输入的设置也需要保持一致。

## 选择请求格式

给 `POST /v1/recall` 或 `POST /v1/preview` 的 JSON 增加 openai 对象。只支持独立 API 回复端。示例中的模型名请换成自己的 Responses 模型。

```json
{
  "space": "main",
  "agent_id": "api",
  "request_id": "example-01",
  "query": "相机放在哪里？",
  "openai": {"model": "gpt-5.6-sol", "cache": "auto", "max_output_tokens": 4096}
}
```

使用返回的 `openai_request` 作为 Responses 请求体。该对象包含 model、input、store=false、max_output_tokens，显式模式还包括按空间、Agent 和模型区分的 prompt_cache_key，以及下面的配置。

```json
{"prompt_cache_options": {"mode": "explicit", "ttl": "30m"}}
```

可以先用 preview 检查排列。preview 不推进历史和上次送达位置。已配置的检索服务仍可能产生查询费用。正式调用只发送 openai_request 一份，不重复拼接 messages、responses_input、当前提问、历史或 previous_response_id。直接使用旧接口的应用不用改动。

| cache 选项 | 行为 |
| --- | --- |
| auto，默认 | 依据 mobius/openai_responses.py 中已列出的模型名及日期快照选择显式格式。其余名称使用隐式格式。 |
| implicit | 省略显式字段与缓存键。适合旧模型或兼容性不确定的网关。 |
| explicit | 用于已确认支持相同字段的部署别名。已识别的旧型号会被拒绝。 |

这是发送前的本地选择。服务不会远程探测模型，也不会在出错后重复生成。若网关不支持扩展字段，可配置 implicit。请勿把密钥、Authorization 或自定义服务地址放进 openai 对象。

仅本轮模式、明确拒绝回看或触发敏感过滤时，`openai_request` 为 null。宿主应进入本地处理分支，避免把原消息转发到外部模型。下面的文字示例会停止该次生成并关闭回执。现有的原文回看、附件核验和工具权限仍由宿主控制。

## 接入现有后端

Python 示例中的 memory 是已经配置的 Möbius 客户端。client 是宿主的 Responses 客户端，deliver 按 request_id 去重，返回 delivered、failed 或 unknown。

```python
from examples.backend import handle
from examples.openai_cache import generate_with

options = {"model": "gpt-5.6-sol", "cache": "auto"}
receipt = handle(memory, request_id, "api", question,
                 generate_with(client), deliver, openai=options)
```

Node.js 后端也可以直接读取 turn.openai_request。

```js
import {handle} from "./examples/backend.mjs";
import {generateWith} from "./examples/openai_cache.mjs";

const openai = {model:"gpt-5.6-sol", cache:"auto"};
const receipt = await handle(request, {request_id, agent_id:"api", query, openai},
                             generateWith(client), deliver);
```

两个回调演示非流式纯文本调用。使用流式输出、图片或工具时，在自己的模型调用层扩展。在投递前保存最终输出和待提交数据，通信超时先核对回执，避免重复生成或投递。

## 心跳怎样共用前缀

在领取心跳的 `POST /v1/heartbeat/claim` 请求中加同样的 openai 对象。已开启心跳且领取成功时，使用 `beat.openai_request`。没有任务时 beat 为空，直接跳过。Python 的 heartbeat_once 支持关键字 openai，Node 的 heartbeatOnce 支持第五个参数 openai。

同一空间、同一回复端和同一模型的聊天与心跳共用角色、共用说明、完整钉住准则及相同缓存键。钉住内容按生效时间和行号稳定排序。心跳专用说明、时刻、计划、最近对话和驱力排在共享段之后，不占用聊天的提问断点。已有心跳领取结果中的简短 pins 列表供旧客户端使用，不能用它重新拼接适配器的前缀。

心跳模型自行决定是否留言。沿用 [心跳交付流程](EXTENSIONS.md)，先确认 sending，再投递。用原应用判断静默和投递状态。

## 怎么验证

- `window.openai.breakpoints` 按从零开始的 index 对应 openai_request.input。通用的 window.breakpoints 仍对应 messages。前者最多四个显式断点。没有钉住内容时省去该段。
- 上次提问要同时匹配回复端、已送达回执、轮号和完整前缀指纹。跨端补入的历史仍按原顺序保留。窗口滚动、撤回、计划或角色变动时，失效的断点会被省略。
- `window.openai.stable_prefix_tokens` 是基于角色和正文的本地估算，比较时忽略移动的缓存标注。隐式模式没有显式断点可比较。实际用量以供应商返回为准。
- 在 commit 的 usage 中传入 Responses 的 usage 对象。控制台按回执显示 cached_tokens、cache_write_tokens 和 cache_write_tokens_details 中的 ttl_30m_tokens、ttl_12h_tokens。缺失或 null 不补数，明确返回的 0 正常显示。原有扁平用量也可以继续提交。

短样例用于检查位置。实际复用还受最小可缓存长度、时间间隔及请求设置影响。长时写入可能更贵，建议用真实业务的读写量比较总费用。缓存时长也不等于数据删除期限。模型适用范围和计费以 [OpenAI Prompt Caching 指南](https://developers.openai.com/api/docs/guides/prompt-caching/) 为准。
