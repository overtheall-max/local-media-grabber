"""Writable desktop state, independent of the application/project location."""
from __future__ import annotations
import argparse
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import shutil
import sys
import tempfile


def data_directory():
    return Path.home() / 'Library/Application Support/LocalMediaGrabber'


class Settings:
    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        try:
            value = json.loads(self.path.read_text())
            return {k: v for k, v in value.items() if k in ('download_output', 'convert_output') and isinstance(v, str)}
        except (OSError, ValueError, AttributeError):
            return {}

    def save(self, value):
        clean = self.read()
        for key, path in value.items():
            if key not in ('download_output', 'convert_output') or not isinstance(path, str):
                raise ValueError('无效设置')
            resolved = Path(path).expanduser().resolve()
            if not resolved.is_dir():
                raise ValueError('保存目录不存在')
            clean[key] = str(resolved)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, name = tempfile.mkstemp(dir=self.path.parent, prefix='.settings-')
        try:
            with os.fdopen(fd, 'w') as f:
                json.dump(clean, f, ensure_ascii=False)
                f.flush(); os.fsync(f.fileno())
            os.replace(name, self.path)
        finally:
            Path(name).unlink(missing_ok=True)
        return clean


def import_history(source, directory):
    """Read-only SQLite snapshot; never replace nonempty history or edit source."""
    source, directory = Path(source).resolve(strict=True), Path(directory)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = directory / 'tasks.sqlite3'
    if source == target.resolve():
        raise ValueError('该文件已经是当前历史')
    owner = open(str(target) + '.lock', 'a'); os.chmod(str(target) + '.lock', 0o600)
    temp = None
    try:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with sqlite3.connect(source.as_uri() + '?mode=ro', uri=True) as src:
            if src.execute('PRAGMA user_version').fetchone()[0] != 1:
                raise ValueError('不支持此历史版本，原文件未修改')
            required = {'downloads', 'attempts', 'playlists', 'playlist_items', 'batches'}
            if not required.issubset({r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}):
                raise ValueError('不是有效的视频下载历史')
            if target.exists():
                with sqlite3.connect(target.as_uri() + '?mode=ro', uri=True) as existing:
                    if existing.execute('PRAGMA user_version').fetchone()[0] != 1:
                        raise ValueError('当前历史版本未知，不覆盖')
                    if any(existing.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in required):
                        raise ValueError('当前已有任务历史，为保护数据未覆盖')
            fd, name = tempfile.mkstemp(dir=directory, prefix='.history-', suffix='.sqlite3'); os.close(fd); temp = Path(name)
            with sqlite3.connect(temp) as dst:
                src.backup(dst)
                if dst.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or dst.execute('PRAGMA foreign_key_check').fetchall():
                    raise ValueError('旧历史校验失败，未导入')
            # Immutable source backup also makes migration recovery independent of the project.
            backup = directory / 'imported-history-backup.sqlite3'
            if backup.exists():
                raise ValueError('已存在导入备份，未重复覆盖')
            with backup.open("xb") as copy, temp.open("rb") as original:
                os.chmod(backup, 0o600)
                shutil.copyfileobj(original, copy)
            try:
                os.replace(temp, target)
            except Exception:
                backup.unlink(); raise
        return '历史导入成功；旧文件和已下载媒体均保持原位置。'
    finally:
        if temp is not None: temp.unlink(missing_ok=True)
        owner.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--import-history', type=Path)
    parser.add_argument('--data-dir', type=Path, default=data_directory())
    args = parser.parse_args()
    if args.import_history:
        try:
            print(import_history(args.import_history, args.data_dir))
        except (OSError, sqlite3.Error, ValueError) as exc:
            print('历史导入失败：' + (str(exc) if isinstance(exc, ValueError) else '文件不可用、被占用或损坏。'))
            raise SystemExit(1)
        return
    directory = args.data_dir
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(directory, 0o700)
    output = Path.home() / 'Downloads/视频下载'
    output.mkdir(parents=True, exist_ok=True)
    sys.argv = [sys.argv[0], '--desktop', '--port', '0', '--database', str(directory / 'tasks.sqlite3'),
                '--output', str(output), '--settings', str(directory / 'settings.json')]
    from .app import main as start
    start()


if __name__ == '__main__':
    main()
