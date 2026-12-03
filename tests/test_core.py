import errno
from pathlib import Path
import socket
import time

import pytest

from media_grabber.core import Manager, Task, error_details
from media_grabber.engine import Engine
from media_grabber.media import MediaError, probe, publish, safe_title
from media_grabber.security import NetworkPolicy, PolicyError


def wait(manager, id, states):
    until = time.monotonic() + 45
    while time.monotonic() < until:
        task = manager.get(id)
        if task['status'] in states:
            # Worker releases busy in finally just after publishing state.
            with manager.lock:
                if not manager.busy:
                    return task
        time.sleep(.02)
    raise AssertionError(manager.get(id))


def test_state_cannot_skip_verification(tmp_path):
    m = Manager(tmp_path)
    task = Task('id', 'https://example.org', 'example.org')
    with pytest.raises(RuntimeError):
        m.transition(task, 'COMPLETED')
    m.transition(task, 'FAILED')
    with pytest.raises(RuntimeError):
        m.transition(task, 'READY')
    m.close()


def test_safe_filename_atomic_conflicts(tmp_path):
    source = tmp_path / 'stream.mp4'
    source.write_bytes(b'new')
    (tmp_path / 'a_b.mp4').write_bytes(b'original')
    path = publish(source, tmp_path, 'a/b')
    assert path.name == 'a_b (1).mp4'
    assert (tmp_path / 'a_b.mp4').read_bytes() == b'original'
    assert '/' not in safe_title('../../escape')
    assert len(safe_title('汉' * 500).encode()) <= 160


def test_network_policy_pins_resolution(monkeypatch):
    seen = []
    class Socket:
        def settimeout(self, t): pass
        def connect(self, a): seen.append(a)
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))])
    monkeypatch.setattr(socket, 'socket', lambda *a: Socket())
    NetworkPolicy().connect(('example.org', 443), scheme='https')
    assert seen == [('93.184.216.34', 443)]
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 80))])
    with pytest.raises(PolicyError):
        NetworkPolicy().connect(('example.org', 80))


@pytest.mark.parametrize('url', ['file:///etc/passwd', 'https://user:pass@example.org/a', 'http://localhost:99999', 'https://a\nb'])
def test_bad_urls(url):
    with pytest.raises(PolicyError):
        NetworkPolicy().parse(url)


def test_format_selection_and_drm():
    engine = Engine()
    fmt = {'format_id': 'v', 'protocol': 'https', 'ext': 'mp4', 'vcodec': 'h264', 'acodec': 'none'}
    with pytest.raises(MediaError):
        engine.select({'formats': [fmt]}, ['v+best'])
    with pytest.raises(MediaError):
        engine.select({'formats': [fmt]}, ['v', 'v'])
    fmt['has_drm'] = True
    with pytest.raises(MediaError, match='DRM'):
        engine.select({'formats': [fmt]}, ['v'])


def test_errors_never_expose_secrets():
    code, msg = error_details(Exception('403 https://example.org/?token=SECRET Cookie=PASSWORD'))
    assert code == 'ERR_ACCESS_DENIED'
    assert 'SECRET' not in msg and 'PASSWORD' not in msg
    assert error_details(OSError(errno.ENOSPC, 'raw path'))[0] == 'ERR_DISK_FULL'
    assert error_details(PermissionError('secret'))[0] == 'ERR_PERMISSION_DENIED'


@pytest.mark.integration
@pytest.mark.parametrize('resource', ['sample.mp4', 'split.mpd', 'sample.m3u8'])
def test_real_download(tmp_path, media_server, resource):
    origin, root = media_server
    m = Manager(tmp_path, Engine(NetworkPolicy(frozenset({origin}))))
    try:
        id = m.submit(origin + '/' + resource)['id']
        task = wait(m, id, {'READY', 'FAILED', 'UNSUPPORTED'})
        assert task['status'] == 'READY', task
        if resource == 'split.mpd':
            ids = [next(f['format_id'] for f in task['formats'] if f['streams'] == [kind]) for kind in ('video', 'audio')]
        else:
            ids = [task['formats'][0]['format_id']]
        m.start(id, ids)
        result = wait(m, id, {'COMPLETED', 'FAILED', 'UNSUPPORTED'})
        assert result['status'] == 'COMPLETED', result
        assert probe(Path(result['result']['path']), {'video', 'audio'})['duration'] > 0
        assert [e['state'] for e in result['events']] == ['RESOLVING', 'READY', 'QUEUED', 'DOWNLOADING', 'POST_PROCESSING', 'VERIFYING', 'COMMITTING', 'COMPLETED']
        assert result['work_path'] is None
    finally:
        m.close()


@pytest.mark.integration
def test_redirect_cannot_escape_fixture(media_server):
    origin, _ = media_server
    engine = Engine(NetworkPolicy(frozenset({origin})))
    with engine.ydl() as ydl:
        with pytest.raises(Exception, match='本地|私有'):
            ydl.urlopen(origin + '/redirect')


@pytest.mark.integration
def test_verify_rejects_wrong_stream_and_junk(media_server, tmp_path):
    _, root = media_server
    with pytest.raises(MediaError):
        probe(root / 'video.mp4', {'audio', 'video'})
    p = tmp_path / 'fake.mp4'
    p.write_bytes(b'not video')
    with pytest.raises(MediaError):
        probe(p, {'video'})


