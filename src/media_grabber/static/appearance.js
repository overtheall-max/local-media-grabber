'use strict';
(() => {
  const defaults = {clarity:70, darkness:35, contrast:70};
  const presets = {clear:{clarity:95,darkness:15,contrast:50}, balanced:defaults, readable:{clarity:30,darkness:65,contrast:95}};
  const dialog = $('appearance-dialog');
  let values = {...defaults}, timer, revision = 0, theme='night-lords';
  const hasNative = !!window.webkit?.messageHandlers?.native;
  function normalize(raw) {
    return Object.fromEntries(Object.entries(defaults).map(([key,fallback]) => [key, Math.max(0,Math.min(100,Number.isFinite(Number(raw?.[key])) ? Number(raw[key]) : fallback))]));
  }
  function renderTheme() {
    document.documentElement.dataset.theme=theme;
    $('legion-theme').value=theme;
    const night=theme==='night-lords', mark=document.querySelector('.brand-icon img');
    mark.src=night?'/night-lords.png':'/iron-warriors.png';mark.alt=night?'午夜领主徽记':'钢铁勇士徽记';
    document.querySelector('.brand small').textContent=night?'AVE DOMINUS NOX':'IRON WITHIN';
    $('theme-note').textContent=night?'深色半透明玻璃，高光随指针轻微流动。图标同步运行时 Dock。':'钢铁玻璃保留可调通透度；图标同步运行时 Dock。';
    $('appearance-clarity').disabled=false;
    $('appearance-clarity').previousElementSibling.style.opacity='1';
    $('appearance-clarity').nextElementSibling.textContent=night?'越高越通透，仍保留深色玻璃衬底。':'越高，背景越通透。';
  }
  $('legion-theme').onchange=async()=>{
    const previous=theme;theme=$('legion-theme').value;renderTheme();
    try {if(hasNative)await native('themeSet',theme);else localStorage.setItem('legionTheme',theme);}
    catch(e){theme=previous;renderTheme();notice('主题未保存，请重试。',true);}
  };
  function render() {
    const root = document.documentElement.style;
    const depth=values.darkness/100;
    root.setProperty('--night-opacity', String(.22+values.darkness*.0025+(100-values.clarity)*.0012));
    root.setProperty('--night-surface-opacity', String(.24+values.contrast*.0032));
    root.setProperty('--night-base', `${Math.round(14-depth*9)},${Math.round(23-depth*12)},${Math.round(40-depth*18)}`);
    root.setProperty('--night-panel', `${Math.round(25-values.contrast*.1)},${Math.round(39-values.contrast*.12)},${Math.round(61-values.contrast*.15)}`);
    root.setProperty('--appearance-shade', String(.05 + values.darkness*.0065));
    root.setProperty('--appearance-panel', String(.28 + values.contrast*.006));
    root.setProperty('--appearance-field', String(.62 + values.contrast*.003));
    root.setProperty('--appearance-sidebar', String(.18 + values.darkness*.005));
    for (const key of Object.keys(defaults)) {
      $('appearance-'+key).value=values[key];
      $('appearance-'+key+'-value').textContent=values[key]+'%';
    }
    for (const button of dialog.querySelectorAll('[data-look]')) {
      button.setAttribute('aria-pressed',String(Object.keys(defaults).every(key=>values[key]===presets[button.dataset.look][key])));
    }
  }
  async function save() {
    const current=++revision, snapshot={...values};
    $('appearance-saved').textContent='保存中…';
    try {
      if (hasNative) await native('appearanceSet',JSON.stringify(snapshot));
      else localStorage.setItem('appearance',JSON.stringify(snapshot));
      if(current===revision) $('appearance-saved').textContent='已保存';
    } catch(e) { if(current===revision) $('appearance-saved').textContent='未能保存，请重试'; }
  }
  function change() {render();clearTimeout(timer);timer=setTimeout(save,65);}
  for (const key of Object.keys(defaults)) {
    $('appearance-'+key).oninput=e=>{values[key]=Number(e.target.value);change();};
  }
  for(const button of dialog.querySelectorAll('[data-look]')) button.onclick=()=>{values={...presets[button.dataset.look]};change();};
  $('appearance-reset').onclick=()=>{values={...defaults};change();};
  $('appearance-open').onclick=()=>{if(dialog.open) dialog.close();else dialog.show();browserLayout();};
  $('appearance-close').onclick=()=>dialog.close();
  dialog.addEventListener('close',()=>{clearTimeout(timer);save();browserLayout();$('appearance-open').focus();});
  dialog.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();dialog.close();}});
  render();renderTheme();
  (async()=>{
    try {
      const raw=hasNative ? JSON.parse((await native('appearanceGet'))[0]||'{}') : JSON.parse(localStorage.getItem('appearance')||'{}');
      values=normalize(raw);render();
      theme=hasNative?(await native('themeGet'))[0]:(localStorage.getItem('legionTheme')||'night-lords');
      if(!['night-lords','iron-warriors'].includes(theme))theme='night-lords';renderTheme();
    } catch(e) {$('appearance-saved').textContent='使用默认外观';}
})();
  let frame=0;
  document.addEventListener('pointermove',event=>{
    if(theme!=='night-lords'||matchMedia('(prefers-reduced-motion: reduce)').matches||frame)return;
    frame=requestAnimationFrame(()=>{frame=0;const style=document.documentElement.style;
      style.setProperty('--gleam-x',(event.clientX/innerWidth*100).toFixed(1)+'%');
      style.setProperty('--gleam-y',(event.clientY/innerHeight*100).toFixed(1)+'%');});
  });
})();
