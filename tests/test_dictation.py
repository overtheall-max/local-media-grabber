import base64
import json
import sys
import time
from pathlib import Path
import pytest
from media_grabber.audio import AudioWorkspace
from media_grabber.dictation import Dictation
from media_grabber.desktop_runtime import Settings
from media_grabber.media import MediaError

def until(fn):
    end=time.monotonic()+8
    while time.monotonic()<end:
        if fn():return
        time.sleep(.02)
    assert fn()

def test_stop_drains_ordered_chunks_and_cancel_releases_worker(tmp_path,monkeypatch):
    model=tmp_path/'whisper';model.mkdir();(model/'config.json').write_text('{"model_type":"whisper","n_vocab":51865}');(model/'weights.safetensors').write_bytes(b'fixture')
    s=Settings(tmp_path/'settings.json');s.save({'audio_python':sys.executable,'audio_models':str(tmp_path)})
    # Use a tiny real child process to verify the pipe and session lifecycle without GPU.
    (tmp_path/'dictation_worker.py').write_text('''import sys,json,time
json.loads(sys.stdin.readline())
print('DICTATION_EVENT='+json.dumps(dict(type='ready',load_seconds=0)),flush=True)
for line in sys.stdin:
 item=json.loads(line);time.sleep(.05)
 print('DICTATION_EVENT='+json.dumps(dict(type='text',id=item['id'],text='原話，戰爭結束。',seconds=.05)),flush=True)
''')
    import media_grabber.dictation as module
    monkeypatch.setattr(module,'__file__',str(tmp_path/'dictation.py'))
    audio=AudioWorkspace(s,tmp_path);d=Dictation(audio)
    try:
        assert 'dictation' in audio.model_info(model)['capabilities']
        d.start(str(model),output='original');until(lambda:d.snapshot()['ready'])
        pcm=base64.b64encode(b'\0\0'*16000).decode()
        ids=[d.submit(pcm,source)['id'] for source in ('system','microphone')]
        with pytest.raises(MediaError):d.submit(pcm,'unknown')
        with pytest.raises(MediaError):d.submit('bad')
        d.stop();until(lambda:not d.snapshot()['busy'])
        state=d.snapshot();assert [x['id'] for x in state['segments']]==ids and not state['error']
        assert [x['source'] for x in state['segments']]==['system','microphone']
        assert all(x['text']=='原話，戰爭結束。' for x in state['segments'])
        d.start(str(model),output='original');until(lambda:d.snapshot()['ready']);process=d.process
        d.stop(True);until(lambda:not d.snapshot()['busy']);assert process.poll() is not None
    finally:d.close();audio.close()

def test_decoder_retains_uncertain_speech_and_real_repetition():
    from media_grabber.dictation_worker import accepted_text
    def segment(text, **kwargs):
        return dict(text=text,no_speech_prob=.01,avg_logprob=-.2,compression_ratio=1.2) | kwargs
    spoken = segment('可以，可以。')
    assert accepted_text({'segments':[spoken]}) == ('可以，可以。','')
    for failed in [segment('我可以做到'*15,compression_ratio=5),
                   segment('噪声猜词',no_speech_prob=.9),
                   segment('不确定',avg_logprob=-1.5)]:
        text, warning = accepted_text({'segments':[spoken,failed]})
        assert text == '可以，可以。'+failed['text'] and warning

@pytest.mark.skipif(sys.platform != 'darwin', reason='Uses macOS CoreFoundation text conversion')
def test_script_normalization_preserves_other_languages_and_punctuation():
    from media_grabber.text_normalization import normalize_transcript
    text='心懷戒備，戰爭結束。Whisper 3 / 12:30 🎧\n可以，可以。'
    assert normalize_transcript(text,'zh')=='心怀戒备，战争结束。Whisper 3 / 12:30 🎧\n可以，可以。'
    assert normalize_transcript('図書館で勉強する','ja')=='図書館で勉強する'
    assert normalize_transcript(text,'en')==text
    assert normalize_transcript(text,'')==text
    assert normalize_transcript('戰爭'*2000,'zh')=='战争'*2000


