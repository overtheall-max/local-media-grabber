from pathlib import Path
import hashlib
import json
import os
import signal
import socket
import subprocess
import time

import pytest

from media_grabber.core import Manager, Task, TERMINAL
from media_grabber.engine import Engine
from media_grabber.security import NetworkPolicy, PolicyError
from media_grabber.store import locator
from media_grabber.conversion import inspect, output_extension, TARGETS


def await_task(m, id_, states=TERMINAL, seconds=60):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        t = m.get(id_)
        with m.lock:
            if t['status'] in states and id_ not in m.active:
                return t
        time.sleep(.03)
    raise AssertionError(m.get(id_))


def test_locator_never_persists_signed_query():
    assert locator('https://cdn.example/a.mp4?token=SECRET') is None
    assert locator('https://youtu.be/abc?si=SECRET') == 'https://www.youtube.com/watch?v=abc'
    assert locator('https://www.youtube.com/watch?v=abc&token=SECRET').endswith('v=abc')


def test_doh_validates_answers_and_cache(monkeypatch):
    import media_grabber.dns as dns
    dns._CACHE.clear()
    calls=[]
    def query(host, kind):
        calls.append(kind)
        number=1 if kind=='A' else 28
        return {'Status':0,'Question':[{'name':host,'type':number}],
                'Answer':[{'name':host,'type':1,'TTL':20,'data':'93.184.216.34'}] if kind=='A' else []}
    monkeypatch.setattr(dns,'query',query)
    assert dns.resolve_public('public.example') == ('93.184.216.34',)
    assert dns.resolve_public('public.example') == ('93.184.216.34',)
    assert len(calls)==2
    dns._CACHE.clear()
    monkeypatch.setattr(dns,'query',lambda host,kind:{'Status':0,'Question':[{'name':host,'type':1 if kind=='A' else 28}],
        'Answer':[{'name':host,'type':1,'TTL':30,'data':'93.184.216.34'},{'name':host,'type':1,'TTL':30,'data':'127.0.0.1'}]})
    with pytest.raises(OSError):dns.resolve_public('public.example')
    for host in ('localhost','127.0.0.1','a.local','a.internal'):
        with pytest.raises(OSError):dns.resolve_public(host)


def test_auto_dns_pins_and_announces(monkeypatch):
    import media_grabber.dns as dns
    monkeypatch.setattr(socket,'getaddrinfo',lambda *a,**kw:[(socket.AF_INET,socket.SOCK_STREAM,6,'',('198.18.0.1',443))])
    monkeypatch.setattr(dns,'resolve_public',lambda host:('93.184.216.34',))
    connected=[];notes=[]
    class S:
        def settimeout(self,t):pass
        def connect(self,a):connected.append(a)
    monkeypatch.setattr(socket,'socket',lambda *a:S())
    NetworkPolicy(dns_mode='auto',on_notice=notes.append).connect(('example.org',443))
    assert connected==[('93.184.216.34',443)] and len(notes)==1
    with pytest.raises(PolicyError):NetworkPolicy(dns_mode='auto').connect(('127.0.0.1',443))


def test_language_requires_evidence():
    engine=Engine()
    v={'format_id':'v','ext':'mp4','protocol':'https','height':480,'vcodec':'h264','acodec':'none'}
    a={'format_id':'a','ext':'m4a','protocol':'https','vcodec':'none','acodec':'aac','language':'bn','tbr':128}
    from media_grabber.media import MediaError
    with pytest.raises(MediaError,match='音轨'):engine.choose({'formats':[v,a]}, {})
    b=dict(a,format_id='b',language='en-US',format_note='English original')
    assert [f['format_id'] for f in engine.choose({'formats':[v,a,b]}, {})]==['v','b']
    assert [f['format_id'] for f in engine.choose({'formats':[v,a,b]}, {'language':'en'})]==['v','b']


