/* Invoked only by the popup's explicit action. Captures the current video, never a microphone. */
function recordRadarAudio(recordingId) {
  if(location.hostname!=='www.douyin.com'||!/^\/video\/\d{8,30}$/.test(location.pathname))throw new Error('请打开抖音具体作品页面');
  const video=[...document.querySelectorAll('video')].find(v=>v.getClientRects().length&&v.duration>0&&v.duration<=1200);
  if(!video||!video.captureStream||!MediaRecorder.isTypeSupported('audio/webm;codecs=opus'))throw new Error('当前播放器不支持音轨录制，请补充字幕');
  if(document.querySelector('[data-01-recording]'))throw new Error('此作品已在录制中');
  const marker=document.createElement('span');marker.dataset['01Recording']='true';marker.hidden=true;document.body.appendChild(marker);
  const oldLoop=video.loop,oldRate=video.playbackRate;
  let recorder,stream,ended=false,failed=false,seq=0,chain=Promise.resolve();
  const stop=(error=false)=>{if(ended)return;ended=true;failed=error;if(recorder?.state==='recording')recorder.stop();};
  marker.addEventListener('01-stop-recording',()=>stop(true),{once:true});
  const send=async (audio='',final=false)=>{
    const response=await chrome.runtime.sendMessage({action:'audioChunk',recording_id:recordingId,seq:seq++,audio,final,failed,position:video.currentTime});
    if(response?.error)throw new Error(response.error);
  };
  const start=async()=>{
    try {
      video.pause();video.currentTime=0;video.playbackRate=1;video.loop=false;
      await video.play();
      stream=video.captureStream();
      // captureStream audio exists only after playback has produced a media frame.
      for(let i=0;i<20&&!stream.getAudioTracks().length;i++)await new Promise(r=>setTimeout(r,100));
      if(!stream.getAudioTracks().length)throw new Error('播放器没有可录制音轨');
      const audioStream=new MediaStream(stream.getAudioTracks());
      // Rewind again after tracks appear so startup waiting does not drop the introduction.
      video.pause();video.currentTime=0;
      recorder=new MediaRecorder(audioStream,{mimeType:'audio/webm;codecs=opus',audioBitsPerSecond:32000});
      recorder.ondataavailable=event=>{if(!event.data.size)return;chain=chain.then(async()=>{
        const bytes=new Uint8Array(await event.data.arrayBuffer());
        for(let offset=0;offset<bytes.length;offset+=48000){const part=bytes.subarray(offset,offset+48000);await send(btoa(String.fromCharCode(...part)));}
      }).catch(()=>stop(true));};
      const timer=setTimeout(()=>stop(true),1210*1000);
      const onEnded=()=>stop(false),onError=()=>stop(true);
      video.addEventListener('ended',onEnded,{once:true});video.addEventListener('error',onError,{once:true});
      recorder.onstop=async()=>{
        clearTimeout(timer);video.removeEventListener('ended',onEnded);video.removeEventListener('error',onError);
        try{await chain;await send('',true);}finally{marker.remove();video.loop=oldLoop;video.playbackRate=oldRate;for(const track of stream.getTracks())track.stop();}
      };
      recorder.start(5000);
      await video.play();
    } catch(error) {
      failed=true;
      if(recorder?.state==='recording')stop(true);
      else {marker.remove();video.loop=oldLoop;video.playbackRate=oldRate;await send('',true).catch(()=>{});}
      chrome.runtime.sendMessage({action:'audioError',recording_id:recordingId,message:'录制未启动：'+error.message}).catch(()=>{});
    }
  };
  start();return {started:true};
}
if(typeof module!=='undefined')module.exports={recordRadarAudio};
