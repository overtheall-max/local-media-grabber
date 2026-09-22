import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
import pytest

from media_grabber.sniffer import Sniffer, media_kind
from media_grabber.security import NetworkPolicy, handler_for, PolicyError
from media_grabber.request_context import observed_headers
from media_grabber.engine import Engine
from media_grabber.core import Manager, TERMINAL
from media_grabber.media import probe, MediaError


def wait_for(fn, predicate, seconds=45):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        value=fn()
        if predicate(value):return value
        time.sleep(.05)
    raise AssertionError(value)


def test_detection_and_context_scope():
    assert media_kind('https://example.org/stream?token=private','video/mp4')=='mp4'
    assert media_kind('https://example.org/chunk.m4s','video/mp4') is None
    assert media_kind('https://example.org/video?range=0-1024','video/mp4') is None
    assert media_kind('https://example.org/image.mp4','image/png') is None
    ctx={'origin':'https://example.org','headers':{'authorization':'secret','referer':'https://example.org/watch'},
         'cookies':[{'domain':'example.org','path':'/media','secure':True,'name':'sid','value':'test'}]}
    assert observed_headers(ctx,'https://example.org/media/a')['Cookie']=='sid=test'
    assert 'Cookie' not in observed_headers(ctx,'https://example.org/mediabad/a')
    assert observed_headers(ctx,'https://other.example/a')=={}
    assert observed_headers(ctx,'http://example.org/media/a')=={}


@pytest.fixture
def browser_site(media_server):
    _,root=media_server
    calls=[]
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            calls.append((self.path,dict(self.headers)))
            if self.path=='/page':
                body=b'''<title>Sniff fixture</title><script>
                for(const u of ['/sample.mp4','/sample.m3u8','/split.mpd','/audio.m4a','/noise.png'])fetch(u);
                fetch('/sample.mp4');
                </script>'''
                self.send_response(200);self.send_header('Content-Type','text/html');self.send_header('Set-Cookie','session=fixture-secret; Path=/');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);return
            if self.path!='/noise.png' and ('session=fixture-secret' not in self.headers.get('Cookie','') or not self.headers.get('Referer','').endswith('/page')):
                self.send_response(403);self.send_header('Content-Length','0');self.end_headers();return
            if self.path=='/noise.png':
                self.send_response(200);self.send_header('Content-Type','image/png');self.send_header('Content-Length','0');self.end_headers();return
            super().do_GET()
    server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(root)))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    origin=f'http://127.0.0.1:{server.server_port}'
    yield origin,root,calls
    server.shutdown();server.server_close();thread.join()


def test_real_browser_context_downloads_and_restart(tmp_path,browser_site):
    origin,root,calls=browser_site
    policy=NetworkPolicy(frozenset({origin}))
    sniff=Sniffer(policy,headless=True);m=Manager(tmp_path,Engine(policy))
    try:
        sniff.start(origin+'/page')
        state=wait_for(sniff.snapshot,lambda s:s['state']=='ERROR' or len(s['candidates'])==4)
        assert state['state']!='ERROR',state
        assert len(state['candidates'])==4,state
        assert 'fixture-secret' not in json.dumps(state)
        for public in state['candidates']:
            candidate=sniff.candidate(public['id'])
            t=m.submit(candidate['url'],candidate['context'])
            t=wait_for(lambda:m.get(t['id']),lambda t:t['status'] in TERMINAL|{'READY'})
            assert t['status']=='READY',t
            mode='audio' if public['type']=='M4A' else 'video'
            selected=t['formats'] if public['type']=='DASH' else Engine().choose({'formats':t['formats']},{'mode':mode,'language':'original'})
            m.start(t['id'],[f['format_id'] for f in selected],mode=mode)
            t=wait_for(lambda:m.get(t['id']),lambda t:t['status'] in TERMINAL)
            assert t['status']=='COMPLETED',t
            assert probe(Path(t['result']['path']),{'audio' if mode=='audio' else 'video'})
        assert all('Cookie' not in json.dumps(t.snapshot()) for t in m.tasks.values())
        raw=m.store.db.execute('SELECT snapshot,source FROM downloads').fetchall()
        assert all(source is None for _,source in raw)
        assert 'fixture-secret' not in json.dumps(raw)
        sniff.stop();wait_for(sniff.snapshot,lambda s:s['state']=='STOPPED')
        assert sniff.snapshot()['candidates']==[]
    finally:sniff.close();m.close()
    m=Manager(tmp_path)
    try:
        assert len(m.tasks)==4
        assert all(t.snapshot()['requires_source'] for t in m.tasks.values())
    finally:m.close()


def test_browser_rejects_local_target():
    s=Sniffer(NetworkPolicy(),headless=True)
    try:
        s.start('http://127.0.0.1:1/')
        result=wait_for(s.snapshot,lambda s:s['state'] not in ('STARTING','STOPPED'))
        assert result['state']=='ERROR',result
    finally:s.close()


@pytest.mark.parametrize('name,body',[('locked.mpd','<MPD><ContentProtection/></MPD>'),('locked.m3u8','#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,KEYFORMAT="com.apple.streamingkeydelivery"')])
def test_manifest_protection(media_server,name,body):
    origin,root=media_server;(root/name).write_text(body)
    engine=Engine(NetworkPolicy(frozenset({origin})),{'kind':'dash' if name.endswith('mpd') else 'hls','origin':origin})
    with pytest.raises(MediaError,match='保护'):engine.analyze(origin+'/'+name)


def test_stop_during_start(media_server):
    origin,_=media_server;s=Sniffer(NetworkPolicy(frozenset({origin})),headless=True)
    try:
        s.start(origin+'/sample.mp4');s.stop()
        wait_for(s.snapshot,lambda s:s['state']=='STOPPED',seconds=15)
        assert s.snapshot()['candidates']==[]
    finally:s.close()


def test_redirect_does_not_leak_context(media_server):
    origin,root=media_server
    received=[]
    class Redirect(SimpleHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            received.append(dict(self.headers));self.send_response(302);self.send_header('Location',origin+'/audio.m4a');self.end_headers()
    server=ThreadingHTTPServer(('127.0.0.1',0),Redirect);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    first=f'http://127.0.0.1:{server.server_port}'
    # Instrument policy-bound request handler at destination through a distinct observer server.
    dest_headers=[]
    class Destination(SimpleHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            dest_headers.append(dict(self.headers));self.send_response(200);self.end_headers();self.wfile.write(b'ok')
    dest=ThreadingHTTPServer(('127.0.0.1',0),Destination);dt=threading.Thread(target=dest.serve_forever,daemon=True);dt.start()
    origin=f'http://127.0.0.1:{dest.server_port}'
    ctx={'origin':first,'headers':{'authorization':'secret','referer':first+'/page'},'cookies':[{'name':'s','value':'secret','domain':'127.0.0.1','path':'/'}]}
    try:
        e=Engine(NetworkPolicy(frozenset({first,origin})),ctx)
        with e.ydl() as y:
            with y.urlopen(first+'/redirect') as r:assert r.read()==b'ok'
        assert received[0].get('Authorization')=='secret'
        assert received[0].get('Cookie')=='s=secret'
        assert not any(k.lower() in ('cookie','authorization','referer','origin') for k in dest_headers[0])
    finally:
        server.shutdown();server.server_close();thread.join();dest.shutdown();dest.server_close();dt.join()
