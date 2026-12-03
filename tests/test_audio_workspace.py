import json
import os
from pathlib import Path
import subprocess
import sys
import time
import wave
import pytest
from fastapi.testclient import TestClient
from media_grabber.audio import AudioWorkspace, split_text
from media_grabber.app import create_app
from media_grabber.core import Manager
from media_grabber.desktop_runtime import Settings
from media_grabber.media import MediaError


def wait(audio):
    until=time.monotonic()+10
    while audio.snapshot()['busy'] and time.monotonic()<until: time.sleep(.02)
    assert not audio.snapshot()['busy']
    return audio.snapshot()


def complete(audio, text='没有改词。'):
    segment=audio.segment(text)
    with wave.open(str(audio.path(segment)), 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(24000)
        wav.writeframes(b'\x00\x10'*24000)
    segment.update(status='完成',duration=1)
    return segment


def test_split_keeps_every_character():
    for text in ['啊'*701, ('第一句。否定词不能丢！123.45，英文 Fourier transform。\n'*21), 'hello '*300+'  ']:
        parts=split_text(text)
        assert ''.join(parts)==text
        assert all(0<len(p)<=250 for p in parts)
    assert split_text('完整一句。' + '后'*246)[0] == '完整一句。'
    with pytest.raises(MediaError): split_text('   ')


def test_edit_invalidates_only_changed_segment_and_blocks_export(tmp_path):
    audio=AudioWorkspace(None,tmp_path)
    try:
        a,b=complete(audio),complete(audio,'这一段要保留。')
        audio.state['segments']=[a,b]
        audio.edit(a['id'],'改成这个。')
        assert not audio.path(a).exists()
        assert audio.path(b).exists() and b['status']=='完成'
        with pytest.raises(MediaError): audio.export('不能导出','wav')
        with pytest.raises(KeyError): audio.media('../../outside')
    finally: audio.close()


@pytest.mark.parametrize('fmt',['wav','m4a','mp3'])
def test_export_real_audio_no_overwrite_and_cleanup(tmp_path,fmt):
    audio=AudioWorkspace(None,tmp_path)
    audio.state['segments']=[complete(audio),complete(audio)]
    original=tmp_path/('成品.'+fmt); original.write_bytes(b'keep original')
    try:
        audio.export('成品',fmt)
        state=wait(audio)
        assert not state['error'],state
        assert original.read_bytes()==b'keep original'
        assert Path(state['export']['path']).name=='成品 (1).'+fmt
        assert abs(state['export']['duration']-2)<.1
        assert not list(tmp_path.glob('.audio-export-*'))
        output=Path(state['export']['path']); work=audio.root
    finally: audio.close()
    assert output.is_file() and not work.exists()


def test_cancel_stops_owned_process_and_allows_next_task(tmp_path):
    audio=AudioWorkspace(None,tmp_path)
    def task():
        p=audio.spawn([sys.executable,'-c','import time; time.sleep(60)'])
        p.wait()
        if audio.cancelled.is_set(): raise RuntimeError()
    try:
        with audio.lock: audio.launch(task,'测试')
        until=time.monotonic()+5
        while audio.process is None and time.monotonic()<until: time.sleep(.01)
        p=audio.process
        audio.cancel(); state=wait(audio)
        assert p.poll() is not None and state['status']=='已取消'
        audio.reset(); assert audio.snapshot()['status']=='待输入'
    finally: audio.close()


def test_audio_api_auth_and_failure_does_not_break_downloads(tmp_path):
    m=Manager(tmp_path/'output');m.desktop_settings=Settings(tmp_path/'settings.json')
    origin='http://127.0.0.1:8765';h={'Authorization':'Bearer session','Origin':origin,'X-CSRF-Token':'session'}
    with TestClient(create_app(m,origin,'session'),base_url=origin) as c:
        assert c.get('/api/audio/state').status_code==401
        assert c.get('/api/audio/media/x').status_code==401
        assert c.post('/api/audio/generate',headers=h,json={'text':'测试','voice':'missing'}).status_code==400
        assert c.get('/api/history',headers=h).status_code==200
        assert c.get('/api/audio/state',headers=h).json()['busy'] is False
        assert c.get('/audio.js').status_code==200


def test_settings_preserve_venv_interpreter_path(tmp_path):
    executable=tmp_path/'venv/bin/python';executable.parent.mkdir(parents=True);executable.symlink_to(sys.executable)
    settings=Settings(tmp_path/'settings.json')
    settings.save({'audio_python':str(executable),'audio_library':str(tmp_path),'audio_output':str(tmp_path)})
    assert settings.read()['audio_python']==str(executable)


def test_model_catalog_dispatch_and_redo_keeps_original_recipe(tmp_path):
    models=tmp_path/'models';models.mkdir()
    for name,kind in [('base','base'),('custom','custom_voice'),('design','voice_design')]:
        p=models/name;p.mkdir();(p/'model.safetensors').write_bytes(b'fixture')
        (p/'config.json').write_text(json.dumps({'model_type':'qwen3_tts','tts_model_type':kind,'talker_config':{'spk_id':{'vivian':1}}}))
    unsupported=models/'whisper';unsupported.mkdir();(unsupported/'config.json').write_text('{"model_type":"whisper"}')
    lib=tmp_path/'voices';lib.mkdir();(lib/'reference.wav').write_bytes(b'fixture')
    (lib/'音色目录.json').write_text(json.dumps({'profiles':[{'voice_id':'fqx','profile':'profile.json'}]}))
    (lib/'profile.json').write_text(json.dumps({'engine':'mlx_audio','model_family':'Qwen3-TTS Base','model_path':str(models/'base'),'reference_audio':'reference.wav','reference_text':'参考文本'}))
    settings=Settings(tmp_path/'settings.json');settings.save({'audio_models':str(models),'audio_library':str(lib),'audio_python':sys.executable})
    a=AudioWorkspace(settings,tmp_path)
    calls=[]
    def fake_generate(python,cfg,targets):
        calls.append(cfg.copy())
        for segment in targets: segment.update(status='完成',duration=1)
    a.generate=fake_generate
    try:
        inventory=a.models()
        assert len(inventory['models'])==4
        assert sum(m['available'] for m in inventory['models'])==3
        assert all(Path(m['path']).is_absolute() for m in inventory['models'])
        with pytest.raises(MediaError,match='请选择'): a.prepare('',str(models/'custom'),speaker='fqx')
        with pytest.raises(MediaError,match='描述'): a.prepare('',str(models/'design'))
        with pytest.raises(MediaError,match='识别'): a.prepare('',str(unsupported))
        a.start('全文','',model_path=str(models/'custom'),speaker='vivian');state=wait(a)
        a.start('试音','',True,str(models/'design'),instruct='温和女声');wait(a)
        a.redo(state['segments'][0]['id']);wait(a)
        assert [c['model_kind'] for c in calls]==['custom_voice','voice_design','custom_voice']
        assert 'reference_audio' not in calls[0] and calls[0]['speaker']=='vivian'
        assert a.snapshot()['model']['path']==str(models/'custom')
        assert settings.read()['audio_model']==str(models/'design')
        _,cfg,_=a.prepare('fqx',str(models/'base'));assert cfg['reference_text']=='参考文本'
    finally:a.close()


def test_voice_creation_persistence_and_reference_copy(tmp_path):
    models=tmp_path/'models';models.mkdir()
    for name,kind in [('base','base'),('design','voice_design'),('custom','custom_voice')]:
        p=models/name;p.mkdir();(p/'model.safetensors').write_bytes(b'fixture')
        (p/'config.json').write_text(json.dumps({'model_type':'qwen3_tts','tts_model_type':kind,'talker_config':{'spk_id':{'vivian':1}}}))
    settings=Settings(tmp_path/'settings.json');settings.save({'audio_models':str(models),'audio_python':sys.executable})
    a=AudioWorkspace(settings,tmp_path)
    def fake(python,cfg,targets):
        for segment in targets:
            with wave.open(str(a.path(segment)),'wb') as f:
                f.setnchannels(1);f.setsampwidth(2);f.setframerate(24000);f.writeframes(b'\0\0'*48000)
            segment.update(status='完成',duration=2)
    a.generate=fake
    try:
        a.start('这是声音样本。','',True,str(models/'design'),instruct='清晰女声');state=wait(a)
        with pytest.raises(MediaError):a.save_voice('stale','test',str(models/'base'),'这是声音样本。')
        v=a.save_voice(state['preview']['id'],'设计音色',str(models/'base'),'这是声音样本。')
        v2=a.save_voice(state['preview']['id'],'设计音色',str(models/'base'),'这是声音样本。')
        assert v['path']!=v2['path'] and Path(v['reference_audio']).is_file()
        a.reset();_,cfg,_=a.prepare(v['id'],str(models/'base'))
        assert cfg['reference_text']=='这是声音样本。' and cfg['model_kind']=='base'
        source=tmp_path/'source.wav';source.write_bytes(Path(v['reference_audio']).read_bytes())
        ref=a.import_reference(str(source),0,1.5)
        a.start('换一句话。','__reference__',True,str(models/'base'),reference_text='录音原文。');state=wait(a)
        cloned=a.save_voice(state['preview']['id'],'模拟音色');source.unlink();a.reset()
        _,cfg,_=a.prepare(cloned['id'],str(models/'base'))
        assert cfg['reference_text']=='录音原文。' and Path(cfg['reference_audio']).is_file()
        assert not Path(ref['path']).exists()
        a.start('内置音色。','',True,str(models/'custom'),speaker='vivian',instruct='平静');state=wait(a)
        preset=a.save_voice(state['preview']['id'],'内置预设');a.reset()
        _,cfg,_=a.prepare(preset['id'],str(models/'custom'))
        assert cfg['speaker']=='vivian' and cfg['instruct']=='平静'
        reopened=AudioWorkspace(settings,tmp_path)
        try:assert len(reopened.voices()['voices'])==4
        finally:reopened.close()
    finally:a.close()
