"""Private task history; no extractor dictionaries or signed media URLs."""
import json
import fcntl
import os
from pathlib import Path
import sqlite3
import threading
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit


def locator(url):
    p = urlsplit(url)
    if p.hostname in ('youtube.com', 'www.youtube.com', 'youtu.be'):
        q = parse_qs(p.query)
        if p.hostname == 'youtu.be':
            q['v'] = [p.path.strip('/')]
        allowed = {k: q[k][0] for k in ('v', 'list') if q.get(k)}
        if allowed:
            return 'https://www.youtube.com/' + ('watch' if 'v' in allowed else 'playlist') + '?' + urlencode(allowed)
    if p.query or p.fragment or p.username or p.password:
        return None
    return urlunsplit((p.scheme, p.netloc, p.path, '', ''))


class Store:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if path.is_symlink():
            raise ValueError('数据库不能为符号链接')
        self.owner = open(str(path) + '.lock', 'a')
        os.chmod(str(path) + '.lock', 0o600)
        try:
            fcntl.flock(self.owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.owner.close()
            raise ValueError('此历史数据库已由另一个应用实例使用') from exc
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=5)
        os.chmod(path, 0o600)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA busy_timeout=5000')
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, 1):
            self.db.close()
            self.owner.close()
            raise ValueError('未知数据库版本，未修改')
        with self.db:
            self.db.executescript('''
                CREATE TABLE IF NOT EXISTS downloads(id TEXT PRIMARY KEY, snapshot TEXT NOT NULL, source TEXT);
                CREATE TABLE IF NOT EXISTS attempts(task_id TEXT NOT NULL REFERENCES downloads(id),
                    attempt INTEGER NOT NULL, state TEXT NOT NULL, error TEXT, PRIMARY KEY(task_id,attempt));
                CREATE TABLE IF NOT EXISTS playlists(id TEXT PRIMARY KEY, snapshot TEXT NOT NULL, source TEXT);
                CREATE TABLE IF NOT EXISTS playlist_items(id TEXT PRIMARY KEY, parent_id TEXT NOT NULL REFERENCES playlists(id),
                    position INTEGER NOT NULL, snapshot TEXT NOT NULL, source TEXT, UNIQUE(parent_id,position));
                CREATE TABLE IF NOT EXISTS batches(key TEXT PRIMARY KEY, parent_id TEXT NOT NULL, task_ids TEXT NOT NULL);
                PRAGMA user_version=1;
            ''')

    def prune_finished(self, terminal_states, keep_ids=()):
        """Discard ended records while retaining unfinished tasks and list input."""
        with self.lock, self.db:
            rows = [(id_, json.loads(raw)) for id_, raw in self.db.execute('SELECT id,snapshot FROM downloads')]
            discard = [id_ for id_, value in rows if id_ not in keep_ids and (value.get('status') in terminal_states or value.get('hidden'))]
            self.clear(discard)
            removed = set(discard)
            parents = {value.get('parent_id') for id_, value in rows if id_ not in removed}
            submitted = {value.get('parent_id') for _, value in rows}
            # Batch records also identify downloads already cleared by the user.
            submitted.update(parent for parent, ids in self.db.execute('SELECT parent_id,task_ids FROM batches')
                             if json.loads(ids))
            for id_, raw in self.db.execute('SELECT id,snapshot FROM playlists').fetchall():
                status = json.loads(raw).get('status')
                # No submitted child is not evidence that this list is finished.
                if id_ in submitted and id_ not in parents and status not in ('RESOLVING', 'INTERRUPTED'):
                    self.db.execute('DELETE FROM batches WHERE parent_id=?', (id_,))
                    self.db.execute('DELETE FROM playlist_items WHERE parent_id=?', (id_,))
                    self.db.execute('DELETE FROM playlists WHERE id=?', (id_,))

    def save(self, task):
        value = task.snapshot()
        value['commit'] = task.commit
        value['formats'] = [f for f in task.formats if f['format_id'] in task.selection]  # curated selected metadata only
        with self.lock, self.db:
            self.db.execute('INSERT INTO downloads VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET snapshot=excluded.snapshot,source=excluded.source',
                            (task.id, json.dumps(value, ensure_ascii=False), None if task.sniffed else locator(task.source_url)))
            self.db.execute('DELETE FROM attempts WHERE task_id=? AND attempt<>?', (task.id, task.attempt))
            self.db.execute('INSERT OR REPLACE INTO attempts VALUES(?,?,?,?)',
                            (task.id, task.attempt, task.status, json.dumps(task.error)))

    def tasks(self):
        with self.lock:
            return [(json.loads(s), u or '') for s, u in self.db.execute('SELECT snapshot,source FROM downloads ORDER BY rowid') if not json.loads(s).get('hidden')]

    def clear(self, ids):
        with self.lock, self.db:
            for id_ in ids:
                self.db.execute('DELETE FROM attempts WHERE task_id=?', (id_,))
                self.db.execute('DELETE FROM downloads WHERE id=?', (id_,))

    def save_list(self, value, source):
        clean = {k: v for k, v in value.items() if k != 'entries'}
        with self.lock, self.db:
            self.db.execute('INSERT INTO playlists VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET snapshot=excluded.snapshot,source=excluded.source', (value['id'], json.dumps(clean), locator(source)))
            for item in value['entries']:
                public = {k: v for k, v in item.items() if k != 'source_url'}
                self.db.execute('INSERT OR REPLACE INTO playlist_items VALUES(?,?,?,?,?)',
                                (item['id'], value['id'], item['index'], json.dumps(public), locator(item['source_url'])))

    def lists(self):
        with self.lock:
            result = []
            for id_, snapshot, source in self.db.execute('SELECT id,snapshot,source FROM playlists'):
                value = json.loads(snapshot)
                value['entries'] = [dict(json.loads(s), source_url=u or '') for s, u in self.db.execute(
                    'SELECT snapshot,source FROM playlist_items WHERE parent_id=? ORDER BY position', (id_,))]
                result.append((value, source or ''))
            return result

    def batch(self, key):
        with self.lock:
            row = self.db.execute('SELECT parent_id,task_ids FROM batches WHERE key=?', (key,)).fetchone()
            return (row[0], json.loads(row[1])) if row else None

    def save_batch(self, key, parent, ids):
        with self.lock, self.db:
            self.db.execute('INSERT INTO batches VALUES(?,?,?)', (key, parent, json.dumps(ids)))

    def close(self):
        with self.lock:
            self.db.close()
            self.owner.close()
