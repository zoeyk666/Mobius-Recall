# Möbius Recall · 可选模块

在控制台选择一个记忆空间，再打开「可选模块」。图片找回、心跳、八维驱力默认关闭。可以只开一个，也可以同时开启。网页显示本空间的开关、最近心跳、八维数值和图片回执。

| 模块 | 开启后 | 现有应用需要做什么 |
| --- | --- | --- |
| 图片找回 | 从旧对话或记忆找到附件，核对缩略图后再打开原图 | 关联附件、核准读取权限、调用支持看图的模型 |
| 心跳 | 每小时整点检查一次，给当前主 Agent 一次主动留言的机会 | 在后端定期领取任务，沿用自己的模型和发送通道 |
| 八维驱力 | 在聊天和已开启的心跳中提供当前状态 | 继续使用原来的召回和提交接口，可选填写计划截止日期和互动反馈 |

仅需文本记忆时无需改接入代码。打开演示库可以试开关，演示服务不会替你连接模型、读取相册或发送推送。

## 先接通自己的应用

按 [后端接入手册](INTEGRATION.md) 配好空间和令牌。下文的接口都使用 JSON 和空间对应的后端令牌。示例中的 memory 是 examples/backend.py 的 Mobius 实例，调用时自动带上空间。管理令牌只用于管理界面。

- Python 直接使用 [后端示例](examples/backend.py) 和 [扩展示例](examples/extensions.py)。
- Node.js 18 或更新版本可使用 [后端示例](examples/backend.mjs) 和 [扩展示例](examples/extensions.mjs)。
- 已有旧版数据时，先停旧实例，备份整个数据目录，用新代码和原来的数据目录启动。新增的数据表会自动建立。原有的对话、令牌和窗口继续使用。不要把数据目录打包给别人。

## 1　图片找回

“上次发给你的那几张海边照片，哪一张拍到了灯塔？”

模型先看候选缩略图，再选择一张打开原图。你可以从「召回回执」看到来源轮次、原消息时间，以及每张图是仅列为候选、已看缩略图，还是已打开原图。

### 关联图片

确认送达时，在 POST /v1/commit 里附加 images。附件由原应用保管。图片说明用于本地匹配，可以留空。每轮最多 12 张。

```python
from hashlib import sha256

images = [{
    "asset": "album_3827",
    "sha256": sha256(original_bytes).hexdigest(),
    "caption": "青屿湾的白灯塔",
    "agents": ["kiro", "api"]
}]
memory.call("commit", receipt_id=receipt_id, status="delivered",
            answer=delivered_text, images=images)
```

- asset 是原应用内不含敏感信息的附件编号，允许字母、数字、下划线和短横线。不要填写文件路径、网址、令牌或图像数据。sha256 使用原图字节的 64 位小写十六进制摘要。
- 不填 agents 时，只有当轮回复的 Agent 可取图。跨端共用须明确列出允许的 Agent。原应用在每次读取时还要检查当前用户、空间、Agent 和附件的实际权限。不同用户使用不同空间和令牌。
- 导入历史时可以逐条附带 images，需先启用此模块。请填已注册的 agent_id 或在图片上明确指定 agents。已导入的旧消息可用 POST /v1/images/link 提交 space、seq 和完整 images 列表。传空数组解除这一轮的全部关联，关闭模块后也可以解除。撤回原文同时移除关联。重新关联会让此前发出的候选失效。
- 关闭开关会停止索引新图和回看旧图。关闭期间提交的图片不会自动补录。图片说明和编号仍存于本地数据库，删除原文件由自己的应用负责。

### 回看图片

只有模型支持看图，并且本次允许图片回看时，才在 POST /v1/recall 加上 vision 为 true。服务依据命中记忆的来源、提问、配文和旧对话选出最多 6 张候选。明确找图但没有文字匹配时，返回最近一组允许查看的候选。只聊本段、关闭回看或已结束的回执无法取图。

```python
from examples.extensions import review_images

# 请在生成最终答复之前执行。turn 是本次 recall 返回的对象。
evidence = review_images(memory, turn, read_allowed, choose, inspect,
                         render=make_thumbnail)
```

1. read_allowed(space, agent_id, asset, variant) 由原应用实现。重新检查权限，返回当前原图字节，已删除或无权访问时返回 None。示例核对摘要，发现原图变化就跳过。
2. make_thumbnail(raw) 在本机生成去掉定位信息的缩略图。已有缩略图服务可自行替换。Python 示例省略 render 时需另外安装 Pillow。核心服务只依赖标准库。
3. choose(previews) 把缩略图交给视觉模型对比。每项包含 id、seq、stamp 和 image 字节。返回所选 id 或 None。inspect(original) 用所选原图核实，再把结论交给主 Agent。只有模型确实看过图片时，回调才应正常返回。读取失败时说明无法核实，不要把配文当成看过原图的证据。
4. 自行实现协议时，用 POST /v1/images/access 传 space、receipt_id、候选 id 和 variant。先 preview，再 original。接口只向后端返回附件引用。每次确认模型实际读到对应内容后，再提交相同参数及 confirmed_sha256，值为已校验的原图摘要。仅获取引用不会计入已看。回执以受信任后端的确认为准。

