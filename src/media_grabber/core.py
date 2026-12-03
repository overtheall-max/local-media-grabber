from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
import errno
import os
import re
import signal
import subprocess
import sys
import time
from collections import deque
from .store import Store, locator
import json
import logging
from pathlib import Path
import shutil
import threading
import uuid
from urllib.parse import urlsplit

from .engine import Engine, public_format, streams_for, audio_possible
from .media import MediaError, merge, remux, probe, publish
from .security import PolicyError

LOG = logging.getLogger('media_grabber')
TRANSITIONS = {
    'CREATED': {'RESOLVING'}, 'RESOLVING': {'READY'}, 'READY': {'QUEUED'},
    'QUEUED': {'DOWNLOADING'}, 'DOWNLOADING': {'POST_PROCESSING'},
    'POST_PROCESSING': {'VERIFYING'}, 'VERIFYING': {'COMMITTING'}, 'COMMITTING': {'COMPLETED'},
    'NEEDS_SELECTION': {'QUEUED'},
}
TERMINAL = {'COMPLETED', 'FAILED', 'DRM_BLOCKED', 'AUTH_REQUIRED', 'UNSUPPORTED', 'EXPIRED', 'CANCELLED', 'INTERRUPTED'}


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
        return 'ERR_AUTH_REQUIRED', '资源需要认证，请在嗅探网页中正常访问后重新捕获'
    if '404' in text:
        return 'ERR_MEDIA_NOT_FOUND', '媒体不存在或已移除'
    if 'unsupported url' in text:
        return 'ERR_UNSUPPORTED_SITE', '直接解析暂不支持此 URL，可尝试网页嗅探'
    if any(x in text for x in ('timed out', 'timeout', 'connection reset', 'temporary failure', 'dns', 'name resolution')) or re.search(r'\b50[0234]\b', text):
        return 'ERR_TRANSIENT', '网络暂时不可用，将有限重试'
    return 'ERR_DOWNLOAD_FAILED', '可用解析/下载路线仍未成功，请检查网络与网址后重试'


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

    kind: str = 'download'
    download_mode: str = 'video'
    sniffed: bool = False
    output_dir: str | None = None
    local_info: dict | None = None
    target_format: str | None = None
    notices: list = field(default_factory=list)
    attempt: int = 0
    parent_id: str | None = None
    item_id: str | None = None
    selection_policy: dict = field(default_factory=dict)
    selection_signature: list = field(default_factory=list)
    retry_count: int = 0
    cancel_requested: bool = False
    commit: dict | None = None

    def snapshot(self):
        value = deepcopy({k: v for k, v in vars(self).items() if k not in {'source_url', 'info', 'commit'}})
        value['requires_source'] = self.kind == 'download' and (self.sniffed or not bool(locator(self.source_url)))
        return value