@pytest.mark.skipif(sys.platform != 'darwin', reason='Uses macOS CoreFoundation text conversion')
def test_traditional_script_conversion():
    from media_grabber.text_normalization import normalize_transcript
    assert normalize_transcript('战争结束。','zh','traditional')=='戰爭結束。'
    assert normalize_transcript('戰爭結束。','zh','original')=='戰爭結束。'
    assert normalize_transcript('図書館','ja','traditional')=='図書館'


def test_output_mode_validation():
    class Audio:
        def model_info(self,model):return {'recognition_available':True}
        def config(self):return {'audio_python':sys.executable}
    with pytest.raises(MediaError,match='翻译'):Dictation(Audio()).start('/model',output='en')


def test_natural_punctuation_and_pause_paragraphs():
    from media_grabber.dictation_worker import natural_text, vocabulary_prompt
    result={'text':'先听再看然后停','segments':[{'words':[{'word':'先听','start':0,'end':1},{'word':'再看','start':1.7,'end':2.2},{'word':'然后停','start':4.2,'end':5}]}]}
    assert natural_text(result,'stop','zh')=='先听，再看。\n\n然后停。'
    assert natural_text({'text':'半句话'},'limit','zh')=='半句话'
    assert natural_text({'text':'可以吗'},'silence','zh')=='可以吗？'
    class Tokenizer:
        def encode(self,text):return list(text)
    prompt,note=vocabulary_prompt('傅里叶\n卷积\n傅里叶\n很长很长的名词',Tokenizer(),8)
    assert prompt=='傅里叶，卷积' and '2/3' in note and '未使用' in note


def test_vocabulary_import_reuse_and_no_overwrite(tmp_path):
    from media_grabber.vocabulary import Vocabulary
    store=Vocabulary(Settings(tmp_path/'settings.json'))
    first=store.import_text('信号.txt','傅里叶\n卷积')
    second=store.import_text('信号.txt','波形')
    assert first['name']!=second['name']
    assert store.read(first['name'])=='傅里叶\n卷积'
    assert first['name'] in store.listing()['files']
    with pytest.raises(MediaError):store.import_text('../outside.txt','词')
    with pytest.raises(MediaError):store.read('missing.txt')


def test_partial_alignment_never_discards_text():
    from media_grabber.dictation_worker import natural_text
    result={'text':'完整的原话还有尾句','segments':[{'words':[{'word':'完整','start':0,'end':1}]}]}
    assert natural_text(result,'stop','zh')=='完整的原话还有尾句。'


def test_asr_inventory_defaults_and_language_capabilities(tmp_path):
    models=tmp_path/'models';models.mkdir()
    qwen=models/'qwen3-asr-1.7b-8bit';qwen.mkdir()
    (qwen/'config.json').write_text(json.dumps({'model_type':'qwen3_asr','support_languages':['Chinese','English','Cantonese']}))
    (qwen/'model.safetensors').write_bytes(b'fixture')
    zipformer=models/'zipformer';zipformer.mkdir()
    for name in ('encoder.int8.onnx','decoder.onnx','joiner.int8.onnx','tokens.txt'):(zipformer/name).write_bytes(b'fixture')
    settings=Settings(tmp_path/'settings.json');settings.save({'asr_models':str(models),'asr_python':sys.executable})
    audio=AudioWorkspace(settings,tmp_path)
    try:
        by_kind={m['kind']:m for m in audio.models()['models']}
        assert by_kind['qwen3_asr']['recognition_default']
        assert 'yue' in by_kind['qwen3_asr']['recognition_languages']
        assert by_kind['zipformer']['recognition_languages']==['','zh']
        assert all(m['supports_vocabulary'] and not m['available'] for m in by_kind.values())
        with pytest.raises(MediaError,match='语种'):Dictation(audio).start(str(zipformer),language='en')
    finally:audio.close()


def test_zipformer_vocabulary_encodes_byte_fallback():
    from media_grabber.dictation_worker import zipformer_hotwords
    tokens={'积','▁','▁积'}|{f'<0x{i:02X}>' for i in range(256)}
    encoded,accepted,rejected=zipformer_hotwords(['卷积','积'],tokens)
    assert accepted==['卷积','积'] and rejected==[]
    assert '<0xE5> <0x8D> <0xB7> 积' in encoded
    assert '▁积' in encoded


