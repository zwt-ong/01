"use strict";
document.querySelector('#identifier').textContent=chrome.runtime.id;
async function status(){
 const data=await chrome.storage.local.get(['run','dailyEnabled','recording','audioNotice']);
 document.querySelector('#status').textContent=data.run?.message||'等待开始自动检索';
 document.querySelector('#daily').checked=!!data.dailyEnabled;
 document.querySelector('#audio-status').textContent=data.audioNotice||data.recording?.message||'';
}
for(const action of ['pair','run','open','resume','skip','stop','record','stopAudio']){
 const button=document.querySelector('#'+action);
 button.addEventListener('click',async()=>{
  button.disabled=true;
  const target=document.querySelector(['record','stopAudio'].includes(action)?'#audio-status':'#status');
  target.textContent=action==='run'?'正在启动自动检索与整理…':'正在处理，请稍候…';
  try{
   const result=await chrome.runtime.sendMessage({action,token:document.querySelector('#token').value.trim()});
   if(!result)throw new Error('助手未返回响应，请重新打开助手查看后台状态');
   if(result.error)throw new Error(result.error);
   document.querySelector('#token').value='';await status();
   if(action==='pair')document.querySelector('#status').textContent='配对成功，可开始自动检索';
  }catch(error){target.textContent=error.message;await chrome.storage.local.set({audioNotice:error.message});}
  finally{button.disabled=false;}
 });
}
document.querySelector('#daily').addEventListener('change',async event=>{
 try{const result=await chrome.runtime.sendMessage({action:'daily',enabled:event.target.checked});if(result?.error)throw new Error(result.error);await status();}
 catch(error){document.querySelector('#status').textContent=error.message;}
});
chrome.storage.onChanged.addListener(()=>status());status();