class Manager:
    def __init__(self, root: Path, engine=None, *, database=None, concurrency=2, retain_history=True):
        if not 1 <= concurrency <= 3:
            raise ValueError('下载并发必须为 1–3')
        self.root = root.expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.work_root = self.root / '.work'
        if self.work_root.is_symlink():
            raise ValueError('工作目录不能是符号链接')
        self.work_root.mkdir(exist_ok=True, mode=0o700)
        self.engine = engine or Engine()
        self.lock = threading.RLock()
        self.store = Store(database or self.root / '.history' / 'tasks.sqlite3')
        if not retain_history:
            ended = TERMINAL - {'INTERRUPTED'}
            keep = {value['id'] for value, _ in self.store.tasks()
                    if value['status'] in ended and not self._clean_record_work(value)}
            self.store.prune_finished(ended, keep)
        self.tasks, self.playlists, self.list_sources = {}, {}, {}
        self.request_contexts = {}
        self.pending = deque()
        self.active = {}
        self.concurrency = concurrency
        self.stopping = False
        self.pool = ThreadPoolExecutor(max_workers=concurrency + 2, thread_name_prefix='coordinator')
        self.timers = []
        for snapshot, source in self.store.tasks():
            snapshot.pop('requires_source', None)
            task = Task(source_url=source, **snapshot)
            self.tasks[task.id] = task
            if task.status == 'COMMITTING':
                self._recover_commit(task)
            elif task.status not in TERMINAL:
                task.status = 'INTERRUPTED'
                task.error = {'code': 'ERR_INTERRUPTED', 'message': '上次运行已中断，请重试；从头下载', 'stage': 'restart'}
            self.store.save(task)
        for value, source in self.store.lists():
            self.playlists[value['id']], self.list_sources[value['id']] = value, source
            if value.get('status') == 'RESOLVING':
                self._interrupt_playlist(value['id'])

    @property
    def busy(self):
        with self.lock:
            return bool(self.active or self.pending)

    def transition(self, task, state):
        with self.lock:
            if task.status in TERMINAL or (state not in TERMINAL - {'COMPLETED'} and state not in TRANSITIONS.get(task.status, set())):
                raise RuntimeError(f'非法状态迁移 {task.status} -> {state}')
            self._state(task, state)

    def _state(self, task, state):
        task.status = state
        task.events.append({'state': state, 'at': datetime.now(timezone.utc).isoformat()})
        task.events = task.events[-100:]
        self.store.save(task)
        LOG.info(json.dumps({'task_id': task.id, 'host': task.host, 'state': state}))

    def _queue(self, task, operation):
        task.attempt += 1
        self.pending.append((task.id, task.attempt, operation))
        self.store.save(task)
        self._schedule()

    def _schedule(self):
        if self.stopping:
            return
        for _ in range(len(self.pending)):
            id_, attempt, operation = self.pending.popleft()
            # READY can be visible before the previous operation closes its pipes.
            # Never replace that operation's cancellation handle during handoff.
            if id_ in self.active:
                self.pending.append((id_, attempt, operation))
                continue
            metadata = operation in ('analyze', 'playlist')
            count = sum((a['operation'] in ('analyze', 'playlist')) == metadata for a in self.active.values())
            if count >= (1 if metadata else self.concurrency):
                self.pending.append((id_, attempt, operation))
                continue
            handle = {'operation': operation, 'attempt': attempt, 'process': None, 'cancel': False}
            self.active[id_] = handle
            self.pool.submit(self._run, id_, attempt, operation, handle)

    def submit(self, url, request_context=None):
        self.engine.policy.parse(url)
        with self.lock:
            if self.stopping:
                raise MediaError('ERR_BUSY', '服务正在关闭')
            task = Task(uuid.uuid4().hex, url, urlsplit(url).hostname)
            if request_context:
                task.sniffed = True
                self.request_contexts[task.id] = deepcopy(request_context)
            self.tasks[task.id] = task
            self._state(task, 'RESOLVING')
            self._queue(task, 'analyze')
            return task.snapshot()

    def start(self, task_id, ids, output=None, mode=None):
        with self.lock:
            task = self.tasks[task_id]
            if task.status not in ('READY', 'NEEDS_SELECTION'):
                raise MediaError('ERR_BUSY', '任务尚未就绪或已入队')
            mode = mode or task.download_mode
            if mode not in ('video', 'audio'):
                raise MediaError('ERR_INVALID_FORMAT', '下载内容必须为视频或音频')
            chosen = self.engine.select({'formats': task.formats}, ids)
            if mode == 'audio' and (len(chosen) != 1 or not audio_possible(chosen[0])):
                raise MediaError('ERR_INVALID_FORMAT', '仅音频模式请选择一个含音频的格式')
            if mode == 'video' and not any('video' in streams_for(f) for f in chosen):
                raise MediaError('ERR_INVALID_FORMAT', '请选择视频格式，或切换仅音频模式')
            self._discard_previous_work(task)
            task.download_mode = mode
            task.selection_policy = {}
            task.output_dir = str(self.output_path(output))
            task.selection = list(ids)
            task.selection_signature = [{k: f.get(k) for k in ('format_id','height','language','original_audio','streams','ext')}
                                        for f in task.formats if f['format_id'] in ids]
            task.cancel_requested = False
            task.error = None
            self._state(task, 'QUEUED')
            self._queue(task, 'download')
            return task.snapshot()

    def _fail(self, task, exc):
        code, message = error_details(exc)
        task.error = {'code': code, 'message': message, 'stage': task.status}
        state = {'ERR_DRM_DETECTED': 'DRM_BLOCKED', 'ERR_AUTH_REQUIRED': 'AUTH_REQUIRED',
                 'ERR_UNSUPPORTED_SITE': 'UNSUPPORTED', 'ERR_NEEDS_SELECTION': 'NEEDS_SELECTION',
                 'ERR_INVALID_FORMAT': 'NEEDS_SELECTION'}.get(code, 'FAILED')
        self._state(task, state)

    def _run(self, id_, attempt, operation, handle):
        task = self.tasks.get(id_)
        work = None
        received, verified, failure = False, None, None
        try:
            output_root = self.output_path(task.output_dir) if task else self.root
            work = self.task_work_root(output_root) / f'{id_}-{attempt}'
            policy = self.engine.policy
            body = {'operation': operation, 'policy': {'fixture_origins': list(policy.fixture_origins),
                    'dns_overrides': policy.dns_overrides, 'dns_mode': policy.dns_mode}}
            if task and task.sniffed:
                if id_ not in self.request_contexts:
                    raise MediaError('ERR_SOURCE_REQUIRED', '网页会话已失效，请重新嗅探')
                body['request_context'] = self.request_contexts[id_]
            if operation == 'playlist':
                value = self.playlists[id_]
                body.update(url=self.list_sources[id_], offset=value['offset'], limit=value['limit'])
            else:
                body.update(url=task.source_url, selection=[] if task.selection_policy else task.selection,
                            signature=task.selection_signature, selection_policy=task.selection_policy, work=str(work),
                            source=(task.local_info or {}).get('path'), target=task.target_format, mode=task.download_mode)
            with self.lock:
                if handle['cancel']:
                    return
                proc = subprocess.Popen([sys.executable, '-m', 'media_grabber.worker'], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
                handle['process'] = proc
            proc.stdin.write((json.dumps(body) + '\n').encode())
            proc.stdin.flush()
            # Worker input contains no secrets on the command line or in environment.
            while True:
                line = proc.stdout.readline(2_000_001)
                if not line:
                    break
                if len(line) > 2_000_000:
                    raise MediaError('ERR_WORKER', '任务进程响应过大')
                event = json.loads(line)
                with self.lock:
                    if handle['cancel']:
                        continue
                    if operation == 'playlist':
                        if event['kind'] == 'notice':
                            notes = self.playlists[id_].setdefault('notices', [])
                            if event['message'] not in notes:
                                notes.append(event['message'])
                        elif event['kind'] == 'playlist':
                            self._list_result(id_, event['value'])
                            received = True
                        elif event['kind'] == 'error':
                            failure = MediaError(event['code'], event['message'])
                        continue
                    if task.attempt != attempt:
                        continue
                    kind = event['kind']
                    if kind == 'notice':
                        if event['message'] not in task.notices:
                            task.notices.append(event['message'])
                            task.notices = task.notices[-10:]
                            self.store.save(task)
                    elif kind == 'local_metadata':
                        task.local_info = event['value']
                        task.title = Path(event['value']['filename']).stem
                        task.duration = event['value']['duration']
                        received = True
                    elif kind == 'metadata':
                        task.title, task.duration, task.formats = event['title'], event['duration'], event['formats']
                        received = True
                    elif kind == 'selected':
                        task.selection = event['ids']
                    elif kind == 'state':
                        task.work_path = str(work)
                        self._state(task, event['state'])
                    elif kind == 'progress':
                        task.progress = event['value']
                        if time.monotonic() - handle.get('saved', 0) >= 1:
                            self.store.save(task)
                            handle['saved'] = time.monotonic()
                    elif kind == 'verified':
                        verified = event
                    elif kind == 'error':
                        failure = MediaError(event['code'], event['message'])
            code = proc.wait(timeout=5)
            with self.lock:
                if handle['cancel']:
                    return
                if failure:
                    raise failure
                if code or not received or (operation in ('download', 'convert') and not verified):
                    raise MediaError('ERR_WORKER', '任务进程未正常完成')
                if operation == 'analyze':
                    self._state(task, 'READY')
                elif operation in ('download', 'convert'):
                    self._commit(task, work, verified)
        except Exception as exc:
            with self.lock:
                if not handle['cancel']:
                    if operation == 'playlist':
                        self.playlists[id_].update(status='FAILED', error={'code': error_details(exc)[0], 'message': error_details(exc)[1]})
                        self.store.save_list(self.playlists[id_], self.list_sources[id_])
                    else:
                        self._fail(task, exc)
                        if task.error['code'] == 'ERR_TRANSIENT' and task.retry_count < 3 and not self.stopping:
                            task.retry_count += 1
                            self._state(task, 'RETRY_WAIT')
                            # Start the retry delay after this worker has actually exited.
                            handle['retry_delay'] = 2 ** (task.retry_count - 1)
        finally:
            proc = handle['process']
            if proc:
                # Stop any child left by a failed operation, using its owned session only.
                if proc.poll() is None:
                    self._kill(handle)
                for stream in (proc.stdin, proc.stdout):
                    if stream:
                        stream.close()
            with self.lock:
                if handle['cancel'] and task:
                    task.work_path = str(work) if work else None
                    try:
                        if work and work.exists():
                            shutil.rmtree(work)
                        task.work_path = None
                    except OSError:
                        task.notices.append('任务已停止；临时文件清理失败，已保留路径供检查')
                    if task.status not in TERMINAL:
                        if handle.get('shutdown'):
                            task.error = {'code': 'ERR_INTERRUPTED', 'message': '应用退出前任务未完成，请重试；从头处理', 'stage': task.status}
                            self._state(task, 'INTERRUPTED')
                        else:
                            self._state(task, 'CANCELLED')
                    else:
                        self.store.save(task)
                if self.active.get(id_) is handle:
                    self.active.pop(id_, None)
                if (task and task.status == 'RETRY_WAIT' and 'retry_delay' in handle
                        and not handle['cancel'] and not self.stopping):
                    timer = threading.Timer(handle['retry_delay'], self._automatic_retry, args=(task.id, attempt, operation))
                    timer.daemon = True
                    self.timers.append(timer)
                    timer.start()
                self._schedule()

    def _automatic_retry(self, id_, attempt, operation):
        with self.lock:
            task = self.tasks.get(id_)
            if task is None or self.stopping or task.attempt != attempt or task.status != 'RETRY_WAIT':
                return
            try:
                self._discard_previous_work(task)
            except MediaError as exc:
                self._fail(task, exc)
                return
            task.error = None
            self._state(task, 'QUEUED' if operation in ('download', 'convert') else 'RESOLVING')
            self._queue(task, operation)

    def _commit(self, task, work, event):
        name = event['candidate']
        if Path(name).name != name:
            raise MediaError('ERR_VERIFY_FAILED', '产物路径无效')
        source = work / name
        # Parent validation also detects a worker's accidental protocol/schema regression.
        verification = event['probe']
        if source.is_symlink() or not source.is_file() or source.stat().st_size != verification['bytes'] or not verification['streams']:
            raise MediaError('ERR_VERIFY_FAILED', '已验证产物发生变化')
        from .media import safe_title
        output_root = self.output_path(task.output_dir)
        for n in range(10000):
            title = task.title if not task.parent_id else f'{self.playlists[task.parent_id]["title"]} - {next(i["index"] for i in self.playlists[task.parent_id]["entries"] if i["id"] == task.item_id):03d} - {task.title}'
            dest = output_root / (safe_title(title) + (f' ({n})' if n else '') + source.suffix)
            if dest.exists() or dest.is_symlink():
                continue
            task.commit = {'source': str(source), 'target': str(dest), 'probe': verification}
            self._state(task, 'COMMITTING')
            try:
                os.link(source, dest, follow_symlinks=False)
            except FileExistsError:
                continue
            task.result = {'path': str(dest), 'filename': dest.name, 'probe': verification, 'temporary_files': 'retained'}
            self._state(task, 'COMPLETED')
            try:
                shutil.rmtree(work)
                task.work_path = None
                task.result['temporary_files'] = 'removed'
            except OSError:
                pass
            task.commit = None
            self.store.save(task)
            return
        raise MediaError('ERR_PERMISSION_DENIED', '同名文件过多')

    def _recover_commit(self, task):
        try:
            record = task.commit or {}
            source, target = Path(record['source']), Path(record['target'])
            if source.is_symlink() or target.is_symlink() or source.parent.parent != self.task_work_root(self.output_path(task.output_dir)) or target.parent != self.output_path(task.output_dir):
                raise ValueError()
            if source.stat().st_ino != target.stat().st_ino or source.stat().st_dev != target.stat().st_dev:
                raise ValueError()
            verification = probe(target, set(record['probe']['streams']), task.duration)
            task.result = {'path': str(target), 'filename': target.name, 'probe': verification, 'temporary_files': 'retained'}
            task.status = 'COMPLETED'
        except (KeyError, ValueError, OSError, MediaError):
            task.status = 'INTERRUPTED'
            task.error = {'code': 'ERR_INTERRUPTED', 'message': '发布记录需要重新检查，请重试', 'stage': 'COMMITTING'}

    def _kill(self, handle):
        proc = handle.get('process')
        if not proc:
            return
        # SIGINT requests a cooperative Python unwind; group termination includes FFmpeg.
        for sig, timeout in [(signal.SIGINT, 2), (signal.SIGTERM, 3), (signal.SIGKILL, 1)]:
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                break
            try:
                proc.wait(timeout=timeout)
                # Children may outlive the leader; terminate the remaining owned group.
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                break
            except subprocess.TimeoutExpired:
                continue

    def cancel(self, id_):
        with self.lock:
            task = self.tasks[id_]
            if task.status in TERMINAL or task.status == 'COMMITTING':
                raise MediaError('ERR_BUSY', '任务已结束或正在发布，不能取消')
            task.cancel_requested = True
            self.pending = deque(x for x in self.pending if x[0] != id_)
            handle = self.active.get(id_)
            if handle:
                handle['cancel'] = True
                self._state(task, 'CANCEL_PENDING')
            else:
                self._state(task, 'CANCELLED')
        if handle:
            self._kill(handle)
        return self.get(id_)

    def retry(self, id_, source=None):
        with self.lock:
            task = self.tasks[id_]
            if task.status not in TERMINAL - {'COMPLETED'} or id_ in self.active:
                raise MediaError('ERR_BUSY', '只能重试已结束的失败或取消任务')
            if task.sniffed and id_ not in self.request_contexts:
                raise MediaError('ERR_SOURCE_REQUIRED', '网页会话已失效，请重新嗅探')
            if source and not task.sniffed:
                self.engine.policy.parse(source)
                task.source_url, task.host = source, urlsplit(source).hostname
            if not task.source_url and task.kind == 'download':
                raise MediaError('ERR_SOURCE_REQUIRED', '来源含敏感参数或无法恢复，请重新输入 URL')
            self._discard_previous_work(task)
            task.cancel_requested, task.error, task.retry_count, task.progress = False, None, 0, {}
            operation = 'convert' if task.kind == 'convert' else ('download' if task.selection or task.selection_policy else 'analyze')
            self._state(task, 'QUEUED' if operation in ('download', 'convert') else 'RESOLVING')
            self._queue(task, operation)
            return task.snapshot()

    def _discard_previous_work(self, task):
        # Retry is from scratch. Clean the exact recorded attempt before incrementing
        # its number, otherwise its directory can no longer be safely attributed.
        if task.work_path and not self._clean_record_work(vars(task)):
            raise MediaError('ERR_WORK_CLEANUP', '上次临时目录无法安全清理，已保留原记录；请检查目录与权限后重试')
        task.work_path = None
        task.commit = None

    def _clean_record_work(self, value):
        """Remove only this record's exact disposable work directory, never media."""
        if not value.get('work_path'):
            return True
        output = Path(value.get('output_dir') or self.root).expanduser().resolve()
        path = Path(value['work_path'])
        expected = output / '.work' / f"{value['id']}-{value['attempt']}"
        if path != expected or path.is_symlink() or path.parent.is_symlink():
            return False
        try:
            if path.exists(): shutil.rmtree(path)
            return True
        except OSError:
            return False

    def clear_history(self, kind='download'):
        if kind not in ('download', 'convert'):
            raise MediaError('ERR_INVALID_HISTORY', '无效记录类型')
        with self.lock:
            pending = {p[0] for p in self.pending}
            ids = [t.id for t in self.tasks.values() if t.kind == kind and t.status in TERMINAL
                   and t.id not in self.active and t.id not in pending and self._clean_record_work(vars(t))]
            self.store.clear(ids)
            for id_ in ids:
                self.tasks.pop(id_)
                self.request_contexts.pop(id_, None)
            return {'cleared': len(ids), 'files_preserved': True}

    def playlist(self, url, offset=0, limit=50, id_=None):
        self.engine.policy.parse(url)
        with self.lock:
            if id_ and id_ not in self.playlists:
                raise KeyError(id_)
            id_ = id_ or uuid.uuid4().hex
            if id_ in self.active or any(p[0] == id_ for p in self.pending):
                raise MediaError('ERR_BUSY', '列表正在解析')
            value = self.playlists.setdefault(id_, {'id': id_, 'title': '播放列表', 'entries': []})
            value.update(status='RESOLVING', offset=offset, limit=limit, error=None)
            self.list_sources[id_] = url
            self.store.save_list(value, url)
            self.pending.append((id_, 0, 'playlist'))
            self._schedule()
            return self.get_playlist(id_)

    def _list_result(self, id_, result):
        value = self.playlists[id_]
        by_index = {i['index']: i for i in value['entries']}
        for item in result['entries']:
            item['id'] = by_index.get(item['index'], {}).get('id', uuid.uuid4().hex)
            by_index[item['index']] = item
        value.update(result, entries=sorted(by_index.values(), key=lambda i: i['index']), status='READY')
        self.store.save_list(value, self.list_sources[id_])

    def _interrupt_playlist(self, id_):
        value = self.playlists[id_]
        value.update(status='INTERRUPTED', error={'code': 'ERR_INTERRUPTED',
                     'message': '列表解析已中断，请重新解析；已加载条目保留'})
        self.store.save_list(value, self.list_sources[id_])

    def get_playlist(self, id_):
        with self.lock:
            value = deepcopy(self.playlists[id_])
            value['source_url'] = locator(self.list_sources[id_]) or ''
            for item in value['entries']:
                item.pop('source_url', None)
                matches = [t for t in self.tasks.values() if t.item_id == item['id'] and t.selection]
                if matches:
                    task = matches[-1]
                    chosen = [f for f in task.formats if f['format_id'] in task.selection]
                    if chosen:
                        item['ext'] = 'mkv' if len(chosen) > 1 or chosen[0]['protocol'] in ('m3u8','m3u8_native') else chosen[0]['ext']
                    if task.result:
                        item['ext'] = Path(task.result['path']).suffix.lstrip('.')
                    elif task.download_mode == 'audio' and chosen and ('video' in chosen[0]['streams'] or chosen[0]['protocol'] in ('m3u8','m3u8_native')):
                        item['ext'] = 'm4a'
                    if task.duration:
                        item['duration'] = task.duration
            counts = {}
            for task in self.tasks.values():
                if task.parent_id == id_:
                    counts[task.status] = counts.get(task.status, 0) + 1
            value['counts'] = counts
            return value

    def enqueue(self, id_, item_ids, key, policy, output=None):
        if policy.get('mode', 'video') not in ('video', 'audio'):
            raise MediaError('ERR_INVALID_FORMAT', '无效下载内容')
        with self.lock:
            existing = self.store.batch(key)
            if existing:
                if existing[0] != id_:
                    raise MediaError('ERR_BUSY', '批次标识已被其他列表使用')
                return [self.get(i) for i in existing[1] if i in self.tasks]
            entries = {i['id']: i for i in self.playlists[id_]['entries']}
            if not item_ids or len(item_ids) != len(set(item_ids)) or any(i not in entries or not entries[i]['available'] for i in item_ids):
                raise MediaError('ERR_INVALID_LIST', '请选择列表中可用的条目')
            if any(not entries[i]['source_url'] for i in item_ids):
                raise MediaError('ERR_SOURCE_REQUIRED', '部分来源不可恢复，请重新解析列表')
            result = []
            for id_item in item_ids:
                item = entries[id_item]
                task = Task(uuid.uuid4().hex, item['source_url'], urlsplit(item['source_url']).hostname,
                            title=item['title'], download_mode=policy.get('mode', 'video'), parent_id=id_, item_id=id_item, selection_policy=policy, output_dir=str(self.output_path(output)))
                self.tasks[task.id] = task
                self._state(task, 'QUEUED')
                # Persist batch before any worker can finish, under the coordinator lock.
                task.attempt = 1
                self.store.save(task)
                self.pending.append((task.id, task.attempt, 'download'))
                result.append(task.snapshot())
            self.store.save_batch(key, id_, [t['id'] for t in result])
            self._schedule()
            return result

    def output_path(self, value=None):
        path = Path(value).expanduser().resolve() if value else self.root
        if not path.is_dir():
            raise MediaError('ERR_OUTPUT_DIR', '保存位置不存在，请重新选择文件夹')
        return path

    def task_work_root(self, output):
        work = output / '.work'
        if work.is_symlink():
            raise MediaError('ERR_OUTPUT_DIR', '临时目录不能为符号链接')
        work.mkdir(exist_ok=True, mode=0o700)
        return work

    def conversions(self, entries, output):
        from .conversion import TARGETS
        with self.lock:
            if not entries or len(entries) > 200:
                raise MediaError('ERR_LOCAL_FILE', '每批请选择 1–200 个文件')
            output = self.output_path(output)
            prepared = []
            for entry in entries:
                source = Path(entry['path']).expanduser().resolve()
                if not source.is_file() or entry['target'] not in TARGETS:
                    raise MediaError('ERR_LOCAL_FILE', '文件不存在或目标格式无效')
                prepared.append((source, entry['target']))
            result = []
            for source, target in prepared:
                task = Task(uuid.uuid4().hex, '', '本机文件', kind='convert', title=source.stem,
                            output_dir=str(output), target_format=target, local_info={'path': str(source), 'filename': source.name})
                self.tasks[task.id] = task
                self._state(task, 'QUEUED')
                self._queue(task, 'convert')
                result.append(task.snapshot())
            return result

    def get(self, task_id):
        with self.lock:
            return self.tasks[task_id].snapshot()

    def all(self, offset=0, limit=200, kind=None, state='all'):
        with self.lock:
            tasks = [t for t in reversed(list(self.tasks.values())) if kind is None or t.kind == kind]
            if state == 'active':
                tasks = [t for t in tasks if t.status not in TERMINAL]
            elif state == 'done':
                tasks = [t for t in tasks if t.status == 'COMPLETED']
            elif state == 'failed':
                tasks = [t for t in tasks if t.status in TERMINAL - {'COMPLETED'}]
            if kind is not None:
                tasks.sort(key=lambda t: t.status in TERMINAL)
            return [t.snapshot() for t in tasks[offset:offset + limit]]

    def close(self):
        with self.lock:
            self.stopping = True
            for timer in self.timers:
                timer.cancel()
            handles = list(self.active.values())
            for handle in handles:
                if not handle.get('cancel'):
                    handle['shutdown'] = True
                handle['cancel'] = True
            self.pending.clear()
        for handle in handles:
            self._kill(handle)
        self.pool.shutdown(wait=True)
        with self.lock:
            for task in self.tasks.values():
                if task.status not in TERMINAL:
                    self._state(task, 'INTERRUPTED')
            for id_, value in self.playlists.items():
                if value.get('status') == 'RESOLVING':
                    self._interrupt_playlist(id_)
            self.store.close()
