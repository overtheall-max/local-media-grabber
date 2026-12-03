(() => {
  const dialog=$('models-dialog');let root='';
  window.renderModelManager=data=>{
    root=data.root;$('models-root').textContent=root;
    $('models-list').replaceChildren(...data.models.map(m=>{
      const row=el('div',undefined,'model-entry');
      const heading=el('div',undefined,'model-heading');
      heading.append(el('strong',m.name),el('span',m.available||m.recognition_available?'可用':m.dependency_available?'后台辅助':'未启用','model-badge'));
      const detail=el('details'),summary=el('summary','位置与说明');
      detail.append(summary,el('p','入口：'+(m.entry_path||m.path),'path'),el('p','模型文件：'+m.path,'path'),el('p',m.description||'','hint'));
      detail.append(audioButton('打开文件夹',()=>native('reveal',m.entry_path||m.path)));
      if(m.manifest_path)detail.append(audioButton('定位说明 TXT',()=>native('reveal',m.manifest_path)));
      row.append(heading,el('p',(m.functions||[]).join(' · ')+' · '+(m.engine||m.kind),'hint'));
      if(m.reason)row.append(el('p',m.reason,'hint'));
      row.append(detail);return row;
    }));
  };
  async function refresh(){
    if(window.audioBusy||window.dictationBusy)throw new Error('请先完成或停止当前音频任务，再刷新模型。');
    await loadAudioModels();
  }
  $('models-open').onclick=async()=>{dialog.show();browserLayout();try{await refresh();}catch(e){notice(e.message,true);}};
  $('models-refresh').onclick=async()=>{try{await refresh();}catch(e){notice(e.message,true);}};
  $('models-folder').onclick=()=>root&&native('reveal',root);
  $('models-help').onclick=()=>root&&native('reveal',root+'/00-添加模型说明.txt');
  $('models-close').onclick=()=>dialog.close();dialog.addEventListener('close',browserLayout);
  dialog.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();dialog.close();}});
})();