@pytest.mark.integration
def test_real_flat_list_ten_and_failed_only_retry(tmp_path,media_server):
    origin,root=media_server
    # Real HTML5 playlist parsed by yt-dlp, real video-only files; one later disappears.
    for i in range(10):(root/f'item{i}.mp4').write_bytes((root/'video.mp4').read_bytes())
    (root/'list.html').write_text('<html><title>Ten videos</title>'+''.join(f'<video src="item{i}.mp4"></video>' for i in range(10))+'</html>')
    m=Manager(tmp_path,Engine(NetworkPolicy(frozenset({origin}))))
    try:
        p=m.playlist(origin+'/list.html',limit=10);id_=p['id']
        until=time.monotonic()+30
        while m.get_playlist(id_)['status']=='RESOLVING' and time.monotonic()<until:time.sleep(.05)
        p=m.get_playlist(id_);assert p['status']=='READY',p;assert len(p['entries'])==10
        (root/'item9.mp4').unlink()
        tasks=m.enqueue(id_,[i['id'] for i in p['entries']], 'unique-batch', {'height':720,'language':'original'})
        duplicate=m.enqueue(id_,[i['id'] for i in p['entries']], 'unique-batch', {'height':720})
        assert [t['id'] for t in tasks]==[t['id'] for t in duplicate]
        max_active=0;until=time.monotonic()+60
        while time.monotonic()<until:
            with m.lock:max_active=max(max_active,sum(v['operation']=='download' for v in m.active.values()))
            if all(m.get(t['id'])['status'] in TERMINAL for t in tasks) and not m.busy:break
            time.sleep(.02)
        counts=m.get_playlist(id_)['counts'];assert counts=={'COMPLETED':9,'FAILED':1},counts
        assert max_active==2
        done=[m.get(t['id']) for t in tasks if m.get(t['id'])['status']=='COMPLETED']
        before={t['id']:t['attempt'] for t in done}
        failed=next(t for t in tasks if m.get(t['id'])['status']=='FAILED')
        (root/'item9.mp4').write_bytes((root/'video.mp4').read_bytes())
        m.retry(failed['id']);assert await_task(m,failed['id'])['status']=='COMPLETED'
        assert all(m.get(k)['attempt']==v for k,v in before.items())
        assert m.get_playlist(id_)['counts']=={'COMPLETED':10}
    finally:m.close()


@pytest.mark.integration
@pytest.mark.parametrize('target',TARGETS)
def test_offline_real_conversion_profiles(tmp_path,media_server,target,monkeypatch):
    _,root=media_server
    destination=tmp_path/'selected-folder';destination.mkdir()
    original=hashlib.sha256((root/'sample.mp4').read_bytes()).hexdigest()
    # Any accidental parent-side networking fails; workers also restrict FFmpeg to file.
    monkeypatch.setattr(socket,'create_connection',lambda *a,**kw:(_ for _ in ()).throw(AssertionError('offline')))
    m=Manager(tmp_path/'default')
    try:
        t=m.conversions([{'path':str(root/'sample.mp4'),'target':target}],str(destination))[0]
        t=await_task(m,t['id']);assert t['status']=='COMPLETED',t
        path=Path(t['result']['path']);assert path.parent==destination and path.suffix=='.'+output_extension(target)
        info=inspect(path);assert info['duration']>0
        if target=='alac':assert [s['codec'] for s in info['streams']]==['alac']
        assert hashlib.sha256((root/'sample.mp4').read_bytes()).hexdigest()==original
    finally:m.close()


@pytest.mark.integration
def test_restart_and_publish_recovery(tmp_path,media_server):
    _,root=media_server
    m=Manager(tmp_path)
    t=m.conversions([{'path':str(root/'sample.mp4'),'target':'mp4'}],None)[0]
    t=await_task(m,t['id']);assert t['status']=='COMPLETED';m.close()
    m=Manager(tmp_path)
    assert m.get(t['id'])['result']==t['result']
    incomplete=Task('interrupted','https://example.org/file?token=SECRET','example.org',status='DOWNLOADING')
    m.tasks[incomplete.id]=incomplete;m.store.save(incomplete)
    work=m.work_root/'recovery-1';work.mkdir();source=work/'converted.mp4';source.write_bytes((root/'sample.mp4').read_bytes())
    target=tmp_path/'recovered.mp4';os.link(source,target)
    from media_grabber.media import probe
    task=Task('recovery','','localhost',status='COMMITTING',commit={'source':str(source),'target':str(target),'probe':probe(source,{'video','audio'})})
    m.store.save(task)
    # Simulate abrupt process death by closing storage, not graceful Manager.close.
    m.pool.shutdown();m.store.close()
    m=Manager(tmp_path)
    try:
        assert m.get('recovery')['status']=='COMPLETED'
        assert m.get('interrupted')['status']=='INTERRUPTED'
        assert m.get('interrupted')['requires_source']
        assert b'SECRET' not in (tmp_path/'.history/tasks.sqlite3').read_bytes()
    finally:m.close()


