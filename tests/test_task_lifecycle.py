"""Task handoff, restart retention, and exact retry-work ownership."""
import os
import shlex
import threading
import time
import wave

import pytest

from media_grabber.core import Manager, Task
from media_grabber.media import MediaError
from media_grabber.store import Store


def test_start_waits_for_previous_operation_to_release_task(tmp_path, monkeypatch):
    manager = Manager(tmp_path)
    submitted = []
    monkeypatch.setattr(manager.pool, 'submit', lambda *args: submitted.append(args))
    task = Task('handoff', 'https://example.org/video.mp4', 'example.org',
                status='READY', attempt=1,
                formats=[{'format_id': 'v', 'ext': 'mp4', 'protocol': 'https',
                          'vcodec': 'h264', 'acodec': 'none', 'streams': ['video']}])
    # Metadata is already visible, but the analyze operation is still closing its pipes.
    previous = {'operation': 'analyze', 'attempt': 1, 'process': None, 'cancel': False}
    manager.tasks[task.id] = task
    manager.active[task.id] = previous
    try:
        result = manager.start(task.id, ['v'])
        assert result['status'] == 'QUEUED'
        assert manager.active[task.id] is previous
        assert not submitted
        manager.active.pop(task.id)
        manager._schedule()
        assert len(submitted) == 1
        assert manager.active[task.id]['operation'] == 'download'
        assert manager.active[task.id]['attempt'] == 2
    finally:
        manager.active.clear()
        manager.close()


@pytest.mark.integration
def test_exit_keeps_active_and_queued_conversions_for_restart(tmp_path, monkeypatch):
    source = tmp_path / 'source.wav'
    with wave.open(str(source), 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b'\x01\x00' * 16000)
    marker = tmp_path / 'conversion-started'
    tools = tmp_path / 'tools'
    tools.mkdir()
    ffmpeg = tools / 'ffmpeg'
    ffmpeg.write_text('#!/bin/sh\nprintf started > ' + shlex.quote(str(marker)) + '\nexec sleep 60\n')
    ffmpeg.chmod(0o700)
    monkeypatch.setenv('PATH', str(tools) + os.pathsep + os.environ['PATH'])
    output = tmp_path / 'output'
    manager = Manager(output, concurrency=1)
    tasks = manager.conversions([{'path': str(source), 'target': 'wav'}] * 2, None)
    try:
        until = time.monotonic() + 15
        while not marker.exists() and time.monotonic() < until:
            time.sleep(.02)
        assert marker.exists(), manager.get(tasks[0]['id'])
    finally:
        manager.close()
    restarted = Manager(output, retain_history=False)
    try:
        assert set(restarted.tasks) == {task['id'] for task in tasks}
        assert all(task.status == 'INTERRUPTED' for task in restarted.tasks.values())
        assert not list(output.glob('*.wav'))
    finally:
        restarted.close()


@pytest.mark.integration
def test_exit_after_publication_keeps_completed_result(tmp_path, monkeypatch):
    import media_grabber.core as core
    source = tmp_path / 'source.wav'
    with wave.open(str(source), 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b'\x01\x00' * 16000)
    closing_pipe, release_pipe = threading.Event(), threading.Event()
    popen = core.subprocess.Popen

    class ClosingPipe:
        def __init__(self, pipe):
            self.pipe = pipe
        def readline(self, *args):
            return self.pipe.readline(*args)
        def close(self):
            closing_pipe.set()
            assert release_pipe.wait(10)
            self.pipe.close()

    def delay_worker_cleanup(*args, **kwargs):
        process = popen(*args, **kwargs)
        if args[0][1:3] == ['-m', 'media_grabber.worker']:
            process.stdout = ClosingPipe(process.stdout)
        return process

    monkeypatch.setattr(core.subprocess, 'Popen', delay_worker_cleanup)
    manager = Manager(tmp_path / 'output')
    task = manager.conversions([{'path': str(source), 'target': 'wav'}], None)[0]
    closing = None
    try:
        assert closing_pipe.wait(10)
        completed = manager.get(task['id'])
        assert completed['status'] == 'COMPLETED'
        closing = threading.Thread(target=manager.close)
        closing.start()
        until = time.monotonic() + 5
        while not manager.stopping and time.monotonic() < until:
            time.sleep(.01)
        assert manager.stopping
    finally:
        release_pipe.set()
        if closing:
            closing.join(10)
        else:
            manager.close()
    assert not closing.is_alive()
    assert manager.get(task['id'])['status'] == 'COMPLETED'
    assert manager.get(task['id'])['result'] == completed['result']


@pytest.mark.parametrize('automatic', [False, True])
def test_retry_removes_only_previous_attempt_work(tmp_path, monkeypatch, automatic):
    manager = Manager(tmp_path)
    monkeypatch.setattr(manager.pool, 'submit', lambda *args: None)
    task = Task('retry', 'https://example.org/video.mp4', 'example.org',
                status='RETRY_WAIT' if automatic else 'FAILED', attempt=1)
    previous = manager.work_root / 'retry-1'
    previous.mkdir()
    (previous / 'stream.part').write_bytes(b'incomplete')
    other = manager.work_root / 'other-1'
    other.mkdir()
    (other / 'keep').write_bytes(b'other task')
    task.work_path = str(previous)
    manager.tasks[task.id] = task
    manager.store.save(task)
    try:
        if automatic:
            manager._automatic_retry(task.id, 1, 'download')
        else:
            manager.retry(task.id)
        assert task.attempt == 2
        assert not previous.exists()
        assert task.work_path is None
        assert (other / 'keep').read_bytes() == b'other task'
    finally:
        manager.active.clear()
        manager.close()


