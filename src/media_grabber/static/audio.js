'use strict';
let audioState=null,audioOutput='',audioVoices=[],audioInitialized=false,audioRefreshing=false,audioAttempted=false,audioConfigPromise=null;
const audioURLs=new Map();
let audioModels=[],voiceStore='',referenceURL=null,referenceImportPromise=null;
let audioCreateMethod='clone';
let audioMode='apply', audioDrafts={}, previewTickets={}, heardPreview='', savedVoice=null;
const trialText='你好，这是一段声音试听。我会清楚、自然地说话，让你判断这个音色是否合适。';
function modelModes(m){return m.audio_modes||((m.capabilities||[]).includes('design')?['create']:['apply','create']);}
function modeModels(){return audioModels.filter(m=>m.available&&modelModes(m).includes(audioMode)&&(audioMode!=='create'||m.capabilities.includes(audioCreateMethod)));}
function showCreateMethods(){
 const supported=['clone','design','builtin_voice'].filter(c=>audioModels.some(m=>m.available&&modelModes(m).includes('create')&&m.capabilities.includes(c)));
 if(!supported.includes(audioCreateMethod))audioCreateMethod=supported[0]||'clone';
 $('ai-create-methods').hidden=audioMode!=='create';
 document.querySelectorAll('[data-voice-method]').forEach(b=>{b.hidden=!supported.includes(b.dataset.voiceMethod);b.disabled=!!audioState?.busy;b.setAttribute('aria-pressed',String(b.dataset.voiceMethod===audioCreateMethod));});
 if(audioMode==='create')$('ai-mode-hint').textContent={clone:'放入参考人声 → 用新台词试听 → 保存音色',design:'描述想要的声音 → 生成试听 → 保存音色',builtin_voice:'选择内置音色并调整风格 → 试听 → 保存预设'}[audioCreateMethod];
}
document.querySelectorAll('[data-voice-method]').forEach(b=>b.onclick=()=>{if(audioState?.busy)return;audioCreateMethod=b.dataset.voiceMethod;fillAudioModels();updateVoiceSave();});

