const assert=require('node:assert/strict');
const fs=require('node:fs');const vm=require('node:vm');const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'..','browser-helper','recorder.js'),'utf8');
async function run(interrupted=false,playFailure=false){
  const messages=[],listeners={},markerListeners={};let removed=false,recorder;
  const track={stopped:false,stop(){this.stopped=true;}};
  const stream={getAudioTracks:()=>[track],getTracks:()=>[track]};
  const video={duration:60,currentTime:35,loop:true,playbackRate:2,getClientRects:()=>[{}],pause(){},async play(){if(playFailure)throw new Error('autoplay denied');},captureStream:()=>stream,addEventListener(n,cb){listeners[n]=cb;},removeEventListener(n){delete listeners[n];}};
  const marker={dataset:{},addEventListener(n,cb){markerListeners[n]=cb;},remove(){removed=true;}};
  class Recorder{static isTypeSupported(){return true;}constructor(){recorder=this;this.state='inactive';}start(){this.state='recording';}stop(){this.state='inactive';this.ondataavailable({data:new Blob([new Uint8Array([1,2,3])])});queueMicrotask(()=>this.onstop());}}
  const context=vm.createContext({module:{exports:{}},document:{querySelectorAll:()=>[video],querySelector:()=>null,createElement:()=>marker,body:{appendChild(){}}},location:{hostname:'www.douyin.com',pathname:'/video/7695774571525410074'},MediaRecorder:Recorder,MediaStream:class{},Blob,Uint8Array,btoa:v=>Buffer.from(v,'binary').toString('base64'),chrome:{runtime:{async sendMessage(message){messages.push(message);return {ok:true};}}},setTimeout:()=>1,clearTimeout(){},queueMicrotask});
  vm.runInContext(source,context);
  context.module.exports.recordRadarAudio('fixture-recording');
  await new Promise(setImmediate);
  if(playFailure){assert.equal(messages[0].failed,true);assert.match(messages[1].message,/未启动/);assert.equal(removed,true);return;}
  assert.equal(video.currentTime,0);assert.equal(video.loop,false);assert.equal(video.playbackRate,1);
  video.currentTime=interrupted?7:60;
  if(interrupted)markerListeners['01-stop-recording']();else listeners.ended();
  await new Promise(setImmediate);await new Promise(setImmediate);
  assert.equal(messages[0].seq,0);assert.equal(messages[0].audio,'AQID');
  assert.equal(messages[1].seq,1);assert.equal(messages[1].final,true);assert.equal(messages[1].failed,interrupted);
  assert.equal(messages[1].position,interrupted?7:60);assert.equal(removed,true);assert.equal(track.stopped,true);
  assert.equal(video.loop,true);assert.equal(video.playbackRate,2);
}
(async()=>{await run();await run(true);await run(false,true);console.log('Recorder checks passed: audio chunks, complete/end, stop, playback failure and player settings restoration.');})().catch(error=>{console.error(error);process.exitCode=1;});