def test_retry_refuses_to_forget_unowned_work(tmp_path, monkeypatch):
    manager = Manager(tmp_path / 'output')
    monkeypatch.setattr(manager.pool, 'submit', lambda *args: None)
    original = tmp_path / 'original'
    original.mkdir()
    (original / 'keep').write_bytes(b'user original')
    task = Task('retry', 'https://example.org/video.mp4', 'example.org',
                status='FAILED', attempt=1, work_path=str(original))
    manager.tasks[task.id] = task
    manager.store.save(task)
    try:
        with pytest.raises(MediaError) as error:
            manager.retry(task.id)
        assert error.value.code == 'ERR_WORK_CLEANUP'
        assert task.status == 'FAILED' and task.attempt == 1
        assert task.work_path == str(original)
        assert (original / 'keep').read_bytes() == b'user original'
    finally:
        manager.active.clear()
        manager.close()


def test_exit_marks_active_and_queued_playlists_interrupted(tmp_path, monkeypatch):
    manager = Manager(tmp_path)
    monkeypatch.setattr(manager.pool, 'submit', lambda *args: None)
    first = manager.playlist('https://example.org/first-list')
    second = manager.playlist('https://example.org/second-list')
    assert first['id'] in manager.active
    assert any(item[0] == second['id'] for item in manager.pending)
    manager.close()
    assert {value['status'] for value in manager.playlists.values()} == {'INTERRUPTED'}
    restarted = Manager(tmp_path, retain_history=False)
    try:
        assert set(restarted.playlists) == {first['id'], second['id']}
        assert {value['status'] for value in restarted.playlists.values()} == {'INTERRUPTED'}
        assert restarted.list_sources[first['id']] == 'https://example.org/first-list'
        assert restarted.list_sources[second['id']] == 'https://example.org/second-list'
    finally:
        restarted.close()


def test_session_cleanup_preserves_unfinished_playlists_and_prunes_finished_lists(tmp_path):
    states = {'resolving': 'RESOLVING', 'interrupted': 'INTERRUPTED',
              'ready': 'READY', 'failed': 'FAILED',
              'loading-more': 'RESOLVING', 'loading-interrupted': 'INTERRUPTED',
              'finished': 'READY', 'cleared': 'READY'}
    store = Store(tmp_path / '.history' / 'tasks.sqlite3')
    for id_, status in states.items():
        store.save_list({'id': id_, 'title': id_, 'status': status, 'offset': 0, 'limit': 50,
                         'entries': [{'id': id_ + '-item', 'index': 1, 'available': True,
                                      'source_url': 'https://example.org/video.mp4'}]},
                        'https://example.org/' + id_)
    for parent in ('loading-more', 'loading-interrupted', 'finished', 'cleared'):
        task = Task(parent + '-download', 'https://example.org/video.mp4', 'example.org',
                    status='COMPLETED', parent_id=parent)
        store.save(task)
        store.save_batch(parent + '-batch', parent, [task.id])
    # Explicitly cleared completed downloads must not leave their old list forever.
    store.clear(['cleared-download'])
    store.close()

    manager = Manager(tmp_path, retain_history=False)
    try:
        kept = set(states) - {'finished', 'cleared'}
        assert set(manager.playlists) == kept
        assert not manager.tasks
        persisted = {value['id']: value for value, _ in manager.store.lists()}
        for id_ in kept:
            expected = 'INTERRUPTED' if states[id_] == 'RESOLVING' else states[id_]
            assert manager.playlists[id_]['status'] == expected
            assert persisted[id_]['status'] == expected
            assert manager.list_sources[id_] == 'https://example.org/' + id_
            assert manager.playlists[id_]['entries'][0]['source_url'] == 'https://example.org/video.mp4'
        assert manager.store.batch('finished-batch') is None
        assert manager.store.batch('cleared-batch') is None
    finally:
        manager.close()


def test_playlist_source_is_safe_to_restore(tmp_path, monkeypatch):
    manager = Manager(tmp_path)
    monkeypatch.setattr(manager.pool, 'submit', lambda *args: None)
    sources = [('https://example.org/playlist', 'https://example.org/playlist'),
               ('https://example.org/playlist?signature=private-token', ''),
               ('https://www.youtube.com/playlist?list=public-id&token=private-token',
                'https://www.youtube.com/playlist?list=public-id')]
    expected = {}
    try:
        for original, public in sources:
            result = manager.playlist(original)
            expected[result['id']] = public
            assert result['source_url'] == public
            assert manager.list_sources[result['id']] == original
            assert 'source_url' not in manager.playlists[result['id']]
    finally:
        manager.close()
    restarted = Manager(tmp_path, retain_history=False)
    try:
        assert {id_: restarted.get_playlist(id_)['source_url'] for id_ in expected} == expected
    finally:
        restarted.close()
