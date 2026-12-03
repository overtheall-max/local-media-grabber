import json
from pathlib import Path
from media_grabber.audio import AudioWorkspace
from media_grabber.desktop_runtime import Settings
from media_grabber.model_registry import scan


def add(root, name, kind, engine, function, state='启用'):
    p=root/name;p.mkdir()
    cfg={'model_type':'qwen3_tts','tts_model_type':kind} if kind in ('base','custom_voice','voice_design') else {'model_type':kind}
    (p/'config.json').write_text(json.dumps(cfg));(p/'weights.safetensors').touch()
    (p/'00-模型说明.txt').write_text(f'名称 = {name}\n引擎 = {engine}\n功能 = {function}\n状态 = {state}\n模型文件 = .\n')
    return p


def test_registry_filters_capabilities_and_refreshes(tmp_path):
    tts=add(tmp_path,'voice','base','qwen3_tts/base','配音、声音模拟')
    asr=add(tmp_path,'speech','qwen3_asr','qwen3_asr','听写')
    add(tmp_path,'wrong-function','whisper','whisper','配音')
    add(tmp_path,'wrong-engine','whisper','qwen3_asr','听写')
    add(tmp_path,'unsupported','other','other','听写')
    add(tmp_path,'disabled','base','qwen3_tts/base','配音','停用')
    def read():return {m['name']:m for m in scan(tmp_path,AudioWorkspace.probe_model)}
    items=read()
    assert [m['name'] for m in items.values() if m['available']]==['voice']
    assert [m['name'] for m in items.values() if m['recognition_available']]==['speech']
    assert items['speech']['supports_vocabulary']
    assert '不匹配' in items['wrong-engine']['reason']
    assert '尚未接入' in items['unsupported']['reason']
    (asr/'00-模型说明.txt').write_text((asr/'00-模型说明.txt').read_text().replace('启用','停用'))
    assert not read()['speech']['recognition_available']
    shared=tmp_path/'shared';shared.mkdir();(shared/'模型文件').symlink_to(tts,target_is_directory=True)
    (shared/'00-模型说明.txt').write_text('名称 = 别名\n引擎 = qwen3_tts/base\n功能 = 声音模拟\n模型文件 = 模型文件\n')
    # Duplicate real paths may never turn into duplicate enabled menu entries.
    enabled=[m for m in read().values() if m['available']]
    assert len(enabled)==1 and enabled[0]['path']==str(tts.resolve())


def test_external_reference_and_model_info(tmp_path):
    weights=tmp_path/'weights';weights.mkdir()
    add(weights,'base','base','qwen3_tts/base','配音')
    root=tmp_path/'registry';root.mkdir();entry=root/'voice';entry.mkdir()
    (entry/'模型文件').symlink_to(weights/'base',target_is_directory=True)
    (entry/'00-模型说明.txt').write_text('名称 = 共享音色\n引擎 = qwen3_tts/base\n功能 = 配音、声音模拟\n模型文件 = 模型文件\n')
    settings=Settings(tmp_path/'settings.json');settings.save({'model_registry':str(root)})
    audio=AudioWorkspace(settings,tmp_path)
    try:
        model=audio.models()['models'][0]
        assert model['path']==str(weights/'base')
        assert audio.model_info(weights/'base')['available']
        assert not audio.model_info(tmp_path/'unregistered')['available']
    finally:audio.close()


def test_audio_modes_follow_manifest_and_real_engine(tmp_path):
    base=add(tmp_path,'base','base','qwen3_tts/base','创建音频、创建音色')
    add(tmp_path,'preset','custom_voice','qwen3_tts/custom_voice','创建音频、创建音色')
    add(tmp_path,'design','voice_design','qwen3_tts/voice_design','创建音色')
    add(tmp_path,'false-design','voice_design','qwen3_tts/voice_design','创建音频')
    def read():return {m['name']:m for m in scan(tmp_path,AudioWorkspace.probe_model)}
    items=read()
    assert items['base']['audio_modes']==['apply','create']
    assert items['preset']['audio_modes']==['apply','create']
    assert items['design']['audio_modes']==['create']
    assert not items['false-design']['available']
    manifest=base/'00-模型说明.txt'
    manifest.write_text(manifest.read_text().replace('创建音频、创建音色','创建音色'))
    assert read()['base']['audio_modes']==['create']


def test_disabled_or_invalid_alias_does_not_shadow_enabled_model(tmp_path):
    root=tmp_path/'registry';root.mkdir()
    model=add(root,'z-enabled','base','qwen3_tts/base','配音')
    for name,state,engine in [('a-disabled','停用','qwen3_tts/base'),('b-invalid','启用','qwen3_asr')]:
        entry=root/name;entry.mkdir()
        (entry/'00-模型说明.txt').write_text(
            f'名称 = {name}\n引擎 = {engine}\n功能 = 配音\n状态 = {state}\n模型文件 = {model}\n')
    items={m['name']:m for m in scan(root,AudioWorkspace.probe_model)}
    assert items['z-enabled']['available']
    assert items['a-disabled']['reason']=='已停用'
    assert '不匹配' in items['b-invalid']['reason']
    assert sum(m['available'] for m in items.values())==1
    settings=Settings(tmp_path/'settings.json');settings.save({'model_registry':str(root)})
    audio=AudioWorkspace(settings,tmp_path)
    try:assert audio.model_info(model)['available']
    finally:audio.close()
