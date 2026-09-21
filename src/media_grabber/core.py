from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
import errno
import json
import logging
from pathlib import Path
import shutil
import threading
import uuid
from urllib.parse import urlsplit

from .engine import Engine, public_format, streams_for
from .media import MediaError, merge, remux, probe, publish
from .security import PolicyError

LOG = logging.getLogger('media_grabber')
TRANSITIONS = {
    'CREATED': {'RESOLVING'}, 'RESOLVING': {'READY'}, 'READY': {'QUEUED'},
    'QUEUED': {'DOWNLOADING'}, 'DOWNLOADING': {'POST_PROCESSING'},
    'POST_PROCESSING': {'VERIFYING'}, 'VERIFYING': {'COMPLETED'},
}
TERMINAL = {'COMPLETED', 'FAILED', 'DRM_BLOCKED', 'AUTH_REQUIRED', 'UNSUPPORTED', 'EXPIRED'}


def error_details(exc):
    if isinstance(exc, MediaError):
        return exc.code, exc.message
    if isinstance(exc, PolicyError):
        return 'ERR_INVALID_URL', str(exc)
    if isinstance(exc, OSError):
        if exc.errno == errno.ENOSPC:
            return 'ERR_DISK_FULL', '磁盘空间不足'
        if isinstance(exc, PermissionError):
            return 'ERR_PERMISSION_DENIED', '没有输出目录或文件访问权限'
    text = str(exc).lower()  # classification only; never persist the raw exception
    if '禁止访问本地或私有网络地址' in text:
        return 'ERR_NETWORK_POLICY', 'DNS 或重定向指向非公网地址；若使用 Fake-IP 代理，请让该域名返回真实公网 IP'
    if 'drm' in text:
        return 'ERR_DRM_DETECTED', '引擎报告 DRM 保护，已停止'
    if '403' in text or 'forbidden' in text:
        return 'ERR_ACCESS_DENIED', '服务器拒绝访问；可重新分析，不自动重试'
    if '401' in text or 'sign in' in text or 'login required' in text:
        return 'ERR_AUTH_REQUIRED', '资源需要认证；首版不支持登录'
    if '404' in text:
        return 'ERR_MEDIA_NOT_FOUND', '媒体不存在或已移除'
    if 'unsupported url' in text:
        return 'ERR_UNSUPPORTED_SITE', '此 URL 暂不支持；浏览器嗅探留待后续版本'
    return 'ERR_DOWNLOAD_FAILED', '解析或下载失败，请检查网络与 URL 后重新分析'


@dataclass
class Task:
    id: str
    source_url: str
    host: str
    status: str = 'CREATED'
    title: str = ''
    duration: float | None = None
    formats: list = field(default_factory=list)
    info: dict | None = None
    progress: dict = field(default_factory=dict)
    selection: list = field(default_factory=list)
    error: dict | None = None
    result: dict | None = None
    work_path: str | None = None
    events: list = field(default_factory=list)

    def snapshot(self):
        return deepcopy({k: v for k, v in vars(self).items() if k not in {'source_url', 'info'}})


