"""Native WK acceptance fixture, isolated from user data; prints disposable app URL."""
from pathlib import Path
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import subprocess, tempfile, threading
import uvicorn
from media_grabber.app import create_app
from media_grabber.core import Manager
from media_grabber.engine import Engine
from media_grabber.security import NetworkPolicy
root=Path(tempfile.mkdtemp(prefix='native-sniff-'))
subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=24','-f','lavfi','-i','sine=frequency=440','-t','3','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(root/'sample.mp4')],check=True)
subprocess.run(['ffmpeg','-v','error','-i',str(root/'sample.mp4'),'-vn','-c','copy',str(root/'audio.m4a')],check=True)
(root/'watch').write_text('''<meta charset="utf-8"><title>已登录 · 内嵌嗅探验收</title><h1>已登录：音视频验收</h1><p>这是3秒测试样本，不是QQ歌曲。</p><video src="/sample.mp4" controls width="420"></video><audio src="/audio.m4a" controls></audio><p><a href="/second">前往第二页</a> <a href="/popup" target="_blank">打开登录弹窗</a></p>''')
class Handler(SimpleHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        if self.path in ('/','/second','/popup'):
            text={'/':'<h1>内嵌浏览器登录验收</h1><a href="/login">登录测试会话</a>', '/second':'<h1>第二页</h1><a href="/watch">返回媒体页面</a>', '/popup':'<h1>登录弹窗正常</h1><button onclick="window.close()">关闭弹窗</button>'}[self.path]
            body=('<meta charset="utf-8">'+text).encode();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);return
        if self.path=='/login':
            self.send_response(302);self.send_header('Set-Cookie','native_session=fixture-only; Path=/; HttpOnly');self.send_header('Location','/watch');self.send_header('Content-Length','0');self.end_headers();return
        if self.path in ('/watch','/sample.mp4','/audio.m4a') and 'native_session=fixture-only' not in self.headers.get('Cookie',''):
            self.send_response(403);self.send_header('Content-Length','0');self.end_headers();return
        super().do_GET()
    def guess_type(self,path):return 'text/html; charset=utf-8' if path.endswith('/watch') else super().guess_type(path)
server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(root)))
threading.Thread(target=server.serve_forever,daemon=True).start()
origin=f'http://127.0.0.1:{server.server_port}'
# WK uses CONNECT for both schemes. Trust only this disposable fixture endpoint.
policy=NetworkPolicy(frozenset({origin,origin.replace('http:','https:')}))
m=Manager(root/'output',Engine(policy))
print('PAGE='+origin+'/',flush=True);print('OUTPUT='+str(root/'output'),flush=True)
try:uvicorn.run(create_app(m,'http://127.0.0.1:8768','disposable-native-ui'),host='127.0.0.1',port=8768,log_level='warning')
finally:server.shutdown();server.server_close()