def test_auto_language_accepts_qwen_segment_lists():
    from media_grabber.dictation_worker import transcript_language, natural_text
    for raw,expected in [(['Chinese'],'zh'),(['','English'],'en'),([],''),(None,''),('Chinese','zh'),('zh','zh'),(['unknown',None,'Cantonese'],'yue')]:
        assert transcript_language(raw)==expected
    assert transcript_language(['English'],'zh')=='zh'
    assert natural_text({'text':''},'silence',transcript_language([]))==''
    assert natural_text({'text':'可以'},'stop',transcript_language(['Chinese']))=='可以。'


def test_empty_intro_then_speech_keeps_session_and_partial_text(tmp_path,monkeypatch):
    model=tmp_path/'whisper';model.mkdir();(model/'config.json').write_text('{"model_type":"whisper","n_vocab":51865}');(model/'weights.safetensors').touch()
    s=Settings(tmp_path/'settings.json');s.save({'audio_python':sys.executable,'audio_models':str(tmp_path)})
    (tmp_path/'dictation_worker.py').write_text('''import sys,json
json.loads(sys.stdin.readline())
print('DICTATION_EVENT='+json.dumps(dict(type='ready',load_seconds=0)),flush=True)
for i,line in enumerate(sys.stdin):
 item=json.loads(line)
 # Long intro, a short phrase, a later empty revision, then more speech.
 text='' if i<8 or i==9 else ('轻声短句' if i==8 else '随后的人声。')
 segment='phrase' if i in (8,9) else item['id']
 print('DICTATION_EVENT='+json.dumps(dict(type='text',id=item['id'],segment_id=segment,text=text,language='zh',seconds=0,final=i!=8)),flush=True)
''')
    import media_grabber.dictation as module
    monkeypatch.setattr(module,'__file__',str(tmp_path/'dictation.py'))
    a=AudioWorkspace(s,tmp_path);d=Dictation(a)
    try:
        d.start(str(model),language='',output='original');until(lambda:d.snapshot()['ready'])
        pcm=base64.b64encode(b'\0\0'*1600).decode()
        for _ in range(8):
            d.submit(pcm,'system');until(lambda:d.snapshot()['pending_seconds']==0)
        state=d.snapshot();assert state['active'] and state['ready'] and not state['error'] and not state['segments']
        assert '继续聆听' in state['status']
        for _ in range(3):
            d.submit(pcm,'system');until(lambda:d.snapshot()['pending_seconds']==0)
        state=d.snapshot();assert state['active'] and not state['error']
        assert [s['text'] for s in state['segments']]==['轻声短句','随后的人声。']
        d.stop();until(lambda:not d.snapshot()['busy'])
        assert not d.snapshot()['error']
    finally:d.close();a.close()


def test_idle_worker_death_is_detected_and_pipes_closed(tmp_path, monkeypatch):
    class Audio:
        def model_info(self, model): return {'recognition_available': True}
        def config(self): return {'audio_python': sys.executable}
    (tmp_path / 'dictation_worker.py').write_text("import json,sys,time\njson.loads(sys.stdin.readline())\nprint('DICTATION_EVENT='+json.dumps(dict(type='ready',load_seconds=0)),flush=True)\ntime.sleep(.3)\n")
    import media_grabber.dictation as module
    monkeypatch.setattr(module, '__file__', str(tmp_path / 'dictation.py'))
    d = Dictation(Audio())
    try:
        d.start('/model'); until(lambda: d.snapshot()['ready'])
        process = d.process
        until(lambda: not d.snapshot()['busy'])
        assert '意外退出' in d.snapshot()['error']
        assert process.stdout.closed and process.stdin.closed
    finally: d.close()


