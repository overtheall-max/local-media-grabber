'use strict';
const $=id=>document.getElementById(id);
let token=location.hash.slice(1)||sessionStorage.getItem('local-session')||'';
if(token)sessionStorage.setItem('local-session',token);
history.replaceState(null,'',location.pathname);
let page='download',selected=null,listId=null,listSource='',lastList=null,batchKey=null,loadingAll=false,historyPages=1;
let output='',convertOutput='',localFiles=[],allTasks=[],pendingSelection=null;
let pollTimer=null,refreshAgain=false;
let listOpenGeneration=0;
const selectedItems=new Set(),nativeRequests=new Map(),seenNotices=new Set();
const terminal=new Set(['COMPLETED','FAILED','DRM_BLOCKED','AUTH_REQUIRED','UNSUPPORTED','EXPIRED','CANCELLED','INTERRUPTED']);
const labels={CREATED:'已创建',RESOLVING:'解析中',READY:'待选择',NEEDS_SELECTION:'请选择音轨',QUEUED:'排队中',DOWNLOADING:'下载中',POST_PROCESSING:'合并中',VERIFYING:'校验中',COMMITTING:'保存中',COMPLETED:'已完成',FAILED:'失败',DRM_BLOCKED:'受保护',AUTH_REQUIRED:'需要登录',UNSUPPORTED:'暂不支持',EXPIRED:'已过期',RETRY_WAIT:'等待重试',CANCEL_PENDING:'正在停止',CANCELLED:'已取消',INTERRUPTED:'已中断',CONVERTING:'转换中'};
const formats=['mp4','mkv','mov','webm','avi','mp3','m4a','wav','flac','alac'];
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;}
function expandNotice(open){
  $('notice-details').hidden=!open;$('toggle-notice').setAttribute('aria-expanded',String(open));
  $('toggle-notice').textContent=open?'收起':'详情';
}
function notice(text,error=false){
  const ready=/^已就绪[。]?/.test(text);
  $('notice').textContent=ready?'已就绪':text;
  $('notice').title=text;$('notice-full').textContent=text;$('notice-full').hidden=ready;
  $('clear-notice').hidden=ready;$('message-panel').classList.toggle('has-error',error);
  expandNotice(false);
}
$('toggle-notice').onclick=()=>expandNotice($('notice-details').hidden);
window.addEventListener('error',e=>notice('界面错误：'+e.message,true));
window.addEventListener('unhandledrejection',e=>notice('操作未完成：'+(e.reason?.message||'请重试'),true));
function duration(s){if(!s)return'待解析';s=Math.round(s);return(s>=3600?Math.floor(s/3600)+':':'')+String(Math.floor(s/60)%60).padStart(2,'0')+':'+String(s%60).padStart(2,'0');}
async function api(path,body,signal,keepalive=false){const r=await fetch(path,{signal,keepalive,method:body===undefined?'GET':'POST',headers:{Authorization:'Bearer '+token,...(body===undefined?{}:{'Content-Type':'application/json','X-CSRF-Token':token})},...(body===undefined?{}:{body:JSON.stringify(body)})});const d=await r.json();if(!r.ok)throw new Error(typeof d.detail==='string'?d.detail:'请求无效');return d;}
async function action(path,body){try{const r=await api(path,body);await refresh();return r;}catch(e){notice(e.message,true);return null;}}
function native(action,path){if(!window.webkit?.messageHandlers?.native){if(action==='folder'){const p=prompt('输入保存文件夹的完整路径');return Promise.resolve(p?[p]:[]);}notice('请使用项目文件夹中的“夜之主的工具箱.app”打开系统选择器；浏览器模式可输入文件路径。');return Promise.resolve([]);}return new Promise(resolve=>{const id=crypto.randomUUID();nativeRequests.set(id,resolve);window.webkit.messageHandlers.native.postMessage({id,action,...(path?{path}: {})});});}
window.nativeResult=({id,paths})=>{nativeRequests.get(id)?.(paths);nativeRequests.delete(id);};
function switchPage(value){
  if(page==='dictation'&&value!=='dictation')window.stopDictationOnLeave?.();
  page=value;document.body.classList.toggle("dictation-view",page==="dictation");
  for(const name of ['download','convert','sniff','ai','dictation']){$(name+'-page').hidden=page!==name;$('nav-'+name).classList.toggle('active',page===name);}
  document.querySelector('.task-section').hidden=page==='ai'||page==='dictation';
  const copy={dictation:['DICTATION','把声音变成文字','选择输入来源，自动识别语音；停止后可编辑、复制和保存。'],ai:['AUDIO','让文字成为声音','选择音色，先试听，再逐段打磨与导出。'],download:['DOWNLOAD','保存你想看的视频','粘贴链接，选择内容和画质，剩下的交给我们。'],convert:['CONVERT','转换格式，轻松分享','多种来源格式，一次批量转换。所有操作都在本机完成。'],sniff:['BROWSER','浏览网页，发现音视频','打开网页，自行登录和播放，再分析你想保存的内容。']}[page];
  [$('eyebrow').textContent,$('page-title').textContent,$('subtitle').textContent]=copy;
  const modeBar=$('download-mode').parentElement;
  (page==='sniff'?$('sniff-panel'):$('download-page').querySelector('.source-card')).append(modeBar);
  const parent=page==='sniff'?$('sniff-selection-slot'):$('download-page');
  parent.append($('selection'));(page==='sniff'?$('sniff-destination-slot'):$('download-page')).append($('download-destination'));
  $('tasks-title').textContent=page==='convert'?'转换任务':'下载任务';historyPages=1;allTasks=[];renderTasks();refresh().catch(e=>notice(e.message,true));requestAnimationFrame(browserLayout);
}
for(const name of ['download','convert','sniff','ai','dictation'])$('nav-'+name).onclick=()=>switchPage(name);
async function chooseFolder(kind){
  const paths=await native('folder');if(!paths[0])return;
  try{
    const settings=await api('/api/settings',{[kind+'_output']:paths[0]});
    const path=settings[kind+'_output']||paths[0];
    if(kind==='download'){output=path;batchKey=null;}else convertOutput=path;
    $(kind+'-output').textContent=path;notice('保存位置已更新。');
  }catch(e){notice(e.message+'；继续使用原保存位置。',true);}
}
$('download-folder').onclick=()=>chooseFolder('download');
$('convert-folder').onclick=()=>chooseFolder('convert');
$('analyze').onclick=async()=>{const url=$('url').value.trim();if(!url){notice('请先输入目标网址。',true);return;}const mode=$('source-type').value;let list=mode==='playlist';if(mode==='auto'){try{const u=new URL(url);list=u.searchParams.has('list')||/playlist|\/sets\//i.test(u.pathname);}catch(e){notice('请输入有效的 HTTP(S) 网址。',true);return;}}listOpenGeneration++;$('analyze').disabled=true;pendingSelection=null;selected=null;listId=null;lastList=null;loadingAll=false;$('selection').hidden=true;$('playlist').hidden=true;try{if(list){listSource=url;const p=await api('/api/playlists/analyze',{url});listId=p.id;lastList=null;selectedItems.clear();batchKey=null;$('selection').hidden=true;notice('正在拉取列表，只预览内容，不会自动下载。');}else{const t=await api('/api/analyses',{url});pendingSelection=t.id;notice('正在解析视频的真实格式…');}await refresh();}catch(e){notice(e.message,true);}finally{$('analyze').disabled=false;}};
$('url').onkeydown=e=>{if(e.key==='Enter')$('analyze').click();};
async function listSavedPlaylists(){
  const lists=await api('/api/playlists'),previous=$('saved-list').value;
  $('saved-list').replaceChildren(new Option(lists.length?'选择已有列表':'暂无保留的列表',''));
  for(const p of lists)$('saved-list').add(new Option(`${p.title} · ${labels[p.status]||p.status} · ${p.entries.length} 条`,p.id));
  if(lists.some(p=>p.id===previous))$('saved-list').value=previous;
  $('open-saved-list').disabled=!$('saved-list').value;
}
async function openSavedPlaylist(){
  const id=$('saved-list').value;if(!id||$('analyze').disabled)return;
  const generation=++listOpenGeneration;$('open-saved-list').disabled=true;
  try{
    const p=await api('/api/playlists/'+id);
    if(generation!==listOpenGeneration||id!==$('saved-list').value||page!=='download')return;
    listId=id;listSource=p.source_url||'';pendingSelection=null;selected=null;loadingAll=false;batchKey=null;
    selectedItems.clear();delete $('list-items').dataset.signature;
    $('url').value=listSource;$('source-type').value='playlist';$('selection').hidden=true;
    renderList(p);schedulePoll();
    notice(listSource?'已打开保留的列表；请检查条目后继续。':'已打开保留的列表；需要重新解析或加载更多时，请在上方重新粘贴此列表地址。');
  }catch(e){notice(e.message,true);}
  finally{$('open-saved-list').disabled=!$('saved-list').value;}
}
$('saved-lists').ontoggle=()=>{if($('saved-lists').open)listSavedPlaylists().catch(e=>notice(e.message,true));};
$('refresh-saved-lists').onclick=()=>listSavedPlaylists().catch(e=>notice(e.message,true));
$('saved-list').onchange=()=>{$('open-saved-list').disabled=!$('saved-list').value;};
$('open-saved-list').onclick=openSavedPlaylist;
function describe(f){const kind=f.streams.includes('video')?(f.streams.includes('audio')?'音视频':f.audio_possible?'视频（音轨待确认）':'纯视频'):'纯音频';return`${f.height?f.height+'p · ':''}${(f.ext||'?').toUpperCase()} · ${kind}${f.language?' · '+f.language:''}${f.original_audio?' · 原始音轨':''}${f.audio_possible&&!f.streams.includes('audio')?' · 音轨待下载后确认':''} · ${f.format_id}`;}
function downloadMode(){return $('download-mode').value;}
function updateMode(){const audio=downloadMode()==='audio';$('height').disabled=audio;$('audio-column').hidden=audio;$('format-label').textContent=audio?'音频来源与文件格式':'画质与文件格式';$('mode-hint').textContent=audio?'优先下载独立音轨；只有合一来源时提取为 M4A（AAC 192 kbps）。':'保存视频，可选择画质和音轨。';$('download').textContent=audio?'仅下载音频':'下载所选视频';batchKey=null;}
$('download-mode').onchange=()=>{updateMode();if(selected&&['READY','NEEDS_SELECTION'].includes(selected.status))choose(selected);};
function choose(t){if(page!==(t.sniffed?'sniff':'download'))switchPage(t.sniffed?'sniff':'download');if(t.status==='NEEDS_SELECTION')$('download-mode').value=t.download_mode||'video';updateMode();selected=t;$('selection').hidden=false;$('title').textContent=t.title||'视频';$('meta').textContent=`${duration(t.duration)} · ${t.host} · ${t.formats.length} 个格式`;$('format').replaceChildren();$('audio').replaceChildren(new Option('不添加音轨',''));const audioMode=downloadMode()==='audio';const usable=t.formats.filter(f=>f.supported&&(audioMode?(f.streams.includes('audio')||f.audio_possible):f.streams.includes('video')));usable.sort((a,b)=>audioMode?(Number(b.streams.length===1)-Number(a.streams.length===1)||(b.tbr||0)-(a.tbr||0)):(b.height||0)-(a.height||0));for(const f of usable)$('format').add(new Option(describe(f),f.format_id));const tracks=t.formats.filter(f=>f.supported&&f.streams.length===1&&f.streams[0]==='audio');for(const f of tracks)$('audio').add(new Option(describe(f),f.format_id));const audio=tracks.find(f=>f.original_audio);if(audio)$('audio').value=audio.format_id;updateSelection();$('selection').scrollIntoView({behavior:'smooth',block:'nearest'});}
function updateSelection(){const f=selected?.formats.find(f=>f.format_id===$('format').value);const audioMode=downloadMode()==='audio';const video=f?.streams.length===1&&f.streams[0]==='video';$('audio').disabled=audioMode||!video;if(audioMode||!video)$('audio').value='';const extracting=audioMode&&(f?.streams.includes('video')||['m3u8','m3u8_native'].includes(f?.protocol));const ext=extracting?'m4a':!audioMode&&((video&&$('audio').value)||['m3u8','m3u8_native'].includes(f?.protocol))?'mkv':f?.ext;$('format-note').textContent=!f?(audioMode?'此来源没有可选音轨。':'此来源没有可选视频。'):`文件名：${selected?.title||'media'}.${ext||'?'}${extracting?' · 下载来源后提取音轨，AAC 192 kbps 重新编码，输出不含视频':audioMode?' · 仅保存音频，不重新编码':video&&!f?.audio_possible&&!$('audio').value?' · 当前仅视频，无声音':''}${ext==='mkv'?' · 无转码合并 / 封装':''}`;$('download').disabled=!f||!['READY','NEEDS_SELECTION'].includes(selected?.status);}
$('format').onchange=$('audio').onchange=updateSelection;
$('download').onclick=async()=>{if(!selected)return;const ids=[$('format').value];if($('audio').value)ids.push($('audio').value);$('download').disabled=true;const r=await action(`/api/tasks/${selected.id}/download`,{format_ids:ids,output,mode:downloadMode()});if(r){$('selection').hidden=true;notice('已加入下载队列。');}else updateSelection();};
function renderList(p){lastList=p;for(const msg of p.notices||[]){const k=p.id+msg;if(!seenNotices.has(k)){seenNotices.add(k);notice(msg);}}if(p.error&&!seenNotices.has(p.id+p.error.code)){seenNotices.add(p.id+p.error.code);notice(p.error.message,true);}$('playlist').hidden=false;$('list-title').textContent=p.title;$('list-count').textContent='已加载 '+p.entries.length+' 条';$('list-status').textContent=(p.error?p.error.message:(p.status==='RESOLVING'?'正在读取列表…':Object.entries(p.counts).map(([s,n])=>(labels[s]||s)+' '+n).join(' / ')||'勾选要保存的视频。'))+(p.entries.length>=1000?' · 已达单批 1000 条上限':'');const signature=JSON.stringify(p.entries);if($('list-items').dataset.signature!==signature){$('list-items').dataset.signature=signature;$('list-items').replaceChildren();for(const item of p.entries){const row=el('tr'),check=el('input');check.type='checkbox';check.checked=selectedItems.has(item.id);check.disabled=!item.available;check.setAttribute('aria-label','选择 '+item.title);check.onchange=()=>{check.checked?selectedItems.add(item.id):selectedItems.delete(item.id);batchKey=null;updateListSelection();};const c=el('td');c.append(check);const title=el('td');title.append(el('div',`${item.index}. ${item.title}`,'filename'));if(!item.available)title.append(el('small','不可用 / 已移除'));row.append(c,title,el('td',duration(item.duration)),el('td',item.ext?.toUpperCase()||'下载前解析'));$('list-items').append(row);}}updateListSelection();const retry=['FAILED','INTERRUPTED'].includes(p.status);$('load-more').textContent=retry?'重新解析':'加载更多';$('load-more').disabled=(!p.has_more&&!retry)||p.status==='RESOLVING';$('load-all').disabled=(!p.has_more&&!retry)||loadingAll||p.status==='RESOLVING';$('load-all').textContent=loadingAll?'正在拉取完整列表…':'拉取完整列表';}
function updateListSelection(){$('selected-count').textContent=`已选择 ${selectedItems.size} 条`;$('enqueue').disabled=!selectedItems.size||lastList?.status!=='READY';}
function markAll(on){for(const i of lastList?.entries||[])if(i.available){on?selectedItems.add(i.id):selectedItems.delete(i.id);}batchKey=null;delete $('list-items').dataset.signature;renderList(lastList);}
$('select-all').onclick=()=>markAll(true);$('clear-all').onclick=()=>markAll(false);
async function loadNext(){
  const retry=['FAILED','INTERRUPTED'].includes(lastList?.status);
  if(!retry&&!lastList?.has_more)return;
  const source=listSource||$('url').value.trim();
  if(!source){notice('请重新粘贴此列表地址后重试。',true);loadingAll=false;return;}
  const id=listId,generation=++listOpenGeneration,p=await api('/api/playlists/analyze',{url:source,playlist_id:id,offset:retry?(lastList.offset||0):lastList.next_offset,limit:retry?(lastList.limit||200):200});
  if(id!==listId||generation!==listOpenGeneration)return;
  listSource=source;renderList(p);schedulePoll();
}
$('load-more').onclick=()=>loadNext().catch(e=>notice(e.message,true));$('load-all').onclick=()=>{loadingAll=true;loadNext().catch(e=>{loadingAll=false;notice(e.message,true);});};
$('enqueue').onclick=async()=>{batchKey??=crypto.randomUUID();$('enqueue').disabled=true;const r=await action(`/api/playlists/${listId}/enqueue`,{item_ids:[...selectedItems],key:batchKey,height:Number($('height').value),language:$('language').value,mode:downloadMode(),output});if(r)notice(`已加入 ${r.length} 条视频。最多同时下载 2 条，其余自动排队。`);};
$('height').onchange=$('language').onchange=()=>{batchKey=null;};$('retry-failed').onclick=()=>action(`/api/playlists/${listId}/retry-failed`,{});
async function addFiles(paths){if(!paths.length)return;notice('正在识别本机文件格式…');try{const found=await api('/api/local/inspect',{paths});for(const f of found){if(!localFiles.some(v=>v.path===f.path))localFiles.push({...f,target:$('target-format').value});}renderFiles();notice(`已识别 ${found.filter(f=>!f.error).length} 个文件${found.some(f=>f.error)?'；部分文件无法识别，详见表格。':'，可以开始转换。'}`,found.some(f=>f.error));}catch(e){notice(e.message,true);}}
$('add-files').onclick=async()=>addFiles(await native('files'));$('add-paths').onclick=()=>addFiles($('local-paths').value.split('\n').map(s=>s.trim()).filter(Boolean));
function renderFiles(){$('conversion-empty').hidden=!!localFiles.length;$('conversion-table').hidden=!localFiles.length;$('conversion-items').replaceChildren();for(const f of localFiles){const row=el('tr'),name=el('td');name.append(el('div',f.filename,'filename'),el('small',f.error||`${f.format} · ${(f.bytes/1048576).toFixed(1)} MB`));if(f.error)name.classList.add('error-text');const target=el('select');target.setAttribute('aria-label',f.filename+' 的目标格式');for(const fmt of formats)target.add(new Option(fmt.toUpperCase(),fmt));target.value=f.target;target.onchange=()=>{f.target=target.value;};const cell=el('td');cell.append(target);const remove=el('button','移除','quiet');remove.onclick=()=>{localFiles=localFiles.filter(v=>v!==f);renderFiles();};const last=el('td');last.append(remove);row.append(name,el('td',duration(f.duration)),cell,last);$('conversion-items').append(row);}$('convert-start').disabled=!localFiles.some(f=>!f.error);}
$('target-format').onchange=()=>{localFiles.forEach(f=>f.target=$('target-format').value);renderFiles();};
$('convert-start').onclick=async()=>{$('convert-start').disabled=true;const entries=localFiles.filter(f=>!f.error).map(f=>({path:f.path,target:f.target}));const r=await action('/api/conversions',{entries,output:convertOutput});if(r){localFiles=localFiles.filter(f=>f.error);notice(`已加入 ${r.length} 个转换任务。本地转换无需联网。`);}renderFiles();};
function ring(t){let fraction=null;if(t.status==='COMPLETED')fraction=1;else if(t.progress.fraction!==undefined)fraction=t.progress.fraction;else if(t.progress.total)fraction=Math.min(.99,((t.progress.stream||1)-1+(t.progress.bytes||0)/t.progress.total)/(t.progress.stream_count||1));const n=el('div',undefined,'ring'+(fraction===null&&!terminal.has(t.status)?' indeterminate':'')+(t.status==='COMPLETED'?' done':''));const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 38 38');for(const cls of ['track','value']){const c=document.createElementNS(svg.namespaceURI,'circle');c.setAttribute('cx','19');c.setAttribute('cy','19');c.setAttribute('r','16');c.setAttribute('pathLength','100');c.setAttribute('class',cls);if(cls==='value')c.setAttribute('stroke-dashoffset',String(100-(fraction===null?24:fraction*100)));svg.append(c);}n.append(svg,el('span',t.status==='COMPLETED'?'✓':fraction===null?'':Math.floor(fraction*100)+'%'));n.setAttribute('aria-label',t.status==='COMPLETED'?'已完成':fraction===null?labels[t.status]||t.status:`进度 ${Math.floor(fraction*100)}%`);return n;}
function taskMeta(t){const chosen=t.formats.filter(f=>t.selection.includes(f.format_id));const fmt=(t.kind==='convert'?t.target_format:null)||t.result?.filename?.split('.').pop()||t.target_format||(t.download_mode==='audio'&&(chosen[0]?.streams.includes('video')||['m3u8','m3u8_native'].includes(chosen[0]?.protocol))?'m4a':chosen.length>1?'mkv':chosen[0]?.ext)||'';const quality=t.download_mode==='audio'?null:chosen.find(f=>f.height)?.height;return `${duration(t.duration||t.result?.probe?.duration)}${t.kind==='download'?(t.download_mode==='audio'?' · 仅音频':' · 视频'):''}${quality?' · '+quality+'p':''}${fmt?' · '+fmt.toUpperCase():''}${t.result?' · '+(t.result.probe.bytes/1048576).toFixed(1)+' MB':t.progress.bytes?' · 当前流 '+(t.progress.bytes/1048576).toFixed(1)+' MB':''}${t.result?' · '+t.result.path:''}`;}
function renderTasks(){const filter=$('task-filter').value;const tasks=allTasks.filter(t=>(t.kind||'download')===(page==='convert'?'convert':'download')).filter(t=>filter==='all'||(filter==='active'&&!terminal.has(t.status))||(filter==='done'&&t.status==='COMPLETED')||(filter==='failed'&&terminal.has(t.status)&&t.status!=='COMPLETED'));const allowed=new Set(tasks.map(t=>t.id));for(const child of [...$('tasks').children])if(!allowed.has(child.dataset.id))child.remove();if(!tasks.length){const e=el('div',undefined,'empty compact');e.append(el('p','暂无记录，添加内容即可开始。'));$('tasks').append(e);}for(const t of tasks){const old=$('tasks').querySelector('[data-id="'+t.id+'"]');const signature=JSON.stringify([t.status,t.title,t.duration,t.error,t.result,t.notices,t.selection,t.formats]);if(old&&old.dataset.signature===signature){old.querySelector('.ring').replaceWith(ring(t));old.querySelector('.task-meta').textContent=taskMeta(t);if(selected?.id===t.id)selected=t;continue;}const row=el('div',undefined,'task'),main=el('div',undefined,'task-main'),actions=el('div',undefined,'task-actions');main.append(el('div',t.result?.filename||t.title||t.host,'task-title'));const chosen=t.formats.filter(f=>t.selection.includes(f.format_id));const fmt=t.target_format||(chosen.length>1?'mkv':chosen[0]?.ext)||'';const quality=chosen.find(f=>f.height)?.height;main.append(el('div',taskMeta(t),'task-meta'));if(t.error){main.append(el('div',t.error.message,'task-error'));}for(const msg of t.notices||[]){main.append(el('div',msg,'route-note'));}actions.append(el('span',labels[t.status]||t.status,'status'+(t.status==='COMPLETED'?' success':t.error?' error':'')));function button(text,fn){const b=el('button',text,'quiet');b.onclick=fn;actions.append(b);}if(['READY','NEEDS_SELECTION'].includes(t.status)){button('选择格式',()=>choose(t));}if(!terminal.has(t.status)&&!['COMMITTING','CANCEL_PENDING'].includes(t.status))button('取消',()=>action(`/api/tasks/${t.id}/cancel`,{}));if(terminal.has(t.status)&&t.status!=='COMPLETED')button('重试',()=>action(`/api/tasks/${t.id}/retry`,t.requires_source?{url:$('url').value.trim()}:{}));if(t.result){if(window.webkit?.messageHandlers?.native)button('打开位置',()=>native('reveal',t.result.path));if(t.kind!=='convert')button('转换格式',()=>{switchPage('convert');addFiles([t.result.path]);});}row.dataset.id=t.id;row.dataset.signature=signature;row.append(ring(t),main,actions);if(old)old.replaceWith(row);else $('tasks').append(row);if(selected?.id===t.id)selected=t;}tasks.forEach((t,i)=>{const row=$('tasks').querySelector('[data-id="'+t.id+'"]');if(row&&$('tasks').children[i]!==row)$('tasks').insertBefore(row,$('tasks').children[i]||null);});if(selected)updateSelection();}
function taskQuery(){return `kind=${page==='convert'?'convert':'download'}&state=${$('task-filter').value}`;}
let refreshing=false;
async function refresh(){
  if(page==='dictation'){await window.refreshDictation?.();return;}
  if(page==='ai'){if(window.refreshAudio)await window.refreshAudio();return;}
  if(refreshing){refreshAgain=true;return;}
  refreshing=true;
  const query=taskQuery();
  try{
    const batches=await Promise.all(Array.from({length:historyPages},(_,i)=>api(`/api/history?limit=100&offset=${i*100}&${query}`)));
    if(query!==taskQuery()){refreshAgain=true;return;}
    allTasks=batches.flat();renderTasks();
    $('more-history').hidden=batches.at(-1).length<100;
    $('clear-history').disabled=!allTasks.some(t=>terminal.has(t.status));
    if(pendingSelection&&['download','sniff'].includes(page)){
      const id=pendingSelection,selectionPage=page,t=await api('/api/tasks/'+id);
      if(id===pendingSelection&&page===selectionPage){
        if(['READY','NEEDS_SELECTION'].includes(t.status)){pendingSelection=null;choose(t);}
        else if(terminal.has(t.status)){pendingSelection=null;notice(t.error?.message||'解析未完成，请重试。',true);}
      }
    }
    if(page==='sniff')await refreshSniff();
    if(listId){
      const id=listId,generation=listOpenGeneration,p=await api('/api/playlists/'+id);
      if(id!==listId||generation!==listOpenGeneration)return;
      renderList(p);
      if(loadingAll){
        if(p.status==='FAILED'||p.status==='INTERRUPTED')loadingAll=false;
        else if(p.status==='READY'){
          if(p.has_more)await loadNext();
          else{loadingAll=false;markAll(true);notice('完整列表已拉取并全选，可下载选中项。');}
        }
      }
    }
  }finally{
    refreshing=false;
    schedulePoll();
    if(refreshAgain){refreshAgain=false;queueMicrotask(()=>refresh().catch(e=>notice(e.message,true)));}
  }
}
function schedulePoll(){
  clearTimeout(pollTimer);
  const busy=window.audioBusy||pendingSelection||loadingAll||lastList?.status==='RESOLVING'||allTasks.some(t=>!terminal.has(t.status));
  pollTimer=setTimeout(async()=>{try{await refresh();}catch(e){notice(e.message,true);}finally{schedulePoll();}},document.hidden?15000:busy||page==='sniff'?1200:5000);
}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh().catch(e=>notice(e.message,true));schedulePoll();});
$('refresh').onclick=()=>refresh().catch(e=>notice(e.message,true));$('task-filter').onchange=()=>{historyPages=1;refresh().catch(e=>notice(e.message,true));};$('more-history').onclick=()=>{historyPages++;refresh().catch(e=>notice(e.message,true));};$('clear-notice').onclick=()=>notice('已就绪。');
async function init(){if(!token){notice('没有会话凭据，请关闭并重新打开项目中的夜之主的工具箱 App。',true);$('analyze').disabled=true;return;}try{const c=await api('/api/config');output=c.settings?.download_output||c.output;convertOutput=c.settings?.convert_output||c.output;$('download-output').textContent=output;$('convert-output').textContent=convertOutput;$('network').textContent=c.dns_mode==='auto'?'网络：自动适配 · 系统解析不可用时向 Cloudflare 查询域名。转换不使用网络。':'网络：系统 DNS · 转换不使用网络。';$('history-retention').value=c.settings?.history_retention||'session';$('history-retention').disabled=!c.settings_enabled;await refresh();schedulePoll();}catch(e){notice(e.message,true);}}
init();

$('history-retention').onchange=async()=>{try{await api('/api/settings',{history_retention:$('history-retention').value});notice('已保存；下次启动生效。已保存文件和中断任务保留。');}catch(e){notice(e.message,true);}};
$('clear-history').onclick=async()=>{const r=await action('/api/history/clear',{kind:page==='convert'?'convert':'download'});if(r){batchKey=null;if(selected&&terminal.has(selected.status)){selected=null;$('selection').hidden=true;}notice(`已清空 ${r.cleared} 条已结束记录；文件未删除，进行中的任务保留。`);}};

let sniffSignature='';
async function refreshSniff(){
  const s=await api('/api/sniff');
  for(const msg of s.notices||[]){if(!seenNotices.has('sniff:'+msg)){seenNotices.add('sniff:'+msg);notice(msg);}}
  $('sniff-state').textContent=s.candidates.length?`${s.candidates.length} 个候选`:(s.mode==='native'?'等待分析当前页面':s.state==='RUNNING'?'兼容窗口正在捕获':'暂无候选');
  $('sniff-start').disabled=['STARTING','STOPPING'].includes(s.state);
  if(s.error&&s.error!==$('sniff-state').dataset.error){notice(s.error,true);$('sniff-state').dataset.error=s.error;}
  const signature=JSON.stringify(s.candidates);if(signature===sniffSignature)return;sniffSignature=signature;
  $('sniff-candidates').replaceChildren();
  if(!s.candidates.length)$('sniff-candidates').append(el('p','尚未发现媒体。请先在网页播放目标内容，再点击分析当前页面。','muted'));
  for(const c of s.candidates){
    const row=el('div',undefined,'sniff-candidate'),text=el('div');text.append(el('strong',c.title),el('p',`${c.type} · ${c.host}${c.duration?' · '+duration(c.duration):''} · ${c.status}`,'muted'));
    const b=el('button','选择并下载','secondary');b.onclick=async()=>{b.disabled=true;const t=await action(`/api/sniff/candidates/${c.id}/analyze`,{});if(t){selected=null;$('selection').hidden=true;pendingSelection=t.id;notice('正在解析此媒体的可用格式，请稍候。');}b.disabled=false;};row.append(text,b);$('sniff-candidates').append(row);
  }
}
function browserSend(action,values={}){
  if(!window.webkit?.messageHandlers?.native){notice('内嵌浏览器请使用“夜之主的工具箱.app”；此 Web 页面可通过兼容浏览器窗口嗅探。',true);return false;}
  window.webkit.messageHandlers.native.postMessage({id:crypto.randomUUID(),action,...values});return true;
}
function browserLayout(){const r=$('browser-view').getBoundingClientRect();browserSendSilent({visible:page==='sniff'&&!$('appearance-dialog')?.open&&!$('models-dialog')?.open,x:r.x,y:r.y,width:r.width,height:r.height});}
function browserSendSilent(values){window.webkit?.messageHandlers?.native?.postMessage({id:'layout',action:'browserLayout',...values});}
window.browserState=s=>{
  if(document.activeElement!==$('browser-url')&&s.url)$('browser-url').value=s.url;
  $('browser-back').disabled=!s.back;$('browser-forward').disabled=!s.forward;
  $('browser-status').textContent=s.error||(s.loading?'正在加载网页…':s.open?`网页已打开 · 已观察到 ${s.observed} 个媒体来源`:'浏览器已就绪');
  if(s.error)notice(s.error,true);
};
window.browserAnalyzed=async ok=>{$('browser-analyze').disabled=false;if(ok){await refreshSniff();notice('分析完成。选择下方媒体可查看格式并下载；没有结果时请先播放，再分析。');}else notice('页面分析失败，请重试。',true);};
$('browser-go').onclick=()=>{let url=$('browser-url').value.trim();if(!url){notice('请输入目标网页网址。',true);return;}if(!/^[a-z][a-z0-9+.-]*:/i.test(url))url='https://'+url;$('browser-url').value=url;browserLayout();browserSend('browserNavigate',{url});};
$('browser-url').onkeydown=e=>{if(e.key==='Enter')$('browser-go').click();};
for(const name of ['back','forward','reload'])$('browser-'+name).onclick=()=>browserSend('browserCommand',{command:name});
$('browser-analyze').onclick=()=>{if(browserSend('browserCommand',{command:'analyze'})){notice('正在分析当前页面已加载的视频和音频…');}};
$('sniff-start').onclick=async()=>{const url=$('browser-url').value.trim();if(!url){notice('请先输入网页网址。',true);return;}await action('/api/sniff/start',{url});};
$('sniff-stop').onclick=async()=>{if(window.webkit?.messageHandlers?.native){browserSend('browserCommand',{command:'close'});}else await action('/api/sniff/stop',{});};
window.addEventListener('resize',browserLayout);window.addEventListener('scroll',browserLayout,{passive:true});new ResizeObserver(browserLayout).observe($('browser-view'));

// Short path labels retain the complete location on hover.
for(const id of ['download-output','convert-output','ai-output']){const node=$(id);const refreshTitle=()=>{node.title=node.textContent;};new MutationObserver(refreshTitle).observe(node,{childList:true,characterData:true,subtree:true});refreshTitle();}
