"""Exercise relocated packaged Chromium and workers with a clean bundled runtime."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile

CHECK = r'''
from pathlib import Path
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
import functools,threading,time,subprocess,json,sys,os
from media_grabber.sniffer import Sniffer
from media_grabber.core import Manager,TERMINAL
from media_grabber.engine import Engine
from media_grabber.security import NetworkPolicy
base=Path.cwd()
assert all(not p.startswith(('/opt/homebrew','/Library/Frameworks')) for p in sys.path)
from playwright import async_api
assert '/移动后的 视频下载.app/' in str(Path(async_api.__file__))
subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=160x120:rate=12','-f','lavfi','-i','sine=frequency=600','-t','2','-c:v','libx264','-c:a','aac','sample.mp4'],check=True)
(base/'page.html').write_text('<title>Bundled browser acceptance</title><script>fetch("sample.mp4")</script>')
class Handler(SimpleHTTPRequestHandler):
    def log_message(self,*args):pass
server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(base)))
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
origin=f'http://127.0.0.1:{server.server_port}';policy=NetworkPolicy(frozenset({origin}))
s=Sniffer(policy,headless=True);m=Manager(base/'output',Engine(policy))
def wait(fn,predicate):
    until=time.monotonic()+60
    while time.monotonic()<until:
        value=fn()
        if predicate(value):return value
        time.sleep(.1)
    raise AssertionError(value)
try:
    s.start(origin+'/page.html');state=wait(s.snapshot,lambda x:x['state']=='ERROR' or bool(x['candidates']))
    assert state['state']!='ERROR',state
    c=s.candidate(state['candidates'][0]['id']);t=m.submit(c['url'],c['context'])
    t=wait(lambda:m.get(t['id']),lambda t:t['status'] in TERMINAL|{'READY'});assert t['status']=='READY',t
    m.start(t['id'],[t['formats'][0]['format_id']],mode='audio')
    t=wait(lambda:m.get(t['id']),lambda t:t['status'] in TERMINAL);assert t['status']=='COMPLETED',t
    assert t['result']['probe']['streams']==['audio']
    (base/'result.json').write_text(json.dumps({'python':sys.executable,'candidate':state,'result':t},ensure_ascii=False,indent=2))
    print('RELOCATED_BROWSER_AND_AUDIO_WORKER=PASS',flush=True)
finally:s.close();m.close();server.shutdown();server.server_close()
'''


def main():
    root=Path(__file__).resolve().parents[1]
    work=Path(tempfile.mkdtemp(prefix='V04 独立嗅探 ',dir='/private/tmp'))
    moved=work/'移动后的 视频下载.app';shutil.copytree(root/'视频下载.app',moved,symlinks=True)
    c=moved/'Contents'
    script=work/'check.py';script.write_text(CHECK)
    env={'HOME':str(Path.home()),'LANG':'en_US.UTF-8','PATH':str(c/'MacOS')+':/usr/bin:/bin',
         'PYTHONHOME':str(c/'Resources/python'),'PYTHONPATH':str(c/'Resources/app'),
         'PYTHONNOUSERSITE':'1','PYTHONSAFEPATH':'1','PYTHONDONTWRITEBYTECODE':'1'}
    print('RELOCATED_APP='+str(moved),flush=True)
    # An extra sandbox-exec profile conflicts with Chromium's own renderer sandbox.
    # Keep Chromium sandbox enabled; verify relocation, clean environment and package paths.
    subprocess.run([str(c/'MacOS/python3'),str(script)],cwd=work,env=env,check=True)
    print('EVIDENCE='+str(work/'result.json'))

if __name__=='__main__':main()