def test_language_and_output_capabilities_follow_actual_model(tmp_path):
    from media_grabber.recognition import model_info, whisper_capabilities
    qwen=model_info(tmp_path,{'support_languages':['Chinese','English','Japanese','Thai','Filipino']},'qwen3_asr')
    assert set(qwen['recognition_languages'])=={'','zh','en','ja','th','tl'}
    assert qwen['recognition_language_labels']['en']=='英语'
    assert not any(o['value']=='translate_en' for o in qwen['recognition_outputs'])
    assert all('en' not in o['languages'] for o in qwen['recognition_outputs'] if o['value']!='original')
    english=whisper_capabilities({'n_vocab':51864})
    assert english['recognition_languages']==['en']
    assert [o['value'] for o in english['recognition_outputs']]==['original']
    turbo=whisper_capabilities({'n_vocab':51866,'n_text_layer':4,'n_audio_layer':32})
    assert 'yue' in turbo['recognition_languages'] and 'th' in turbo['recognition_languages']
    assert not any(o['value']=='translate_en' for o in turbo['recognition_outputs'])
    full=whisper_capabilities({'n_vocab':51866,'n_text_layer':32,'n_audio_layer':32})
    assert any(o['value']=='translate_en' for o in full['recognition_outputs'])


@pytest.mark.parametrize('group_permission_error', [False, True])
def test_cancel_discards_queued_pcm_and_late_worker_result(tmp_path, monkeypatch, group_permission_error):
    import threading
    import media_grabber.dictation as module
    class Audio:
        def model_info(self, model): return {'recognition_available': True}
        def config(self): return {'audio_python': sys.executable}
    (tmp_path/'dictation_worker.py').write_text(
        "import json,sys\njson.loads(sys.stdin.readline())\n"
        "print('DICTATION_EVENT='+json.dumps(dict(type='ready',load_seconds=0)),flush=True)\n"
        "for line in sys.stdin:\n item=json.loads(line)\n"
        " print('DICTATION_EVENT='+json.dumps(dict(type='text',id=item['id'],text='late text',seconds=0)),flush=True)\n")
    monkeypatch.setattr(module,'__file__',str(tmp_path/'dictation.py'))
    if group_permission_error:
        def denied(*args):
            raise PermissionError('simulated process-group permission race')
        monkeypatch.setattr(module.os, 'killpg', denied)
    d=Dictation(Audio());received=threading.Event();release=threading.Event()
    real_event=d.event
    def delayed_event(process):
        event=real_event(process)
        if event['type']=='text':
            received.set();assert release.wait(5)
        return event
    monkeypatch.setattr(d,'event',delayed_event)
    try:
        d.start('/model',language='en',output='original');until(lambda:d.snapshot()['ready'])
        session=d.snapshot()['session_id'];pcm=base64.b64encode(b'\0\0'*1600).decode()
        d.submit(pcm,session_id=session);assert received.wait(5)
        d.submit(pcm,session_id=session);assert not d.queue.empty()
        d.stop(True,session);assert d.queue.empty()
        release.set();until(lambda:not d.snapshot()['busy'])
        assert d.snapshot()['segments']==[]
        assert d.snapshot()['status']=='已取消'
    finally:release.set();d.close()


