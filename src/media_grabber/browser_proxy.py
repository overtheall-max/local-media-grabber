"""Authenticated CONNECT proxy; TLS remains end-to-end in Chromium."""
import base64
import hmac
import secrets
import select
import socket
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, urlunsplit


class BrowserProxy:
    def __init__(self, policy):
        self.policy = policy
        self.username, self.password = 'browser', secrets.token_urlsafe(32)
        self.sockets = set()
        self.lock = threading.Lock()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'
            def log_message(self, *args): pass
            def setup(self):
                super().setup()
                self.connection.settimeout(30)
            def authorized(self):
                expected = 'Basic ' + base64.b64encode((owner.username+':'+owner.password).encode()).decode()
                if hmac.compare_digest(self.headers.get('Proxy-Authorization', ''), expected): return True
                self.send_response(407); self.send_header('Proxy-Authenticate', 'Basic realm="media"')
                self.send_header('Content-Length', '0'); self.end_headers(); return False
            def relay(self, remote):
                with owner.lock: owner.sockets.update((remote, self.connection))
                try:
                    while True:
                        readable, _, _ = select.select([self.connection, remote], [], [], 30)
                        if not readable: break
                        for source in readable:
                            data = source.recv(65536)
                            if not data: return
                            (remote if source is self.connection else self.connection).sendall(data)
                finally:
                    with owner.lock:
                        owner.sockets.discard(remote); owner.sockets.discard(self.connection)
                    remote.close()
            def do_CONNECT(self):
                if not self.authorized(): return
                try:
                    p, port = owner.policy.parse('https://' + self.path)
                    if p.path or p.query or p.fragment: raise ValueError()
                    remote = owner.policy.connect((p.hostname, port), scheme='https')
                except Exception:
                    self.send_error(403, 'Destination unavailable'); return
                self.send_response(200); self.end_headers()
                self.relay(remote); self.close_connection = True
            def forward(self):
                if not self.authorized(): return
                try:
                    p, port = owner.policy.parse(self.path)
                    if p.scheme != 'http' or self.headers.get('Transfer-Encoding'): raise ValueError()
                    length = int(self.headers.get('Content-Length', '0'))
                    if not 0 <= length <= 8*1024*1024: raise ValueError()
                    remote = owner.policy.connect((p.hostname, port), scheme='http')
                except Exception:
                    self.send_error(403, 'Destination unavailable'); return
                target = urlunsplit(('', '', p.path or '/', p.query, ''))
                lines = [f'{self.command} {target} HTTP/1.1', 'Host: '+p.netloc, 'Connection: close']
                for k, v in self.headers.items():
                    if k.lower() not in ('host','connection','proxy-connection','proxy-authorization','upgrade','keep-alive'):
                        lines.append(k+': '+v)
                try:
                    remote.sendall(('\r\n'.join(lines)+'\r\n\r\n').encode('latin1'))
                    if length: remote.sendall(self.rfile.read(length))
                    self.relay(remote)
                finally: remote.close()
                self.close_connection = True
            do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = forward

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def config(self):
        return {'server': f'http://127.0.0.1:{self.server.server_port}', 'username':self.username, 'password':self.password}

    def close(self):
        self.server.shutdown(); self.server.server_close()
        with self.lock:
            for s in self.sockets:
                try: s.shutdown(socket.SHUT_RDWR)
                except OSError: pass
                s.close()
        self.thread.join(timeout=2)