function previewKey(){return JSON.stringify([audioMode,$('ai-model').value,$('ai-text').value,$('ai-voice').value,$('ai-speaker').value,$('ai-instruct').value,$('ai-reference-text').value,$('ai-reference-location').textContent,$('ai-reference-path').value,$('ai-reference-start').value,$('ai-reference-end').value]);}
function currentPreview(){const t=previewTickets[audioMode],p=audioState?.preview;return t&&p&&p.id===t.id&&t.key===previewKey()?p:null;}
function updateVoiceSave(){
 const p=currentPreview(),show=audioMode==='create'&&p?.status==='完成';
 $('ai-save-voice-panel').hidden=!show;
 const usable=modeModels().some(m=>m.path===$('ai-model').value);
 $('ai-preview').disabled=!!audioState?.busy||!!referenceImportPromise||!usable;$('ai-generate').disabled=!!audioState?.busy||!!referenceImportPromise||!usable;
 $('ai-save-voice').disabled=!show||audioState?.busy||!!referenceImportPromise||heardPreview!==p?.id;
 $('ai-save-hint').textContent=heardPreview===p?.id?'可以继续调整，满意后再保存':'先播放试音，再保存音色';
 $('ai-preview-result').hidden=!currentPreview();
}
function fillAudioModels(preferred){
 showCreateMethods();const models=modeModels();$('ai-model').replaceChildren(...models.map(m=>new Option(m.name,m.path)));
 $('ai-model').value=models.find(m=>m.path===preferred)?.path||models.find(m=>m.kind===(audioMode==='create'?'voice_design':'base'))?.path||models[0]?.path||'';
 if(!models.length)$('ai-model').append(new Option('此模式暂无可用模型',''));
 showAudioModel();
}
function setAudioMode(mode){
 if(audioState?.busy||mode===audioMode)return;
 audioDrafts[audioMode]={text:$('ai-text').value,instruct:$('ai-instruct').value,model:$('ai-model').value,voice:$('ai-voice').value,speaker:$('ai-speaker').value,method:audioCreateMethod};
 document.querySelectorAll('#ai-page audio').forEach(p=>p.pause());
 audioMode=mode;const draft=audioDrafts[mode]||{};audioCreateMethod=draft.method||audioCreateMethod;
 $('ai-text').value=draft.text??(mode==='create'?trialText:'');$('ai-instruct').value=draft.instruct||'';
 fillAudioModels(draft.model);
 if([...$('ai-voice').options].some(o=>o.value===draft.voice))$('ai-voice').value=draft.voice;
 if([...$('ai-speaker').options].some(o=>o.value===draft.speaker))$('ai-speaker').value=draft.speaker;
 $('ai-mode-toggle').innerHTML=(mode==='create'?'创建音色':'创建音频')+' <span aria-hidden="true">⌄</span>';
 $('ai-mode-menu').hidden=true;$('ai-mode-toggle').setAttribute('aria-expanded','false');
 document.querySelectorAll('[data-audio-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.audioMode===mode)));
 $('ai-workspace').dataset.mode=mode;
 $('ai-text-label').textContent=mode==='create'?'试听文本':'朗读文本';
 $('ai-text').placeholder=mode==='create'?'用一两句简短的话判断声音效果。':'输入要说的话，按原文生成。';
 $('ai-mode-hint').textContent=mode==='create'?'设定声音 → 生成试音 → 试听满意后存入音色库':'选择音色，输入正文，试听或生成全文。';
 $('ai-preview').textContent=mode==='create'?'生成试音':'试听一句';$('ai-generate').hidden=mode==='create';$('ai-destination').hidden=mode==='create';
 const text=$('ai-text-block'),row=$('ai-model').closest('section').querySelector('.ai-model-row');
 if(mode==='create'){text.before($('ai-instruct-wrap'));text.before($('ai-reference-wrap'));text.before(row);}else{text.after(row);row.after($('ai-instruct-wrap'));$('ai-destination').after($('ai-reference-wrap'));}
 showCreateMethods();showVoiceChoice();if(audioState)renderAudio(audioState);
}
$('ai-model-slot').append($('ai-model').parentElement);
$('ai-mode-toggle').onclick=()=>{const open=$('ai-mode-menu').hidden;$('ai-mode-menu').hidden=!open;$('ai-mode-toggle').setAttribute('aria-expanded',String(open));};
document.querySelectorAll('[data-audio-mode]').forEach(b=>b.onclick=()=>setAudioMode(b.dataset.audioMode));
document.addEventListener('click',e=>{if(!e.target.closest('.ai-mode-picker')){$('ai-mode-menu').hidden=true;$('ai-mode-toggle').setAttribute('aria-expanded','false');}});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){$('ai-mode-menu').hidden=true;$('ai-mode-toggle').setAttribute('aria-expanded','false');}});
$('ai-workspace').addEventListener('input',updateVoiceSave);
$('ai-workspace').addEventListener('change',updateVoiceSave);

