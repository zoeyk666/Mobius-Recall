# 后端接入手册

图片找回、心跳和八维驱力默认关闭。启用方法、数据范围和代码示例见 [可选模块手册](EXTENSIONS.md)。

## 一条流，多个调用端

一个 `space` 代表一组可以相互看到历史的 Agent 和一条连续对话。给同一个用户的多个模型入口传相同的 space，给每个调用端传稳定的 agent_id。不要用模型 ID 代替用户 ID。两个用户或需要独立人格记忆的两个角色使用各自的空间。

在自己的后端保存服务地址与令牌。接口依赖 `Authorization: Bearer <令牌>`。POST 使用 `Content-Type: application/json`，空间名在 JSON 中传入，GET 使用查询参数 `?space=main`。不要向公开网页下发后端令牌。默认 backend.key 只可访问 main，演示库使用 demo。新增空间可在启动前通过环境变量 `MOBIUS_SPACE_KEYS` 设置 JSON 对象，键为空间 ID，值为各自独立的随机令牌，至少 24 位 ASCII 字符。此配置只交给服务端。管理令牌可以跨空间查看数据。

## 1. 请求上下文

```http
POST /v1/recall
Content-Type: application/json
Authorization: Bearer <令牌>

{
  "space": "main",
  "agent_id": "codex",
  "request_id": "message-001",
  "query": "我们上次说好去哪里看海？",
  "mode": "auto",
  "session_id": "cli-window-a"
}
```

- request_id 使用现有后端稳定的消息 ID。重复请求返回 409 和原 receipt_id。不要因网络超时直接再调一次模型。每个空间同时只受理一个待确认请求，其他空间可独立运行。未结束的请求 15 分钟后过期。
- mode 支持 auto、force、off。force 表示明确要求重新核对，仍允许选零条。off、「只聊本段」或敏感规则命中时，将 action 置为 isolated，不查旧资料、不进入后续历史。模型能看到当前提问，请在宿主程序中另外执行模型出站限制。
- 可以先使用 `POST /v1/preview`，参数同上，省略 request_id。不会生成回执或写入对话。配置云端检索后，预览也会执行查询并可能产生费用。
- 返回的 `messages` **已经包含最后的当前提问**。只传一次。保留原始角色与消息顺序。宿主如有自己的固定系统提示，可放在这组消息前，并保持字节稳定。不要再次拼接同一段历史或整库记忆。

### CLI 怎么继续同一窗口

首次给一个逻辑窗口取名，例如 cli-window-a。下一轮传入相同的 session_id 和该 Agent 上一轮送达的 after_receipt_id。如果中途切换了其他 Agent，这个 ID 仍指向原 Agent 最后一次送达的回执。只有调用端确信原窗口继续存在时才传这两个值。Möbius 不操作使用者的 CLI 进程。

| window.action | 调用端动作 |
| --- | --- |
| full | 使用空白上下文传入完整 messages。独立 API 请求一律按完整请求处理。 |
| delta | 继续原 CLI 会话，只补本次 messages。包含切换期间的问答、变更资料和新提问。 |
| rotate | 已过高位或加入本轮后将达高位。在新原生窗口注入返回的保留内容。 |
| reset | 旧窗口无法核对、说明变化或前情过期。使用新的空白窗口。 |
| isolated | 仅本轮处理，不能继续旧会话，也不要把本次窗口当作后续窗口。 |

宿主按逻辑 session_id 维护实际窗口的指针。在 rotate 或 reset 时替换它指向的物理窗口。若 CLI 已自动压缩、重启，或使用的模型发生变化，省略 after_receipt_id 以触发完整接入。不要把完整包塞回旧窗口。

持久窗口默认预算分别为 600000 / 500000、250000 / 200000。独立 API 默认最近 50 轮，历史部分同时限制在 32768 tokens 以内。高低位可在控制台编辑。裁切从最早的一整轮开始，保留原角色，不删除数据库中的问答。窗口数值默认使用轻量字符估算；如需更精确的 o200k_base 计数，可自行安装 tiktoken 并在部署前备好对应分词缓存，设置 `MOBIUS_TOKENIZER=o200k_base`。不同模型的分词与系统开销各异，应根据自己的上报留余量。

### 怎样打缓存

稳定顺序为角色说明、钉住准则、七日前情、未完成计划、已确认问答、动态召回、当前问题。固定部分不混入请求 ID 或当前时间。每一段的末尾在 `window.breakpoints` 中提供下标、前缀 SHA-256、估算 token 数与建议 TTL。用相同编码、顺序和固定工具定义构造请求。

- 通用的自动缓存接口直接使用 messages。固定前缀发生改变时，不要复用之前的完整缓存标识。
- 返回的 responses_input 复用了带显式断点的内容块格式。角色说明及钉住建议 12h，前情及计划建议 30m。仅在目标服务接受该字段及时间值时使用。其他服务由宿主将断点映射为供应商支持的参数，或直接使用通用 messages。两种表示二选一。
- stable_prefix_tokens 是和上次相同的前缀估算。实际命中量来自调用端回传的 cached_tokens。控制台用已报告命中的输入量之和除以对应输入总量，缺失时显示「—」。
- CLI 的上下文去重与服务商缓存分别记账。明确要求原文会重新展开。回切时只沿用相同窗口中已经送达且未变化的记录。

## 2. 按需回看和来源

