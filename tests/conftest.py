import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import threading

import pytest


@pytest.fixture(scope='session')
def media_server(tmp_path_factory):
    root = tmp_path_factory.mktemp('media')
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=24',
                    '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000', '-t', '2',
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(root / 'sample.mp4')], check=True)
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(root / 'sample.mp4'), '-an', '-c', 'copy', str(root / 'video.mp4')], check=True)
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(root / 'sample.mp4'), '-vn', '-c', 'copy', str(root / 'audio.m4a')], check=True)
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(root / 'sample.mp4'), '-c', 'copy',
                    '-f', 'dash', str(root / 'split.mpd')], check=True)
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(root / 'sample.mp4'), '-c', 'copy',
                    '-hls_time', '1', '-hls_playlist_type', 'vod', str(root / 'sample.m3u8')], check=True)

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_GET(self):
            if self.path == '/redirect':
                self.send_response(302)
                self.send_header('Location', 'http://127.0.0.1:1/private')
                self.end_headers()
            else:
                super().do_GET()
    server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Handler, directory=str(root)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f'http://127.0.0.1:{server.server_port}'
    yield origin, root
    server.shutdown()
    server.server_close()
    thread.join()