@pytest.mark.integration
def test_active_conversion_and_queued_cancel(tmp_path,media_server,monkeypatch):
    _,root=media_server
    # A real long-lived tool process and descendant exercise process-group cancellation.
    bin_dir=tmp_path/'bin';bin_dir.mkdir();fake=bin_dir/'ffmpeg'
    fake.write_text('#!/bin/sh\nsleep 120 &\necho $! > "'+str(tmp_path/'child.pid')+'"\nwait\n');fake.chmod(0o700)
    monkeypatch.setenv('PATH',str(bin_dir)+os.pathsep+os.environ['PATH'])
    m=Manager(tmp_path/'out',concurrency=1)
    try:
        tasks=m.conversions([{'path':str(root/'sample.mp4'),'target':'mp4'}]*2,None)
        until=time.monotonic()+20
        while not (tmp_path/'child.pid').exists() and time.monotonic()<until:time.sleep(.02)
        assert (tmp_path/'child.pid').exists()
        m.cancel(tasks[1]['id']);assert m.get(tasks[1]['id'])['status']=='CANCELLED'
        start=time.monotonic();m.cancel(tasks[0]['id']);t=await_task(m,tasks[0]['id'],seconds=7)
        assert time.monotonic()-start<6 and t['status']=='CANCELLED'
        assert not list((tmp_path/'out').glob('*.mp4'))
        pid=int((tmp_path/'child.pid').read_text());until=time.monotonic()+2
        while time.monotonic()<until:
            try:os.kill(pid,0)
            except ProcessLookupError:break
            time.sleep(.02)
        else:raise AssertionError('tool descendant survived cancel')
    finally:m.close()


def test_database_single_owner_and_unknown_schema(tmp_path):
    from media_grabber.store import Store
    import sqlite3
    path=tmp_path/'tasks.sqlite3'
    store=Store(path)
    with pytest.raises(ValueError,match='另一个'):Store(path)
    store.close()
    db=sqlite3.connect(path);db.execute('PRAGMA user_version=99');db.close()
    before=path.read_bytes()
    with pytest.raises(ValueError,match='未知'):Store(path)
    assert path.read_bytes()==before


@pytest.mark.integration
def test_missing_output_reports_failure_not_stuck(tmp_path,media_server):
    _,root=media_server
    output=tmp_path/'target';output.mkdir()
    m=Manager(tmp_path/'app',concurrency=1)
    try:
        with m.lock:
            t=m.conversions([{'path':str(root/'sample.mp4'),'target':'mp4'}],str(output))[0]
            output.rmdir()
        t=await_task(m,t['id']);assert t['status']=='FAILED' and t['error']['code']=='ERR_OUTPUT_DIR'
    finally:m.close()


def test_doh_cname_ttl_and_mismatch(monkeypatch):
    import media_grabber.dns as dns
    dns._CACHE.clear()
    def query(host,kind):
        return {'Status':0,'Question':[{'name':host,'type':1 if kind=='A' else 28}],
                'Answer':([] if kind=='AAAA' else [{'name':host,'type':5,'data':'alias.example','TTL':0},
                        {'name':'alias.example','type':1,'data':'93.184.216.34','TTL':300}])}
    monkeypatch.setattr(dns,'query',query)
    assert dns.resolve_public('test.example')==('93.184.216.34',)
    assert dns._CACHE['test.example'][0]<=time.monotonic()
    monkeypatch.setattr(dns,'query',lambda *a:{'Status':0,'Question':[{'name':'wrong.example','type':1}]})
    with pytest.raises(OSError,match='不匹配'):dns.resolve_public('test.example')
