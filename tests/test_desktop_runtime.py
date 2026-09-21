import json
import sqlite3
import pytest
from media_grabber.desktop_runtime import Settings, import_history
from media_grabber.store import Store


def make_history(path):
    store = Store(path)
    store.db.execute('INSERT INTO playlists VALUES(?,?,?)', ('p', json.dumps({'id': 'p'}), None))
    store.db.commit(); store.close()


def test_import_retains_source_and_independent_backup(tmp_path):
    old = tmp_path / 'old.sqlite3'; make_history(old); original = old.read_bytes()
    dest = tmp_path / 'new'; import_history(old, dest)
    assert old.read_bytes() == original
    backup = dest / 'imported-history-backup.sqlite3'; snapshot = backup.read_bytes()
    assert backup.stat().st_ino != (dest / 'tasks.sqlite3').stat().st_ino
    with sqlite3.connect(dest / 'tasks.sqlite3') as db:
        db.execute('DELETE FROM playlists')
    assert backup.read_bytes() == snapshot
    with pytest.raises(ValueError, match='备份'):
        import_history(old, dest)


def test_import_nonempty_or_live_target_refused(tmp_path):
    old = tmp_path / 'old.sqlite3'; make_history(old)
    dest = tmp_path / 'new'; dest.mkdir(); target = dest / 'tasks.sqlite3'; make_history(target)
    original = target.read_bytes()
    with pytest.raises(ValueError, match='已有'):
        import_history(old, dest)
    assert target.read_bytes() == original
    store = Store(target)
    try:
        with pytest.raises(BlockingIOError): import_history(old, dest)
    finally: store.close()


@pytest.mark.parametrize('kind', ['corrupt', 'unknown', 'incomplete'])
def test_invalid_history_never_publishes(tmp_path, kind):
    old = tmp_path / 'old.sqlite3'
    if kind == 'corrupt': old.write_bytes(b'not sqlite')
    else:
        with sqlite3.connect(old) as db: db.execute('PRAGMA user_version=' + ('7' if kind == 'unknown' else '1'))
    with pytest.raises((ValueError, sqlite3.DatabaseError)): import_history(old, tmp_path / 'new')
    assert not (tmp_path / 'new/tasks.sqlite3').exists()


def test_import_empty_current_and_settings(tmp_path):
    old = tmp_path / 'old.sqlite3'; make_history(old)
    target = tmp_path / 'new'; Store(target / 'tasks.sqlite3').close()
    import_history(old, target)
    settings = Settings(target / 'settings.json')
    settings.save({'convert_output': str(tmp_path)})
    settings.save({'download_output': str(target)})
    assert Settings(settings.path).read() == {'convert_output': str(tmp_path), 'download_output': str(target)}
    with pytest.raises(ValueError): settings.save({'download_output': str(tmp_path / 'missing')})
    assert settings.read()['download_output'] == str(target)
    assert settings.path.stat().st_mode & 0o777 == 0o600


def test_settings_api_guard_and_persistence(tmp_path):
    from fastapi.testclient import TestClient
    from media_grabber.app import create_app
    from media_grabber.core import Manager
    m = Manager(tmp_path / 'output')
    m.desktop_settings = Settings(tmp_path / 'settings.json')
    origin = 'http://127.0.0.1:8765'
    with TestClient(create_app(m, origin, 'session'), base_url=origin) as c:
        assert c.post('/api/settings', json={'download_output': str(tmp_path)}).status_code == 401
        h = {'Authorization':'Bearer session','Origin':origin,'X-CSRF-Token':'session'}
        assert c.post('/api/settings', headers=h, json={'download_output':str(tmp_path)}).status_code == 200
        assert c.get('/api/config', headers=h).json()['settings']['download_output'] == str(tmp_path)
        assert c.post('/api/settings', headers=h, json={'unknown':'value'}).status_code == 400