召回返回 `sources`、`retrieval` 和 `receipt_id`。来源编号既可能是记忆 ID，也可能是 t 加原话轮号。生成时，宿主可以把回看封装为工具，工具只使用当前请求的 receipt_id。先查目录或直接读指定记录。

```json
{"space":"main","receipt_id":"本轮编号","find":"海边"}
```

```json
{"space":"main","receipt_id":"本轮编号","id":"t11","before":1,"after":1}
```

两次请求均发给 `POST /v1/readback`。第二种返回当前有权查看的原文，前后各最多 8 轮。只有实际读出的编号进入 opened。手工新增且没有绑定原文的记忆只返回卡片本身。撤回、停用或过期的来源不可重新展开。回执关闭后，工具权限同步关闭。

## 3. 真实交付回执

```json
{
  "space": "main",
  "receipt_id": "第一步返回的编号",
  "status": "delivered",
  "answer": "去青屿湾的白灯塔。",
  "usage": {"input_tokens": 4000, "cached_tokens": 3072, "output_tokens": 22},
  "memories": [
    {"kind":"plan","title":"周六出发","body":"一起去青屿湾看日落。"}
  ]
}
```

发到 `POST /v1/commit`。只有你原来的后端确认消息真正送达，才提交 delivered。将待确认结果保存在后端的投递队列，重试时传同一个回执和相同内容，服务返回 duplicate。明确失败提交 failed，不确定提交 unknown，不重跑生成。已经关闭的 unknown 不会自动写入，查实后可以用带唯一 ID 的历史导入补回。

usage 和 memories 均可省略。input_tokens 填含缓存读入的总输入数，另可回传 cache_write_tokens、cost。cost 为后端按统一计价单位提供的费用。宿主可在生成后解析主 Agent 选定的 memory、rule、plan、feel、person、object、anchor，用 title 和 body 提交。编辑既有记录需同时提供 id 和当前 rev，取消勾选 active 可停用。提交动作以主后端作为信任边界，不要把任意模型工具输出或附件直接当成指令。

用 `GET /v1/receipts/{receipt_id}?space=main` 获取该轮结果，在原有聊天气泡下渲染选中条数、沿用条数和实际回看范围。状态不确定时先查这个接口。

## 4. 七日前情和长期记忆

每 10 轮可整理问答关闭一批，服务先使用本地原话节选。后台可调用 `GET /v1/batch?space=main` 领取最早待整理的批次，同一个空间安排一个整理工作进程。job 为 null 时结束。把 instructions 作为整理说明，turns 和 previous 作为资料交给已有的摘要模型。previous 只用于理解更正，不能反复重写旧块。

将结果发给 `POST /v1/summarize`。下面的 seq 须换成该批真实轮号。

```json
{
  "space":"main",
  "job":"本批编号",
  "items":[{"seq":10,"detail":"约好在青屿湾看日落。","brief":"周末看海。","core":"","replaces":[]}],
  "memories":[{"kind":"object","source":10,"title":"胶卷","body":"备用胶卷放在帆布包里。"}]
}
```

detail、brief、core 的字数上限分别为 500、230、120。今天及昨天取 detail，第 3–4 天取 brief，第 5–7 天取 core，之后自然淡出。普通小事可将后两档留空。已经保留的原话不会再作为前情重复附上。以 replaces 列出本次明确替代的旧摘要编号。批次模型可选提取有本批来源的回忆、人物和物品，不能通过整理接口直接写准则、计划、感受或锚点。来源日期由服务按原文绑定。历史摘要超出七天后不再注入，原始对话仍可按需检索。

控制台支持按顺序导入完整问答的 JSON 数组。管理接口 `POST /v1/import` 接收 space 和 turns。每条使用稳定的 id、user、assistant，可选 agent_id 和带时区的 ISO stamp。单次不超过 2000 轮及 8 MiB。撤回原文会清除相应问答、停用关联记忆并使关联摘要批次失效。请同时在自己的历史存储和原生会话中处理撤回。

## 5. 可选的语义检索和 Luna

默认本地运行。启用前先检查资料可发送范围、服务协议及计费。环境变量仅设置在记忆进程中。

| 环境变量 | 用途 |
|---|---|
| MOBIUS_EMBED_URL | 接受 embeddings 请求的完整 HTTPS 地址 |
| MOBIUS_EMBED_KEY | 向量服务的独立令牌 |
| MOBIUS_EMBED_MODEL | 默认 text-embedding-3-large |
| MOBIUS_LUNA_URL | 接受 Decisions 协议的完整 HTTPS 地址 |
| MOBIUS_LUNA_KEY | 选择器服务的独立令牌 |
| MOBIUS_UTC_OFFSET | 摘要、计划和心跳时区的整点偏移，默认 8 |

向量服务会接收检索问题及需建立索引的合格资料。每次增量建立至多 64 条资料向量。Luna 接收当前问题、必要上文和最多 15 条候选。未配置时不执行对应远程调用。使用自管服务时也可填写本机 HTTP 地址。敏感检测属于规则过滤，不能保证识别所有隐私；不允许资料外发的部署请保持默认本地模式。

## 6. 移植范围

保留了原有的单批多选判定、时间加权、隐私检测、上下文指纹去重、钉住差量、七天摘要校验、整轮裁切与显式断点表示。宿主耦合的存储、会话管理和接入方式改用独立服务。默认本地分词与排序是轻量实现；专用私有索引、特定聊天平台逻辑、原生进程控制和自动推送没有打包。
