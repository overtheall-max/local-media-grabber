import hashlib
import time
from pathlib import Path
import pytest
from media_grabber.core import Manager, Task, TERMINAL
from media_grabber.engine import Engine
from media_grabber.security import NetworkPolicy
from media_grabber.media import probe, MediaError


def wait(m,id_,states=TERMINAL):
    until=time.monotonic()+45
    while time.monotonic()<until:
        t=m.get(id_)
        with m.lock:
            if t['status'] in states and id_ not in m.active:return t
        time.sleep(.03)
    raise AssertionError(m.get(id_))


@pytest.mark.parametrize('source',['sample.mp4','audio.m4a','sample.m3u8'])
def test_audio_single_real(tmp_path,media_server,source):
    origin,_=media_server;m=Manager(tmp_path,Engine(NetworkPolicy(frozenset({origin}))))
    try:
        t=wait(m,m.submit(origin+'/'+source)['id'],TERMINAL|{'READY'})
        assert t['status']=='READY',t
        candidates=[f for f in t['formats'] if 'audio' in f['streams'] or f.get('audio_possible')]
        assert candidates,t['formats']
        m.start(t['id'],[candidates[0]['format_id']],mode='audio')
        t=wait(m,t['id']);assert t['status']=='COMPLETED',t
        assert t['download_mode']=='audio'
        assert probe(Path(t['result']['path']),{'audio'})['streams']==['audio']
    finally:m.close()


def test_audio_list_and_silent_isolation(tmp_path,media_server):
    origin,root=media_server
    (root/'audio-list.html').write_text('<title>Audio batch</title><video src="sample.mp4"></video><video src="audio.m4a"></video><video src="video.mp4"></video>')
    m=Manager(tmp_path,Engine(NetworkPolicy(frozenset({origin}))))
    try:
        p=m.playlist(origin+'/audio-list.html',limit=3)
        until=time.monotonic()+30
        while m.get_playlist(p['id'])['status']=='RESOLVING' and time.monotonic()<until:time.sleep(.03)
        p=m.get_playlist(p['id']);assert len(p['entries'])==3,p
        tasks=m.enqueue(p['id'],[e['id'] for e in p['entries']],'audio-key',{'mode':'audio','language':'original'})
        results=[wait(m,t['id']) for t in tasks]
        assert [t['status'] for t in results]==['COMPLETED','COMPLETED','FAILED'],results
        assert results[2]['error']['code']=='ERR_NO_AUDIO'
        files=[Path(t['result']['path']) for t in results[:2]]
        digests=[hashlib.sha256(f.read_bytes()).hexdigest() for f in files]
        assert m.clear_history()['cleared']==3
        assert m.get_playlist(p['id'])['counts']=={}
        assert m.enqueue(p['id'],[e['id'] for e in p['entries']],'audio-key',{'mode':'audio'})==[]
        assert m.store.db.execute('SELECT count(*) FROM downloads').fetchone()[0]==0
        assert m.store.db.execute('SELECT count(*) FROM attempts').fetchone()[0]==0
        assert [hashlib.sha256(f.read_bytes()).hexdigest() for f in files]==digests
    finally:m.close()


def test_clear_terminal_only_restart(tmp_path):
    m=Manager(tmp_path)
    for id_,status,kind in [('done','COMPLETED','download'),('active','DOWNLOADING','download'),('conversion','COMPLETED','convert'),('ending','FAILED','download')]:
        t=Task(id_,'https://example.org/file.mp4','example.org',status=status,kind=kind)
        m.tasks[id_]=t;m.store.save(t)
    m.active['ending']={'operation':'download','process':None}
    assert m.clear_history()=={'cleared':1,'files_preserved':True}
    assert set(m.tasks)=={'active','conversion','ending'}
    m.active.clear();m.close()
    m=Manager(tmp_path)
    try:
        assert 'done' not in m.tasks
        assert m.store.db.execute("SELECT count(*) FROM downloads WHERE id='done'").fetchone()[0]==0
    finally:m.close()


def test_audio_choice_prefers_track_and_language():
    e=Engine(); audio={'format_id':'a','ext':'m4a','protocol':'https','vcodec':'none','acodec':'aac','language':'en','format_note':'original','tbr':128}
    combined=dict(audio,format_id='v',vcodec='h264',height=720,tbr=900)
    assert e.choose({'formats':[combined,audio]},{'mode':'audio'})==[audio]
    with pytest.raises(MediaError):e.choose({'formats':[audio]},{'mode':'audio','language':'zh'})


def test_history_api_guards_and_mode_validation(tmp_path):
    from fastapi.testclient import TestClient
    from media_grabber.app import create_app
    m=Manager(tmp_path);o='http://127.0.0.1:8765'
    with TestClient(create_app(m,o,'token'),base_url=o) as c:
        assert c.post('/api/history/clear',json={}).status_code==401
        h={'Authorization':'Bearer token','Origin':o,'X-CSRF-Token':'token'}
        assert c.post('/api/history/clear',headers=h,json={'kind':'everything'}).status_code==422
        assert c.post('/api/history/clear',headers=h,json={}).json()['cleared']==0
        assert c.post('/api/history/restore',headers=h,json={}).status_code==404
        assert c.post('/api/tasks/missing/download',headers=h,json={'format_ids':['x'],'mode':'other'}).status_code==422


def test_earlier_cleared_snapshot_stays_cleared(tmp_path):
    import json
    m=Manager(tmp_path)
    t=Task('previous-clear','https://example.org/file.mp4','example.org',status='COMPLETED')
    m.store.save(t)
    raw=t.snapshot();raw['hidden']=True
    with m.store.db:
        m.store.db.execute('UPDATE downloads SET snapshot=? WHERE id=?',(json.dumps(raw),t.id))
    m.close()
    m=Manager(tmp_path)
    try:assert 'previous-clear' not in m.tasks
    finally:m.close()
