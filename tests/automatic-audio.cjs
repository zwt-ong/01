const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');const path=require('node:path');
const helper=path.join(__dirname,'..','browser-helper');
async function test(options={}){
 let memory={},tabs=new Map(),n=0,captures=0,listener,audioReady=false,queue;
 const requests=[],extension='a'.repeat(32),url='https://www.douyin.com/video/7680368728127747067';
 const row={url,platform:'抖音',title:'我用AI编程做产品实战',creator:'测试作者',creator_url:'https://www.douyin.com/user/author',published:new Date(Date.now()-86400000).toISOString(),duration_seconds:90};
 const chrome={storage:{local:{async get(keys){return Object.fromEntries((typeof keys==='string'?[keys]:keys).filter(k=>k in memory).map(k=>[k,structuredClone(memory[k])]));},async set(value){Object.assign(memory,structuredClone(value));},async setAccessLevel(){}}},runtime:{id:extension,getURL:p=>'chrome-extension://'+extension+'/'+p,onInstalled:{addListener(){}},onStartup:{addListener(){}},onMessage:{addListener(cb){listener=cb;}}},alarms:{async get(){return {};},async create(){},onAlarm:{addListener(){}}},action:{async setBadgeText(){}},tabs:{async create(value){const tab={...value,id:++n,status:'complete'};tabs.set(tab.id,tab);return tab;},async get(id){if(!tabs.has(id))throw new Error('closed');return tabs.get(id);},async update(id,value){Object.assign(tabs.get(id),value);return tabs.get(id);},async remove(id){tabs.delete(id);}},scripting:{async executeScript({func,args}){
  if(func.name==='readRadarPage')return [{frameId:0,result:{items:[row]}}];
  if(func.name==='prepareRadarPage')return [];
  if(func.name==='recordRadarAudio'){captures++;return [{result:{started:true}}];}
  return [{result:{duration:90,supported:!options.unsupported}}];
 }}};
 const fetch=async(value,request)=>{
  const endpoint=new URL(value).pathname;requests.push(endpoint);
  let result={};
  if(endpoint==='/api/browser-jobs')result={jobs:[{platform:'抖音',kind:'search',url:'https://www.douyin.com/search/vibe?type=video'}],auto_audio:true,audio_limit:3,audio_max_seconds:600,audio_states:{video:{state:audioReady?'ready':'transcribing'}}};
  if(endpoint==='/api/browser-import')result={item_ids:['video'],audio_tasks:['video'],with_original_time:1};
  if(endpoint==='/api/browser-audio-start'){if(options.stopDuringStart)await queue.command({action:'stop'});result={recording_id:'recording-fixture'};}
  if(endpoint==='/api/browser-audio')result={transcribe:true};
  return {ok:true,json:async()=>result};
 };
 const context=vm.createContext({chrome,URL,Date,AbortSignal,fetch,console,setTimeout:cb=>queueMicrotask(cb),module:{exports:{}},importScripts:name=>vm.runInContext(fs.readFileSync(path.join(helper,name),'utf8'),context)});
 vm.runInContext(fs.readFileSync(path.join(helper,'background.js'),'utf8'),context);queue=context.module.exports;
 assert.equal(queue.recordTarget('https://www.douyin.com/jingxuan?modal_id=7680368728127747067'),url);
 assert.equal(queue.recordTarget('https://www.douyin.com/search/test?modal_id=7680368728127747067'),url);
 for(const bad of ['https://www.douyin.com.evil.test/?modal_id=7680368728127747067','http://www.douyin.com/?modal_id=7680368728127747067','https://www.douyin.com/?modal_id=123&modal_id=456','https://www.douyin.com/video/7680368728127747067?modal_id=7695774571525410074'])assert.equal(queue.recordTarget(bad),null);
 await queue.start();await queue.tick();
 if(options.stopDuringStart){assert.equal(memory.run.phase,'stopped');assert.equal(captures,0);return;}
 if(options.unsupported){await queue.tick();assert.equal(memory.run.phase,'complete');assert.equal(captures,0);assert.equal(memory.run.errors['抖音'],true);return;}
 assert.equal(memory.run.phase,'recording');assert.equal(captures,1);assert.equal(memory.recording.itemId,'video');
 await queue.tick();assert.equal(captures,1);assert.equal(memory.run.phase,'recording');
 const sender={id:extension,frameId:0,tab:{id:memory.recording.tabId},url};
 const send=(value,source=sender)=>new Promise(resolve=>listener(value,source,resolve));
 const message={action:'audioChunk',recording_id:'recording-fixture',seq:0,audio:'',position:90,final:true};
 assert.match((await send(message,{...sender,frameId:1})).error,/不匹配/);
 await send(message);assert.equal(memory.recording.state,'transcribing');
 await queue.tick();assert.equal(memory.run.phase,'recording');
 audioReady=true;await queue.tick();assert.equal(memory.run.phase,'complete');assert.equal(captures,1);assert.equal(tabs.size,0);
 assert.ok(requests.includes('/api/browser-finish'));assert.ok(requests.indexOf('/api/browser-import')<requests.indexOf('/api/browser-audio-start'));
}
(async()=>{await test();await test({unsupported:true});await test({stopDuringStart:true});console.log('Automatic audio queue: discovery -> audio -> wait for transcription -> finish, unsupported skip, stop, modal IDs and sender boundaries passed.');})().catch(error=>{console.error(error);process.exitCode=1;});
