"""A failed subsystem shutdown must not strand other workers or the task database."""
import pytest
from fastapi.testclient import TestClient

from media_grabber.app import create_app
from media_grabber.core import Manager
from media_grabber.store import Store


@pytest.mark.parametrize('failure', ['browser', 'dictation', 'audio', 'native', 'manager'])
def test_shutdown_cleans_every_owner_even_when_one_close_fails(tmp_path, monkeypatch, failure):
    from media_grabber import audio, dictation, native_sniffer, sniffer

    closed = []

    def close(name):
        closed.append(name)
        if name == failure:
            raise RuntimeError('close failed: ' + name)

    def fake_owner(name):
        class Owner:
            def __init__(self, *args, **kwargs):
                pass

            def start(self, *args):
                return {'state': 'RUNNING'}

            def close(self):
                close(name)

        return Owner

    monkeypatch.setattr(sniffer, 'Sniffer', fake_owner('browser'))
    monkeypatch.setattr(native_sniffer, 'NativeSniffer', fake_owner('native'))
    monkeypatch.setattr(audio, 'AudioWorkspace', fake_owner('audio'))
    monkeypatch.setattr(dictation, 'Dictation', fake_owner('dictation'))
    database = tmp_path / 'tasks.sqlite3'
    manager = Manager(tmp_path / 'output', database=database)
    original_close = manager.close

    def close_manager():
        original_close()
        close('manager')

    monkeypatch.setattr(manager, 'close', close_manager)
    origin = 'http://127.0.0.1:8765'
    headers = {'Authorization': 'Bearer session', 'Origin': origin, 'X-CSRF-Token': 'session'}
    with pytest.raises(RuntimeError, match='close failed: ' + failure):
        with TestClient(create_app(manager, origin, 'session'), base_url=origin) as client:
            assert client.post('/api/sniff/start', headers=headers, json={'url': 'https://example.org'}).status_code == 200
    assert closed == ['browser', 'dictation', 'audio', 'native', 'manager']
    # Reopening the same store proves the Manager released its lifetime lock.
    Store(database).close()