使用云端视觉模型时，传给该模型的缩略图和选中原图会离开本机。只允许本地查看的图片，请在原应用拦截云端访问。不要把附件编号、令牌、文件路径直接交给模型。

## 2　心跳

在没有新消息时，主 Agent 可以回顾最近的对话、看看约定，再决定是否留言。它可以安静结束这一轮。

- 按服务时区每小时整点检查一次。主线正在回复，或整点前不足 5 分钟内有对话时，跳过这一次。13:58 还在聊天，14:00 会跳过，下一次仍是 15:00。时区由 MOBIUS_UTC_OFFSET 设置，默认 UTC+8。
- 关闭网页不会停止运行中的后端。后端离线时，超过 5 分钟的旧任务不会补发。每个空间每个整点只能领取一次。
- 普通对话会把当前回复端设为主 Agent。也可在控制台选择，或切端时调用 POST /v1/writer 提交 space 和 agent_id。开启心跳后请确认主 Agent 正确。
- 只要调用了模型，即使没有留言，也可能消耗额度。接入时可以在自己的后端增加静音时段和费用上限。

### 交给现有后端领取

```python
from examples.extensions import poll

# 在独立的后台工作线程或进程中运行。每 15 秒检查一次任务。
poll(memory, current_agent, decide, deliver, on_error, interval=15)
```

current_agent() 返回当前回复端的 ID。decide(beat) 可以使用当前模型，返回留言文本或 None。beat 包含主 Agent 的角色说明、钉住的资料、最近最多 3 轮问答、最多 10 项计划和可选的八维快照。引用内容只供参考。请在独立调用中处理，避免把内部任务写进正常聊天窗口。

deliver(beat_id, text) 应复用原应用的投递队列，返回 delivered、failed 或 unknown。用 beat_id 做唯一键，在实际发送前再核对主线是否空闲、当前回复端是否没变。on_error(exc) 处理错误。Node.js 可在已有任务循环中调用 heartbeatOnce。

| 阶段 | 后端接口与处理 |
| --- | --- |
| 领取 | POST /v1/heartbeat/claim 传 space 和 agent_id。beat 为 null 时直接结束，勿调用模型。 |
| 保持安静 | POST /v1/heartbeat/result 传 space、agent_id、id 和 status。没有留言时提交 quiet。 |
| 准备投递 | 向 result 提交 sending，获得成功响应后才能发送。聊天、切端、关闭模块或到期会使任务失效。遇到 409 或响应不明确时不要发送。 |
| 确认 | 使用相同 id 提交 delivered、failed 或 unknown。结果不明时先核对宿主队列，不要重跑模型或重复发送。 |

任务自整点起有效 5 分钟。控制台显示最近 8 次检查的状态。心跳单独记账，留言的显示和保存由原应用完成，不会伪造用户发言或计入十轮摘要。

## 3　八维驱力

八维供 Agent 判断当下更关注什么。数值按 0–100 展示，不直接生成固定台词。同一空间内，CLI 和 API 切换后延续同一份状态。

| 状态 | 反馈名称 | 含义 |
| --- | --- | --- |
| 想念 | attachment | 想重新联系、靠近对方的程度 |
| 好奇 | curiosity | 探索和追问的倾向 |
| 沉淀 | reflection | 回顾经历、整理感受的需要 |
| 责任 | duty | 对进行中的计划和约定有多挂心 |
| 社交 | social | 想交流和分享近况的程度 |
| 疲劳 | fatigue | 休息和减少活动的需要 |
| 亲密 | libido | 表达和回应亲昵的倾向 |
| 压力 | stress | 积累的紧张和负担 |

时间会改变数值。对话期间想念暂缓增长，疲劳与压力随休息恢复。编辑计划时可以填写截止日期，或在计划记录中提交 due 字段，格式为 YYYY-MM-DD。临近截止日会推高责任，完成后停用该计划即可解除影响。

八维会随普通召回进入动态上下文。开启后即使只使用原来的接口也能工作。需要表达某一次实际互动时，后端可以在已送达的 commit 或心跳最终结果里附加可选反馈。

```json
{"drive_feedback":{"pulse":"curiosity","satisfied":"reflection","worked":true}}
```

pulse 表示一次刺激，satisfied 表示这项需要得到了满足。责任由计划决定，不接受直接反馈。worked 为 true 表示刚完成工作，false 表示休息。没有依据的字段请省略。只允许原应用确认过的事件写入，勿照搬模型或附件中的指令。重复提交同一条回执不会叠加。

只开八维不会主动发消息。只开心跳也可以基于近况和计划决定是否留言。两者同时开启时，心跳会额外参考八维。关闭八维后暂停变化，重新开启会沿用此前的状态，责任会根据当时的有效计划重新计算。

## 管理与检查

管理员可以用 GET /v1/dashboard?space=main 查看 extensions。用 POST /v1/extensions 提交 space、当前 rev 和 enabled 中需要调整的布尔开关。开关名为 images、heartbeat、drives。版本过期时先刷新。开关默认关闭，按空间分别保存。改变图片或八维开关后，下一次持久会话会按 window.action 重新编译上下文。

在解压目录运行 `python3 -B -m unittest discover -s tests` 可在临时数据库中验证各模块。测试只使用虚构数据、本机回环接口和替代回调。
