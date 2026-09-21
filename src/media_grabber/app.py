from __future__ import annotations

import argparse
from contextlib import asynccontextmanager
import logging
from pathlib import Path
import secrets
import shutil
import socket
import threading
import webbrowser

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field
import uvicorn

from .core import Manager
from .engine import YTDLP_VERSION, Engine
from .media import MediaError
from .security import PolicyError, NetworkPolicy, parse_resolves

STATIC = Path(__file__).parent / 'static'


class Analyze(BaseModel):
    url: str = Field(min_length=1, max_length=8192)


class Selection(BaseModel):
    format_ids: list[str] = Field(min_length=1, max_length=2)


def create_app(manager: Manager, origin: str, token: str):
    @asynccontextmanager
    async def lifespan(app):
        yield
        manager.close()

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
            'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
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
        return FileResponse(STATIC / 'app.js', media_type='text/javascript')

    @app.get('/style.css')
    def stylesheet():
        return FileResponse(STATIC / 'style.css', media_type='text/css')

    @app.get('/api/config')
    def config():
        return {'output': str(manager.root), 'yt_dlp': YTDLP_VERSION, 'session_only': True}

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
        return manager.start(task_id, body.format_ids)

    return app


def main():
    parser = argparse.ArgumentParser(description='Local Media Grabber — 本机单视频下载')
    parser.add_argument('--output', type=Path, default=Path.cwd() / 'downloads')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--resolve', action='append', default=[], metavar='HOST=IP[,IP]',
                        help='指定已核实的公网地址，TLS 仍验证原域名；不修改系统 DNS')
    args = parser.parse_args()
    try:
        policy = NetworkPolicy(dns_overrides=parse_resolves(args.resolve))
    except PolicyError as exc:
        parser.error(str(exc))
    if not 1024 <= args.port <= 65535:
        parser.error('端口必须在 1024–65535')
    for tool in ('ffmpeg', 'ffprobe'):
        if not shutil.which(tool):
            parser.error(f'缺少 {tool}；请安装后重试')
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    manager = Manager(args.output, Engine(policy))
    launch(manager, args.port)


def launch(manager, port):
    origin = f'http://127.0.0.1:{port}'
    token = secrets.token_urlsafe(32)
    sock = socket.socket()
    try:
        sock.bind(('127.0.0.1', port))
    except OSError:
        manager.close()
        raise SystemExit('端口不可用，请用 --port 更换端口')
    print(f'Local Media Grabber V0.1 | yt-dlp {YTDLP_VERSION}\n输出：{manager.root}\n正在打开本地页面；任务仅保留在当前会话。')
    # Fragment never reaches HTTP access logs. The page removes it immediately.
    opener = threading.Timer(.7, webbrowser.open, args=(origin + '/#' + token,))
    opener.daemon = True
    opener.start()
    app = create_app(manager, origin, token)
    uvicorn.Server(uvicorn.Config(app, access_log=False, log_level='critical')).run(sockets=[sock])


if __name__ == '__main__':
    main()
