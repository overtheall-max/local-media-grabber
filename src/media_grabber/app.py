from __future__ import annotations

import argparse
import json
import os
from contextlib import ExitStack, asynccontextmanager
import logging
from pathlib import Path
import secrets
import shutil
import socket
import threading
from typing import Literal
import webbrowser

from fastapi import FastAPI, Request, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field
import uvicorn

from .core import Manager
from . import __version__
from .engine import YTDLP_VERSION, Engine
from .media import MediaError
from .security import PolicyError, NetworkPolicy, parse_resolves

STATIC = Path(__file__).parent / 'static'


class Analyze(BaseModel):
    url: str = Field(min_length=1, max_length=8192)


class Selection(BaseModel):
    mode: Literal['video', 'audio'] | None = None
    format_ids: list[str] = Field(min_length=1, max_length=2)
    output: str | None = Field(default=None, max_length=4096)


class ListRequest(Analyze):
    offset: int = Field(default=0, ge=0, le=999)
    limit: int = Field(default=50, ge=1, le=200)
    playlist_id: str | None = None


class Enqueue(BaseModel):
    mode: Literal['video', 'audio'] = 'video'
    item_ids: list[str] = Field(min_length=1, max_length=1000)
    key: str = Field(min_length=1, max_length=100)
    height: int = Field(default=720, ge=144, le=4320)
    language: str = Field(default='original', min_length=1, max_length=40)
    output: str | None = Field(default=None, max_length=4096)


class LocalFiles(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=200)

