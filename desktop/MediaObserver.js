(() => {
  const sent = new Map();
  const isMedia = (url, mime='') => /^(audio|video)\//i.test(mime) || /mpegurl|dash\+xml/i.test(mime) || /\.(mp4|webm|m4a|mp3|aac|ogg|opus|flac|wav|m3u8|mpd)([?#]|$)/i.test(url);
  function report(raw, mime='', duration=null, headers={}) {
    try {
      const url = new URL(raw, location.href).href;
      if (!/^https?:/.test(url) || !isMedia(url,mime)) return;
      if (!sent.has(url) && sent.size >= 100) return;
      const item = {url, mime, duration:Number.isFinite(duration)&&duration>0&&duration<=604800?duration:null,
        title:document.title.slice(0,200), referer:document.referrerPolicy==='no-referrer'?'':new URL(url).origin===location.origin?location.href:location.origin+'/', headers};
      const signature=JSON.stringify(item);
      if(sent.get(url)===signature)return;
      sent.set(url,signature);
      window.webkit.messageHandlers.mediaObserved.postMessage(item);
    } catch (_) {}
  }
  const safeHeaders = value => {
    const result={};
    try { new Headers(value).forEach((v,k)=>{if(['authorization','origin','referer'].includes(k)&&v.length<=8192)result[k]=v;}); } catch(_){}
    return result;
  };
  const originalFetch=window.fetch;
  window.fetch=async function(input, options) {
    const response=await originalFetch.apply(this,arguments);
    try { if(response.ok && (options?.method || (input instanceof Request?input.method:'GET')).toUpperCase()==='GET')report(response.url,response.headers.get('content-type')||'',null,
      new URL(input instanceof Request?input.url:input,location.href).origin===new URL(response.url).origin ? safeHeaders(options?.headers || (input instanceof Request?input.headers:undefined)) : {}); } catch(_){}
    return response;
  };
  const open=XMLHttpRequest.prototype.open, send=XMLHttpRequest.prototype.send, setHeader=XMLHttpRequest.prototype.setRequestHeader;
  const requests=new WeakMap();
  XMLHttpRequest.prototype.open=function(method,url){requests.set(this,{method:String(method).toUpperCase(),url:new URL(url,location.href).href,headers:{}});return open.apply(this,arguments);};
  XMLHttpRequest.prototype.setRequestHeader=function(k,v){const r=requests.get(this);if(r&&['authorization','origin','referer'].includes(String(k).toLowerCase())&&String(v).length<=8192)r.headers[String(k).toLowerCase()]=String(v);return setHeader.apply(this,arguments);};
  XMLHttpRequest.prototype.send=function(){this.addEventListener('load',()=>{const r=requests.get(this);if(r?.method==='GET'&&this.status>=200&&this.status<300)report(this.responseURL,this.getResponseHeader('content-type')||'',null,new URL(r.url).origin===new URL(this.responseURL).origin?r.headers:{});},{once:true});return send.apply(this,arguments);};
  function scan(){
    document.querySelectorAll('video,audio').forEach(n=>{
      if(n.currentSrc)report(n.currentSrc,n.getAttribute('type')||'',n.duration);
      if(n.src)report(n.src,n.getAttribute('type')||'',n.duration);
      n.querySelectorAll('source[src]').forEach(s=>report(s.src,s.type,n.duration));
    });
    performance.getEntriesByType('resource').forEach(e=>report(e.name));
  }
  try{new PerformanceObserver(list=>list.getEntries().forEach(e=>report(e.name))).observe({type:'resource',buffered:true});}catch(_){}
  document.addEventListener('loadedmetadata',scan,true);
  document.addEventListener('play',scan,true);
  document.addEventListener('DOMContentLoaded',scan,{once:true});
  window.__localMediaScan=()=>{sent.clear();scan();};
  setInterval(scan,2000);
})();
