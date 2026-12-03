"""Human-editable model inventory. Declarations grant no executable code or new engines."""
from pathlib import Path
import re

MANIFEST = '00-模型说明.txt'
FUNCTIONS = {
    '配音': {'clone', 'saved_voice', 'builtin_voice', 'style', 'design'},
    '创建音频': {'clone', 'saved_voice', 'builtin_voice', 'style'},
    '创建音色': {'clone', 'saved_voice', 'builtin_voice', 'style', 'design'},
    '声音模拟': {'clone', 'saved_voice'}, '造声': {'design'}, '听写': {'dictation'},
    '语音活动检测': set(), '标点恢复': set(), '处理器': set(),
}
ENGINES = {'qwen3_tts/base': 'base', 'qwen3_tts/custom_voice': 'custom_voice',
           'qwen3_tts/voice_design': 'voice_design', 'qwen3_asr': 'qwen3_asr',
           'zipformer': 'zipformer', 'whisper': 'whisper'}
HELPERS = {'silero_vad': ('语音活动检测', 'silero_vad.onnx'),
           'ct_transformer': ('标点恢复', 'model.int8.onnx'),
           'processor': ('处理器', 'preprocessor_config.json')}

def scan(root, probe):
    root = Path(root).expanduser()
    if not root.is_dir(): return []
    items = []
    seen = set()
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or entry.name.startswith(('.', '_')): continue
        manifest = entry / MANIFEST
        info = dict(path=str(entry.resolve()), name=entry.name, kind='unknown', capabilities=[],
                    available=False, recognition_available=False, supports_vocabulary=False,
                    entry_path=str(entry), manifest_path=str(manifest), functions=[], enabled=False,
                    engine='', reason='缺少 '+MANIFEST, dependency_available=False)
        try:
            if manifest.stat().st_size > 65536: raise ValueError('说明文件过大，请保持在64KB以内')
            values = {}
            for line in manifest.read_text(encoding='utf-8-sig').splitlines():
                line = line.strip()
                if not line or line.startswith('#'): continue
                if '=' not in line: raise ValueError('说明文件请使用“名称 = 内容”的格式')
                key, value = (v.strip() for v in line.split('=', 1))
                if key in values: raise ValueError('重复字段：'+key)
                values[key] = value
            engine = values.get('引擎', '')
            funcs = [s.strip() for s in re.split(r'[,，、;；]+', values.get('功能', '')) if s.strip()]
            path = (entry / values.get('模型文件', '.')).expanduser().resolve()
            info.update(path=str(path), name=values.get('名称') or entry.name, functions=funcs,
                        engine=engine, enabled=values.get('状态', '启用') == '启用',
                        description=values.get('说明', ''), recognition_default=values.get('默认听写') == '是')
            if any(f not in FUNCTIONS for f in funcs): raise ValueError('未知功能，请参照模型目录中的添加说明')
            if not funcs: raise ValueError('未填写功能')
            if not path.is_dir(): raise ValueError('模型文件目录不存在')
            if not info['enabled']: raise ValueError('已停用')
            if str(path) in seen: raise ValueError('同一模型文件已在其他目录登记，请只保留一个入口')
            if engine in HELPERS:
                function, filename = HELPERS[engine]
                if funcs != [function]: raise ValueError('此辅助引擎只支持：'+function)
                if not (path / filename).is_file(): raise ValueError('缺少 '+filename)
                info.update(kind=engine, dependency_available=True, reason='后台辅助，不作为功能模型选择')
            elif engine in ENGINES:
                actual = probe(path)
                if actual['kind'] != ENGINES[engine]: raise ValueError('说明中的引擎与模型配置/文件不匹配')
                allowed = set().union(*(FUNCTIONS[f] for f in funcs))
                caps = [c for c in actual['capabilities'] if c in allowed]
                available = actual['available'] and bool(set(caps) & {'clone','builtin_voice','design'})
                recognition = actual['recognition_available'] and 'dictation' in caps
                info = {**actual, **info, 'kind': actual['kind'], 'capabilities': caps,
                        'available': available, 'recognition_available': recognition,
                        'supports_vocabulary': recognition and actual.get('supports_vocabulary', False)}
                declared_modes = set(funcs) & {'创建音频', '创建音色'}
                modes = []
                if available:
                    if set(caps) & {'clone', 'builtin_voice'} and (not declared_modes or '创建音频' in declared_modes): modes.append('apply')
                    if set(caps) & {'clone', 'builtin_voice', 'design'} and (not declared_modes or '创建音色' in declared_modes): modes.append('create')
                info['audio_modes'] = modes
                info['reason'] = '' if available or recognition else (actual['reason'] or '声明的功能与实际能力不匹配')
            else: info['reason'] = '尚未接入此引擎：'+(engine or '未填写')
            # A disabled or invalid alias must not hide a later usable registration.
            if info['available'] or info['recognition_available'] or info['dependency_available']:
                seen.add(str(path))
        except (OSError, ValueError) as exc:
            info['reason'] = str(exc) if isinstance(exc, ValueError) else '说明文件缺失或不可读取'
        items.append(info)
    return items