function audioButton(label,fn,disabled=false){const b=el('button',label,'secondary');b.disabled=disabled;b.onclick=async()=>{try{await fn();}catch(e){notice(e.message,true);}};return b;}
async function audioRequest(path,body){const state=await api('/api/audio/'+path,body);renderAudio(state);return state;}
function releaseAudio(){for(const url of audioURLs.values())URL.revokeObjectURL(url);audioURLs.clear();}
async function playSegment(s,container,button){
  button.disabled=true;
  try{
    let url=audioURLs.get(s.id+':'+s.revision);
    if(!url){const r=await fetch('/api/audio/media/'+s.id,{headers:{Authorization:'Bearer '+token}});if(!r.ok)throw new Error('这段音频已失效，请重新生成。');url=URL.createObjectURL(await r.blob());audioURLs.set(s.id+':'+s.revision,url);}
    let player=container.querySelector('audio');if(!player){player=el('audio');player.controls=true;container.append(player);}player.src=url;player.onplay=()=>{if(audioState?.preview?.id===s.id){heardPreview=s.id;updateVoiceSave();}};await player.play().catch(()=>{});
  }finally{button.disabled=false;}
}
function renderAudio(state){
  audioState=state;window.audioBusy=state.busy;showCreateMethods();
  $('ai-status').textContent=state.status;$('ai-error').textContent=state.error||'';
  for(const id of ['ai-generate','ai-preview','ai-save-resources','ai-reload','ai-reset','ai-folder','ai-library-pick','ai-model','ai-speaker','ai-instruct','ai-models-pick','ai-reference-load','ai-reference-pick','ai-store-pick','ai-save-voice','ai-clone-model','ai-reference-text','ai-voice-name','ai-design-reference-text','ai-mode-toggle'])$(id).disabled=state.busy;
  $('ai-cancel').disabled=!state.busy;$('ai-text').disabled=state.busy;$('ai-voice').disabled=state.busy;
  $('ai-segments-section').hidden=audioMode==='create'||!state.segments.length;
  $('ai-used-model').textContent=state.model?`本次全文使用：${state.model.name} · ${state.model.path}。单段重做继续使用本次模型；切换模型后点击“生成全文”才会应用。`:'';
  $('ai-resume').disabled=state.busy||!state.segments.some(s=>s.status!=='完成');
  $('ai-export').disabled=state.busy||!state.segments.length||state.segments.some(s=>s.status!=='完成');
  const valid=new Set([...state.segments,...(state.preview?[state.preview]:[])].map(s=>s.id+':'+s.revision));
  for(const [key,url] of audioURLs)if(!valid.has(key)){URL.revokeObjectURL(url);audioURLs.delete(key);}
  const preview=$('ai-preview-result'),ps=JSON.stringify([state.preview,state.busy]);
  if(preview.dataset.signature!==ps){preview.dataset.signature=ps;preview.replaceChildren();if(state.preview){const s=state.preview;preview.append(el('p','试音（'+(s.model||'当前音色')+'）：'+s.text,'hint'));if(s.status==='完成'){const b=audioButton('播放试音',()=>playSegment(s,preview,b),state.busy);preview.append(b);}}}
  const host=$('ai-segments');
  for(const node of [...host.children])if(!state.segments.some(s=>s.id===node.dataset.id))node.remove();
  state.segments.forEach((s,i)=>{
    let row=host.querySelector('[data-id="'+s.id+'"]');const signature=JSON.stringify([s,state.busy]);
    if(row?.dataset.signature===signature)return;
    const old=row,edited=old && old.querySelector('textarea').value!==old.dataset.text ? old.querySelector('textarea').value : null;row=el('div',undefined,'audio-segment');row.dataset.id=s.id;row.dataset.signature=signature;row.dataset.text=s.text;
    row.append(el('p',`${i+1} · ${s.status}${s.duration?' · '+s.duration.toFixed(1)+' 秒':''}`));
    const input=el('textarea');input.value=edited??s.text;input.maxLength=250;input.disabled=state.busy;input.setAttribute('aria-label',`第 ${i+1} 段文本`);row.append(input);
    const actions=el('div',undefined,'toolbar');
    const redo=audioButton('保存并重做本段',async()=>{await saveAudioEdits();await audioRequest('redo',{id:s.id});},state.busy);
    const save=audioButton('保存文字',()=>saveAudioEdits(),state.busy||input.value===s.text);
    input.oninput=()=>{save.disabled=state.busy||input.value===s.text;$('ai-text').value=[...host.querySelectorAll('textarea')].map(n=>n.value).join('');updateAudioCount();$('ai-export').disabled=true;};
    actions.append(redo,save);
    if(s.status==='完成'){const b=audioButton('试听本段',()=>playSegment(s,row,b),state.busy);actions.append(b);}
    row.append(actions);if(old)old.replaceWith(row);else host.append(row);
  });
  // Unsaved edits must not be mistaken for the audio being exported.
  const dirty=[...host.querySelectorAll('textarea')].some((n,i)=>n.value!==state.segments[i].text);
  if(dirty)$('ai-export').disabled=true;
  const result=$('ai-export-result');result.replaceChildren();if(state.export){result.append(el('p','已导出：'+state.export.path,'path'));result.append(audioButton('打开文件位置',()=>native('reveal',state.export.path)));}
  const sample=currentPreview();
  if(sample?.status==='完成'){
    $('ai-design-save').hidden=sample.kind!=='voice_design';
    if($('ai-design-reference-text').dataset.sample!==sample.id){$('ai-design-reference-text').value=sample.text;$('ai-design-reference-text').dataset.sample=sample.id;$('ai-saved-result').textContent='';}
  }
  updateVoiceSave();updateAudioCount();updateReferenceControls();
  const m=state.metrics;$('ai-metrics').textContent=m.total_seconds?`本次处理 ${m.total_seconds} 秒 · 冷启动 ${m.load_seconds??'—'} 秒 · 进程峰值内存 ${m.peak_memory_mb??'—'} MB`:'';
}
function updateAudioCount(){
  $('ai-count').textContent=$('ai-text').value.length+' 字';
  if(audioMode==='apply' && audioState?.segments.length && $('ai-text').value!==audioState.segments.map(s=>s.text).join('')){
    $('ai-export').disabled=true;$('ai-status').textContent='全文输入已更改，请重新生成全文后导出。';
  }
}
async function saveAudioEdits(){
  const edits=[...$('ai-segments').querySelectorAll('textarea')].map((n,i)=>({id:audioState.segments[i].id,text:n.value}));
  if(audioMode==='apply'&&$('ai-text').value!==edits.map(edit=>edit.text).join(''))throw new Error('全文输入已更改，请先生成全文；当前分段不能覆盖新输入。');
  let state=audioState;
  for(const edit of edits)if(edit.text!==state.segments.find(s=>s.id===edit.id).text)state=await api('/api/audio/edit/'+edit.id,{text:edit.text});
  $('ai-text').value=state.segments.map(s=>s.text).join('');renderAudio(state);updateAudioCount();
}
$('ai-text').oninput=updateAudioCount;
async function audioMetadata(path){
  try{return await api(path,undefined,AbortSignal.timeout(12000));}
  catch(e){if(e.name==='TimeoutError'||e.name==='AbortError')throw new Error('读取本地资源超时。请查看 macOS 是否在等待“夜之主的工具箱”访问文件夹的允许提示；也可在资源设置重新选择目录后刷新。');throw e;}
}
async function loadAudioConfig(){
  if(audioConfigPromise)return audioConfigPromise;
  audioAttempted=true;
  audioConfigPromise=(async()=>{
    $('ai-resource-state').textContent='正在读取本地模型和音色…';
    $('ai-model-purpose').textContent='正在读取本地资源…';
    // Show and allow editing saved paths even when an external folder is unavailable.
    const c=await audioMetadata('/api/config');
    audioOutput=c.settings?.audio_output||c.output;$('ai-output').textContent=audioOutput;
    $('ai-library').value=c.settings?.audio_library||'';$('ai-python').value=c.settings?.audio_python||'';
    $('ai-models-root').value=c.settings?.model_registry||c.settings?.audio_models||'';
    const results=await Promise.allSettled([
      (async()=>{
        const v=await audioMetadata('/api/audio/voices');audioVoices=v.voices;voiceStore=v.store;$('ai-voice-store').value=v.store;$('ai-store-path').textContent='音色保存到：'+v.store;renderVoiceLibrary();
        const selected=$('ai-voice').value;$('ai-voice').replaceChildren(...v.voices.map(v=>new Option(v.name,v.id)));if(v.voices.some(v=>v.id===selected))$('ai-voice').value=selected;
        $('ai-resource-state').textContent=v.error||`已找到 ${v.voices.length} 个音色。模型将在点击生成时加载。`;
        if(v.error)$('ai-resources').open=true;
      })(),loadAudioModels()
    ]);
    const error=results.find(r=>r.status==='rejected');
    if(error)throw error.reason;
    showAudioModel();audioInitialized=true;
  })();
  try{return await audioConfigPromise;}
  catch(e){$('ai-resource-state').textContent=e.message;$('ai-model-purpose').textContent=e.message;$('ai-resources').open=true;throw e;}
  finally{audioConfigPromise=null;}
}
window.refreshAudio=async()=>{if(audioRefreshing)return;audioRefreshing=true;try{if(!audioAttempted)await loadAudioConfig();renderAudio(await api('/api/audio/state'));}finally{audioRefreshing=false;}};
function audioHandler(id,fn){$(id).onclick=async()=>{try{await fn();}catch(e){notice(e.message,true);}};}
audioHandler('ai-preview',async()=>{
 const key=previewKey(),mode=audioMode;
 const state=await audioRequest('generate',{...audioSelection(),preview:true});
 previewTickets[mode]={id:state.preview.id,key};heardPreview='';savedVoice=null;$('ai-use-saved').hidden=true;renderAudio(state);
});
audioHandler('ai-generate',async()=>{await audioRequest('generate',audioSelection());releaseAudio();});
audioHandler('ai-cancel',()=>audioRequest('cancel',{}));
audioHandler('ai-resume',async()=>{await saveAudioEdits();await audioRequest('redo',{});});
function resetAudioReference(){
  if(referenceURL)URL.revokeObjectURL(referenceURL);referenceURL=null;
  $('ai-reference-player').replaceChildren();$('ai-reference-location').textContent='';delete $('ai-reference-location').dataset.loaded;
  for(const id of ['ai-reference-path','ai-reference-end','ai-reference-text'])$(id).value='';
  $('ai-reference-start').value='0';
}
audioHandler('ai-reset',async()=>{if(referenceImportPromise)throw new Error('请等待参考片段载入完成，再清空本次配音。');await audioRequest('reset',{});releaseAudio();resetAudioReference();$('ai-text').value='';updateAudioCount();});
audioHandler('ai-export',()=>audioRequest('export',{title:$('ai-title').value,format:$('ai-format').value,output:audioOutput}));
audioHandler('ai-folder',async()=>{const paths=await native('folder');if(!paths[0])return;const c=await api('/api/settings',{audio_output:paths[0]});audioOutput=c.audio_output||paths[0];$('ai-output').textContent=audioOutput;});
audioHandler('ai-library-pick',async()=>{const paths=await native('folder');if(paths[0])$('ai-library').value=paths[0];});
audioHandler('ai-save-resources',async()=>{await api('/api/settings',{audio_library:$('ai-library').value,audio_python:$('ai-python').value,audio_voice_store:$('ai-voice-store').value,...($('ai-models-root').value?{model_registry:$('ai-models-root').value}:{})});await loadAudioConfig();notice('音频资源设置已保存。');});
audioHandler('ai-reload',()=>loadAudioConfig());
function audioSelection(){
  const model=modeModels().find(m=>m.path===$('ai-model').value);
  if(!model?.available||!modelModes(model).includes(audioMode))throw new Error('请选择可用于配音的本地模型。');
  if(model.capabilities.includes('clone')&&$('ai-voice').value==='__reference__'&&$('ai-reference-location').dataset.loaded!==JSON.stringify([$('ai-reference-path').value,$('ai-reference-start').value,$('ai-reference-end').value]))throw new Error('请先载入当前参考片段。');
  return {text:$('ai-text').value,voice:$('ai-voice').value,model:model.path,speaker:$('ai-speaker').value,instruct:$('ai-instruct').value,reference_text:$('ai-reference-text').value};
}
function showVoiceChoice(){
  const model=modeModels().find(m=>m.path===$('ai-model').value),c=model?.capabilities||[];
  const voice=audioMode==='apply'?audioVoices.find(v=>v.id===$('ai-voice').value):null;
  $('ai-reference-wrap').hidden=!c.includes('clone')||$('ai-voice').value!=='__reference__';
  $('ai-speaker-wrap').hidden=!c.includes('builtin_voice')||!!voice;
  $('ai-instruct-wrap').hidden=!(c.includes('design')||(c.includes('style')&&!voice));
  $('ai-voice-location').textContent=voice?'音色配置：'+voice.path+(voice.reference_audio?'；参考音频：'+voice.reference_audio:'；内置音色：'+voice.speaker):'';
  $('ai-voice-reveal').disabled=!voice;
}
function showAudioModel(){
  const model=modeModels().find(m=>m.path===$('ai-model').value),c=model?.capabilities||[];
  $('ai-model-path').textContent=model?.path||'尚未找到本地模型';$('ai-model-reveal').disabled=!model;
  $('ai-voice-wrap').hidden=audioMode==='create'||!c.includes('saved_voice');
  $('ai-instruct-label').textContent=c.includes('design')?'声音描述（必填）':'语气与风格（可选）';
  $('ai-model-purpose').textContent=model?.reason||(c.includes('clone')?'声音模拟 · 已存音色或参考录音':c.includes('design')?'造声 · 描述声音，试听后可保存复用':c.includes('builtin_voice')?'内置音色 · 可调风格或复用预设':'请选择已接入的模型。');
  const old=$('ai-voice').value;
  const available=audioVoices.filter(v=>(c.includes('clone')&&v.kind==='base')||(c.includes('builtin_voice')&&v.kind==='custom_voice'&&v.model_path===model.path));
  const choice=c.includes('clone')?new Option('新参考录音 · 模拟一个声音','__reference__'):new Option('使用内置音色','');
  $('ai-voice').replaceChildren(choice,...available.map(v=>new Option(v.name,v.id)));
  $('ai-voice').value=audioMode==='create'?choice.value:([choice.value,...available.map(v=>v.id)].includes(old)?old:available[0]?.id||choice.value);
  const speaker=$('ai-speaker').value;$('ai-speaker').replaceChildren(...(model?.speakers||[]).map(name=>new Option(name,name)));
  if(model?.speakers.includes(speaker))$('ai-speaker').value=speaker;
  showVoiceChoice();
}
function useVoice(v){
  const model=audioModels.find(m=>m.available&&modelModes(m).includes('apply')&&m.path===v.model_path);
  if(!model){notice('此音色对应的模型不在当前可用清单中，请在资源设置定位：'+v.model_path,true);return;}
  setAudioMode('apply');$('ai-model').value=model.path;showAudioModel();$('ai-voice').value=v.id;showVoiceChoice();
  $('ai-model').scrollIntoView({block:'center'});
}
function renderVoiceLibrary(){
  $('ai-voice-list').replaceChildren(...audioVoices.map(v=>{
    const row=el('div',undefined,'audio-model-entry');row.append(el('p',v.name+(v.kind==='base'?' · 声音模拟':' · 内置音色预设')),audioButton('使用',()=>useVoice(v)),audioButton('打开位置',()=>native('reveal',v.path)));
    const info=el('details');info.append(el('summary','文件与模型位置'),el('p','配置：'+v.path,'path'));
    if(v.reference_audio)info.append(el('p','参考音频：'+v.reference_audio,'path'));
    info.append(el('p','复用模型：'+v.model_path,'path'));row.append(info);
    return row;
  }));
  if(!audioVoices.length)$('ai-voice-list').textContent='还没有保存的音色。完成试音后，可给满意的声音命名保存。';
}
async function loadAudioModels(){
  const data=await audioMetadata('/api/audio/models');audioModels=data.models;
  $('ai-models-root').value=data.root;
  const chosen=$('ai-model').value||data.selected;
  fillAudioModels(chosen);
  $('ai-model-inventory').replaceChildren(...audioModels.map(m=>{
    const row=el('div',undefined,'audio-model-entry');row.append(el('p',m.name+' · '+(m.available||m.recognition_available?(m.functions||[]).join('、')||'可用':m.reason)),el('p',m.path,'path'));
    row.append(audioButton('打开位置',()=>native('reveal',m.path)));return row;
  }));
  const clone=$('ai-clone-model').value;
  $('ai-clone-model').replaceChildren(...audioModels.filter(m=>m.available&&modelModes(m).includes('apply')&&m.capabilities.includes('clone')).map(m=>new Option(m.name,m.path)));
  if(audioModels.some(m=>m.path===clone))$('ai-clone-model').value=clone;
  window.renderModelManager?.(data);
  if(!window.dictationBusy) window.setDictationModels?.(audioModels);
  showAudioModel();
}
$('ai-model').onchange=()=>{showAudioModel();updateVoiceSave();};
audioHandler('ai-model-reveal',()=>native('reveal',$('ai-model').value));
audioHandler('ai-models-pick',async()=>{const paths=await native('folder');if(!paths[0])return;await api('/api/settings',{model_registry:paths[0]});await loadAudioModels();});
// Read resources when this page is first opened; ordinary downloads need no audio access.

