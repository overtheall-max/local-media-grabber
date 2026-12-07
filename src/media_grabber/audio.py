"""One ephemeral audio workspace; external models are read-only and loaded on demand."""
from __future__ import annotations
import copy
import json
import logging
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import threading
import uuid
from .media import MediaError, probe, publish, run_tool, DEMUXERS
from .voices import VoiceStore


def split_text(text, limit=250):
    if not isinstance(text, str) or not text.strip() or len(text) > 50000:
        raise MediaError('ERR_TEXT', '请输入 1–50000 字的朗读文本')
    # Keep every character, including punctuation and spaces. No model rewrites.
    chunks = []
    while text:
        if len(text) <= limit:
            chunks.append(text); break
        candidates = list(re.finditer(r'[。！？!?；;\n]|\.(?=\s|$)', text[:limit]))
        if not candidates:
            candidates = list(re.finditer(r'[，,、](?=\s|[^0-9])|\s', text[:limit]))
        cut = candidates[-1].end() if candidates else limit
        chunks.append(text[:cut]); text = text[cut:]
    return chunks


class AudioWorkspace:
    def __init__(self, settings, output):
        self.settings, self.default_output = settings, Path(output)
        self.temp = tempfile.TemporaryDirectory(prefix='media-grabber-audio-')
        self.root = Path(self.temp.name)
        self.lock = threading.RLock()
        self.process = None
        self.thread = None
        self.cancelled = threading.Event()
        self.closed = False
        self.recipe = None
        self.preview_recipe = None
        self.reference = None
        self.voices_store = VoiceStore(settings)
        self.state = {'busy': False, 'status': '待输入', 'segments': [], 'preview': None,
                      'voice': None, 'model': None, 'error': None, 'export': None, 'metrics': {}}

    def config(self):
        return self.settings.read() if self.settings else {}

    def voices(self):
        config = self.config()
        return {'voices': self.voices_store.list(), 'settings': config, 'output': str(self.default_output),
                'store': str(self.voices_store.root()), 'error': None if config.get('audio_python') else '请选择已安装 MLX Audio 的配音 Python。'}

    def import_reference(self, path, start=0, end=None):
        with self.lock:
            self.idle()
            source = Path(path).expanduser().resolve()
            info = probe(source, {'audio'})
            end = min(info['duration'], end if end is not None else start+30)
            if start < 0 or not 1 <= end-start <= 30.01:
                raise MediaError('ERR_REFERENCE', '请选择 1–30 秒的有效参考片段。')
            dest = self.root/('reference-'+uuid.uuid4().hex+'.wav')
            try:
                run_tool(['ffmpeg','-nostdin','-v','error','-n','-protocol_whitelist','file','-format_whitelist',DEMUXERS,
                    '-ss',str(start),'-i',str(source),'-t',str(end-start),'-map','0:a:0','-vn',
                    '-ar','24000','-ac','1','-c:a','pcm_s16le',str(dest)], 'ERR_REFERENCE')
                result = probe(dest, {'audio'})
            except Exception:
                dest.unlink(missing_ok=True);raise
            # Old snapshots may still be needed by the full draft or its preview.
            self.reference = {'path': str(dest), 'source': str(source), 'duration': result['duration']}
            return self.reference

    def save_voice(self, preview_id, name, clone_model=None, reference_text=''):
        with self.lock:
            self.idle()
            preview = self.state['preview']
            if not preview or preview['id'] != preview_id or preview['status'] != '完成' or not self.preview_recipe:
                raise MediaError('ERR_VOICE', '请先完成并试听当前样本，再保存音色。')
            cfg = copy.deepcopy(self.preview_recipe)
            reference = None
            if cfg['model_kind'] == 'voice_design':
                info = self.model_info(clone_model or '')
                if not info['available'] or 'clone' not in info['capabilities']:
                    raise MediaError('ERR_VOICE', '请选择可用的 Base 克隆模型来复用设计出的声音。')
                if not reference_text.strip(): raise MediaError('ERR_VOICE', '请核对并填写样本实际说出的原文。')
                if not 1 <= preview['duration'] <= 30:
                    raise MediaError('ERR_VOICE', '请用 1–30 秒的简短试音保存音色。')
                reference = self.path(preview)
                cfg.update(model_kind='base', model_path=info['path'], reference_text=reference_text.strip(),
                           design_model=cfg['model_path'], design_description=cfg.get('instruct',''))
                cfg.pop('instruct',None);cfg.pop('speaker',None)
            elif cfg['model_kind'] == 'base': reference = Path(cfg['reference_audio'])
            return self.voices_store.save(name, cfg, reference)

    def models(self):
        settings = self.config()
        if settings.get('model_registry'):
            from .model_registry import scan
            return {'models': scan(settings['model_registry'], self.probe_model), 'root': settings['model_registry'], 'selected': settings.get('audio_model', '')}
        paths = set()
        root = Path(settings['audio_models']).expanduser().resolve() if settings.get('audio_models') else None
        if root is None:
            try:
                library = Path(settings.get('audio_library', ''))
                registry = json.loads((library / '音色目录.json').read_text())
                for item in registry['profiles']:
                    profile = (library / item['profile']).resolve()
                    if not profile.is_relative_to(library.resolve()): continue
                    cfg = json.loads(profile.read_text())
                    path = (profile.parent / cfg['model_path']).resolve()
                    paths.add(path)
                    if root is None: root = path.parent
            except (OSError, ValueError, KeyError, TypeError) as exc:
                logging.getLogger(__name__).warning('Failed to scan legacy audio_library %s: %s', settings.get('audio_library'), exc)
        if root and root.is_dir():
            paths.update(p.resolve() for p in root.iterdir() if p.is_dir() and not p.name.startswith('.'))
        if settings.get('audio_model'): paths.add(Path(settings['audio_model']).resolve())
        if settings.get('asr_models'):
            asr_root = Path(settings['asr_models']).expanduser()
            if asr_root.is_dir(): paths.update(p.resolve() for p in asr_root.iterdir() if p.is_dir())
        items = [self.model_info(p) for p in sorted(paths)]
        # Processor-only directories are dependencies, not selectable models.
        items = [m for m in items if m['kind'] != 'processor']
        return {'models': items, 'root': str(root) if root else '', 'selected': settings.get('audio_model', '')}

    def model_info(self, path):
        if self.config().get('model_registry'):
            resolved = str(Path(path).expanduser().resolve())
            matches = [info for info in self.models()['models'] if info['path'] == resolved]
            for info in matches:
                if info['available'] or info['recognition_available'] or info.get('dependency_available'):
                    return info
            if matches: return matches[0]
            return {'path': resolved, 'available': False, 'recognition_available': False,
                    'capabilities': [], 'reason': '模型未登记，请在模型管理中添加说明并刷新'}
        return self.probe_model(path)

    def recognition_resources(self):
        if not self.config().get('model_registry'): return {}
        helpers = {m['engine']: m for m in self.models()['models'] if m.get('dependency_available')}
        if 'silero_vad' not in helpers:
            raise MediaError('ERR_AUDIO_MODEL', '请在模型管理中启用可用的语音活动检测模型（silero_vad）。')
        return {'vad_model': str(Path(helpers['silero_vad']['path'])/'silero_vad.onnx'),
                'punctuation_model': str(Path(helpers['ct_transformer']['path'])/'model.int8.onnx') if 'ct_transformer' in helpers else ''}

    @staticmethod
    def probe_model(path):
        path = Path(path).expanduser().resolve()
        cfg = {}
        cfg_path = path / 'config.json'
        if cfg_path.is_file():
            try:
                raw_cfg = json.loads(cfg_path.read_text())
                if isinstance(raw_cfg, dict):
                    cfg = raw_cfg
            except (OSError, ValueError) as exc:
                logging.getLogger(__name__).warning('Invalid model config %s: %s', cfg_path, exc)
        kind = cfg.get('tts_model_type') if cfg.get('model_type') == 'qwen3_tts' else cfg.get('model_type', 'unknown')
        if not isinstance(kind, str): kind = 'unknown'
        zip_files = ('encoder.int8.onnx', 'decoder.onnx', 'joiner.int8.onnx', 'tokens.txt')
        if all((path / name).is_file() for name in zip_files): kind = 'zipformer'
        if kind in ('qwen3_asr', 'zipformer'):
            from .recognition import model_info
            return model_info(path, cfg, kind)
        if kind == 'unknown' and (path / 'preprocessor_config.json').is_file(): kind = 'processor'
        if kind == 'unknown' and (path / 'config.yaml').is_file() and (path / 'gpt.pth').is_file(): kind = 'index'
        labels = {'index': 'Index · 本地配音', 'base': 'Qwen Base · 参考音色', 'custom_voice': 'Qwen CustomVoice · 内置音色',
                  'voice_design': 'Qwen VoiceDesign · 描述造声', 'whisper': 'Whisper · 语音识别'}
        capabilities = {'base':['clone','saved_voice'], 'custom_voice':['builtin_voice','style','saved_voice'], 'voice_design':['design'], 'whisper':['dictation']}.get(kind, [])
        supported = kind in ('base', 'custom_voice', 'voice_design')
        weights = path.is_dir() and any(path.glob('*.safetensors'))
        reason = '' if supported and weights else ('缺少本地模型权重' if supported else '当前未接入该配音引擎')
        if kind == 'whisper': reason = '用于语音识别，不能生成配音'
        if not path.is_dir(): reason = '模型目录不存在，请重新定位'
        from .recognition import whisper_capabilities
        return {'path': str(path), 'name': labels.get(kind, path.name) + (' · ' + str(cfg['tts_model_size']).replace('1b7','1.7B').replace('0b6','0.6B') if cfg.get('tts_model_size') else ''),
                'kind': kind, 'capabilities': capabilities, 'available': supported and weights, 'recognition_available': kind == 'whisper' and weights, 'reason': reason,
                'supports_vocabulary': kind=='whisper' and weights,
                'recognition_engine': 'whisper', 'chunk_seconds': 4,
                'whisper_vocab': cfg.get('n_vocab',0) if kind=='whisper' else 0,
                'dictation_note': ('Whisper turbo：多语种原文转写，不支持翻译。' if cfg.get('n_text_layer')==4 and cfg.get('n_audio_layer')==32 else 'Whisper：原语种转写；多语种完整版另可翻译为英语，英语专用版仅转写英语。') if kind=='whisper' else '',
                'speakers': list((cfg.get('talker_config') or {}).get('spk_id', {})),
                **(whisper_capabilities(cfg) if kind=='whisper' else {})}

    def prepare(self, voice_id, model_path=None, speaker='', instruct='', reference_text=''):
        if not model_path:
            python, cfg = self.voice(voice_id)
            model_path = cfg['model_path']
        info = self.model_info(model_path)
        if not info['available']: raise MediaError('ERR_AUDIO_MODEL', info['reason'])
        python = self.config().get('audio_python', '')
        if not python or not Path(python).is_file() or not os.access(python, os.X_OK):
            raise MediaError('ERR_AUDIO_CONFIG', '请先配置可用的配音 Python。')
        if info['kind'] == 'base':
            if voice_id == '__reference__':
                if not self.reference or not reference_text.strip(): raise MediaError('ERR_REFERENCE', '请选择参考片段，并填写片段实际说出的原文。')
                cfg = {'reference_audio':self.reference['path'], 'reference_text':reference_text.strip(), 'language':'Chinese', 'parameters':{'temperature':.7,'max_tokens':1600,'seed':42}}
            else: python, cfg = self.voice(voice_id, info['path'])
        else:
            cfg = {'language': 'Chinese', 'parameters': {'temperature': .7, 'max_tokens': 1600, 'seed': 42}}
        if info['kind'] == 'custom_voice' and voice_id.startswith('saved:'):
            saved, _, _ = self.voices_store.read(voice_id)
            if saved['model_kind'] != 'custom_voice' or saved['model_path'] != info['path']:
                raise MediaError('ERR_VOICE', '所选音色预设与模型不匹配。')
            speaker, instruct = saved['speaker'], saved.get('instruct','')
        if info['kind'] == 'custom_voice' and speaker not in info['speakers']:
            raise MediaError('ERR_AUDIO_MODEL', '请选择此模型提供的内置音色。')
        if info['kind'] == 'voice_design' and not instruct.strip():
            raise MediaError('ERR_AUDIO_MODEL', '请描述希望生成的声音。')
        cfg.update(model_path=info['path'], model_kind=info['kind'], speaker=speaker, instruct=instruct.strip())
        return python, cfg, info

    def voice(self, voice_id, model_path=None):
        config = self.config()
        python = Path(config.get('audio_python', ''))
        if not config.get('audio_python') or not python.is_file() or not os.access(python, os.X_OK):
            raise MediaError('ERR_AUDIO_CONFIG', '配音 Python 不存在或不可执行，请更新资源设置。')
        cfg, _, _ = self.voices_store.read(voice_id)
        if cfg['model_kind'] != 'base': raise MediaError('ERR_VOICE', '此音色不是声音克隆参考。')
        if model_path: cfg['model_path'] = str(Path(model_path).resolve())
        if not Path(cfg['model_path']).is_dir() or not Path(cfg.get('reference_audio','')).is_file() or not cfg.get('reference_text','').strip():
            raise MediaError('ERR_AUDIO_CONFIG', '音色引用的模型或参考音频不可用。')
        return str(python), cfg

    def snapshot(self):
        with self.lock:
            return copy.deepcopy(self.state)

    def idle(self):
        if self.closed or self.state['busy']:
            raise MediaError('ERR_BUSY', '音频任务正在处理，请等待或取消。')

    def segment(self, text):
        return {'id': uuid.uuid4().hex, 'text': text, 'status': '待生成', 'duration': None, 'revision': 0}

    def start(self, text, voice_id, preview=False, model_path=None, speaker='', instruct='', reference_text=''):
        with self.lock:
            self.idle()
            python, cfg, info = self.prepare(voice_id, model_path, speaker, instruct, reference_text)
            parts = split_text(text)
            if self.settings: self.settings.save({'audio_model': info['path']})
            if preview:
                # A short sentence, never silently modify the full draft.
                match = re.search(r'[。！？!?\n]', parts[0][:100])
                sample = parts[0][:match.end() if match else min(100, len(parts[0]))]
                old = self.state['preview']
                if old: self.path(old).unlink(missing_ok=True)
                self.preview_recipe = copy.deepcopy(cfg)
                self.state['preview'] = dict(self.segment(sample), model=info['name'], kind=info['kind'])
                targets = [self.state['preview']]
            else:
                for seg in self.state['segments']: self.path(seg).unlink(missing_ok=True)
                self.state['segments'] = [self.segment(t) for t in parts if t.strip()]
                self.state['voice'] = voice_id
                self.state['model'] = info
                self.recipe = (python, copy.deepcopy(cfg))
                self.state['export'] = None
                targets = self.state['segments']
            return self.launch(lambda: self.generate(python, cfg, targets), '正在加载模型')

    def edit(self, id_, text):
        with self.lock:
            self.idle()
            if not isinstance(text, str) or not text.strip() or len(text) > 250:
                raise MediaError('ERR_TEXT', '单段文本需要 1–250 字；更长内容请在全文输入区重新生成。')
            seg = next((s for s in self.state['segments'] if s['id'] == id_), None)
            if seg is None: raise KeyError(id_)
            if text != seg['text']:
                self.path(seg).unlink(missing_ok=True)
                seg.update(text=text, status='待生成', duration=None, revision=seg['revision'] + 1)
                self.state['export'] = None
            return self.snapshot()

    def redo(self, id_=None):
        with self.lock:
            self.idle()
            if not self.recipe: raise MediaError('ERR_AUDIO_MODEL', '请先生成全文。')
            python, cfg = self.recipe
            if not self.model_info(cfg['model_path'])['available']:
                raise MediaError('ERR_AUDIO_MODEL', '本次配音使用的模型已不可用，请重新生成全文。')
            targets = [s for s in self.state['segments'] if s['id'] == id_] if id_ else [s for s in self.state['segments'] if s['status'] != '完成']
            if not targets: raise MediaError('ERR_TEXT', '没有需要生成的段落。')
            for seg in targets:
                self.path(seg).unlink(missing_ok=True)
                seg.update(status='待生成', duration=None, revision=seg['revision'] + 1)
            self.state['export'] = None
            return self.launch(lambda: self.generate(python, cfg, targets), '正在加载模型')

    def path(self, segment):
        return self.root / (segment['id'] + '.wav')

    def media(self, id_):
        with self.lock:
            all_segments = self.state['segments'] + ([self.state['preview']] if self.state['preview'] else [])
            seg = next((s for s in all_segments if s['id'] == id_ and s['status'] == '完成'), None)
            if not seg: raise KeyError(id_)
            return self.path(seg)

    def launch(self, action, status, reset_metrics=True):
        self.state.update(busy=True, status=status, error=None)
        if reset_metrics: self.state['metrics'] = {}
        self.cancelled.clear()
        def run():
            try:
                action()
                with self.lock: self.state['status'] = '已完成'
            except Exception as exc:
                with self.lock:
                    self.state['status'] = '已取消' if self.cancelled.is_set() else '处理失败'
                    self.state['error'] = (
                        None
                        if self.cancelled.is_set()
                        else (exc.message if isinstance(exc, MediaError) else f'音频处理失败（{type(exc).__name__}: {exc}）')
                    )
                    for s in self.state['segments'] + ([self.state['preview']] if self.state['preview'] else []):
                        if s['status'] == '生成中': s['status'] = '待生成' if self.cancelled.is_set() else '失败'
            finally:
                process = self.process
                if process and process.poll() is None:
                    try: os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError: pass
                    process.wait()
                if process:
                    for stream in (process.stdin, process.stdout, process.stderr):
                        if stream:
                            try: stream.close()
                            except OSError: pass
                for path in self.root.glob('*.partial.wav'):
                    try: path.unlink(missing_ok=True)
                    except OSError: pass
                with self.lock:
                    self.state['busy'] = False
                    self.process = None
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        return self.snapshot()

    def spawn(self, args, **kwargs):
        with self.lock:
            if self.cancelled.is_set(): raise MediaError('ERR_CANCELLED', '已取消')
            self.process = subprocess.Popen(args, start_new_session=True, **kwargs)
            return self.process

    def generate(self, python, cfg, targets):
        env = {k: v for k, v in os.environ.items() if k not in ('PYTHONHOME', 'PYTHONPATH')}
        env.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1')
        process = self.spawn([python, '-I', '-u', str(Path(__file__).with_name('audio_worker.py'))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        request = {'voice': cfg, 'segments': [dict(s, path=str(self.path(s))) for s in targets]}
        process.stdin.write(json.dumps(request, ensure_ascii=False)); process.stdin.close()
        error = None
        for line in process.stdout:
            if not line.startswith('AUDIO_EVENT='): continue
            event = json.loads(line.removeprefix('AUDIO_EVENT='))
            with self.lock:
                if self.cancelled.is_set(): continue
                kind = event['type']
                if kind == 'loaded':
                    self.state['metrics']['load_seconds'] = event['load_seconds']
                elif kind in ('start', 'done'):
                    seg = next(s for s in targets if s['id'] == event['id'])
                    if kind == 'start':
                        seg['status'] = '生成中'; self.state['status'] = f'正在生成 {targets.index(seg) + 1} / {len(targets)} 段'
                    else:
                        probe(self.path(seg), {'audio'}, event['duration'])
                        seg.update(status='完成', duration=event['duration'], seconds=event['seconds'])
                elif kind == 'metrics': self.state['metrics'].update({k: v for k, v in event.items() if k != 'type'})
                elif kind == 'error': error = event['message']
        code = process.wait()
        if code or self.cancelled.is_set() or any(s['status'] != '完成' for s in targets):
            raise MediaError('ERR_AUDIO', error or '模型没有完成全部段落；已完成段落保留，可以继续生成。')

    def export(self, title, format_, output=None):
        with self.lock:
            self.idle()
            segments = self.state['segments']
            if not segments or any(s['status'] != '完成' for s in segments):
                raise MediaError('ERR_AUDIO', '请先完成所有段落，再导出。')
            if format_ not in ('wav', 'mp3', 'm4a'): raise MediaError('ERR_AUDIO', '不支持的音频格式')
            root = Path(output or self.config().get('audio_output') or self.default_output).expanduser().resolve()
            if not root.is_dir(): raise MediaError('ERR_AUDIO', '导出目录不存在，请重新选择。')
            def render():
                listing = self.root / 'concat.txt'
                listing.write_text('\n'.join("file '" + self.path(s).name + "'" for s in segments))
                with tempfile.TemporaryDirectory(prefix='.audio-export-', dir=root) as tmp:
                    target = Path(tmp) / ('output.' + format_)
                    codec = {'wav': ['-c:a', 'pcm_s16le'], 'mp3': ['-c:a', 'libmp3lame', '-b:a', '192k'], 'm4a': ['-c:a', 'aac', '-b:a', '192k']}[format_]
                    process = self.spawn(['ffmpeg', '-nostdin', '-v', 'error', '-n', '-f', 'concat', '-safe', '1',
                        '-i', str(listing), '-map', '0:a:0', '-map_metadata', '-1', *codec, str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                    _, err = process.communicate()
                    if process.returncode or self.cancelled.is_set(): raise MediaError('ERR_AUDIO', '导出未完成，已有文件未改变。')
                    info = probe(target, {'audio'}, sum(s['duration'] for s in segments))
                    with self.lock:
                        if self.cancelled.is_set(): raise MediaError('ERR_CANCELLED', '已取消')
                        dest = publish(target, root, title)
                        self.state['export'] = dict(info, path=str(dest), filename=dest.name)
            return self.launch(render, '正在导出', reset_metrics=False)

    def cancel(self):
        with self.lock:
            if not self.state['busy']: return self.snapshot()
            self.cancelled.set()
            self.state['status'] = '正在停止'
            process = self.process
            if process and process.poll() is None:
                try: os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError: pass
            return self.snapshot()

    def reset(self):
        with self.lock:
            self.idle()
            for p in self.root.iterdir():
                if p.is_file(): p.unlink()
            self.recipe = None
            self.preview_recipe = None
            self.reference = None
            self.state.update(segments=[], preview=None, voice=None, model=None, status='待输入', error=None, export=None, metrics={})
            return self.snapshot()

    def close(self):
        with self.lock:
            self.closed = True
            self.cancel()
        if self.thread: self.thread.join(timeout=10)
        if not self.thread or not self.thread.is_alive(): self.temp.cleanup()
