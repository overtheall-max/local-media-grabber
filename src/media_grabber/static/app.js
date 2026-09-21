'use strict';
let token = location.hash.slice(1);
history.replaceState(null, '', location.pathname);
const $ = id => document.getElementById(id);
const labels = {CREATED:'已创建',RESOLVING:'解析中',READY:'待选择格式',QUEUED:'已排入',DOWNLOADING:'下载中',POST_PROCESSING:'后处理 / 合并',VERIFYING:'校验与保存',COMPLETED:'已完成',FAILED:'失败',DRM_BLOCKED:'DRM 已阻断',AUTH_REQUIRED:'需要认证',UNSUPPORTED:'暂不支持',EXPIRED:'已过期'};
let selected = null, busy = false;
function notice(text='') { $('notice').textContent=text; }
async function api(path, body) {
  const response = await fetch(path,{method:body?'POST':'GET',headers:{Authorization:'Bearer '+token,...(body?{'Content-Type':'application/json','X-CSRF-Token':token}:{})},...(body?{body:JSON.stringify(body)}:{})});
  const data=await response.json();
  if(!response.ok) throw new Error(typeof data.detail==='string'?data.detail:'请求格式错误');
  return data;
}
function describe(f) {
  const kind=f.streams.join('+').replace('video','视频').replace('audio','音频');
  return `${f.format_id} · ${f.height?f.height+'p · ':''}${kind} · ${f.ext||'?'} · ${f.vcodec||'视频编码未知'} / ${f.acodec||'音频编码未知'}${f.supported?'':' · 暂不支持'}`;
}
function choose(task) {
  selected=task;
  $('selection').hidden=false;
  $('title').textContent=task.title;
  $('meta').textContent=`${task.host} · ${task.duration?Math.round(task.duration)+' 秒':'时长未知'} · DRM 未检出明确证据不等于确认无保护`;
  $('format').replaceChildren(); $('audio').replaceChildren(new Option('不添加音轨',''));
  for(const f of task.formats) {
    const option=new Option(describe(f),f.format_id); option.disabled=!f.supported;
    $('format').add(option);
    if(f.streams.length===1&&f.streams[0]==='audio'&&f.supported) $('audio').add(new Option(describe(f),f.format_id));
  }
  const first=task.formats.find(f=>f.supported);
  if(first) $('format').value=first.format_id;
  updateSelection();
}
function updateSelection(){
  const f=selected?.formats.find(f=>f.format_id===$('format').value);
  const videoOnly=f?.streams.length===1&&f.streams[0]==='video';
  $('audio').disabled=!videoOnly;
  if(!videoOnly) $('audio').value='';
  $('format-note').textContent=videoOnly?($('audio').value?'将下载视频与音轨，无转码合并为 MKV。':'当前选择为纯视频，保存后可能没有声音；可选择附加音轨。'):(['m3u8','m3u8_native'].includes(f?.protocol)?'HLS 下载后无转码封装为 MKV。':'保留所选格式，不自动转码。');
  $('download').disabled=busy||!f?.supported||selected?.status!=='READY';
}
$('format').onchange=updateSelection; $('audio').onchange=updateSelection;
$('analyze').onclick=async()=>{notice();try{await api('/api/analyses',{url:$('url').value.trim()});await refresh();}catch(e){notice(e.message);}};
$('url').onkeydown=e=>{if(e.key==='Enter'&&!$('analyze').disabled)$('analyze').click();};
$('download').onclick=async()=>{notice();$('download').disabled=true;try{const ids=[$('format').value];if($('audio').value)ids.push($('audio').value);await api(`/api/tasks/${selected.id}/download`,{format_ids:ids});$('selection').hidden=true;await refresh();}catch(e){notice(e.message);updateSelection();}};
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;}
async function refresh(){
  const tasks=await api('/api/tasks');
  busy=tasks.some(t=>['CREATED','RESOLVING','QUEUED','DOWNLOADING','POST_PROCESSING','VERIFYING'].includes(t.status));
  $('analyze').disabled=busy;
  if(!tasks.length)return;
  $('tasks').replaceChildren();
  for(const t of tasks){
    const row=el('div',undefined,'task'),head=el('div',undefined,'task-head');
    head.append(el('span',t.title||t.host,'task-title'),el('span',labels[t.status]||t.status,'status'+(t.error?' failed':'')));row.append(head);
    if(t.status==='DOWNLOADING'){
      const p=el('progress');if(t.progress.total){p.max=t.progress.total;p.value=t.progress.bytes||0;}row.append(p);
      row.append(el('p',`第 ${t.progress.stream||1}/${t.progress.stream_count||1} 路 · ${((t.progress.bytes||0)/1048576).toFixed(2)} MB${t.progress.total?' / '+(t.progress.total/1048576).toFixed(2)+' MB'+(t.progress.estimated?'（估计）':''): ' / 总大小未知'}`,'details'));
    }
    if(t.status==='READY'){
      const b=el('button','选择格式');b.disabled=busy;b.onclick=()=>choose(t);row.append(b);
      if(!selected)choose(t);
      else if(selected.id===t.id)selected=t;
    }
    if(t.error)row.append(el('p',`${t.error.message}\n${t.error.code} · ${labels[t.error.stage]||t.error.stage}${t.work_path?'\n临时文件保留：'+t.work_path:''}`,'details'));
    if(t.result)row.append(el('p',`${t.result.path}\n校验：${t.result.probe.streams.join(' + ')} · ${t.result.probe.duration.toFixed(2)} 秒 · 临时文件${t.result.temporary_files==='removed'?'已清理':'已登记保留'}`,'details'));
    $('tasks').append(row);
  }
  updateSelection();
}
async function init(){
  if(!token){notice('没有会话凭据。请从终端重新启动工具，由启动入口打开此页面。');$('analyze').disabled=true;return;}
  try{const c=await api('/api/config');$('output').textContent='保存目录：'+c.output;await refresh();
    setInterval(()=>refresh().catch(e=>notice(e.message)),1000);
  }catch(e){notice(e.message);$('analyze').disabled=true;}
}
init();
