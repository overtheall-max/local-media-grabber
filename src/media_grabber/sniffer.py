"""Isolated browser session. Only curated candidate metadata leaves memory."""
import asyncio
from copy import deepcopy
from dataclasses import replace
import os
from pathlib import Path
import threading
import uuid
from urllib.parse import urlsplit, parse_qs

from .media import MediaError
from .browser_proxy import BrowserProxy

MIME = {'video/mp4':'mp4','video/webm':'webm','audio/mp4':'m4a','audio/mp4a-latm':'m4a','audio/x-m4a':'m4a','audio/x-wav':'wav','audio/x-flac':'flac','audio/mpeg':'mp3',
        'audio/aac':'aac','audio/ogg':'ogg','audio/flac':'flac','audio/wav':'wav',
        'application/vnd.apple.mpegurl':'hls','application/x-mpegurl':'hls',
        'audio/mpegurl':'hls','audio/x-mpegurl':'hls','application/dash+xml':'dash'}
EXT = {'mp4':'mp4','webm':'webm','m4a':'m4a','mp3':'mp3','aac':'aac','ogg':'ogg','opus':'opus',
       'flac':'flac','wav':'wav','m3u8':'hls','mpd':'dash'}


def media_kind(url, content_type):
    mime = content_type.split(';')[0].strip().lower()
    parsed = urlsplit(url)
    suffix = Path(parsed.path).suffix.lower().lstrip('.')
    # A URL that itself selects a byte fragment is not a complete media candidate.
    if {'range','bytestart','byteend'} & {k.lower() for k in parse_qs(parsed.query)}:
        return None
    if suffix in ('ts','m4s','vtt','srt') or mime in ('video/mp2t','image/jpeg','image/png','text/html','text/css','application/javascript','text/javascript') or mime.startswith('image/'):
        return None
    if mime in MIME: return MIME[mime]
    return EXT.get(suffix) if mime in ('','application/octet-stream','binary/octet-stream') else None


def browser_path():
    bundle = Path(__file__).resolve().parents[2] / 'browsers'
    if bundle.is_dir(): os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(bundle)
    else:
        dev = Path(__file__).resolve().parents[2] / 'runtime/browsers'
        if dev.is_dir(): os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(dev)


class Sniffer:
    def __init__(self, policy, *, headless=False):
        self.policy, self.headless = policy, headless
        self.lock = threading.RLock()
        self.state, self.error, self.host = 'STOPPED', None, ''
        self.candidates, self.seen = {}, {}
        self.notices = []
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True, name='browser-session')
        self.thread.start()
        self.browser = self.context = self.pw = self.proxy = None
        self.generation = 0
        self.jobs = set()
        self.opening = None
        self.cleanup_lock = asyncio.Lock()

    def snapshot(self):
        with self.lock:
            return {'state':self.state,'error':self.error,'host':self.host,
                    'notices':list(self.notices), 'candidates':[deepcopy(v['public']) for v in self.candidates.values()]}

    def start(self, url):
        p, _ = self.policy.parse(url)
        with self.lock:
            if self.state in ('STARTING','STOPPING'): raise MediaError('ERR_BUSY','浏览器正在切换，请稍后再试')
            self.state, self.error, self.host = 'STARTING', None, p.hostname
        self.opening = asyncio.run_coroutine_threadsafe(self._start(url), self.loop)
        return self.snapshot()

    async def _start(self, url):
        await self._stop()
        with self.lock:
            self.state='STARTING'; self.candidates.clear(); self.seen.clear()
        try:
            browser_path()
            from playwright.async_api import async_playwright
            self.pw = await async_playwright().start()
            self.proxy = BrowserProxy(replace(self.policy,on_notice=self._notice))
            self.browser = await self.pw.chromium.launch(headless=self.headless, channel='chromium', proxy=self.proxy.config,
                chromium_sandbox=True, args=['--proxy-bypass-list=<-loopback>', '--disable-quic',
                '--force-webrtc-ip-handling-policy=disable_non_proxied_udp','--disable-background-networking'])
            self.context = await self.browser.new_context(service_workers='block', accept_downloads=False)
            await self.context.route('**/*', self._route)
            self.context.on('response', self._response)
            self.context.on('page', lambda page: page.on('download', lambda download: asyncio.create_task(download.cancel())))
            page = await self.context.new_page()
            generation = self.generation
            self.browser.on('disconnected', lambda: self._disconnected(generation))
            await page.goto(url, wait_until='domcontentloaded', timeout=45000)
            with self.lock: self.state='RUNNING'
        except Exception:
            await self._stop()
            with self.lock:
                self.state='ERROR'; self.error='网页打开失败，请检查网址或网络后重新打开；浏览器组件需来自完整 App。'

    def _notice(self, message):
        with self.lock:
            if message not in self.notices: self.notices.append(message)
            self.notices=self.notices[-5:]

    def _disconnected(self, generation):
        if generation == self.generation:
            asyncio.create_task(self._stop())

    async def _route(self, route):
        try:
            self.policy.parse(route.request.url)
            await route.continue_()
        except Exception: await route.abort()

    def _response(self, response):
        job=asyncio.create_task(self._capture(response, self.generation))
        self.jobs.add(job); job.add_done_callback(self.jobs.discard)

    async def _capture(self, response, generation):
        try:
            if response.status not in (200,206) or response.request.method != 'GET': return
            kind = media_kind(response.url, response.headers.get('content-type',''))
            if not kind: return
            self.policy.parse(response.url)
            with self.lock:
                if response.url in self.seen or len(self.candidates)>=100: return
                self.seen[response.url]=True
            headers=await response.request.all_headers()
            cookies=await self.context.cookies([response.url])
            page=response.request.frame.page
            title=(await page.title())[:200] or '网页媒体'
            url=response.url; host=urlsplit(url).hostname
            context={'origin':urlsplit(url).scheme+'://'+urlsplit(url).netloc,
                     'headers':{k:v for k,v in headers.items() if k.lower() in ('user-agent','referer','origin','authorization')},
                     'cookies':cookies, 'kind':kind, 'title':title}
            id_=uuid.uuid4().hex
            public={'id':id_,'title':title,'host':host,'type':kind.upper(),
                    'status':'待解析格式和时长','size':response.headers.get('content-length')}
            with self.lock:
                if generation == self.generation:
                    self.candidates[id_]={'public':public,'url':url,'context':context}
        except Exception:
            pass  # Browser detach/navigation errors must not expose signed URLs.

    def candidate(self, id_):
        with self.lock:
            if id_ not in self.candidates: raise MediaError('ERR_SOURCE_REQUIRED','候选已失效，请重新打开网页并播放')
            return deepcopy(self.candidates[id_])

    def stop(self):
        with self.lock: self.state='STOPPING'
        if self.opening: self.opening.cancel()
        asyncio.run_coroutine_threadsafe(self._stop(), self.loop)
        return self.snapshot()

    async def _stop(self):
        async with self.cleanup_lock:
            self.generation+=1
            for job in list(self.jobs): job.cancel()
            if self.jobs: await asyncio.gather(*list(self.jobs),return_exceptions=True)
            try:
                if self.browser: await self.browser.close()
            finally:
                if self.pw: await self.pw.stop()
                if self.proxy: await asyncio.to_thread(self.proxy.close)
                self.browser=self.context=self.pw=self.proxy=None
                with self.lock:
                    self.state='STOPPED'; self.candidates.clear(); self.seen.clear()

    def close(self):
        if self.opening: self.opening.cancel()
        try: asyncio.run_coroutine_threadsafe(self._stop(), self.loop).result(timeout=15)
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop); self.thread.join(timeout=3)