$('ai-voice').onchange=showVoiceChoice;
audioHandler('ai-voice-reveal',()=>{const v=audioVoices.find(v=>v.id===$('ai-voice').value);if(v)return native('reveal',v.path);});
audioHandler('ai-reference-pick',async()=>{const paths=await native('files');if(paths[0]){$('ai-reference-path').value=paths[0];$('ai-reference-start').value='0';$('ai-reference-end').value='';await importAudioReference();}});
function referenceSelection(){return [$('ai-reference-path').value,$('ai-reference-start').value,$('ai-reference-end').value];}
function updateReferenceControls(){
  const busy=!!audioState?.busy||!!referenceImportPromise;
  for(const id of ['ai-reference-load','ai-reference-pick','ai-reference-path','ai-reference-start','ai-reference-end','ai-reference-text','ai-reset'])$(id).disabled=busy;
}
async function importAudioReference(){
  if(referenceImportPromise)return referenceImportPromise;
  const selection=referenceSelection(),key=JSON.stringify(selection),textBefore=$('ai-reference-text').value;
  const [path,start,end]=selection;
  delete $('ai-reference-location').dataset.loaded;
  $('ai-reference-location').textContent='正在载入参考片段…';
  $('ai-reference-player').replaceChildren();if(referenceURL)URL.revokeObjectURL(referenceURL);referenceURL=null;
  const request=(async()=>{
    const ref=await api('/api/audio/reference',{path,start:Number(start)||0,end:end?Number(end):null});
    const r=await fetch('/api/audio/reference/media',{headers:{Authorization:'Bearer '+token}});
    if(!r.ok)throw new Error('参考片段读取失败。');
    const blob=await r.blob();referenceURL=URL.createObjectURL(blob);
    const player=el('audio');player.controls=true;player.src=referenceURL;$('ai-reference-player').replaceChildren(player);
    // The response describes the submitted selection, never fields edited while it was pending.
    $('ai-reference-location').dataset.loaded=key;
    $('ai-reference-location').textContent='来源：'+ref.source+'；本次参考副本：'+ref.path+'；'+ref.duration.toFixed(1)+' 秒';
    if(JSON.stringify(referenceSelection())===key&&$('ai-reference-text').value===textBefore)$('ai-reference-text').value='';
  })();
  referenceImportPromise=request;updateReferenceControls();updateVoiceSave();
  try{return await request;}
  catch(e){$('ai-reference-location').textContent='参考片段未载入，请重新选择并载入。';throw e;}
  finally{if(referenceImportPromise===request)referenceImportPromise=null;updateReferenceControls();updateVoiceSave();}
}
audioHandler('ai-reference-load',importAudioReference);
audioHandler('ai-store-pick',async()=>{const paths=await native('folder');if(!paths[0])return;await api('/api/settings',{audio_voice_store:paths[0]});await loadAudioConfig();});
audioHandler('ai-save-voice',async()=>{
  if(!currentPreview()||heardPreview!==currentPreview().id)throw new Error('请先生成并播放当前设置的试音。');
  const v=await api('/api/audio/voices/save',{preview_id:audioState.preview.id,name:$('ai-voice-name').value,clone_model:$('ai-clone-model').value||null,reference_text:$('ai-design-reference-text').value});
  await loadAudioConfig();$('ai-saved-result').textContent='已保存：'+v.path+(v.reference_audio?'；参考音频：'+v.reference_audio:'');savedVoice=v;$('ai-use-saved').hidden=false;notice('音色已存入音色库，可在创建音频中选择。');
});

audioHandler('ai-use-saved',()=>{if(savedVoice)useVoice(savedVoice);});
