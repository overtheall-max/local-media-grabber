'use strict';
let micActive=false,micStarting=false,inputSession=null,nativeInput=false,inputPhase='';
let micPending=[],micSending=false,micStopping=false,micTimer=null;
let dictationPollPromise=null,pollFailures=0,disconnectStopping=false;
let dictationGeneration=0,backendSession=null;
let inputBuffers={},inputLevels={},releasePromise=null,stopPromise=null,micDraining=false,dictationModelsLoaded=false,dictationModelsPromise=null;
const inputNames={system:'系统',microphone:'麦克风'};
let dictationBaseText='',dictationSignature='';
let recognitionModels=[],inputClocks={},lastVoiceEnd={},unfinishedSources={},vocabularyRoot='';
function formatTranscript(segments){
  let text='',source=null,paragraphLength=0;
  for(const segment of segments){
    const part=segment.text.trim();if(!part)continue;
    const changed=source!==segment.source;
    const paragraph=changed||segment.pause_before>=1.8||(paragraphLength>=240&&/[。！？.!?]$/.test(text));
    if(paragraph){text+=(text?'\n\n':'')+(changed?'【'+inputNames[segment.source||'microphone']+'】':'');paragraphLength=0;}
    else if(/[\p{Script=Latin}\p{N}]$/u.test(text)&&/^[\p{Script=Latin}\p{N}]/u.test(part))text+=' ';
    text+=(segment.warning?'〔待核对〕':'')+part;paragraphLength+=part.length;source=segment.source;
  }
  return text;
}
async function refreshVocabulary(){
  const data=await api('/api/dictation/vocabulary');vocabularyRoot=data.root;
  const previous=$('dictation-vocabulary').value;
  $('dictation-vocabulary').replaceChildren(new Option('不使用词表',''),...data.files.map(name=>new Option(name,name)));
  if(data.files.includes(previous))$('dictation-vocabulary').value=previous;
  $('dictation-vocabulary-path').textContent=data.root;
}
$('dictation-vocabulary-import').onclick=async()=>{
  if(!window.webkit?.messageHandlers?.native){$('dictation-vocabulary-file').click();return;}
  try{
    const paths=await native('files');let last;
    for(const path of paths)last=await api('/api/dictation/vocabulary/file',{path});
    await refreshVocabulary();if(last){$('dictation-vocabulary').value=last.name;$('dictation-vocabulary').onchange();}
  }catch(e){notice(e.message,true);}
};
$('dictation-vocabulary').onchange=()=>{$('dictation-vocabulary-status').textContent=$('dictation-vocabulary').value?'已选 '+$('dictation-vocabulary').value+'；开始时核对可用长度。':'未使用词表';};
$('dictation-vocabulary-file').onchange=async event=>{
  const file=event.target.files?.[0];if(!file)return;
  try{
    if(!file.name.toLowerCase().endsWith('.txt')||file.size>65536)throw new Error('请选择不超过64 KB的TXT词表。');
    const bytes=await file.arrayBuffer();let text;
    try{text=new TextDecoder('utf-8',{fatal:true}).decode(bytes);}catch(e){throw new Error('词表请保存为UTF-8编码的TXT。');}
    const result=await api('/api/dictation/vocabulary',{name:file.name,text});
    await refreshVocabulary();$('dictation-vocabulary').value=result.name;
    $('dictation-vocabulary-status').textContent='已选 '+result.name+'；开始听写时核对模型可用长度。';
  }catch(e){notice(e.message,true);}finally{event.target.value='';}
};
$('dictation-vocabulary-refresh').onclick=()=>refreshVocabulary().catch(e=>notice(e.message,true));
$('dictation-vocabulary-reveal').onclick=()=>native('reveal',vocabularyRoot);
window.setDictationModels=models=>{
  recognitionModels=models.filter(m=>m.recognition_available).sort((a,b)=>Number(!!b.recognition_default)-Number(!!a.recognition_default));
  const selected=$('dictation-model').value;
  $('dictation-model').replaceChildren(...recognitionModels.map(m=>new Option(m.name,m.path)));
  $('dictation-model').value=recognitionModels.some(m=>m.path===selected)?selected:(recognitionModels[0]?.path||'');
  $('dictation-model').onchange();dictationModelsLoaded=true;void refreshVocabulary().catch(e=>notice(e.message,true));
};
window.refreshDictation=async()=>{if(dictationModelsLoaded)return;if(dictationModelsPromise)return dictationModelsPromise;dictationModelsPromise=(async()=>{const data=await audioMetadata('/api/audio/models');window.setDictationModels(data.models);})();try{await dictationModelsPromise;}finally{dictationModelsPromise=null;}};
$('dictation-reload').onclick=async()=>{try{dictationModelsLoaded=false;await window.refreshDictation();}catch(e){notice(e.message,true);}};
$('dictation-model').onchange=()=>{
  const model=recognitionModels.find(m=>m.path===$('dictation-model').value);
  $('dictation-vocabulary-tools').hidden=!model?.supports_vocabulary;
  $('dictation-model-path').textContent=model?.path||'尚未找到可用的本地识别模型';
  $('dictation-model-note').textContent=model?.dictation_note||'请先选择可用模型。';
  const languages=model?.recognition_languages||['','zh','en'];
  const previous=$('dictation-language').value,labels=model?.recognition_language_labels||{};
  $('dictation-language').replaceChildren(...languages.map(code=>new Option(labels[code]||({'':'自动识别',zh:'中文',en:'英语',ja:'日语',yue:'粤语'}[code])||code,code)));
  $('dictation-language').value=languages.includes(previous)?previous:(languages.includes('zh')?'zh':languages[0]||'');
  $('dictation-language').onchange();
};
$('dictation-language').onchange=()=>{
  const model=recognitionModels.find(m=>m.path===$('dictation-model').value),language=$('dictation-language').value,previous=$('dictation-output').value;
  const labels=model?.recognition_language_labels||{'':'自动识别',zh:'中文',en:'英语',ja:'日语',yue:'粤语'};
  const capabilities=model?.recognition_outputs||[{value:'original',label:'原语种',languages:model?.recognition_languages||['','zh','en']},...['simplified','traditional'].map((value,i)=>({value,label:i?'中文繁体':'中文简体',languages:['','zh','yue']}))];
  const options=capabilities.filter(option=>option.languages.includes(language)).map(option=>{
    const label=option.value==='original'?(language?(labels[language]||language)+'原文':'原语种（自动识别）'):
      !language&&['simplified','traditional'].includes(option.value)?'原语种 · 中文转'+(option.value==='simplified'?'简体':'繁体'):option.label;
    return [option.value,label];
  });
  $('dictation-output').replaceChildren(...options.map(([value,label])=>new Option(label,value)));
  $('dictation-output').value=options.some(([value])=>value===previous)?previous:options[0]?.[0]||'original';
  $('dictation-output').title=options.some(([value])=>value==='translate_en')?'输出方式：原语种转写或模型支持的英语翻译':'转写原语种；当前模型不支持跨语种翻译';
};
$('dictation-permissions').onclick=async()=>{const status=await native('audioPermissions');$('dictation-permission-state').textContent=status.join('；');};
$('dictation-settings').onclick=()=>native('audioPermissionSettings',$('dictation-input').value);
$('dictation-model-reveal').onclick=()=>{if($('dictation-model').value)native('reveal',$('dictation-model').value);};
$('dictation-input').onchange=()=>{
  const mode=$('dictation-input').value;
  $('dictation-input-help').textContent=mode==='all'?'同时监听系统和麦克风，按语音活动自动识别并标记来源。外放可能被麦克风再次拾取；建议戴耳机。':mode==='system'?'直接采集电脑播放的声音，不开启麦克风。首次使用需允许 macOS 屏幕与系统音频录制权限；本工具不接收画面。':'只采集 macOS 当前默认麦克风。外放的视频声音也可能被麦克风拾取。';
};
$('dictation-input').onchange();
function micControls(busy){
  for(const id of ['dictation-start','dictation-reload','dictation-input','dictation-model','dictation-language','dictation-output','dictation-vocabulary','dictation-vocabulary-import','dictation-vocabulary-refresh','dictation-clear','dictation-save'])$(id).disabled=busy;
  $('dictation-stop').disabled=!busy;$('dictation-cancel').disabled=!busy;$('dictation-text').readOnly=busy;
  window.dictationBusy=busy;
}
function flushInput(source,ending='stop'){
  const b=inputBuffers[source];if(!b)return;
  // An empty stop still finalizes the previous growing utterance.
  if(!b.voiced&&unfinishedSources[source]&&ending!=='limit'&&b.count<800){b.parts=[new Uint8Array(1600)];b.count=800;}
  if(b.count>=800){
    let binary='';for(const part of b.parts)for(let i=0;i<part.length;i+=8192)binary+=String.fromCharCode(...part.subarray(i,i+8192));
    micPending.push({pcm:btoa(binary),source,ending,pause_before:b.pauseBefore||0});
    unfinishedSources[source]=ending==='limit';
  }
  inputBuffers[source]={parts:[],count:0,voiced:false,quiet:0,pauseBefore:0};
}
window.dictationInput=event=>{
  if(event.session!==inputSession)return;
  if(event.error){notice(event.error,true);void stopMic(false);return;}
  const source=event.source;if(!inputNames[source]||!event.pcm)return;
  const bytes=Uint8Array.from(atob(event.pcm),c=>c.charCodeAt(0));
  const view=new DataView(bytes.buffer);let energy=0;const count=bytes.length/2;
  for(let i=0;i<count;i++)energy+=(view.getInt16(i*2,true)/32768)**2;
  const rms=Math.sqrt(energy/Math.max(1,count));inputLevels[source]=Math.round(Math.min(1,rms*12)*100);
  $('dictation-level').textContent=Object.entries(inputLevels).map(([key,value])=>inputNames[key]+' '+value+'%').join(' · ');
  const clock=inputClocks[source]||0;inputClocks[source]=clock+count/16000;
  const b=inputBuffers[source]??={parts:[],count:0,voiced:false,quiet:0,pauseBefore:0};
  b.parts.push(bytes);b.count+=count;
  // Transport all PCM, including silence. The backend VAD reconsiders weak onsets with context.
  if(rms>0){
    if(!b.voiced)b.pauseBefore=lastVoiceEnd[source]===undefined?0:Math.max(0,clock-lastVoiceEnd[source]);
    b.voiced=true;b.quiet=0;lastVoiceEnd[source]=inputClocks[source];
  }else b.quiet+=count/16000;
  if(b.quiet>=.8&&(b.voiced||unfinishedSources[source])){flushInput(source,'silence');void sendMic();}
  else if(b.count>=16000*(recognitionModels.find(m=>m.path===$('dictation-model').value)?.chunk_seconds||4)){flushInput(source,'limit');void sendMic();}
  const pendingSeconds=micPending.reduce((seconds,item)=>seconds+item.pcm.length*3/4/32000,0);
  if(pendingSeconds>=12&&!micStopping){notice('发送积压超过12秒，已停止收音并处理已录内容。');void stopMic(false);}
};
function ensureDictationPoll(){if(micTimer===null)micTimer=setInterval(()=>void pollDictation(),700);}
function cancelDictation(session=backendSession,keepalive=false){
  return session?api('/api/dictation/cancel',{session_id:session},undefined,keepalive):Promise.resolve(null);
}
async function releaseMic(generation=dictationGeneration){
  if(generation!==dictationGeneration)return;
  micActive=false;micStarting=false;inputPhase='';
  if(releasePromise)return releasePromise;
  const release=(async()=>{
    if(nativeInput){nativeInput=false;await native('audioInputStop');}
    if(generation!==dictationGeneration)return;
    inputSession=null;$('dictation-level').textContent='音频输入已关闭';
  })();
  releasePromise=release;
  try{await release;}finally{if(releasePromise===release)releasePromise=null;}
}
async function sendMic(){
  if(micSending)return;
  const generation=dictationGeneration,session=backendSession;
  micSending=true;
  try{
    while(micPending.length){
      const item=micPending[0];
      try{
        await api('/api/dictation/chunk',{...item,session_id:session});
        // A reply from a cancelled session owns neither the new queue nor its input.
        if(generation!==dictationGeneration)return;
        if(micPending[0]===item)micPending.shift();
      }catch(e){
        if(generation!==dictationGeneration)return;
        if(e.message.includes('识别尚未跟上')){
          micStopping=true;await releaseMic(generation);if(generation!==dictationGeneration)return;
          for(const source of Object.keys(inputBuffers))flushInput(source);micDraining=true;
          $('dictation-status').textContent='识别暂时跟不上，已停止收音，等待已录内容完成。';return;
        }
        throw e;
      }
    }
    if(micDraining){micDraining=false;micStopping=false;await api('/api/dictation/stop',{session_id:session});}
  }catch(e){
    if(generation!==dictationGeneration)return;
    await releaseMic(generation);if(generation!==dictationGeneration)return;
    disconnectStopping=true;ensureDictationPoll();await cancelDictation(session).catch(()=>{});
    if(generation===dictationGeneration)notice(e.message+'；已有文字保留，正在确认后台停止。',true);
  }finally{if(generation===dictationGeneration)micSending=false;}
}
async function pollDictation(){
  // Serialize polls within one session; an old session's response cannot replace new text.
  if(dictationPollPromise)return dictationPollPromise;
  const request=readDictationState(dictationGeneration);dictationPollPromise=request;
  try{return await request;}finally{if(dictationPollPromise===request)dictationPollPromise=null;}
}
async function readDictationState(generation){
  try{
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),5000);
    let state;
    try{state=await api('/api/dictation/state',undefined,controller.signal);}finally{clearTimeout(timeout);}
    if(generation!==dictationGeneration)return null;
    // No stale poll may adopt another session's model, text or cancel target.
    if(backendSession&&state.session_id!==backendSession){
      disconnectStopping=true;await releaseMic(generation);if(generation!==dictationGeneration)return null;
      // Confirm cancellation of our ID even when its start has not arrived yet.
      await cancelDictation(backendSession);if(generation!==dictationGeneration)return null;
      disconnectStopping=false;micPending=[];inputBuffers={};micDraining=false;micControls(false);clearInterval(micTimer);micTimer=null;
      $('dictation-status').textContent='本次听写已停止，已显示文字保留。';return null;
    }
    pollFailures=0;
    if(disconnectStopping&&state.busy){await cancelDictation();return state;}
    if(!state.busy)disconnectStopping=false;
    const signature=JSON.stringify(state.segments);
    if(signature!==dictationSignature){
      dictationSignature=signature;const text=formatTranscript(state.segments);
      $('dictation-text').value=dictationBaseText+(dictationBaseText&&text?'\n\n':'')+text;
    }
    $('dictation-loading').hidden=!(state.busy&&!state.ready);
    if(state.vocabulary_note)$('dictation-vocabulary-status').textContent=state.vocabulary_note;
    if(state.error){await releaseMic(generation);if(generation!==dictationGeneration)return null;notice(state.error,true);}
    $('dictation-status').textContent=state.error||`${inputPhase||((micActive?'正在收音 · ':'')+state.status)}${state.pending_seconds?` · 待识别 ${state.pending_seconds.toFixed(1)} 秒`:''}${state.warning?` · ${state.warning}（${state.uncertain} 句待核对）`:''}`;
    if(micPending.length&&!micSending&&state.active)void sendMic();
    if(!state.busy&&!micStarting){
      await releaseMic(generation);if(generation!==dictationGeneration)return null;
      micControls(false);clearInterval(micTimer);micTimer=null;if(!state.error)notice('听写已停止');
    }
    return state;
  }catch(e){
    if(generation!==dictationGeneration)return null;
    pollFailures++;
    $('dictation-status').textContent='暂时无法读取听写状态，正在重连；已有文字保留。';
    if(pollFailures>=3){
      const session=backendSession;
      disconnectStopping=true;await releaseMic(generation);if(generation!==dictationGeneration)return null;
      micPending=[];inputBuffers={};micDraining=false;
      await cancelDictation(session).catch(()=>{});if(generation!==dictationGeneration)return null;
      $('dictation-status').textContent='连接连续失败，已关闭收音；正在确认识别任务停止。已有文字保留，未完成片段可能未识别。';
    }
    return null;
  }
}
$('dictation-start').onclick=async()=>{
  if(micStarting||micActive||window.dictationBusy)return;
  if(!window.webkit?.messageHandlers?.native){notice('多来源听写请使用夜之主的工具箱 App。',true);return;}
  if(!$('dictation-model').value){notice('请先定位本地识别模型。',true);return;}
  const generation=++dictationGeneration,session=crypto.randomUUID();
  backendSession=session;micSending=false;dictationPollPromise=null;stopPromise=null;
  micStarting=true;micStopping=false;micDraining=false;pollFailures=0;disconnectStopping=false;micPending=[];inputBuffers={};inputLevels={};inputClocks={};lastVoiceEnd={};unfinishedSources={};dictationBaseText=$('dictation-text').value.trim();dictationSignature='';micControls(true);$('dictation-loading').hidden=false;
  inputSession=session;
  try{
    document.querySelectorAll('audio').forEach(a=>a.pause());
    notice('正在准备听写…');
    const started=await api('/api/dictation/start',{session_id:session,model:$('dictation-model').value,language:$('dictation-language').value,vocabulary:$('dictation-vocabulary-tools').hidden?'':$('dictation-vocabulary').value,output:$('dictation-output').value});
    if(generation!==dictationGeneration){await cancelDictation(session);return;}
    if(started.session_id!==session)throw new Error('听写会话标识不匹配，请重新打开 App。');
    ensureDictationPoll();
    if(!micStarting){await cancelDictation(backendSession);await pollDictation();return;}
    for(;;){const s=await pollDictation();if(generation!==dictationGeneration||!micStarting)return;if(s&&(s.error||!s.busy))throw new Error(s.error||'识别未启动。');if(s?.ready)break;await new Promise(r=>setTimeout(r,350));}
    const mode=$('dictation-input').value;
    inputPhase=mode==='microphone'?'正在请求麦克风，请处理 macOS 授权提示…':'正在请求系统音频'+(mode==='all'?'与麦克风':'')+'，请处理 macOS 授权提示…';
    nativeInput=true;
    let timeout;
    const result=await Promise.race([native('audioInputStart',JSON.stringify({mode,session})),new Promise((_,reject)=>{timeout=setTimeout(()=>reject(new Error('音频授权或启动未完成；请处理系统提示后再点开始。')),60000);})]).finally(()=>clearTimeout(timeout));
    if(generation!==dictationGeneration||!micStarting||inputSession!==session)return;
    if(result[0]!=='ok')throw new Error(result[1]||'音频输入未启动。');
    inputPhase='';micStarting=false;micActive=true;notice('正在听写');await pollDictation();
  }catch(e){
    if(generation!==dictationGeneration)return;
    const cancelled=!micStarting;await releaseMic(generation);if(generation!==dictationGeneration)return;
    disconnectStopping=true;micControls(true);ensureDictationPoll();$('dictation-loading').hidden=true;
    $('dictation-status').textContent='已关闭收音，正在取消这次启动并确认后台停止。';
    await cancelDictation(session).catch(()=>{});if(generation!==dictationGeneration)return;
    await pollDictation();if(generation!==dictationGeneration)return;
    if(!window.dictationBusy)$('dictation-status').textContent=cancelled?'已取消':'未开始';
    if(!cancelled)notice('听写未开始：'+e.message+(window.dictationBusy?'；正在确认后台停止。':''),true);
  }
};
async function stopMic(abort){
  if(stopPromise){
    // Cancel must still work while graceful stop is waiting for a chunk response.
    if(abort){const session=backendSession;inputSession=null;micPending=[];inputBuffers={};micDraining=false;disconnectStopping=true;ensureDictationPoll();await releaseMic();await cancelDictation(session);}
    return stopPromise;
  }
  const request=finishStop(abort);stopPromise=request;try{await request;}finally{if(stopPromise===request)stopPromise=null;}
}
async function finishStop(abort){
  const generation=dictationGeneration,session=backendSession,starting=micStarting;
  micStopping=true;
  if(abort||starting)inputSession=null;
  await releaseMic(generation);if(generation!==dictationGeneration)return;
  if(!session)return;
  if(abort||starting){micPending=[];inputBuffers={};micStopping=false;micDraining=false;disconnectStopping=true;ensureDictationPoll();await cancelDictation(session);}
  else{for(const source of Object.keys(inputBuffers))flushInput(source);micDraining=true;await sendMic();}
  if(generation===dictationGeneration)await pollDictation();
}
$('dictation-stop').onclick=()=>stopMic(false).catch(e=>notice(e.message,true));
$('dictation-cancel').onclick=()=>stopMic(true).catch(e=>notice(e.message,true));
$('dictation-copy').onclick=async()=>{try{await native('copy',$('dictation-text').value);notice('听写文字已复制。');}catch(e){notice(e.message,true);}};
$('dictation-clear').onclick=()=>{$('dictation-text').value='';$('dictation-saved').textContent='';dictationBaseText='';dictationSignature='';};
$('dictation-save').onclick=async()=>{try{const paths=await native('folder');if(!paths[0])return;const result=await api('/api/dictation/save',{text:$('dictation-text').value,title:'听写',output:paths[0]});$('dictation-saved').textContent='已保存：'+result.path;}catch(e){notice(e.message,true);}};
window.stopDictationOnLeave=()=>{if(micActive||micStarting)void stopMic(false);};
window.addEventListener('pagehide',()=>{
  inputSession=null;micStarting=false;micActive=false;micPending=[];inputBuffers={};micDraining=false;
  if(nativeInput){nativeInput=false;void native('audioInputStop');}
  if(window.dictationBusy)void cancelDictation(backendSession,true).catch(()=>{});
});