def test_api_session_identity_rejects_missing_and_previous_session(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from media_grabber.app import create_app
    from media_grabber.core import Manager
    import media_grabber.dictation as module
    model=tmp_path/'whisper';model.mkdir()
    (model/'config.json').write_text('{"model_type":"whisper","n_vocab":51865}')
    (model/'weights.safetensors').touch()
    (tmp_path/'dictation_worker.py').write_text(
        "import json,sys\njson.loads(sys.stdin.readline())\n"
        "print('DICTATION_EVENT='+json.dumps(dict(type='ready',load_seconds=0)),flush=True)\n"
        "for line in sys.stdin:\n item=json.loads(line)\n"
        " print('DICTATION_EVENT='+json.dumps(dict(type='text',id=item['id'],text='current session',seconds=0)),flush=True)\n")
    monkeypatch.setattr(module,'__file__',str(tmp_path/'dictation.py'))
    m=Manager(tmp_path/'output');m.desktop_settings=Settings(tmp_path/'settings.json')
    m.desktop_settings.save({'audio_python':sys.executable,'audio_models':str(tmp_path)})
    origin='http://127.0.0.1:8765';headers={'Authorization':'Bearer session','Origin':origin,'X-CSRF-Token':'session'}
    with TestClient(create_app(m,origin,'session'),base_url=origin,headers=headers) as c:
        def state():return c.get('/api/dictation/state').json()
        payload={'model':str(model),'language':'en','output':'original'}
        assert c.post('/api/dictation/start',json=payload).status_code==422
        payload['session_id']='session-one'
        old=c.post('/api/dictation/start',json=payload).json()['session_id']
        until(lambda:state()['ready'])
        assert c.post('/api/dictation/cancel',json={'session_id':old}).status_code==200
        until(lambda:not state()['busy'])
        payload['session_id']='session-two'
        current=c.post('/api/dictation/start',json=payload).json()['session_id']
        assert current!=old;until(lambda:state()['ready'])
        pcm=base64.b64encode(b'\0\0'*1600).decode()
        for endpoint,body in [('chunk',{'pcm':pcm}),('stop',{}),('cancel',{})]:
            assert c.post('/api/dictation/'+endpoint,json=body).status_code==422
            rejected=c.post('/api/dictation/'+endpoint,json=dict(body,session_id=old))
            if endpoint=='cancel':
                assert rejected.status_code==200 and rejected.json()['current_session_unchanged']
            else:
                assert rejected.status_code==400 and rejected.json()['code']=='ERR_SESSION'
            assert state()['active'] and state()['session_id']==current
        # A cancellation that reaches the server before start must also win.
        early=c.post('/api/dictation/cancel',json={'session_id':'cancel-before-start'})
        assert early.status_code==200 and early.json()['current_session_unchanged']
        delayed=c.post('/api/dictation/start',json=dict(payload,session_id='cancel-before-start'))
        assert delayed.status_code==400 and delayed.json()['code']=='ERR_SESSION'
        assert state()['active'] and state()['session_id']==current
        accepted=c.post('/api/dictation/chunk',json={'pcm':pcm,'session_id':current})
        assert accepted.status_code==200
        until(lambda:state()['pending_seconds']==0)
        assert [s['text'] for s in state()['segments']]==['current session']
        c.post('/api/dictation/stop',json={'session_id':current});until(lambda:not state()['busy'])


def test_start_freezes_engine_and_resources_before_worker_runs(tmp_path, monkeypatch):
    import threading
    import media_grabber.dictation as module
    class Audio:
        engine='qwen3_asr';resources='/selected/models'
        def model_info(self,model):return {'recognition_available':True,'recognition_engine':self.engine}
        def config(self):return {'audio_python':sys.executable,'asr_models':self.resources}
    (tmp_path/'dictation_worker.py').write_text(
        "import json,sys\ncfg=json.loads(sys.stdin.readline())\n"
        "print('DICTATION_EVENT='+json.dumps(dict(type='ready',load_seconds=0)),flush=True)\n"
        "for line in sys.stdin:\n item=json.loads(line)\n"
        " print('DICTATION_EVENT='+json.dumps(dict(type='text',id=item['id'],text=cfg['engine']+' '+cfg['resources'],seconds=0)),flush=True)\n")
    monkeypatch.setattr(module,'__file__',str(tmp_path/'dictation.py'))
    audio=Audio();d=Dictation(audio);release=threading.Event();original_run=d.run
    def run_after_settings_change(*args):
        assert release.wait(5);original_run(*args)
    monkeypatch.setattr(d,'run',run_after_settings_change)
    try:
        d.start('/selected/model',language='en',output='original')
        audio.engine='whisper';audio.resources='/changed/models';release.set()
        until(lambda:d.snapshot()['ready'])
        d.submit(base64.b64encode(b'\0\0'*1600).decode())
        d.stop();until(lambda:not d.snapshot()['busy'])
        assert d.snapshot()['segments'][0]['text']=='qwen3_asr /selected/models'
    finally:release.set();d.close()


def test_cancelled_start_registry_is_bounded():
    d=Dictation(object())
    for i in range(300):
        result=d.stop(True,'cancel-'+str(i))
        assert result['current_session_unchanged']
    assert len(d.closed_sessions)==128
    assert d.snapshot()['session_id'] is None and not d.snapshot()['busy']
    with pytest.raises(MediaError,match='取消或结束'):
        d.start('/unused',session_id='cancel-299')
