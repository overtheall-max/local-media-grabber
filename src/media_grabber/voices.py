"""Small persistent voice assets; legacy library is read-only."""
import json
import logging
from pathlib import Path
import shutil
import tempfile
import uuid
from .media import MediaError, safe_title

logger = logging.getLogger(__name__)


class VoiceStore:
    def __init__(self, settings):
        self.settings = settings

    def config(self):
        return self.settings.read() if self.settings else {}

    def root(self):
        c = self.config()
        base = self.settings.path.parent if self.settings else Path.home() / 'Library/Application Support/LocalMediaGrabber'
        return Path(c.get('audio_voice_store') or base / 'voices').expanduser().resolve()

    def entries(self):
        items = []
        c = self.config()
        if c.get('audio_library'):
            root = Path(c['audio_library']).resolve()
            index_path = root / '音色目录.json'
            if index_path.is_file():
                try:
                    for item in json.loads(index_path.read_text())['profiles']:
                        p = (root / item['profile']).resolve()
                        if p.is_relative_to(root):
                            items.append((item['voice_id'], p, True))
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    logger.warning('Failed to read legacy voice index %s: %s', index_path, exc)
        root = self.root()
        if root.is_dir():
            items.extend(
                ('saved:' + p.parent.name, p, False)
                for p in sorted(root.glob('*/voice.json'))
                if not p.parent.name.startswith('.')
            )
        return items

    def read(self, id_):
        for ident, path, legacy in self.entries():
            if ident != id_:
                continue
            try:
                cfg = json.loads(path.read_text())
                if cfg.get('engine') != 'mlx_audio':
                    raise ValueError(f"unsupported engine: {cfg.get('engine')!r}")
                cfg.setdefault('model_kind', 'base' if cfg.get('model_family') == 'Qwen3-TTS Base' else '')
                if cfg['model_kind'] not in ('base', 'custom_voice'):
                    raise ValueError(f"unsupported model_kind: {cfg['model_kind']!r}")
                cfg['model_path'] = str((path.parent / cfg['model_path']).resolve())
                if cfg.get('reference_audio'):
                    cfg['reference_audio'] = str((path.parent / cfg['reference_audio']).resolve())
                return cfg, path, legacy
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise MediaError('ERR_VOICE', f'音色配置不可用（{path.name}：{exc}），请重新选择或检查存放位置。') from exc
        raise MediaError('ERR_VOICE', '音色配置不可用，请重新选择或检查存放位置。')

    def list(self):
        items = []
        for id_, _, _ in self.entries():
            try:
                c, path, legacy = self.read(id_)
                items.append({
                    'id': id_,
                    'name': c.get('display_name', id_),
                    'kind': c['model_kind'],
                    'model_path': c['model_path'],
                    'path': str(path),
                    'reference_audio': c.get('reference_audio', ''),
                    'reference_text': c.get('reference_text', ''),
                    'speaker': c.get('speaker', ''),
                    'instruct': c.get('instruct', ''),
                    'legacy': legacy,
                })
            except MediaError as exc:
                logger.warning('Skipping invalid voice %s: %s', id_, exc.message)
        return items

    def save(self, name, cfg, reference=None):
        name = name.strip()
        if not name or len(name) > 100:
            raise MediaError('ERR_VOICE', '音色名称需要 1–100 字。')
        root = self.root()
        root.mkdir(parents=True, exist_ok=True)
        ident = safe_title(name) + '-' + uuid.uuid4().hex[:10]
        cfg = dict(cfg, display_name=name, engine='mlx_audio', schema_version=1)
        with tempfile.TemporaryDirectory(prefix='.saving-', dir=root) as tmp:
            stage = Path(tmp) / 'voice'
            stage.mkdir()
            if reference:
                shutil.copyfile(reference, stage / 'reference.wav')
                cfg['reference_audio'] = 'reference.wav'
            (stage / 'voice.json').write_text(json.dumps(cfg, ensure_ascii=False, indent=2))
            stage.rename(root / ident)
        return next(v for v in self.list() if v['id'] == 'saved:' + ident)