@pytest.mark.integration
@pytest.mark.parametrize('failure', ['merge', 'probe', 'publish'])
def test_failures_never_completed(tmp_path, media_server, monkeypatch, failure):
    import media_grabber.core as core
    origin, _ = media_server
    def fail(*args):
        if failure == 'publish':
            raise PermissionError('secret')
        raise MediaError('ERR_FFMPEG_FAILED' if failure == 'merge' else 'ERR_VERIFY_FAILED', 'injected failure')
    if failure == 'publish':
        monkeypatch.setattr(core.os, 'link', lambda *a, **kw: fail())
    else:
        import os
        bin_dir = tmp_path / 'bin'
        bin_dir.mkdir()
        tool = bin_dir / ('ffmpeg' if failure == 'merge' else 'ffprobe')
        tool.write_text('#!/bin/sh\nexit 42\n')
        tool.chmod(0o700)
        monkeypatch.setenv('PATH', str(bin_dir) + os.pathsep + os.environ['PATH'])
    m = Manager(tmp_path, Engine(NetworkPolicy(frozenset({origin}))))
    try:
        id = m.submit(origin + '/split.mpd')['id']
        task = wait(m, id, {'READY', 'FAILED'})
        assert task['status'] == 'READY', task
        ids = [next(f['format_id'] for f in task['formats'] if f['streams'] == [kind]) for kind in ('video', 'audio')]
        m.start(id, ids)
        task = wait(m, id, {'COMPLETED', 'FAILED'})
        assert task['status'] == 'FAILED'
        assert not list(tmp_path.glob('*.mkv'))
        assert task['work_path']
    finally:
        m.close()


@pytest.mark.integration
def test_ffmpeg_nonzero_is_failure(tmp_path):
    from media_grabber.media import merge
    invalid = tmp_path / 'invalid.mp4'
    invalid.write_bytes(b'not a media file')
    with pytest.raises(MediaError, match='退出码') as result:
        merge(invalid, invalid, tmp_path / 'out.mkv')
    assert result.value.code == 'ERR_FFMPEG_FAILED'


def test_redirect_strips_cross_origin_credentials():
    import urllib.request
    from media_grabber.security import handler_for
    from http.cookiejar import CookieJar
    from media_grabber.engine import QuietLogger
    rh = handler_for(NetworkPolicy())(logger=QuietLogger())
    opener = rh._create_instance({}, CookieJar())
    redirect = next(h for h in opener.handlers if isinstance(h, urllib.request.HTTPRedirectHandler))
    req = urllib.request.Request('https://example.org/a', headers={'Authorization': 'secret', 'Cookie': 'secret'})
    result = redirect.redirect_request(req, None, 302, '', {}, 'https://other.example/b')
    assert not any(k.lower() in ('authorization', 'cookie') for k in result.headers)
    with pytest.raises(PolicyError):
        redirect.redirect_request(req, None, 302, '', {}, 'file:///etc/passwd')


def test_network_policy_error_is_actionable():
    code, message = error_details(Exception('RequestError 禁止访问本地或私有网络地址'))
    assert code == 'ERR_NETWORK_POLICY' and 'Fake-IP' in message


@pytest.mark.integration
def test_derived_hls_segment_obeys_network_policy(tmp_path, media_server):
    origin, root = media_server
    (root / 'blocked.m3u8').write_text('#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:2,\nhttp://127.0.0.1:1/private.ts\n#EXT-X-ENDLIST\n')
    m = Manager(tmp_path, Engine(NetworkPolicy(frozenset({origin}))))
    try:
        id = m.submit(origin + '/blocked.m3u8')['id']
        task = wait(m, id, {'READY', 'FAILED', 'UNSUPPORTED'})
        assert task['status'] == 'READY', task
        m.start(id, [task['formats'][0]['format_id']])
        task = wait(m, id, {'FAILED', 'COMPLETED', 'UNSUPPORTED'})
        assert task['status'] == 'FAILED', task
        assert task['error']['code'] == 'ERR_NETWORK_POLICY', task
        assert not list(tmp_path.glob('*.mkv'))
    finally:
        m.close()


def test_explicit_public_resolution_does_not_weaken_policy(monkeypatch):
    from media_grabber.security import parse_resolves
    for value in ('example.org=198.18.0.58', 'example.org=127.0.0.1', 'example.org=::1', 'example.org=10.0.0.1'):
        with pytest.raises(PolicyError):
            parse_resolves([value])
    with pytest.raises(PolicyError):
        NetworkPolicy(dns_overrides={'example.org': ('127.0.0.1',)})
    connected = []
    class Socket:
        def settimeout(self, value): pass
        def connect(self, address): connected.append(address)
    def unexpected_dns(*a, **kw): raise AssertionError('override must pin IP')
    monkeypatch.setattr(socket, 'getaddrinfo', unexpected_dns)
    monkeypatch.setattr(socket, 'socket', lambda *a: Socket())
    policy = NetworkPolicy(dns_overrides=parse_resolves(['example.org=93.184.216.34']))
    policy.connect(('example.org', 443), scheme='https')
    assert connected == [('93.184.216.34', 443)]


def test_media_tools_reject_disguised_local_playlists(tmp_path):
    import wave
    from media_grabber.media import remux, extract_audio
    private = tmp_path / 'personal.wav'
    with wave.open(str(private), 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)
        wav.writeframes(b'\x01\x00' * 16000)
    # Looks like a media download but instructs FFmpeg to read a different local file.
    malicious = tmp_path / 'download.mp4'
    malicious.write_text('ffconcat version 1.0\nfile personal.wav\nduration 1.0\n')
    for operation in (lambda: probe(malicious, {'audio'}),
                      lambda: remux(malicious, tmp_path / 'remuxed.mkv'),
                      lambda: extract_audio(malicious, tmp_path / 'stolen.m4a')):
        with pytest.raises(MediaError): operation()
    assert not (tmp_path / 'remuxed.mkv').exists()
    assert not (tmp_path / 'stolen.m4a').exists()
    assert probe(private, {'audio'})['duration'] == 1