class Manager:
    def __init__(self, root: Path, engine=None):
        self.root = root.expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.work_root = self.root / '.work'
        if self.work_root.is_symlink():
            raise ValueError('工作目录不能是符号链接')
        self.work_root.mkdir(exist_ok=True, mode=0o700)
        self.engine = engine or Engine()
        self.tasks = {}
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='media')
        self.busy = False

    def transition(self, task, state):
        with self.lock:
            if task.status in TERMINAL or (state not in TERMINAL - {'COMPLETED'} and state not in TRANSITIONS.get(task.status, set())):
                raise RuntimeError(f'非法状态迁移 {task.status} -> {state}')
            task.status = state
            task.events.append({'state': state, 'at': datetime.now(timezone.utc).isoformat()})
            LOG.info(json.dumps({'task_id': task.id, 'host': task.host, 'state': state}))

    def submit(self, url):
        self.engine.policy.parse(url)
        with self.lock:
            if self.busy:
                raise MediaError('ERR_BUSY', '当前有解析或下载正在运行，请稍后再试')
            if len(self.tasks) >= 100:
                raise MediaError('ERR_BUSY', '本次会话任务已达 100，请完成任务后重启应用')
            task = Task(uuid.uuid4().hex, url, urlsplit(url).hostname)
            self.tasks[task.id] = task
            self.busy = True
            self.pool.submit(self._analyze, task)
            return task.snapshot()

    def _fail(self, task, exc):
        code, message = error_details(exc)
        with self.lock:
            task.error = {'code': code, 'message': message, 'stage': task.status}
            self.transition(task, {'ERR_DRM_DETECTED': 'DRM_BLOCKED', 'ERR_AUTH_REQUIRED': 'AUTH_REQUIRED',
                                   'ERR_UNSUPPORTED_SITE': 'UNSUPPORTED'}.get(code, 'FAILED'))

    def _analyze(self, task):
        try:
            self.transition(task, 'RESOLVING')
            info = self.engine.analyze(task.source_url)
            with self.lock:
                task.info = info
                task.title = str(info.get('title') or 'media')[:500]
                task.duration = info.get('duration')
                task.formats = [public_format(f) for f in info['formats']]
                self.transition(task, 'READY')
        except Exception as exc:
            self._fail(task, exc)
        finally:
            with self.lock:
                self.busy = False

    def start(self, task_id, ids):
        with self.lock:
            task = self.tasks[task_id]
            if task.status != 'READY' or self.busy:
                raise MediaError('ERR_BUSY', '任务不处于可下载状态，或已有任务正在运行')
            formats = self.engine.select(task.info, ids)
            task.selection = list(ids)
            self.transition(task, 'QUEUED')
            self.busy = True
            self.pool.submit(self._download, task, formats)
            return task.snapshot()

    def _progress(self, task, stream, count, event):
        if event.get('status') not in ('downloading', 'finished'):
            return
        with self.lock:
            task.progress = {'stream': stream, 'stream_count': count, 'bytes': event.get('downloaded_bytes', 0),
                             'total': event.get('total_bytes') or event.get('total_bytes_estimate'),
                             'estimated': not bool(event.get('total_bytes')), 'speed': event.get('speed'), 'eta': event.get('eta')}

    def _download(self, task, formats):
        work = self.work_root / task.id
        try:
            work.mkdir(mode=0o700)
            with self.lock:
                task.work_path = str(work.relative_to(self.root))
            self.transition(task, 'DOWNLOADING')
            paths = self.engine.download(task.info, formats, work, lambda i, n, d: self._progress(task, i, n, d))
            self.transition(task, 'POST_PROCESSING')
            if len(paths) == 2:
                candidate = work / 'merged.mkv'
                merge(paths[0], paths[1], candidate)
            elif formats[0]['protocol'] in ('m3u8', 'm3u8_native'):
                candidate = work / 'remuxed.mkv'
                remux(paths[0], candidate)
            else:
                candidate = paths[0]
            self.transition(task, 'VERIFYING')
            expected = set().union(*(streams_for(f) for f in formats))
            verification = probe(candidate, expected, task.duration)
            final = publish(candidate, self.root, task.title)
            # Keep cleanup status inspectable, even if successful output cleanup fails.
            cleanup = 'removed'
            try:
                shutil.rmtree(work)
            except OSError:
                cleanup = 'retained'
            with self.lock:
                task.result = {'path': str(final), 'filename': final.name, 'probe': verification,
                               'temporary_files': cleanup}
                if cleanup == 'removed':
                    task.work_path = None
                self.transition(task, 'COMPLETED')
        except Exception as exc:
            self._fail(task, exc)
        finally:
            with self.lock:
                self.busy = False

    def get(self, task_id):
        with self.lock:
            return self.tasks[task_id].snapshot()

    def all(self):
        with self.lock:
            return [t.snapshot() for t in reversed(list(self.tasks.values()))]

    def close(self):
        self.pool.shutdown(wait=True)
