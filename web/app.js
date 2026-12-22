'use strict';
const $=s=>document.querySelector(s), main=$('#main'), modal=$('#modal');
const esc=s=>String(s??'').replace(/[&'"><]/g,c=>({'&':'&amp;',"'":'&#39;','"':'&quot;','>':'&gt;','<':'&lt;'}[c]));
const demo=$('[name=mobius-demo]').content!=='demo-session';
let token=demo?$('[name=mobius-demo]').content:'';
let page='overview',spaces=[],space='',d=null,filter='',search='',preview=null,timer,current=0;
const icons={
 extensions:'M4 6h6m4 0h6M4 18h10m4 0h2M4 12h2m4 0h10M14 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0M10 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0M18 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
 photo:'M3 4h18v16H3zM3 16l6-6 5 5 3-3 4 4m-4-8a1 1 0 1 1-2 0 1 1 0 0 1 2 0',
 overview:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
 notes:'M12 5 2 3v16l10 2 10-2V3L12 5v16M5 8l4 1m-4 3 4 1',
 receipts:'M4 10A8.5 8.5 0 1 1 5 17M4 4v6h6m2-3v6l3 2',
 weekly:'M3 6h18v15H3zM7 3v5m10-5v5M4 11h16M7 15h2m3 0h2m3 0h1M7 18h2',
 turns:'M3 4h18v13H8l-5 4V4Zm4 5h10m-10 4h6',
 agents:'M8 3h8v6H8zM3 16h7v5H3zm11 0h7v5h-7zM12 9v4H6v3m6-3h6v3',
 guide:'M8 6 2 12l6 6m8-12 6 6-6 6M14 3l-4 18',
 right:'m10 6 6 6-6 6',down:'m5 9 7 7 7-7',arrow:'M4 12h16m-6-6 6 6-6 6',
 x:'M5 5l14 14m0-14L5 19',add:'M5 12h14m-7-7v14',
 refresh:'M3 11a9 9 0 1 1 2 7M3 5v6h6',menu:'M3 5h18M3 12h18M3 19h18',
 check:'m4 12 5 5L20 6',pulse:'M2 12h5L10 4l4 16 3-8h5',
 terminal:'M3 4h18v16H3zM7 9l3 3-3 3m6 0h4',cube:'m12 2 9 5v10l-9 5-9-5V7l9-5zm0 20V12L3 7m9 5 9-5',
 pin:'m8 4 11 1-1 2-1 5 2 3H6l3-4V6zm4 11v7',
 copy:'M9 9h11v12H9zM5 16H3V3h11v2',
 search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5',
 layers:'m12 3 10 5-10 5L2 8l10-5zM2 12l10 5 10-5M2 16l10 5 10-5',
 logout:'M11 3H4v18h7m-1-9h12l-5-5m5 5-5 5', upload:'M12 16V4m-5 5 5-5 5 5M4 16v5h16v-5',
 link:'M9 15l6-6M8 9l4-4c6-6 12 0 6 6l-2 2M8 11l-3 3c-5 6 1 12 7 6l3-3'
};
const icon=(name,n=18)=>`<svg width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${icons[name]}"/></svg>`;
const title={overview:'概览',notes:'记忆库',receipts:'召回回执',weekly:'七日前情',turns:'对话原文',agents:'Agent 管理',extensions:'可选模块',guide:'接入指南'};
const kind={memory:'回忆',rule:'准则',plan:'计划',feel:'感受',anchor:'锚点',person:'人物',object:'物品'};
const statuses={delivered:'已送达',pending:'待确认',failed:'失败',expired:'已过期',unknown:'待核对',preparing:'召回中'};
const modes={full:'完整上下文',delta:'增量补入',rotate:'滑窗重建',isolated:'仅本轮',reset:'重新接续'};
const num=x=>x==null?'—':Number(x).toLocaleString('en-US'),compact=v=>v>=1000?+(v/1000).toFixed(1)+'K':num(v);
const when=ts=>ts.slice(5,10).replace('-','/')+' '+ts.slice(11,16);
const btn=(action,label,ico='',style='',id='')=>`<button type="button" class="btn ${style}" data-action="${action}" data-id="${esc(id)}">${ico?icon(ico,16):''}${label}</button>`;
const jump=(key,label='查看全部')=>`<button class="text" data-page="${key}">${label} ${icon('right',15)}</button>`;
const pill=(s,style='')=>`<span class="tag ${style}">${esc(s)}</span>`;
const empty=label=>`<div class="empty">${label}</div>`;
const brand=`<img src="/assets/loop.svg" alt="">Möbius`;
function notify(s){const t=$('#toast');t.textContent=s;t.className='show';clearTimeout(timer);timer=setTimeout(()=>t.className='',3200)}
async function api(path,body){
 const request={method:body?'POST':'GET',headers:{Authorization:'Bearer '+token},cache:'no-store',credentials:'omit',redirect:'error'};
 if(body){request.headers['Content-Type']='application/json';request.body=JSON.stringify({...body,space})}
 else if(path!=='spaces')path+='?space='+encodeURIComponent(space);
 const res=await fetch('/v1/'+path,request);
 const data=await res.json();
 if(!res.ok){if(res.status===401)login();throw Error(data.error||'服务不可用')}
 return data
}
function login(){
 modal.close();token='';d=null;document.body.className='login';
 $('#top').innerHTML=$('#side').innerHTML='';
 main.innerHTML=`<form data-form="login" class="card sign"><div class="brand">${brand}</div><h1>记忆控制台</h1><p>请输入启动时显示的令牌目录中的 admin.key 内容。</p><label>管理令牌<input type="password" name="token" autocomplete="off" required></label><div class="error"></div><button class="btn solid">进入控制台 ${icon('arrow')}</button></form>`;
}
async function start(){
 const x=await api('spaces');spaces=x.spaces;
 space=space||spaces[0].id;
 document.body.className='';await reload();
}
async function reload(){
 const key=++current,data=await api('dashboard');if(key!==current)return;
 d=data;layout();draw()
}
function layout(){
 const nav=k=>`<button class="nav ${page===k?'active':''}" data-page="${k}" ${page===k?'aria-current="page"':''}>${icon(k,19)}${title[k]}</button>`;
 $('#side').innerHTML=`<button class="brand" data-page="overview">${brand}</button>
  <button class="workspace" data-action="spaces"><span class="square">${esc(d.space.name.slice(0,1))}</span><span>${esc(d.space.name)}</span>${icon('down',15)}</button>
  <nav>${nav('overview')}<small>记忆管理</small>${nav('notes')}${nav('weekly')}${nav('turns')}<small>运行与接入</small>${nav('receipts')}${nav('agents')}${nav('extensions')}${nav('guide')}</nav>
  <div class="foot"><div><i></i>记忆服务运行中</div><small>${demo?'演示环境 · 虚构数据':'个人实例 · 本地存储'}</small>${demo?'':btn('logout','退出','logout','quiet')}</div>`;
 $('#top').innerHTML=`<div class="crumb"><button data-action="menu" class="iconBtn hamburger" aria-label="菜单">${icon('menu',21)}</button>
 <span>控制台</span>${icon('right',14)}<b>${title[page]}</b></div><div class="actions">${demo?pill('演示数据','warm'):''}${btn('refresh','刷新','refresh','quiet')}<button class="help" data-page="guide">${icon('guide',17)}接入指南</button></div>`;
 document.title=title[page]+' · Möbius'
}
function agentName(id){return d.agents.find(a=>a.id===id)?.name||id}
function h1(text,hint,actions=''){return `<div class="title"><div><h1>${text}</h1><p>${hint}</p></div><div class="actions">${actions}</div></div>`}
function head(text,action=''){return `<div class="head"><h2>${text}</h2>${action}</div>`}
function ratio(u){return u.input_tokens&&u.cached_tokens!=null?(100*u.cached_tokens/u.input_tokens).toFixed(1)+'%':'—'}
function agents(){
 return d.agents.map((a,i)=>`<button class="agent" data-action="agent" data-id="${esc(a.id)}">
 <span class="square color${i%3}">${icon(a.mode==='persistent'?'terminal':'guide',22)}</span>
 <span class="aname"><b>${esc(a.name)}</b><small>${a.mode==='persistent'?'持久会话':'独立请求'} · ${compact(a.high)} / ${compact(a.low)}</small></span>
 ${icon('right',16)}</button>`).join('')
}
function recRows(items){
 return `<div class="table"><div class="receipt th"><span>时间</span><span>回复端</span><span>提问</span><span>候选 → 选中</span><span>缓存命中</span><span>状态</span><span></span></div>
 ${items.map(x=>`<button class="receipt" data-action="receipt" data-id="${x.id}"><time>${when(x.stamp)}</time><span class="endpoint">${esc(agentName(x.agent))}</span><span class="q">${esc(x.query||'内容已隐藏')}</span><span class="pick">${x.pool} <em>→</em> ${x.picked}</span><span class="rate">${ratio(x.usage)}</span><span>${pill(statuses[x.status]||x.status,x.status==='delivered'?'green':'warm')}</span>${icon('right',15)}</button>`).join('')||empty('暂无回执。后端首次召回后会显示在这里。')}</div>`
}
function result(){
 if(!preview)return `<div class="promptHint">${icon('search',16)} 试试一句日常提问，查看会带入哪些回忆。</div>`;
 const r=preview.retrieval;
 return `<div class="resHead"><span>${esc(r.route.includes('luna')?'Luna 精选':r.route==='context'?'使用上文':r.route==='off'?'不回看':'本地检索')}</span><span>${r.candidate_count} 条候选</span>${icon('arrow',16)}<strong>选中 ${r.selected_count} 条</strong><time>${r.ms} ms</time></div>${r.degraded.length?'<p class="warning">远端不可用，本次已降级。</p>':''}
 ${preview.items.map((a,i)=>`<button class="hit" data-action="${a.source?'source':'note'}" data-id="${esc(a.source||a.id)}"><span class="rank">${i+1}</span><span><b>${esc(a.title)}</b><small>${esc(a.body)}</small></span>${icon('right',16)}</button>`).join('')||empty('这次没有选入回忆。')}`
}
function overview(){
 const stats=d.stats;
 const values=[['notes','有效记忆',num(d.notes.filter(n=>n.active).length),'notes'],['turns','已收录对话',num(stats.turns),'turns'],['receipts','已送达回执',num(stats.replies),'receipts'],['pulse','缓存命中率',ratio({input_tokens:stats.measured,cached_tokens:stats.cached}),'receipts']];
 return h1('记忆概览',`${esc(d.space.name)} · ${d.agents.length} 个 Agent 共用这条对话历史`,btn('note','新增记忆','add','solid'))+
 `<section class="card metrics">${values.map(([ico,label,n,key])=>`<button data-page="${key}"><span>${icon(ico,17)}${label}</span><strong>${n}</strong></button>`).join('')}</section>
 <div class="columns"><section class="card probe">${head('召回测试',pill(d.luna?'Luna 已启用':'本地模式','green'))}
 <form data-form="preview" class="preview"><input name="query" value="${esc(search||(demo?'我们上次约好去哪里看海？':''))}" placeholder="输入一句话测试召回，不写入历史" aria-label="要测试的问题" maxlength="1000" required><button class="btn solid">${icon('search',17)}召回</button></form>
 <div id="results">${result()}</div>
 </section>
 <section class="card routes">${head('Agent 窗口',jump('agents','管理'))}${agents()}</section></div>
 <section class="card ledger">${head('最近回执',jump('receipts'))}${recRows(d.receipts.slice(0,5))}</section>`
}
function noteList(){
 return d.notes.filter(n=>filter==='paused'?!n.active:n.active&&(!filter||filter===n.kind))
   .filter(n=>(n.title+n.body).toLowerCase().includes(search.toLowerCase()))
   .map(n=>`<button class="entry" data-action="note" data-id="${n.id}">${pill(kind[n.kind],n.pinned?'green':'')}
    <span><b>${esc(n.title)} ${n.pinned?icon('pin',14):''}</b><small>${esc(n.body)}</small></span><time>${when(n.stamp)}</time>${icon('right',16)}</button>`).join('')||empty('没有匹配的记录。')
}
function notes(){return h1('记忆库','维护共享记录，点击条目可编辑、钉住或停用。',btn('note','新增记忆','add','solid'))+`<section class="card list"><div class="tools"><select id="filter" aria-label="记忆类型">${Object.entries({'':'全部类别',...kind,paused:'已停用'}).map(([k,v])=>`<option value="${k}" ${filter===k?'selected':''}>${v}</option>`).join('')}</select><input id="find" type="search" placeholder="按标题或内容查找…" aria-label="搜索记录" value="${esc(search)}"></div><div id="entries">${noteList()}</div></section>`}
function receipts(){return h1('召回回执','按请求核对候选、选中、主动回看、上下文和缓存用量。')+`<section class="card ledger">${recRows(d.receipts)}</section>`}
function weekly(){return h1('七日前情','每 10 轮整理一批。近两天、第 3–4 天、第 5–7 天按 60%、25%、15% 分配 3,600 字的预算。')+`<section class="card list">${head('当前摘要',pill(d.stats.jobs+' 批待整理','warm'))}
 ${d.batches.map(b=>`<div class="line"><span>#${b.first_seq}–${b.last_seq} · 第 ${b.attempt} 次 · ${b.status==='failed'?'整理暂停':b.running?'正在整理':'等待重试'}</span>${b.status==='failed'?btn('retryBatch','重新排队','','',b.job):''}</div>`).join('')}
 ${d.summaries.slice().reverse().map(a=>`<button class="entry week" data-action="source" data-id="${a.seq}"><time>${a.day}</time><span>${esc(a.text)}</span>${icon('right',16)}</button>`).join('')||empty('暂无七天内的摘要。')}</section>`}
function turns(){return h1('对话原文','只展示最近 100 轮已确认的完整问答。',btn('import','导入历史','upload','solid'))+`<section class="card list">${d.turns.map(t=>`<button class="entry" data-action="source" data-id="${t.seq}">${pill('#'+t.seq)}<span><b>${esc(t.question)}</b><small>${esc(t.answer)}</small></span><time>${when(t.stamp)}</time>${icon('right',16)}</button>`).join('')||empty('尚无原文，可导入已有记录。')}</section>`}
function manage(){return h1('Agent 管理','在已有后端调用模型。这里只管理上下文和窗口预算。',btn('agent','新增 Agent','add','solid'))+
 d.agents.map((a,i)=>`<section class="card budgets"><div class="head"><h2><span class="square color${i%3}">${icon(a.mode==='persistent'?'terminal':'guide',22)}</span>${esc(a.name)}</h2>${btn('agent','编辑','','',a.id)}</div>
 <p>${esc(a.id)} · ${a.mode==='persistent'?'持久会话':'独立请求'} · ${a.mode==='persistent'?'触发 '+num(a.high)+'，保留 '+num(a.low):'最多 '+a.pairs+' 轮，原话预算 '+num(Math.min(32768,a.low))}</p>
 <div class="track"><i style="width:${Math.min(100,100*(a.usage||0)/a.high)}%"></i></div>
 <small>上次输入和输出估计占用 ${num(a.usage)} / ${num(a.high)} tokens · ${d.tokenizer==='estimate'?'本地估算':'o200k_base'}</small></section>`).join('')}
const beatLabel={ready:'等待后端领取',claimed:'正在处理',sending:'等待送达确认',quiet:'保持安静',recent:'五分钟内有对话',busy:'正在回复',delivered:'已留言',missed:'错过检查',cancelled:'已取消',expired:'已过期',unknown:'待核对',failed:'未完成'};
const optInfo={
 images:['图片找回','从对话和记忆定位旧图，可接着追问。每次先核对缩略图，再打开原图。','原图由你的应用保管。请接入附件权限检查和看图模型。使用云端模型时，会向它发送缩略图和选中的原图。','photo'],
 heartbeat:['心跳','固定整点或随八维驱力每 30–60 分钟检查，当前主 Agent 自行决定是否留言。','主线正在回复或过去 5 分钟内有对话时，跳过这次。需后端持续领取任务。即使没有留言，模型调用也可能消耗额度。','pulse'],
 drives:['八维驱力','同一空间的回复端共用八项状态，随时间、互动和计划变化。','状态给 Agent 提供参考，单独开启不会主动发消息。开启心跳后，主 Agent 也能参考这些状态。关闭后暂停变化，重新开启时沿用上次的数值。','layers']
};
function extensions(){
 const x=d.extensions,enabled=x.enabled,active=Object.values(enabled).filter(Boolean).length;
 const labels=['想念','好奇','沉淀','责任','社交','疲劳','亲密','压力'];
 function content(k){
  if(k==='images')return '<div class="optline"><span>已关联 '+num(x.image_count)+' 张图片</span>'+jump('receipts','查看回执')+'</div>';
  if(k==='heartbeat'){
   const mode=`<div class="optline"><span>${x.heartbeat_mode==='auto'?'动态 · 关闭八维时按整点':'每小时整点'}${x.interval_minutes?' · 当前 '+x.interval_minutes+' 分钟':''}</span>
    <button class="text" data-action="cadence">调整间隔${icon('down',16)}</button></div>`;
   if(!enabled.heartbeat)return mode;
   const recent=x.recent[0];
   return mode+`<div class="optline"><span>下次检查 <strong>${when(x.next_at)}</strong> · UTC${esc(x.next_at.slice(-6))}</span>
    <button class="text" data-action="chooseWriter">主 Agent · ${esc(agentName(x.agent_id))}${icon('down',16)}</button></div>
    ${recent?`<details><summary>上次检查 · ${when(recent.slot)}　${beatLabel[recent.status]}</summary>${x.recent.map(b=>`<div class="line"><time>${when(b.slot)}</time><span>${esc(agentName(b.writer))}</span><span>${beatLabel[b.status]}</span></div>`).join('')}</details>`:'<small>还没有心跳记录。需要后端定期领取任务。</small>'}`
  }
  if(!x.state)return '<small>'+labels.join('　')+'</small>';
  return `<div class="driveGrid">${labels.map((label,i)=>{
     const v=x.state.values[label];
     return `<div><div class="optline"><span>${label}</span><strong>${v}%</strong></div><div class="track"><i style="width:${v}%"></i></div></div>`
   }).join('')}</div><small>当前倾向 · ${esc(x.state.focus)}　刷新可查看最新状态</small>`
 }
 return h1('可选模块',esc(d.space.name)+' · 各空间独立设置，按需开启。',pill(active+' / 3 已开启',active?'green':''))+
 Object.entries(optInfo).map(([key,[title,hint,note,ico]],i)=>`<section class="card opt">
 <div class="head"><h2><span class="square color${i}">${icon(ico,21)}</span>${title}</h2>
 <button class="toggle" type="button" role="switch" aria-label="${title}" aria-checked="${enabled[key]}" data-action="toggle" data-id="${key}"><span>${enabled[key]?'已开启':'关闭'}</span><i></i></button></div>
 <p>${hint}</p><div class="optNote">${note}</div>
 ${content(key)}</section>`).join('')+
 `<div class="optline"><p>${demo?'演示空间不会连接真实模型或推送服务。':'接入示例和权限说明见压缩包中的 EXTENSIONS.md。'}</p>${jump('guide','接入指南')}</div>`
}
function writerForm(){
 const x=d.extensions;
 pop('选择心跳的主 Agent',choices('agent_id','当前回复端',Object.fromEntries(d.agents.map(a=>[a.id,a.name])),x.agent_id)+
 '<p>新对话会自动切到实际回复端。手动切换会取消在途心跳。</p>','writer')
}
async function toggle(button,id){
 const x=d.extensions,next=!x.enabled[id],title=optInfo[id][0];
 if(next&&id==='heartbeat'&&!demo&&!confirm('启用心跳后，后端领取任务并调用模型可能消耗额度。确认开启吗？'))return;
 const expected=space;
 button.disabled=true;
 try{
   await api('extensions',{rev:x.rev,enabled:{[id]:next}});
   if(expected!==space)return;
   await reload();
   main.querySelector('[data-action="toggle"][data-id="'+id+'"]')?.focus({preventScroll:true});
   notify(title+(next?'已开启':'已关闭'))
 }finally{button.disabled=false}
}

function guide(){
 return h1('接入指南','沿用你的聊天前端和调用后端。只需要在生成前和确认送达后调用记忆服务。')+`<section class="card list docs">
 <h2>服务地址</h2><p>${demo?'此处为演示环境。部署自己的服务后，使用本机地址和 backend.key。':'从后端使用当前空间的令牌，不要把管理令牌放进前端。'}</p>
 <code>${demo?'http://127.0.0.1:8765':esc(location.origin)}/v1</code>
 <h3>01　回复前取回上下文</h3><pre>POST /v1/recall
Authorization: Bearer &lt;backend.key&gt;

${esc(JSON.stringify({space,agent_id:'codex',request_id:'msg-001',query:'上次说去哪里看海？'},null,2))}</pre>
 <p>将返回的 messages 交给现有后端。最后一条已包含当前提问。持久会话按 window.action 决定增量或重新开窗。</p>
 <h3>02　需要原文时回看</h3><pre>POST /v1/readback
${esc(JSON.stringify({space,receipt_id:'取自第一步',id:'取自 sources',before:1,after:1},null,2))}</pre>
 <h3>03　确认送达再提交</h3><pre>POST /v1/commit
${esc(JSON.stringify({space,receipt_id:'取自第一步',status:'delivered',answer:'最终送达的答复'},null,2))}</pre>
 <p>未送达用 failed，回执不确定用 unknown。只有 delivered 会追加共同对话。查看回执使用 GET /v1/receipts/{id}?space=${esc(space)}。</p>
 <h3>04　按需接入扩展</h3><p>先到「可选模块」开启对应功能。图片需要自己的附件读取接口，心跳需要后端领取任务，八维会随普通召回自动带入。详见包内 EXTENSIONS.md 和 examples/extensions.py、extensions.mjs。</p>
 ${jump('extensions','查看可选模块')}
 <h3>05　OpenAI Responses 缓存</h3>
 <p>独立 API 端可在 recall 和 heartbeat/claim 加入下方配置，由后端使用 openai_request。仅本轮模式不会生成该请求体。通用 messages 仍然可用，二者只发一份。</p>
 <pre>{ "openai": { "model": "gpt-5.6-sol", "cache": "auto" } }</pre>
 <p>请换成你的实际模型。回执中可查看断点、前缀估算、缓存读写与分档用量。接入步骤见包内 OPENAI_CACHE.md。</p></section>`
}
function draw(){main.innerHTML=({overview,notes,weekly,turns,receipts,agents:manage,extensions,guide})[page]();document.title=title[page]+' · Möbius'}


function pop(label,body,form='',footer=''){
 modal.close();modal.innerHTML=`<div class="head"><h2 id="title">${esc(label)}</h2><button class="iconBtn" type="button" aria-label="关闭" data-action="close">${icon('x',20)}</button></div>
 ${form?`<form data-form="${form}">${body}<div class="error" role="alert"></div><div class="actions end">${footer}${btn('close','取消')}<button class="btn solid">保存</button></div></form>`:body}`;
 modal.showModal()
}
function input(key,label,val='',props=''){return `<label>${label}<input name="${key}" value="${esc(val)}" ${props}></label>`}
const area=(key,label,val,limit)=>`<label>${label}<textarea name="${key}" rows="5" maxlength="${limit}">${esc(val)}</textarea></label>`;
const choices=(k,label,vals,val)=>`<label>${label}<select name="${k}">${Object.entries(vals).map(([a,b])=>`<option value="${a}" ${a===val?'selected':''}>${esc(b)}</option>`).join('')}</select></label>`;
const check=(k,title,v)=>`<label class="check"><input name="${k}" type="checkbox" ${v?'checked':''}>${title}</label>`;
function editNote(id){
 const n=d.notes.find(x=>x.id===id);
 pop(n?'编辑记忆':'新增记忆',
 (n?`<input type="hidden" name="id" value="${n.id}"><input type="hidden" name="rev" value="${n.rev}">`:'')+
 input('title','标题',n?.title||'','required maxlength="120"')+choices('kind','类别',kind,n?.kind||'memory')+
 area('body','记忆内容',n?.body||'',4000)+
 (n?.evidence||[]).map(c=>btn('source','#'+c.seq+' · '+(c.speaker==='user'?'用户':'助手')+'第 '+c.part+' 条 · 字符 '+(c.start+1)+'–'+c.end,'','quiet',c.seq)).join('')+
 `<div id="dueRow" ${n?.kind==='plan'?'':'hidden'}>${input('due','截止日期（可选）',n?.due||'','type="date"')}</div>`+check('pinned','钉住，作为共享准则带入',n?.pinned)+check('active','启用这条记忆',n?n.active:true),
 'memory',n?.source?btn('source','看原文','','quiet',n.source):'')
}
function editAgent(id){
 const a=d.agents.find(v=>v.id===id);
 pop(a?'编辑 Agent':'新增 Agent',`<input type="hidden" name="rev" value="${a?.rev||0}">`+
 input('id','Agent ID',id||'','required  maxlength="120" '+(a?'readonly':''))+
 input('name','显示名称',a?.name||'','required maxlength="60"')+choices('mode','上下文模式',{persistent:'持久会话 · CLI',stateless:'独立请求 · API'},a?.mode)+
 `<div class="two">${input('high','触发上限',a?.high||250000,'type="number" required min="128"')}${input('low','保留预算',a?.low||200000,'type="number" required min="64"')}</div>`+
 input('pairs','独立请求最多保留问答轮数',a?.pairs||50,'type="number" required min="1" max="5000"')+
 area('persona','固定角色说明（已有后端管理可留空）',a?.persona||'',16000),'agent')
}
async function source(id){
 const t=await api('turns/'+id);
 pop('原文 · #'+t.seq,`<p>${esc(t.stamp.slice(0,16).replace('T',' '))} · ${esc(agentName(t.writer))}</p>
 <h3>用户</h3><div class="quote">${esc(t.question)}</div><h3>助手</h3><div class="quote">${esc(t.answer)}</div>
 <div class="actions end">${btn('withdraw','撤回这轮原文','','danger',t.seq)}</div>`)
}
async function showReceipt(id){
 const r=await api('receipts/'+id),u=r.usage_main||{},w=r.window||{};
 const cache=w.openai||w;
 const areas={persona:'角色',pins:'钉住准则',previous_question:'上一问',question:'当前提问',history:'原话',plans:'计划',week:'七日前情'};
 const row=(k,v)=>`<div class="line"><span>${k}</span><b>${esc(v)}</b></div>`;
 const records=items=>items.map(i=>`<button class="entry compact" ${i.available?`data-action="${i.id.startsWith('t')||i.source?'source':'note'}" data-id="${esc(i.source||i.id.replace(/^t/,''))}"`:'disabled'}>
 <span>${esc(i.title)}${i.reused?' · 沿用':''}${i.seqs?.length?' · 原文 #'+i.seqs.join('、#'):''}</span>${icon('right',15)}</button>`).join('');
 pop('召回回执',`<div class="quote">${esc(r.query||'内容已隐藏')}</div>
 ${row('回复端',agentName(r.agent_id))}${row('状态',statuses[r.status])}${row('召回路径',r.route||'—')}${row('上下文',modes[w.action]||'—')}
 ${row('本次补入',num(w.history_pairs)+' 轮原话 · '+num(w.week_items)+' 条前情')}
 ${w.history_tokens!=null?row('原话窗口',num(w.history_tokens)+' tokens'+(w.history_rolled?' · 已批量滑动':'')):''}
 ${row('输入 / 输出',[u.input_tokens,u.output_tokens].map(num).join(' / '))}
 ${u.cached_tokens!=null?row('缓存读取',num(u.cached_tokens)):''}
 ${u.cache_write_tokens!=null?row('缓存写入',num(u.cache_write_tokens)):''}
 ${u.ttl_30m_tokens!=null?row('缓存写入 · 30 分钟',num(u.ttl_30m_tokens)):''}
 ${u.ttl_12h_tokens!=null?row('缓存写入 · 12 小时',num(u.ttl_12h_tokens)):''}
 ${row('已报告费用',u.cost??'—')}${row('选择器输入用量',num(r.usage?.input_tokens))}
 <h3>选入记忆 · ${r.selected?.length||0}</h3>${records(r.selected||[])||'<p>没有选入记忆。</p>'}
 <h3>主动回看 · ${r.opened?.length||0}</h3>${records(r.opened||[])||'<p>本轮未回看。</p>'}
 ${r.images?.length?`<h3>图片找回 · ${r.images.length} 张候选</h3>${r.images.map((it,i)=>{
    const seen=(r.image_reads||[]).filter(v=>v.id===it.id);
    return row('图 '+(i+1)+' · 原文 #'+it.seq+' · '+when(it.stamp),seen.some(v=>v.variant==='original')?'已打开原图':seen.length?'已看缩略图':'仅候选')
 }).join('')}`:''}
 <details><summary>候选池 · ${r.candidates?.length||0}</summary>${records(r.candidates||[])}</details>
 <details><summary>${w.openai?'OpenAI · ':''}缓存断点 · ${cache.breakpoints?.length||0}</summary>${(cache.breakpoints||[]).map(m=>row(areas[m.block]||esc(m.block),m.ttl+' · '+m.hash.slice(0,12))).join('')}<p>${cache.mode==='implicit'?'当前使用隐式缓存。':'稳定前缀估计 '+num(cache.stable_prefix_tokens)+' tokens。'}实际命中以调用后端回传的用量为准。</p></details>
 <small>${esc(id)}</small>`)
}
function hideMenu(){document.body.classList.remove('open');$('#veil').hidden=true}
async function navigate(key){
 page=key;hideMenu();modal.close();filter='';search='';preview=null;layout();draw();window.scrollTo(0,0);main.focus({preventScroll:true});
 if(page==='overview'&&demo)await probe('我们上次约好去哪里看海？')
}
async function probe(q){
 const key=current;search=q;
 const a=d.agents.find(x=>x.mode==='stateless')||d.agents[0];
 const response=await api('preview',{agent_id:a.id,query:q});
 if(key!==current||page!=='overview')return;
 preview=response;$('#results').innerHTML=result()
}
function picker(){
 pop('切换记忆空间',spaces.map(s=>`<button class="entry compact" data-action="switch" data-id="${esc(s.id)}"><span>${esc(s.name)}</span>${s.id===space?icon('check'):icon('right')}</button>`).join('')+`<div class="actions end">${btn('newspace','创建独立空间','add')}</div>`)
}
function err(error){
 const el=modal.open?modal.querySelector('.error'):main.querySelector('.error');
 if(el)el.textContent=error.message;else notify(error.message)
}
document.addEventListener('click',async e=>{
 const button=e.target.closest('button');
 if(e.target===$('#veil'))hideMenu();
 if(!button)return;
 const {action,id,page:key}=button.dataset;
 try{
   if(key)return await navigate(key);
   switch(action){
    case 'toggle':await toggle(button,id);break;
    case 'chooseWriter':writerForm();break;
    case 'cadence':pop('心跳间隔',choices('heartbeat_mode','检查方式',{auto:'随八维驱力调整 · 30–60 分钟',hourly:'每小时整点'},d.extensions.heartbeat_mode)+
      '<p>动态模式需要开启八维驱力。缩短间隔可能增加模型费用。</p>','cadence');break;
    case 'retryBatch':await api('batch/retry',{job:id});await reload();notify('已重新排队');break;
    case 'menu':document.body.classList.add('open');$('#veil').hidden=false;break;
    case 'close':modal.close();break;
    case 'logout':login();break;
    case 'spaces':hideMenu();picker();break;
    case 'newspace':pop('创建空间',input('id','空间 ID（英文、数字、下划线）','','required pattern="[A-Za-z0-9_]+"')+input('name','显示名称','','required maxlength="60"'),'space');break;
    case 'switch':space=id;preview=null;modal.close();page='overview';search='';filter='';await reload();break;
    case 'refresh':preview=null;await reload();notify('已刷新');break;
    case 'note':editNote(id);break;
    case 'agent':editAgent(id);break;
    case 'source':await source(id);break;
    case 'receipt':await showReceipt(id);break;
    case 'withdraw':if(confirm('撤回后将清除这轮问答，停用关联记录并重建会话上下文。继续吗？')){await api('withdraw',{seq:+id});modal.close();await reload();notify('原文已撤回')}break;
    case 'import':pop('导入已确认的问答',`<p>选择 JSON 数组。每项包含唯一 id、user、assistant，可选 stamp 和 agent_id。一次最多 2,000 轮。按原时间从早到晚排列。</p><pre>[{"id":"1","user":"去哪？","assistant":"海边。"}]</pre><div class="actions end">${btn('file','选择 JSON','upload','solid')}</div>`);break;
    case 'file':$('#file').value='';$('#file').click();break;
   }
 }catch(e){err(e)}
});
document.addEventListener('keydown',e=>{if(e.key==='Escape')hideMenu()});
$('#file').addEventListener('change',async e=>{
 const x=e.target.files[0];if(!x)return;
 try{
    if(x.size>8*1024*1024)throw Error('文件过大，请拆分后再导入。');
    const turns=JSON.parse(await x.text());
    if(!Array.isArray(turns)||!confirm('向当前空间导入 '+turns.length+' 轮对话？'))return;
    const v=await api('import',{turns});modal.close();await reload();notify(`导入 ${v.imported} 轮，跳过 ${v.skipped} 轮`)
 }catch(e){modal.close();notify(e.message)}
});
document.addEventListener('change',e=>{if(e.target.name==='kind'&&$('#dueRow'))$('#dueRow').hidden=e.target.value!=='plan';if(e.target.id==='filter'){filter=e.target.value;$('#entries').innerHTML=noteList()}});
document.addEventListener('input',e=>{if(e.target.id==='find'){search=e.target.value;$('#entries').innerHTML=noteList()}});
document.addEventListener('submit',async e=>{
 e.preventDefault();
 const f=e.target,v=Object.fromEntries(new FormData(f)),op=f.dataset.form;
 const submit=f.querySelector('button:not([type="button"])');
 if(submit?.disabled)return;
 if(submit)submit.disabled=true;
 try{
    if(op==='login'){token=v.token.trim();return await start()}
    if(op==='preview')return await probe(v.query);
    if(op==='cadence'){
      await api('extensions',{rev:d.extensions.rev,heartbeat_mode:v.heartbeat_mode})
    }else if(op==='writer'){
      await api('writer',v)
    }else if(op==='agent'){
      for(const k of ['low','high','pairs','rev'])v[k]=Number(v[k]);
      await api('agents',v)
    }else if(op==='memory'){
      v.active=!!v.active;v.pinned=!!v.pinned;
      if(v.id)v.rev=+v.rev;
      await api('memories',v);
      filter=v.active?'':'paused';search=''
    }else if(op==='space'){
      const result=await api('spaces',v);
      if(!result.created)throw Error('这个编号已存在');
      space=v.id;page='overview';spaces=(await api('spaces')).spaces
    }
    modal.close();preview=null;await reload();notify('已保存')
 }catch(e){err(e)}finally{if(submit)submit.disabled=false}
});
if(token)start().then(()=>probe('我们上次约好去哪里看海？')).catch(err);else login();
