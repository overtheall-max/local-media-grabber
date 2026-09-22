"""Disposable UI acceptance server; never opens the user's database or profile."""
from pathlib import Path
import functools
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
import subprocess,tempfile,threading
import uvicorn
import media_grabber.sniffer as sniff_module
from media_grabber.app import create_app
from media_grabber.core import Manager
from media_grabber.engine import Engine
from media_grabber.security import NetworkPolicy

root=Path(tempfile.mkdtemp(prefix='sniff-ui-'))
subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=24','-f','lavfi','-i','sine=frequency=440','-t','2','-c:v','libx264','-c:a','aac',str(root/'sample.mp4')],check=True)
(root/'page.html').write_text('<meta charset="utf-8"><title>网页嗅探验收</title><video controls autoplay muted></video><script>document.querySelector("video").src="sample.mp4"</script>')
class Handler(SimpleHTTPRequestHandler):
    def log_message(self,*args):pass
server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(root)))
threading.Thread(target=server.serve_forever,daemon=True).start()
origin=f'http://127.0.0.1:{server.server_port}'
original=sniff_module.Sniffer
class FixtureSniffer(original):
    def __init__(self,policy):super().__init__(policy,headless=True)
sniff_module.Sniffer=FixtureSniffer
m=Manager(root/'output',Engine(NetworkPolicy(frozenset({origin}))))
print('PAGE='+origin+'/page.html',flush=True)
print('OUTPUT='+str(root/'output'),flush=True)
try:uvicorn.run(create_app(m,'http://127.0.0.1:8768','disposable-sniff-ui'),host='127.0.0.1',port=8768,log_level='warning')
finally:server.shutdown();server.server_close()
