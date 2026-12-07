"use strict";
function videoEvidence(item) {
  const text=item.transcript||state.transcripts?.items?.[item.id];
  if(!text)return '';
  return `<p class="candidate-note"><strong>${h(text.kind||'视频文本处理')}</strong> · ${h(text.message||'')} ${text.chars?' · '+h(text.chars)+' 字符':''}</p>${item.idea?.transcript_kind?`<p class="candidate-note">证据来自${h(item.idea.transcript_kind)}；请对照视频确认，语音转写可能听错。${Number.isFinite(item.idea.quote_seconds)?'引文约在 '+Math.floor(item.idea.quote_seconds)+' 秒处。':''}</p>`:''}`;
}
function videoTextPanel() {
  const value=state.transcripts||{};
  return `<section class="paper settings-panel"><h3>视频字幕与本地转写</h3><p class="muted">B站、YouTube 先尝试平台字幕，没有字幕再尝试公开音轨并在本机转写。抖音由0.3.0助手自动检索队列读取近期相关作品音轨，无需逐条选择；单条补充转写仍可选。不使用麦克风。每轮最多处理6条，每条不超过20分钟。原始时间仍按平台发布时间计算，旧作品不会变成今日新内容。</p><p class="muted">转写依赖：${value.installed?'已安装':'尚未安装'} · 语音模型：${value.speech_ready?'已就绪':'尚未下载'}。音频临时文件处理完会清理，文本与时间片段只留本机。</p><label class="check-label"><input id="video-text-enabled" type="checkbox" ${value.enabled?'checked':''}>更新日报时自动获取视频文本</label></section>`;
}
function filteredIdeas(candidates) {
  return (state.report?.items || []).filter(item => (candidates || item.idea) && (filter==="all" || item.tags?.includes(filter)) && (!search || [item.title_zh,item.title,item.creator,item.excerpt_zh,item.idea?.claim].join(" ").toLowerCase().includes(search.toLowerCase())));
}
function ideaArticle(item,index,inSaved=false) {
  const idea=item.idea;
  const published=item.timestamp_kind==="added"?"原始发布时间待核对":date(item.published,true)+" · 北京时间";
  const originalLink=`<a href="${h(item.url)}" target="_blank" rel="noopener noreferrer">打开来源作品 ↗</a>`;
  const reviewStatus=idea?.status||item.analysis_status||"待阅读原作";
  return `<article class="article idea-card"><div class="article-content"><div class="article-top"><span class="source">${h(item.creator||"提出者待核对")}</span><span class="source-platform">${platformLabel(item.platform||item.source_name)}</span>${item.discovered_today?'<span class="pill">今日首次发现</span>':""}<span class="review-state">${idea?(idea.status?.includes("待人工")?"待核对":"已整理"):"待阅读"}</span></div><h3><a href="${h(item.url)}" target="_blank" rel="noopener noreferrer">${h(item.title_zh||item.title)} <span class="external-arrow" aria-hidden="true">↗</span></a></h3>${idea?`<dl class="idea-fields idea-summary"><dt>核心观点</dt><dd>${h(idea.claim)}</dd><dt>有什么新意</dt><dd>${h(idea.novelty)}</dd></dl><details class="evidence-details"><summary>原文依据与验证方法 <span aria-hidden="true">＋</span></summary><div class="evidence-body"><dl class="idea-fields"><dt>谁提出</dt><dd>${h(item.creator)}</dd><dt>依据或实践经历</dt><dd>${h(idea.evidence)}<blockquote>${h(idea.quote)}</blockquote></dd><dt>原始时间与链接</dt><dd>${h(published)} · ${originalLink}</dd><dt>可以怎样验证或使用</dt><dd>${h(idea.use)}<small>验证建议；不是作者已完成的实验或收益保证。</small></dd></dl><p class="candidate-note">${h(idea.novelty_type)} · 相对差异待核对，不代表世界首创。</p>${videoEvidence(item)}</div></details><p class="card-status">${h(reviewStatus)}</p>`:`<p class="excerpt">${h(item.excerpt_zh||item.excerpt)||"尚无可读原文。取得字幕或作者原文后再整理。"}</p><p class="candidate-note">${h(item.body_kind||"用户摘录")}${Number.isFinite(item.duration_seconds)?" · 时长 "+h(platformDuration(item.duration_seconds)):""} · ${item.primary_confirmed?"个人原始发布页面":"上传者与观点提出者尚待核对"}。新意、说服力和可实践性尚未评估。</p>${videoEvidence(item)}`}${item.commercial_note?`<p class="candidate-note">${h(item.commercial_note)}</p>`:""}<div class="article-footer"><span>发布 ${h(published)}</span><span>首次发现 ${item.first_seen?h(date(item.first_seen,true)):"历史时间未知"}</span></div><div class="idea-actions">${!idea&&['B站','YouTube'].includes(item.platform)?`<button class="text-button" data-video="${h(item.id)}">获取字幕 / 转写并整理</button>`:''}<button class="text-button" data-review="${h(item.id)}">${idea?"核对观点":"补原文 / 整理观点"}</button><button class="text-button ${saved(item.id)?'saved':''}" data-save="${h(item.id)}">${saved(item.id)?"已加入观察":"加入观察"}</button>${inSaved?`<button class="text-button" data-note="${h(item.id)}">记录验证</button>`:""}${item.creator_id?`<button class="text-button secondary-action" data-block="${h(item.id)}">屏蔽作者</button>`:""}</div>${inSaved&&item.note?`<div class="saved-note">${h(item.note)}</div>`:""}${item.language==="en"?`<details class="original"><summary>英文原文标题</summary><p>${h(item.title)}</p><p>译文可能不完整，请核对本人原作。</p></details>`:""}</div></article>`;
}
function ideasDashboard(candidates) {
  const report=state.report;
  if(!report||report.profile!=="creator-ideas-v2")return `<div class="paper">${empty("生成第一份原创观点日报","读取个人原始博客。自动发现 YouTube 陌生创作者需先配置免费密钥。",true)}</div>`;
  const items=filteredIdeas(candidates), ready=report.items.filter(item=>item.idea).length;
  const pending=report.items.length-ready;
  const statusRows=(report.source_status||[]).map(source=>`<div class="coverage-row"><span class="coverage-dot ${source.ok===false?'failed':''}" aria-hidden="true"></span><div><strong>${h(source.name)}</strong><p>${h(source.message)}</p></div></div>`).join("");
  return `<section class="stats" aria-label="本期概览"><div class="stat stat-lead"><div class="stat-label">已整理观点</div><div class="stat-number">${ready}<small> 张</small></div></div><div class="stat"><div class="stat-label">本期展示候选</div><div class="stat-number">${report.items.length}<small> / ${report.candidate_count} 条初筛</small></div></div><div class="stat"><div class="stat-label">展示内容中今日首次发现</div><div class="stat-number">${report.items.filter(item=>item.discovered_today).length}<small> 条</small></div></div></section><div class="reading-layout"><section class="reading-main" aria-label="${candidates?'发现候选':'六字段观点卡'}"><div class="section-head"><div class="section-title"><h2>${candidates?"发现候选":"六字段观点卡"}</h2><span class="section-subtitle" id="list-count">${items.length} ${candidates?'条内容':'张观点'}</span></div><a class="section-link" href="/api/export?report=${encodeURIComponent(report.id)}">导出日报 ↓</a></div>${!candidates&&!ready?`<div class="quiet-state"><div><strong>本期候选还没有完成观点整理</strong><p>有原文依据后生成六字段，模型结果仍需核对。</p><button class="button small" data-view="candidates">查看 ${report.items.length} 条候选 →</button></div></div>`:""}<div class="paper reading-paper"><div class="toolbar"><div class="filter-group" role="group" aria-label="按方向筛选">${["all",...(state.topics||[]).map(t=>t.id),"cross"].map(tag=>`<button class="filter ${filter===tag?"active":""}" aria-pressed="${filter===tag}" data-filter="${tag}">${tag==="all"?"全部":h(labels[tag])}</button>`).join("")}</div><label class="search"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/></svg><input id="search" type="search" aria-label="搜索观点或作者" placeholder="搜索观点或作者" value="${h(search)}"></label></div><div id="article-list">${items.length?items.map((item,index)=>ideaArticle(item,index)).join(""):empty(candidates?"本期没有候选":"这里将显示整理完成的观点","只纳入最近 7 天发布的原作；没有新内容时保留空状态。")}</div></div><p class="report-meta report-period">原始发布范围 ${h(date(report.start,true))} — ${h(date(report.end,true))}</p>${Object.keys(report.excluded||{}).length?`<details class="filter-notes"><summary>本期过滤记录</summary><p>${Object.entries(report.excluded).map(([key,value])=>h(key)+" "+value+" 条").join("；")}</p></details>`:""}</section><aside class="report-rail" aria-label="本期收集情况"><section class="rail-section"><h2>本期阅读</h2><p class="rail-summary">${ready} 张已整理<span> / ${pending} 条待阅读</span></p><div class="reading-progress" role="meter" aria-label="本期已整理比例" aria-valuemin="0" aria-valuemax="${Math.max(report.items.length,1)}" aria-valuenow="${ready}"><span class="progress-ready" data-progress="${report.items.length?Math.round(ready/report.items.length*100):0}"></span></div><p class="rail-description">${pending?'未取得正文、字幕或未完成整理的内容，仍保留在候选中。':'本期展示内容均已整理，可继续核对原文并记录观察。'}</p><button class="button full" data-view="${candidates?'dashboard':'candidates'}">${candidates?'阅读已整理观点':'查看候选'} <span aria-hidden="true">↗</span></button></section><section class="rail-section"><div class="rail-heading"><h2>来源覆盖</h2><button class="text-button" data-view="sources">管理</button></div>${statusRows||'<p class="rail-description">暂无来源记录</p>'}</section><section class="rail-section rail-about"><h2>从原作到实践</h2><p>先看作者说了什么，再看依据，最后决定怎样验证。</p><button class="text-button" data-action="manual">添加本人原作 ↗</button><div class="rail-schedule"><span>每日更新</span><strong>00:00 <small>北京时间</small></strong></div></section></aside></div>`;
}
function ideasSources() {
  return `<div class="view-top"><p>追踪原作者的发布，用关键词发现新的创作者。已启用的来源会在下次更新时读取。</p></div><div class="sources-grid">${state.sources.map(source=>`<article class="source-card"><div class="source-card-top"><h3>${h(source.name)}</h3><label class="toggle"><input type="checkbox" data-source="${h(source.id)}" aria-label="启用${h(source.name)}" ${source.enabled?"checked":""}><span></span></label></div><p>${h(source.kind)} · ${source.language==="en"?"英文 → 中文":"中文"}</p><a href="${h(source.url)}" target="_blank" rel="noopener noreferrer">查看作者订阅源 ↗</a><div class="source-result">${!source.enabled?"已停用":source.status?h(source.status.message):"等待采集"}</div></article>`).join("")}</div><section class="paper settings-panel"><form id="discovery-form" class="settings-form"><div class="settings-copy"><h3>YouTube 自动发现</h3><p class="muted">${state.discovery.configured?"密钥已保存在本地。留空保留现有密钥。":"尚未配置免费 YouTube Data API 密钥。"} 每天最多 6 个关键词，每个取一页并缓存；不会按热门榜替代个人观点。</p></div><div class="settings-controls"><label class="check-label"><input name="enabled" type="checkbox" ${state.discovery.enabled?"checked":""}>启用陌生创作者搜索</label><label>API 密钥<input name="key" type="password" autocomplete="new-password" placeholder="仅填入本地页面，不发送到聊天或 GitHub"></label><label>搜索方向，每行一个，最多 6 个<textarea name="queries" rows="6" maxlength="606">${h(state.discovery.queries.join("\n"))}</textarea></label><div class="idea-actions"><button type="submit" class="button primary small">保存发现设置</button><button type="button" id="clear-key" class="text-button">删除本地密钥</button><a href="https://console.cloud.google.com/apis/library/youtube.googleapis.com" target="_blank" rel="noopener noreferrer">启用 YouTube Data API ↗</a></div></div></form></section><section class="paper settings-panel"><form id="model-form" class="settings-form"><div class="settings-copy"><h3>免费本地模型</h3><p class="muted">仅连接本机 Ollama 的 11434 端口；不会自动安装或下载。视频文本可通过自动获取字幕、本机转写或手动补充取得；没有原文时保留候选。</p></div><div class="settings-controls"><label class="check-label"><input name="enabled" type="checkbox" ${state.analysis.enabled?"checked":""}>启用原文观点整理</label><label>已安装的模型名<input name="model" value="${h(state.analysis.model)}" required></label><div class="idea-actions"><button type="submit" class="button primary small">保存模型设置</button><button type="button" id="check-model" class="button small">检测本地服务</button><a href="https://ollama.com/download/windows" target="_blank" rel="noopener noreferrer">Ollama 官方下载 ↗</a></div><p id="model-status" class="muted" role="status">尚未检测</p></div></form></section><section class="paper settings-panel"><div class="settings-row"><div><strong>免费英文标题与节选翻译</strong><p>公开标题与短摘录发送至 MyMemory；原文和个人笔记不发送。每日最多 4,000 字符，失败会保留英文。六字段由你或本地模型用中文整理。</p></div><label class="toggle"><input type="checkbox" id="translation-toggle" aria-label="启用英文标题与节选翻译" ${state.settings.translation_enabled?"checked":""}><span></span></label></div></section><section class="paper settings-panel"><h3>已屏蔽作者</h3>${state.blocked_creators.length?state.blocked_creators.map(creator=>`<div class="source-row"><span>${h(creator.id)}</span><button class="text-button" data-unblock="${h(creator.id)}">恢复</button></div>`).join(""):"<p class='muted'>暂无。发现候选中可以屏蔽作者，操作可撤销。</p>"}<p class="muted">本人发布不代表观点必然正确；引文核对不验证事实或证明收益。新意、说服力和实践价值需要阅读与使用反馈。</p></section>${videoTextPanel()}`;
}
function reviewValues() {
  const form=$("#review-form");
  return {...Object.fromEntries(new FormData(form)),primary_confirmed:form.elements.primary_confirmed.checked};
}
function fillReview(review) {
  const form=$("#review-form");
  for(const key of ["body","claim","novelty","evidence","quote","use","novelty_type","creator"]){if(review[key]!==undefined)form.elements[key].value=review[key];}
  if(review.primary_confirmed!==undefined)form.elements.primary_confirmed.checked=review.primary_confirmed;
}
document.addEventListener("click",async event=>{
  const button=event.target.closest("button");if(!button)return;
  try{
    if(button.dataset.video){const result=await api('/api/video-process',{id:button.dataset.video});if(!result.started)throw new Error('已有任务正在运行');await load();toast('正在获取视频文本并整理，完成后自动更新');}
    if(button.dataset.review){
      const item=[...(state.report?.items||[]),...state.saved].find(item=>item.id===button.dataset.review);
      if(!item)return;
      const form=$("#review-form");form.reset();form.elements.id.value=item.id;form.elements.creator.value=item.creator==="待核对"?"":item.creator||"";
      $("#review-title").textContent=(item.title_zh||item.title)+" · 原始时间："+(item.timestamp_kind==="added"?"待核对":date(item.published,true));
      $("#review-progress").textContent="";
      const result=await api("/api/review?id="+encodeURIComponent(item.id));fillReview(result.review);
      $("#review-dialog").showModal();
    }
    if(button.dataset.block){await api("/api/block",{id:button.dataset.block});await load();toast("已屏蔽作者，可在设置中恢复");}
    if(button.dataset.unblock){await api("/api/unblock",{creator_id:button.dataset.unblock});await load();toast("已恢复作者");}
    if(button.id==="clear-key"){await api("/api/settings",{youtube_api_key:""});await load();toast("本地密钥已删除");}
    if(button.id==="check-model"){
      button.disabled=true;const status=await api("/api/model-status");$("#model-status").textContent=status.message+(status.models.length?" · "+status.models.join("、"):"");button.disabled=false;
    }
    if(button.id==="analyze-review"){
      const value=reviewValues();if(!value.primary_confirmed||!value.creator||value.body.length<250)throw new Error("先确认作者和本人原作，补充至少 250 字符原文或字幕。");
      button.disabled=true;$("#review-progress").textContent="本地模型正在整理并复核原文，首次加载可能较慢…";
      try{const result=await api("/api/review",{...value,action:"analyze"});fillReview(result.review);$("#review-progress").textContent="模型整理已保存为待核对。请阅读六字段，再点击底部确认。";await load(false);}finally{button.disabled=false;}
    }
  }catch(error){toast(error.message);if(button.id==="analyze-review")$("#review-progress").textContent=error.message;button.disabled=false;}
});
document.addEventListener("submit",async event=>{
  if(!["discovery-form","model-form","review-form"].includes(event.target.id))return;
  event.preventDefault();const form=event.target;const submit=form.querySelector('button[type="submit"]');submit.disabled=true;
  try{
    if(form.id==="discovery-form"){
      const body={youtube_discovery_enabled:form.elements.enabled.checked,discovery_queries:form.elements.queries.value.split("\n").map(s=>s.trim()).filter(Boolean)};
      if(form.elements.key.value.trim())body.youtube_api_key=form.elements.key.value.trim();
      await api("/api/settings",body);await load();toast("发现设置已保存，更新日报后生效");
    }
    if(form.id==="model-form"){await api("/api/settings",{local_model_enabled:form.elements.enabled.checked,local_model:form.elements.model.value});await load();toast("模型设置已保存");}
    if(form.id==="review-form"){await api("/api/review",reviewValues());$("#review-dialog").close();await load();toast("观点卡已保存，原文和笔记仅留本地");}
  }catch(error){toast(error.message);if(form.id==="review-form")$("#review-progress").textContent=error.message;}finally{submit.disabled=false;}
});

document.addEventListener('change',async event=>{if(event.target.id==='video-text-enabled'){try{await api('/api/settings',{video_text_enabled:event.target.checked});await load();toast('视频文本自动处理设置已保存');}catch(error){toast(error.message);}}});
