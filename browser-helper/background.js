/* Resumable queue, normal pages only. No requests to platform APIs. */
// Inject the complete function on each read; page navigation can replace the document.
importScripts('page-reader.js');
importScripts('recorder.js');
const BASE='http://127.0.0.1:8765';
let busy=false;
const day=()=>new Date(Date.now()+8*3600000).toISOString().slice(0,10);
function recordTarget(value) {
  try {
    const u=new URL(value);
    if(u.protocol!=='https:'||u.hostname!=='www.douyin.com'||u.username||u.password||u.port)return null;
    const direct=u.pathname.match(/^\/video\/(\d{8,30})\/?$/);
    const modal=u.searchParams.getAll('modal_id');
    if(modal.length>1||modal.length===1&&!/^\d{8,30}$/.test(modal[0]))return null;
    if(direct&&modal.length&&direct[1]!==modal[0])return null;
    const id=direct?.[1]||modal[0];
    return id?'https://www.douyin.com/video/'+id:null;
  }catch{return null;}
}
async function startCapture(tab,itemId,run=null) {
  let player;
  for(let i=0;i<20;i++) {
    const info=await chrome.scripting.executeScript({target:{tabId:tab.id},func:()=>{
      const v=[...document.querySelectorAll('video')].find(v=>v.getClientRects().length&&v.duration>0);
      return {duration:v?.duration,supported:!!v?.captureStream&&typeof MediaRecorder!=='undefined'&&MediaRecorder.isTypeSupported('audio/webm;codecs=opus')};
    }});
    player=info[0]?.result;if(player?.duration>0)break;
    await new Promise(r=>setTimeout(r,500));
  }
  if(!player?.supported)throw new Error('当前播放器未就绪或不支持音轨读取，已保留候选');
  if(!(player.duration>0&&player.duration<=(run?run.audioMaxSeconds:1200)))throw new Error('视频超过本轮自动音轨时长限制，保留候选');
  if(run&&(await chrome.storage.local.get('cancelledId')).cancelledId===run.id)throw new Error('本轮已停止');
  const response=await api('/api/browser-audio-start',{item_id:itemId,duration:player.duration});
  if(run&&(await chrome.storage.local.get('cancelledId')).cancelledId===run.id) {
    await api('/api/browser-audio',{recording_id:response.recording_id,seq:0,audio:'',final:true,failed:true,position:0}).catch(()=>{});
    throw new Error('本轮已停止');
  }
  const current=await chrome.tabs.get(tab.id);
  await chrome.storage.local.set({audioNotice:'',recording:{id:response.recording_id,itemId,runId:run?.id||'',tabId:tab.id,url:current.url,started:Date.now(),state:'recording',message:'正在自动读取当前作品音轨；完成后自动转写和整理，无需逐条点击。'}});
  try{await chrome.scripting.executeScript({target:{tabId:tab.id},func:recordRadarAudio,args:[response.recording_id]});}
  catch(error){
    await api('/api/browser-audio',{recording_id:response.recording_id,seq:0,audio:'',final:true,failed:true,position:0}).catch(()=>{});
    await chrome.storage.local.set({recording:{state:'failed',message:'未能启动音轨读取：'+error.message}});throw error;
  }
}
function allowedUrl(value) {
  try {
    const u=new URL(value);
    return u.protocol==='https:'&&!u.username&&!u.password&&!u.port&&(
      u.hostname==='search.bilibili.com'&&u.pathname==='/all'||
      u.hostname==='space.bilibili.com'&&/^\/\d+(?:\/upload(?:\/video)?)?\/?$/.test(u.pathname)||
      u.hostname==='www.bilibili.com'&&/^\/video\/BV[A-Za-z0-9]{10}\/?$/.test(u.pathname)||
      u.hostname==='www.douyin.com'&&(/^\/search\/[^/]+$/.test(u.pathname)||/^\/user\/[A-Za-z0-9_-]+$/.test(u.pathname)||/^\/video\/\d{8,30}$/.test(u.pathname)));
  }catch{return false;}
}
async function api(path,value) {
  const {pairToken}=await chrome.storage.local.get('pairToken');
  const response=await fetch(BASE+path,{method:value===undefined?'GET':'POST',headers:{'Content-Type':'application/json','X-01-Browser-Token':pairToken||''},body:value===undefined?undefined:JSON.stringify(value),signal:AbortSignal.timeout(8000)});
  const data=await response.json();if(!response.ok)throw new Error(data.error||'本地01连接失败');return data;
}
async function ensureAlarm() {if(!(await chrome.alarms.get('01-tick')))await chrome.alarms.create('01-tick',{periodInMinutes:1});}
async function start() {
  const {run:old,recording}=await chrome.storage.local.get(['run','recording']);
  if(recording?.state==='recording'&&Date.now()-recording.started<1500000)throw new Error('当前作品音频还在录制，请先等待或停止录制');
  if(busy||old&&['running','paused','recording'].includes(old.phase))throw new Error('本轮尚未结束，请继续、跳过或停止');
  const data=await api('/api/browser-jobs');
  const tasks=data.jobs.filter(job=>allowedUrl(job.url));
  if(!tasks.length)throw new Error('01尚未配置搜索或作者');
  tasks.sort((a,b)=>(a.kind==='creator'?0:1)-(b.kind==='creator'?0:1));
  await chrome.storage.local.set({run:{queue:tasks,details:[],detailCount:{'B站':0,'抖音':0},seen:[],counts:{'B站':0,'抖音':0},errors:{},autoAudio:data.auto_audio===true,audioLimit:Math.min(3,data.audio_limit||3),audioMaxSeconds:Math.min(600,data.audio_max_seconds||600),audioCount:0,phase:'running',message:'开始自动搜索、读取原文与整理',started:Date.now(),id:Date.now()+'-'+Math.random()},lastDay:day()});
  await ensureAlarm();await tick();
}
async function readTab(id) {
  try {
    const frames=await chrome.scripting.executeScript({target:{tabId:id},func:readRadarPage});
    const frame=Array.isArray(frames)?frames.find(frame=>frame?.frameId===0)||frames[0]:null;
    const result=frame?.result;
    if(!result||typeof result!=='object'||Array.isArray(result)||!Array.isArray(result.items))return {items:[],retryable:true,error:'网页切换或加载中，暂未返回作品资料'};
    return result;
  }catch(error) {
    if(/context|frame.*removed|document.*unloaded|navigat/i.test(error.message||''))return {items:[],retryable:true,error:'网页正在切换，请等待后继续'};
    throw error;
  }
}
async function page(job,run) {
  let tab;
  if(run.activeTab) {try {tab=await chrome.tabs.get(run.activeTab);}catch{delete run.activeTab;}}
  if(!tab) {
    tab=await chrome.tabs.create({url:job.url,active:false});
    run.activeTab=tab.id;await chrome.storage.local.set({run});
  }
  try {
    const deadline=Date.now()+15000;
    while(Date.now()<deadline) {
      if((await chrome.tabs.get(tab.id)).status==='complete')break;
      await new Promise(r=>setTimeout(r,500));
    }
    if(!allowedUrl((await chrome.tabs.get(tab.id)).url))throw new Error('页面跳转到支持范围以外，请本人检查');
    let result;
    for(let i=0;i<5;i++) {
      result=await readTab(tab.id);
      if(result.blocked)return {...result,tabId:tab.id};
      if(result.items?.length)break;
      await new Promise(r=>setTimeout(r,750));
    }
    if(job.kind!=='detail')await chrome.scripting.executeScript({target:{tabId:tab.id},func:prepareRadarPage,args:[job.kind]});
    for(let i=0;i<8;i++) {
      result=await readTab(tab.id);
      if(result.blocked)return {...result,tabId:tab.id};
      if(result.items.length&&(job.kind!=='detail'||result.items.some(item=>item.published)))break;
      await new Promise(r=>setTimeout(r,750));
    }
    if(result.items?.length) {
      if(run.autoAudio&&job.kind==='detail'&&job.platform==='抖音')return {...result,tabId:tab.id};
      await chrome.tabs.remove(tab.id);delete run.activeTab;return result;
    }
    return {...result,blocked:true,tabId:tab.id};
  }catch(error) {return {blocked:true,tabId:tab.id,error:error.message,items:[]};}
}
async function tick() {
  if(busy)return;busy=true;
  try {
    let {run,dailyEnabled,lastDay}=await chrome.storage.local.get(['run','dailyEnabled','lastDay']);
    await api('/api/browser-status',{runtime:true,phase:run?.phase||'idle',daily_enabled:!!dailyEnabled,version:'0.3.0'}).catch(()=>{});
    if(!run||run.phase==='complete'||run.phase==='stopped') {
      if(dailyEnabled&&lastDay!==day()) {busy=false;await start();}
      return;
    }
    if(run.phase==='recording') {
      const {recording}=await chrome.storage.local.get('recording');
      let complete=recording?.state==='failed';
      if(recording?.state==='transcribing') {
        const data=await api('/api/browser-jobs');
        complete=['ready','unavailable'].includes(data.audio_states?.[recording.itemId]?.state);
      }
      if(!complete&&recording&&Date.now()-recording.started<1500000) {
        try{await chrome.tabs.get(recording.tabId);}catch{complete=true;run.errors['抖音']=true;}
        if(!complete)return;
      }
      if(recording?.state==='failed'||!complete)run.errors['抖音']=true;
      if(run.activeTab){await chrome.tabs.remove(run.activeTab).catch(()=>{});delete run.activeTab;}
      run.phase='running';run.message='当前音轨处理结束，自动继续下一条';await chrome.storage.local.set({run});
    }
    if(run.phase!=='running')return;
    const job=run.queue[0]||run.details[0];
    if(!job) {
      for(const platform of Object.keys(run.counts))await api('/api/browser-status',{platform,ok:!run.errors[platform],count:run.counts[platform],message:run.errors[platform]?'本轮有页面跳过，结果不完整':'浏览器读取完成；作品资料不是字幕'});
      await api('/api/browser-finish',{});
      run.phase='complete';run.message=`本轮结束：B站 ${run.counts['B站']} 条，抖音 ${run.counts['抖音']} 条带原始时间。${Object.keys(run.errors).length?'存在跳过页面。':''}请到01核对候选。`;
      await chrome.storage.local.set({run});return;
    }
    run.current={platform:job.platform,kind:job.kind,url:job.url};
    const result=await page(job,run);
    const {cancelledId}=await chrome.storage.local.get('cancelledId');
    if(cancelledId===run.id)return;
    if(!result||result.blocked) {
      run.phase='paused';run.message=`${job.platform}：${result?.error||'网页暂未返回有效资料，请稍后继续'}`;
      await chrome.storage.local.set({run});await chrome.action.setBadgeText({text:'!'});
      await api('/api/browser-status',{platform:job.platform,ok:false,count:run.counts[job.platform],message:run.message}).catch(()=>{});return;
    }
    if(job.kind==='detail') {
      // Never merge results from recommendations or a different video into this job.
      const match=result.items.find(item=>item.url.replace(/\/$/,'')===job.url.replace(/\/$/,''));
      if(!match)throw new Error('作品链接不一致，本轮暂停');
      if(job.author_url && (!match.creator_url || new URL(match.creator_url).pathname.replace(/\/$/,'')!==new URL(job.author_url).pathname.replace(/\/$/,'')))throw new Error('作品上传者与追踪主页不一致，请本人核对');
      const item={...job.item,...match,duration_seconds:match.duration_seconds??job.item.duration_seconds};
      const response=await api('/api/browser-import',{items:[item]});
      run.counts[job.platform]+=response.with_original_time;run.details.shift();
      if(run.autoAudio&&job.platform==='抖音'&&run.audioCount<run.audioLimit&&response.audio_tasks?.includes(response.item_ids?.[0])&&result.tabId) {
        run.audioCount++;run.phase='recording';run.message='正在自动读取抖音作品音轨，随后本机转写并整理';await chrome.storage.local.set({run});
        try {
          await chrome.tabs.update(result.tabId,{active:true});
          await startCapture(await chrome.tabs.get(result.tabId),response.item_ids[0],run);
          return;
        } catch(error) {
          if((await chrome.storage.local.get('cancelledId')).cancelledId===run.id)return;
          run.phase='running';run.errors['抖音']=true;run.message='当前音轨未读取：'+error.message+'；自动继续其他作品';
          await api('/api/browser-status',{platform:'抖音',ok:false,count:run.counts['抖音'],audio_error:true,item_id:response.item_ids[0],message:run.message}).catch(()=>{});
          await chrome.storage.local.set({audioNotice:run.message});
        }
      }
      if(result.tabId&&run.activeTab){await chrome.tabs.remove(run.activeTab).catch(()=>{});delete run.activeTab;}
    } else {
      for(const item of result.items.slice(0,8)) {
        if(!allowedUrl(item.url)||run.seen.includes(item.url)||run.detailCount[job.platform]>=10)continue;
        run.seen.push(item.url);run.detailCount[job.platform]++;
        run.details.push({kind:'detail',url:item.url,platform:job.platform,item,author_url:job.kind==='creator'?job.url:''});
      }
      run.queue.shift();
    }
    const next=run.queue[0]||run.details[0];
    run.message=`已读取：${job.platform}；下一页：${next?.platform||'整理日报'}；剩余页面 ${run.queue.length+run.details.length}`;
    await chrome.storage.local.set({run});await chrome.action.setBadgeText({text:''});
  } catch(error) {
    const {run,cancelledId}=await chrome.storage.local.get(['run','cancelledId']);
    if(run&&run.id!==cancelledId){run.phase='paused';run.message=error.message;await chrome.storage.local.set({run});}
  } finally {busy=false;}
}
async function command(message) {
  if(message.action==='stopAudio') {
    const {recording}=await chrome.storage.local.get('recording');
    if(recording?.state==='recording') {
      try{await chrome.scripting.executeScript({target:{tabId:recording.tabId},func:()=>document.querySelector('[data-01-recording]')?.dispatchEvent(new Event('01-stop-recording'))});}catch{}
      recording.state='failed';recording.message='已停止音频录制；不完整音频不生成观点卡';await chrome.storage.local.set({recording});
    }
  }
  if(message.action==='record') {
    const {run,recording}=await chrome.storage.local.get(['run','recording']);
    if(run&&['running','paused','recording'].includes(run.phase))throw new Error('自动队列正在处理作品，无需逐条点击；可等待完成或停止本轮');
    if(recording&&Date.now()-recording.started<1500000&&recording.state==='recording')throw new Error('已有作品正在录制');
    const tabs=await chrome.tabs.query({active:true,lastFocusedWindow:true});let tab=tabs[0];
    const target=recordTarget(tab?.url);
    if(!target)throw new Error('自动发现请点“开始一轮自动检索与整理”；单条补充需先打开抖音视频');
    await chrome.storage.local.set({audioNotice:'正在定位当前作品并准备音轨…'});
    if(new URL(tab.url).pathname!==new URL(target).pathname) {
      await chrome.storage.local.set({audioNotice:'已识别弹层中的作品，正在打开同一视频的独立页面…'});
      tab=await chrome.tabs.create({url:target,active:true});
    }
    let result;
    for(let i=0;i<20;i++) {
      result=await readTab(tab.id);
      if(result.blocked)throw new Error(result.error||'请本人完成登录或验证');
      if(result.items.some(item=>recordTarget(item.url)===target))break;
      await new Promise(r=>setTimeout(r,500));
    }
    const item=result.items.find(item=>recordTarget(item.url)===target);
    if(!item)throw new Error('作品仍在加载，请稍后重试；未读取其他推荐视频');
    const added=await api('/api/browser-import',{items:[item]});
    await startCapture(await chrome.tabs.get(tab.id),added.item_ids[0]);
  }
  if(message.action==='pair') {
    if(!/^[A-Za-z0-9_-]{40,60}$/.test(message.token||''))throw new Error('配对码格式无效');
    await chrome.storage.local.set({pairToken:message.token});await api('/api/browser-jobs');
  }
  if(message.action==='run')await start();
  if(message.action==='resume') {const {run}=await chrome.storage.local.get('run');if(run?.phase==='paused'){run.phase='running';await chrome.storage.local.set({run});await tick();}}
  if(message.action==='open') {const {run}=await chrome.storage.local.get('run');if(run?.activeTab)await chrome.tabs.update(run.activeTab,{active:true});}
  if(message.action==='skip') {
    const {run}=await chrome.storage.local.get('run');
    if(run?.phase==='paused') {
      const task=run.queue[0]||run.details[0];run.errors[task.platform]=true;
      if(run.queue.length)run.queue.shift();else run.details.shift();
      // Leave a paused login/verification tab open for the user; never close it automatically.
      delete run.activeTab;run.phase='running';await chrome.storage.local.set({run});
    }
  }
  if(message.action==='stop') {const {run}=await chrome.storage.local.get('run');if(run){await chrome.storage.local.set({cancelledId:run.id});run.phase='stopped';run.message='已停止';await chrome.storage.local.set({run});}await command({action:'stopAudio'});await chrome.storage.local.set({dailyEnabled:false});}
  if(message.action==='daily') {await chrome.storage.local.set({dailyEnabled:message.enabled===true,lastDay:day()});await ensureAlarm();}
  return {ok:true};
}
chrome.alarms.onAlarm.addListener(a=>{if(a.name==='01-tick')tick();});
chrome.runtime.onStartup.addListener(()=>ensureAlarm());
chrome.runtime.onInstalled.addListener(()=>ensureAlarm());
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  if(['audioChunk','audioError'].includes(message.action)) {
    (async()=>{
      const {recording}=await chrome.storage.local.get('recording');
      if(sender.id!==chrome.runtime.id||sender.frameId!==0||sender.tab?.id!==recording?.tabId||sender.url!==recording?.url||message.recording_id!==recording?.id)throw new Error('录制页面不匹配');
      if(message.action==='audioError'){
        recording.state='failed';recording.message=message.message.slice(0,150);
        await api('/api/browser-status',{platform:'抖音',ok:false,count:0,audio_error:true,item_id:recording.itemId,message:recording.message}).catch(()=>{});
      }
      else {
        const response=await api('/api/browser-audio',message);
        recording.message=message.final?(!response.transcribe?'音频不完整，保留候选':'音轨已送达本机，正在自动转写与整理'): `正在自动读取音轨 ${Math.floor(message.position||0)} 秒，无需逐条操作`;
        if(message.final)recording.state=response.transcribe?'transcribing':'failed';
      }
      await chrome.storage.local.set({recording,audioNotice:''});return {ok:true};
    })().then(reply,error=>reply({error:error.message}));return true;
  }
  if(sender.id!==chrome.runtime.id||sender.url!==chrome.runtime.getURL('popup.html'))return false;
  command(message).then(reply,async error=>{if(['record','run'].includes(message.action))await chrome.storage.local.set({audioNotice:error.message});reply({error:error.message});});return true;
});
chrome.storage.local.setAccessLevel({accessLevel:'TRUSTED_CONTEXTS'}).catch(()=>{});
ensureAlarm();
if(typeof module!=='undefined')module.exports={allowedUrl,recordTarget,startCapture,day,tick,start,command,readTab};
