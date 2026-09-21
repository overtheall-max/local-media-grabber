"""Relocate bundle and deny development paths while running actual worker jobs."""
from pathlib import Path
import argparse
import json
import os
import shutil
import subprocess
import tempfile

CHECK = r'''
from pathlib import Path
import hashlib,json,os,subprocess,sys,time
from media_grabber.core import Manager, TERMINAL
from media_grabber.engine import Engine
from media_grabber.security import NetworkPolicy
from media_grabber.conversion import TARGETS
base=Path.cwd()
assert all(not p.startswith(('/opt/homebrew','/Library/Frameworks')) for p in sys.path)
blocked=[]
for path in json.loads(os.environ['DENIED_PATHS']):
    try: os.listdir(path)
    except PermissionError: blocked.append(path)
assert len(blocked)==3, blocked
sample=base/'sample.mp4'
subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=160x120:rate=12','-f','lavfi','-i','sine=frequency=600','-t','2','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(sample)],check=True)
m=Manager(base/'output',Engine(NetworkPolicy(dns_mode='auto')),database=base/'history.sqlite3')
def wait(id, states, timeout=180):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        t=m.get(id)
        with m.lock:
            if t['status'] in states and id not in m.active: return t
        time.sleep(.1)
    raise AssertionError(m.get(id))
try:
    jobs=m.conversions([{'path':str(sample),'target':fmt} for fmt in TARGETS], None)
    result=[wait(t['id'],TERMINAL) for t in jobs]
    assert all(t['status']=='COMPLETED' for t in result),result
    print('BUNDLED_CONVERSION_9=PASS',flush=True)
    url='https://test-videos.co.uk/vids/bigbuckbunny/mp4/h264/1080/Big_Buck_Bunny_1080_10s_1MB.mp4'
    t=wait(m.submit(url)['id'],TERMINAL|{'READY'})
    assert t['status']=='READY',t
    m.start(t['id'],[next(f['format_id'] for f in t['formats'] if f['supported'])])
    downloaded=wait(t['id'],TERMINAL)
    assert downloaded['status']=='COMPLETED',downloaded
    print('BUNDLED_PUBLIC_DOWNLOAD=PASS',flush=True)
    (base/'result.json').write_text(json.dumps({'denied_paths':blocked,'python':sys.executable,'conversions':result,'download':downloaded},ensure_ascii=False,indent=2))
finally:m.close()
restored=Manager(base/'output',Engine(),database=base/'history.sqlite3')
assert sum(t['status']=='COMPLETED' for t in restored.all())==10
restored.close()
print('BUNDLED_HISTORY_RESTART=PASS',flush=True)
'''


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--app',type=Path,required=True);args=parser.parse_args()
    root=args.app.resolve().parent
    work=Path(tempfile.mkdtemp(prefix='独立 App 验收 ',dir='/private/tmp'))
    moved=work/'移动后的 视频下载.app';shutil.copytree(args.app,moved,symlinks=True)
    c=moved/'Contents'; denied=[str(root),'/opt/homebrew','/Library/Frameworks/Python.framework']
    profile=work/'isolation.sb'
    profile.write_text('(version 1)\n(allow default)\n'+''.join('(deny file-read* (subpath '+json.dumps(p,ensure_ascii=False)+'))\n' for p in denied))
    script=work/'acceptance.py';script.write_text(CHECK)
    env={'HOME':str(Path.home()),'LANG':'en_US.UTF-8','PATH':str(c/'MacOS')+':/usr/bin:/bin',
         'PYTHONHOME':str(c/'Resources/python'),'PYTHONPATH':str(c/'Resources/app'),
         'PYTHONNOUSERSITE':'1','PYTHONSAFEPATH':'1','PYTHONDONTWRITEBYTECODE':'1',
         'DENIED_PATHS':json.dumps(denied)}
    print('RELOCATED_APP='+str(moved),flush=True)
    subprocess.run(['/usr/bin/sandbox-exec','-f',str(profile),str(c/'MacOS/python3'),str(script)],cwd=work,env=env,check=True)
    print('EVIDENCE='+str(work/'result.json'))

if __name__=='__main__':main()