class ConversionEntry(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    target: str = Field(min_length=1, max_length=10)

class ConversionBatch(BaseModel):
    entries: list[ConversionEntry] = Field(min_length=1, max_length=200)
    output: str | None = Field(default=None, max_length=4096)

class HistoryKind(BaseModel):
    kind: Literal['download', 'convert'] = 'download'

class Retry(BaseModel):
    url: str | None = Field(default=None, max_length=8192)


class BrowserCookie(BaseModel):
    name: str = Field(max_length=4096)
    value: str = Field(max_length=16384)
    domain: str = Field(max_length=253)
    path: str = Field(default='/', max_length=8192)
    secure: bool = False
    expires: float = -1

class BrowserMedia(BaseModel):
    url: str = Field(max_length=8192)
    mime: str = Field(default='', max_length=200)
    title: str = Field(default='', max_length=200)
    referer: str = Field(default='', max_length=8192)
    duration: float | None = Field(default=None, ge=0, le=604800)
    headers: dict[str, str] = Field(default_factory=dict, max_length=4)

class BrowserAnalysis(BaseModel):
    entries: list[BrowserMedia] = Field(max_length=100)
    cookies: list[BrowserCookie] = Field(max_length=3000)
    user_agent: str = Field(default='', max_length=1024)


class AudioGenerate(BaseModel):
    text: str = Field(min_length=1, max_length=50000)
    voice: str = Field(default='', max_length=200)
    model: str | None = Field(default=None, max_length=4096)
    speaker: str = Field(default='', max_length=100)
    instruct: str = Field(default='', max_length=2000)
    preview: bool = False
    reference_text: str = Field(default='', max_length=5000)

class AudioReference(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    start: float = Field(default=0, ge=0)
    end: float | None = Field(default=None, gt=0)

class VoiceSave(BaseModel):
    preview_id: str
    name: str = Field(min_length=1, max_length=100)
    clone_model: str | None = None
    reference_text: str = Field(default='', max_length=5000)

class DictationStart(BaseModel):
    session_id: str = Field(min_length=1,max_length=40)
    model: str = Field(min_length=1,max_length=4096)
    language: str = 'zh'
    vocabulary: str = Field(default='',max_length=255)
    output: Literal['original','simplified','traditional','translate_en'] = 'simplified'

class VocabularyFile(BaseModel):
    path: str = Field(min_length=1,max_length=4096)

class VocabularyImport(BaseModel):
    name: str = Field(min_length=1,max_length=255)
    text: str = Field(min_length=1,max_length=65536)

class DictationCommand(BaseModel):
    session_id: str = Field(min_length=1,max_length=40)

class DictationChunk(DictationCommand):
    pcm: str = Field(min_length=1,max_length=430000)
    source: Literal['microphone','system'] = 'microphone'
    ending: Literal['limit','silence','stop'] = 'stop'
    pause_before: float = Field(default=0,ge=0,le=3600)

class TranscriptSave(BaseModel):
    text: str = Field(min_length=1,max_length=500000)
    title: str = Field(default='听写',min_length=1,max_length=100)
    output: str = Field(min_length=1,max_length=4096)

class AudioEdit(BaseModel):
    text: str = Field(min_length=1, max_length=250)

class AudioRedo(BaseModel):
    id: str | None = Field(default=None, max_length=40)

class AudioExport(BaseModel):
    title: str = Field(default='配音', min_length=1, max_length=200)
    format: Literal['wav', 'mp3', 'm4a'] = 'wav'
    output: str | None = Field(default=None, max_length=4096)


def create_app(manager: Manager, origin: str, token: str):
    from .sniffer import Sniffer
    from .native_sniffer import NativeSniffer
    from .audio import AudioWorkspace
    audio = AudioWorkspace(getattr(manager, 'desktop_settings', None), manager.root)
    from .dictation import Dictation
    dictation = Dictation(audio)
    inference_lock = threading.RLock()
    native_sniffer = NativeSniffer(manager.engine.policy)
    sniff_mode = "native"
    sniffer = None
    sniffer_lock = threading.Lock()

    def browser_session():
        nonlocal sniffer
        with sniffer_lock:
            if sniffer is None: sniffer = Sniffer(manager.engine.policy)
            return sniffer

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            # Every owner must release its processes/state even if another close fails.
            with ExitStack() as cleanup:
                for resource in (manager, native_sniffer, audio, dictation):
                    cleanup.callback(resource.close)
                if sniffer:
                    cleanup.callback(sniffer.close)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware('http')
    async def gate(request: Request, call_next):
        if request.headers.get('host') != origin.removeprefix('http://'):
            return JSONResponse({'detail': 'Host 不匹配'}, status_code=403)
        if request.url.path.startswith('/api/'):
            auth = request.headers.get('authorization', '')
            if not secrets.compare_digest(auth, f'Bearer {token}'):
                return JSONResponse({'detail': '会话无效，请从启动入口重新打开'}, status_code=401)
            supplied_origin = request.headers.get('origin')
            if supplied_origin and supplied_origin != origin:
                return JSONResponse({'detail': 'Origin 不匹配'}, status_code=403)
            if request.method not in ('GET', 'HEAD'):
                if supplied_origin != origin or not secrets.compare_digest(request.headers.get('x-csrf-token', ''), token):
                    return JSONResponse({'detail': 'CSRF 校验失败'}, status_code=403)
            if request.headers.get('sec-fetch-site') == 'cross-site':
                return JSONResponse({'detail': '拒绝跨站请求'}, status_code=403)
        response = await call_next(request)
        response.headers.update({
            'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
            'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY',
            'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        })
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return JSONResponse({'detail': '请求字段无效'}, status_code=422)

    @app.exception_handler(MediaError)
    async def media_error(request, exc):
        return JSONResponse({'detail': exc.message, 'code': exc.code}, status_code=409 if exc.code == 'ERR_BUSY' else 400)

    @app.exception_handler(PolicyError)
    async def policy_error(request, exc):
        return JSONResponse({'detail': str(exc), 'code': 'ERR_INVALID_URL'}, status_code=400)

    @app.exception_handler(KeyError)
    async def unknown_task(request, exc):
        return JSONResponse({'detail': '任务不存在'}, status_code=404)

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        # Third-party exceptions must not echo secrets in a HTTP response.
        return JSONResponse({'detail': '内部处理失败，请查看任务状态'}, status_code=500)

    @app.get('/')
    def home():
        return FileResponse(STATIC / 'index.html')

    @app.get('/app.js')
    def javascript():
        # One ordered entry point also works consistently in the native WKWebView.
        return FileResponse(STATIC / 'app.js', media_type='text/javascript')

    @app.get('/iron-warriors.png')
    def insignia():return FileResponse(STATIC/'iron-warriors.png',media_type='image/png')

    @app.get('/style.css')
    def stylesheet():
        return FileResponse(STATIC / 'style.css', media_type='text/css')

    @app.get('/audio.js')
    def audio_javascript():
        return FileResponse(STATIC / 'audio.js', media_type='text/javascript')

    @app.get('/night-lords.png')
    def night_insignia(): return FileResponse(STATIC/'night-lords.png',media_type='image/png')

    @app.get('/models.js')
    def models_js(): return FileResponse(STATIC/'models.js',media_type='text/javascript')

    @app.get('/appearance.js')
    def appearance_js(): return FileResponse(STATIC/'appearance.js',media_type='text/javascript')

    @app.get('/dictation.js')
    def dictation_js(): return FileResponse(STATIC/'dictation.js',media_type='text/javascript')

    from .vocabulary import Vocabulary
    vocabulary=Vocabulary(getattr(manager,'desktop_settings',None))

    @app.get('/api/dictation/vocabulary')
    def vocabulary_list():return vocabulary.listing()

    @app.post('/api/dictation/vocabulary')
    def vocabulary_import(body: VocabularyImport):return vocabulary.import_text(body.name,body.text)

    @app.post('/api/dictation/vocabulary/file')
    def vocabulary_file(body: VocabularyFile):return vocabulary.import_file(body.path)

    @app.post('/api/dictation/start')
    def dictation_start(body: DictationStart):
        with inference_lock:
            if audio.snapshot()['busy']: raise MediaError('ERR_BUSY','请先完成或取消配音，再开始听写。')
            return dictation.start(body.model,body.language,vocabulary.read(body.vocabulary),body.output,body.session_id)

    @app.post('/api/dictation/chunk')
    def dictation_chunk(body: DictationChunk): return dictation.submit(body.pcm,body.source,body.ending,body.pause_before,body.session_id)

    @app.get('/api/dictation/state')
    def dictation_state(): return dictation.snapshot()

    @app.post('/api/dictation/stop')
    def dictation_stop(body: DictationCommand): return dictation.stop(session_id=body.session_id)

    @app.post('/api/dictation/cancel')
    def dictation_cancel(body: DictationCommand): return dictation.stop(True,body.session_id)

    @app.post('/api/dictation/save')
    def dictation_save(body: TranscriptSave):
        import tempfile
        from .media import publish
        root=Path(body.output).expanduser().resolve()
        if not root.is_dir():raise MediaError('ERR_PATH','保存目录不存在。')
        with tempfile.TemporaryDirectory(prefix='.dictation-',dir=root) as temp:
            p=Path(temp)/'transcript.txt';p.write_text(body.text)
            dest=publish(p,root,body.title)
        return {'path':str(dest)}

    @app.get('/api/audio/voices')
    def audio_voices():
        return audio.voices()

    @app.post('/api/audio/reference')
    def audio_reference(body: AudioReference):
        return audio.import_reference(body.path, body.start, body.end)

    @app.get('/api/audio/reference/media')
    def audio_reference_media():
        if not audio.reference: return JSONResponse({'detail':'没有参考片段'}, status_code=404)
        return FileResponse(audio.reference['path'], media_type='audio/wav')

    @app.post('/api/audio/voices/save')
    def audio_voice_save(body: VoiceSave):
        return audio.save_voice(body.preview_id, body.name, body.clone_model, body.reference_text)

    @app.get('/api/audio/models')
    def audio_models():
        return audio.models()

    @app.get('/api/audio/state')
    def audio_state():
        return audio.snapshot()

    @app.post('/api/audio/generate')
    def audio_generate(body: AudioGenerate):
        with inference_lock:
            if dictation.snapshot()['busy']: raise MediaError('ERR_BUSY','请先停止听写，再开始配音。')
            return audio.start(body.text, body.voice, body.preview, body.model, body.speaker, body.instruct, body.reference_text)

    @app.post('/api/audio/edit/{id_}')
    def audio_edit(id_: str, body: AudioEdit):
        return audio.edit(id_, body.text)

    @app.post('/api/audio/redo')
    def audio_redo(body: AudioRedo):
        with inference_lock:
            if dictation.snapshot()['busy']: raise MediaError('ERR_BUSY','请先停止听写，再重做配音。')
            return audio.redo(body.id)

    @app.post('/api/audio/export')
    def audio_export(body: AudioExport):
        return audio.export(body.title, body.format, body.output)

    @app.post('/api/audio/cancel')
    def audio_cancel():
        return audio.cancel()

    @app.post('/api/audio/reset')
    def audio_reset():
        return audio.reset()

    @app.get('/api/audio/media/{id_}')
    def audio_media(id_: str):
        return FileResponse(audio.media(id_), media_type='audio/wav')

    @app.get('/api/config')
    def config():
        return {'output': str(manager.root), 'yt_dlp': YTDLP_VERSION, 'session_only': False, 'dns_mode': manager.engine.policy.dns_mode, 'concurrency': manager.concurrency, 'settings_enabled': bool(getattr(manager, 'desktop_settings', None)), 'settings': manager.desktop_settings.read() if getattr(manager, 'desktop_settings', None) else {}}

    @app.post('/api/settings')
    def save_settings(body: dict[str, str]):
        settings = getattr(manager, 'desktop_settings', None)
        if settings is None:
            return {}  # CLI mode keeps its explicit startup options.
        try:
            return settings.save(body)
        except (ValueError, OSError) as exc:
            raise MediaError('ERR_SETTINGS', '资源或保存位置不可用，设置未保存') from exc

    @app.get('/api/tasks')
    def tasks():
        return manager.all()

    @app.post('/api/analyses', status_code=202)
    def analyze(body: Analyze):
        return manager.submit(body.url.strip())

    @app.get('/api/tasks/{task_id}')
    def task(task_id: str):
        return manager.get(task_id)

    @app.post('/api/tasks/{task_id}/download', status_code=202)
    def download(task_id: str, body: Selection):
        return manager.start(task_id, body.format_ids, body.output, body.mode)

    @app.post('/api/playlists/analyze', status_code=202)
    def list_analyze(body: ListRequest):
        return manager.playlist(body.url.strip(), body.offset, body.limit, body.playlist_id)

    @app.get('/api/playlists')
    def lists():
        with manager.lock:
            return [manager.get_playlist(id_) for id_ in manager.playlists]

    @app.get('/api/playlists/{id_}')
    def playlist(id_: str):
        return manager.get_playlist(id_)

    @app.post('/api/playlists/{id_}/enqueue', status_code=202)
    def enqueue(id_: str, body: Enqueue):
        return manager.enqueue(id_, body.item_ids, body.key, {'height': body.height, 'language': body.language, 'mode': body.mode}, body.output)

    @app.post('/api/playlists/{id_}/retry-failed', status_code=202)
    def retry_failed(id_: str):
        manager.get_playlist(id_)
        with manager.lock:
            ids = [t.id for t in manager.tasks.values() if t.parent_id == id_ and
                   t.status in ('FAILED', 'INTERRUPTED', 'EXPIRED', 'AUTH_REQUIRED', 'UNSUPPORTED', 'DRM_BLOCKED')]
        results = []
        for id_task in ids:
            try:
                results.append(manager.retry(id_task))
            except MediaError as exc:
                results.append({'id': id_task, 'error': {'code': exc.code, 'message': exc.message}})
        return results

    @app.post('/api/tasks/{id_}/cancel', status_code=202)
    def cancel(id_: str):
        return manager.cancel(id_)

    @app.post('/api/tasks/{id_}/retry', status_code=202)
    def retry(id_: str, body: Retry):
        return manager.retry(id_, body.url)

    @app.get('/api/sniff')
    def sniff_status():
        if sniff_mode == 'native': return native_sniffer.snapshot()
        return sniffer.snapshot() if sniffer else {'state':'STOPPED','error':None,'host':'','candidates':[]}

    @app.post('/api/sniff/start')
    def sniff_start(body: Analyze):
        nonlocal sniff_mode
        sniff_mode = 'chromium'
        return browser_session().start(body.url)

    @app.post('/api/sniff/stop')
    def sniff_stop():
        native_sniffer.close()
        if sniffer: sniffer.stop()
        return native_sniffer.snapshot()

    @app.post('/api/sniff/native/start')
    def native_start():
        nonlocal sniff_mode
        sniff_mode = 'native'
        return native_sniffer.start()

    @app.post('/api/sniff/native/analyze')
    def native_analyze(body: BrowserAnalysis):
        nonlocal sniff_mode
        sniff_mode = 'native'
        return native_sniffer.analyze([e.model_dump() for e in body.entries],
                                     [c.model_dump() for c in body.cookies], body.user_agent)

    @app.post('/api/sniff/candidates/{id_}/analyze')
    def sniff_analyze(id_: str):
        candidate = native_sniffer.candidate(id_) if sniff_mode == 'native' else browser_session().candidate(id_)
        return manager.submit(candidate['url'], candidate['context'])

    @app.post('/api/history/clear')
    def clear_history(body: HistoryKind):
        return manager.clear_history(body.kind)

    @app.get('/api/history')
    def history(offset: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=200),
                kind: Literal['download', 'convert'] | None = None, state: Literal['all', 'active', 'done', 'failed'] = 'all'):
        return manager.all(offset, limit, kind, state)

    @app.post('/api/local/inspect')
    def local_inspect(body: LocalFiles):
        from .conversion import inspect
        results = []
        for path in body.paths:
            try:
                results.append(inspect(path))
            except (MediaError, OSError) as exc:
                results.append({'path': path, 'filename': Path(path).name, 'error':
                                exc.message if isinstance(exc, MediaError) else '文件不可访问'})
        return results

    @app.post('/api/conversions', status_code=202)
    def conversions(body: ConversionBatch):
        return manager.conversions([e.model_dump() for e in body.entries], body.output)

    return app


def main():
    parser = argparse.ArgumentParser(description='Local Media Grabber — 本机视频与播放列表下载')
    parser.add_argument('--output', type=Path, default=Path.cwd() / 'downloads')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--desktop', action='store_true')
    parser.add_argument('--settings', type=Path)
    parser.add_argument('--concurrency', type=int, choices=(1, 2, 3), default=2)
    parser.add_argument('--dns-mode', choices=('auto', 'system'), default='auto')
    parser.add_argument('--database', type=Path, default=Path.cwd() / 'runtime' / 'tasks.sqlite3')
    parser.add_argument('--resolve', action='append', default=[], metavar='HOST=IP[,IP]',
                        help='指定已核实的公网地址，TLS 仍验证原域名；不修改系统 DNS')
    args = parser.parse_args()
    try:
        policy = NetworkPolicy(dns_overrides=parse_resolves(args.resolve), dns_mode=args.dns_mode)
    except PolicyError as exc:
        parser.error(str(exc))
    if not (args.desktop and args.port == 0) and not 1024 <= args.port <= 65535:
        parser.error('端口必须在 1024–65535')
    for tool in ('ffmpeg', 'ffprobe'):
        if not shutil.which(tool):
            parser.error(f'缺少 {tool}；请安装后重试')
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    from .desktop_runtime import Settings
    settings = Settings(args.settings) if args.settings else None
    retain_history = settings.read().get('history_retention', 'session') == 'all' if settings else True
    manager = Manager(args.output, Engine(policy), database=args.database, concurrency=args.concurrency, retain_history=retain_history)
    if settings:
        manager.desktop_settings = settings
    launch(manager, args.port, desktop=args.desktop)


def launch(manager, port, desktop=False):
    token = secrets.token_urlsafe(32)
    sock = socket.socket()
    try:
        sock.bind(('127.0.0.1', port))
    except OSError:
        manager.close()
        raise SystemExit('端口不可用，请用 --port 更换端口')
    port = sock.getsockname()[1]
    origin = f'http://127.0.0.1:{port}'
    print(f'夜之主的工具箱 V{__version__} | yt-dlp {YTDLP_VERSION}\n输出：{manager.root}\n正在打开本地页面；历史保存在本机；中断任务可从头重试。')
    # Fragment never reaches HTTP access logs. The page removes it immediately.
    if desktop:
        print('APP_READY=' + json.dumps({'url': origin + '/#' + token}), flush=True)
    else:
        opener = threading.Timer(.7, webbrowser.open, args=(origin + '/#' + token,))
        opener.daemon = True
        opener.start()
    app = create_app(manager, origin, token)
    uvicorn.Server(uvicorn.Config(app, access_log=False, log_level='critical')).run(sockets=[sock])


if __name__ == '__main__':
    main()
