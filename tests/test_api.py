from fastapi.testclient import TestClient
import pytest

from media_grabber.app import create_app
from media_grabber.core import Manager


@pytest.fixture
def client(tmp_path):
    m = Manager(tmp_path)
    with TestClient(create_app(m, 'http://127.0.0.1:8765', 'test-session'), base_url='http://127.0.0.1:8765') as c:
        yield c


def test_api_requires_token(client):
    assert client.get('/api/tasks').status_code == 401
    assert client.get('/api/config', headers={'Authorization': 'Bearer test-session'}).status_code == 200
    assert client.get('/api/config', headers={'Authorization': 'Bearer wrong'}).status_code == 401


def test_host_origin_csrf(client):
    auth = {'Authorization': 'Bearer test-session'}
    assert client.get('/api/tasks', headers={**auth, 'host': 'evil.test:8765'}).status_code == 403
    assert client.get('/api/tasks', headers={**auth, 'origin': 'https://evil.test'}).status_code == 403
    assert client.post('/api/analyses', headers=auth, json={'url': 'https://example.org'}).status_code == 403
    h = {**auth, 'Origin': 'http://127.0.0.1:8765', 'X-CSRF-Token': 'test-session'}
    assert client.post('/api/analyses', headers={**h, 'Origin': 'https://evil.test'}, json={'url':'https://example.org'}).status_code == 403
    assert client.post('/api/analyses', headers=h, json={'url':'file:///secret'}).status_code == 400
    assert client.get('/api/tasks/nope', headers=auth).status_code == 404


def test_page_security_headers(client):
    r = client.get('/')
    assert r.status_code == 200
    assert 'test-session' not in r.text
    assert r.headers['cache-control'] == 'no-store'
    assert "frame-ancestors 'none'" in r.headers['content-security-policy']
    assert client.get('/app.js').status_code == 200
    assert client.get('/../pyproject.toml').status_code == 404


def test_stopping_sniffer_does_not_close_audio_workspaces(client, monkeypatch):
    from media_grabber.audio import AudioWorkspace
    from media_grabber.dictation import Dictation
    closed = []
    monkeypatch.setattr(AudioWorkspace, 'close', lambda self: closed.append('audio'))
    monkeypatch.setattr(Dictation, 'close', lambda self: closed.append('dictation'))
    h = {'Authorization': 'Bearer test-session', 'Origin': 'http://127.0.0.1:8765', 'X-CSRF-Token': 'test-session'}
    assert client.post('/api/sniff/stop', headers=h, json={}).status_code == 200
    assert closed == []
    # A closed AudioWorkspace rejects even reset until the entire App restarts.
    assert client.post('/api/audio/reset', headers=h, json={}).status_code == 200
