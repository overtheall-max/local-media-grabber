"""Per-connection public-address policy; no global socket monkey patches."""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from yt_dlp.networking._urllib import HTTPHandler, RedirectHandler, UrllibRH


class PolicyError(ValueError):
    pass


@dataclass(frozen=True)
class NetworkPolicy:
    # Only supplied by Python test harness; deliberately absent from the CLI/API.
    fixture_origins: frozenset[str] = field(default_factory=frozenset)

    dns_overrides: dict[str, tuple[str, ...]] = field(default_factory=dict)
    dns_mode: str = "system"
    on_notice: object = field(default=None, compare=False, repr=False)

    def __post_init__(self):
        if self.dns_mode not in ("system", "auto"):
            raise PolicyError("未知 DNS 模式")
        for host, addresses in self.dns_overrides.items():
            if not host or not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
                raise PolicyError('指定地址必须全部为真实公网 IP')

    def parse(self, url: str):
        if not isinstance(url, str) or len(url) > 8192 or any(ord(c) < 33 for c in url):
            raise PolicyError('URL 包含空白、控制字符或过长')
        try:
            p = urllib.parse.urlsplit(url)
            if p.scheme not in ('http', 'https') or not p.hostname or p.username is not None or p.password is not None:
                raise ValueError()
            port = p.port or (443 if p.scheme == 'https' else 80)
            if not 1 <= port <= 65535:
                raise ValueError()
        except ValueError as e:
            raise PolicyError('仅支持无账号密码的 HTTP(S) URL') from e
        return p, port

    def connect(self, address, timeout=20, source_address=None, *, scheme='http'):
        host, port = address
        origin = f'{scheme}://{host}:{port}'
        allowed_fixture = origin in self.fixture_origins
        fallback_used = False
        override = self.dns_overrides.get(host.lower().rstrip('.'))
        if override:
            records = [(socket.AF_INET6 if ipaddress.ip_address(ip).version == 6 else socket.AF_INET,
                        socket.SOCK_STREAM, socket.IPPROTO_TCP, '', (ip, port)) for ip in override]
        else:
            try:
                records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
                fallback = not records or any(not ipaddress.ip_address(r[4][0].split('%')[0]).is_global for r in records)
            except socket.gaierror:
                if self.dns_mode != 'auto' or allowed_fixture:
                    raise
                records, fallback = [], True
            if fallback and self.dns_mode == 'auto' and not allowed_fixture:
                from .dns import public_name, resolve_public
                if public_name(host):
                    addresses = resolve_public(host)
                    fallback_used = True
                    records = [(socket.AF_INET6 if ':' in ip else socket.AF_INET, socket.SOCK_STREAM,
                                socket.IPPROTO_TCP, '', (ip, port)) for ip in addresses]
        # Validate all answers, then connect to those exact numeric addresses.
        for _, _, _, _, sockaddr in records:
            ip = ipaddress.ip_address(sockaddr[0].split('%')[0])
            if not ip.is_global and not (allowed_fixture and ip.is_loopback):
                raise PolicyError('禁止访问本地或私有网络地址')
        last = None
        for family, kind, proto, _, sockaddr in records:
            sock = socket.socket(family, kind, proto)
            try:
                sock.settimeout(timeout)
                if source_address:
                    sock.bind(source_address)
                sock.connect(sockaddr)
                if fallback_used and self.on_notice:
                    self.on_notice('系统解析不可用，已切换公网 DNS 路线')
                return sock
            except OSError as e:
                last = e
                sock.close()
        raise last or OSError('DNS 未返回可连接地址')


def handler_for(policy: NetworkPolicy, request_context=None):
    from .request_context import observed_headers
    request_context = request_context or {}
    class GuardedRedirect(RedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            target, _ = policy.parse(newurl)
            source = urllib.parse.urlsplit(req.full_url)
            if (source.scheme, source.netloc) != (target.scheme, target.netloc):
                # Never forward origin-bound credentials to a different origin.
                if req.data is not None:
                    raise PolicyError('拒绝向其他来源重定向请求正文')
                for key in list(req.headers):
                    if key.lower() in ('authorization', 'proxy-authorization', 'cookie'):
                        del req.headers[key]
            redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
            if redirected is not None and request_context:
                for key in list(redirected.headers):
                    if key.lower() in ('cookie','authorization','referer','origin'):
                        del redirected.headers[key]
                for key,value in observed_headers(request_context,newurl).items():
                    redirected.add_header(key,value)
            return redirected

    class GuardedHTTPHandler(HTTPHandler):
        def connection(self, base, scheme, *args, **kwargs):
            conn = base(*args, **kwargs)
            conn._create_connection = lambda address, timeout=20, source_address=None: policy.connect(
                address, timeout, source_address, scheme=scheme)
            return conn

        def http_open(self, req):
            policy.parse(req.full_url)
            return self.do_open(lambda *a, **kw: self.connection(http.client.HTTPConnection, 'http', *a, **kw), req)

        def https_open(self, req):
            policy.parse(req.full_url)
            return self.do_open(lambda *a, **kw: self.connection(http.client.HTTPSConnection, 'https', *a, **kw),
                                req, context=self._context)

    class GuardedRH(UrllibRH):
        _SUPPORTED_URL_SCHEMES = ('http', 'https')
        _SUPPORTED_PROXY_SCHEMES = ()

        def _create_instance(self, proxies, cookiejar, legacy_ssl_support=None):
            # No environment proxies: a proxy would resolve/connect outside this policy.
            opener = urllib.request.OpenerDirector()
            ctx = ssl.create_default_context(cafile='/etc/ssl/cert.pem')
            for handler in (
                GuardedHTTPHandler(context=ctx),
                urllib.request.HTTPCookieProcessor(cookiejar),
                urllib.request.UnknownHandler(), urllib.request.HTTPDefaultErrorHandler(),
                urllib.request.HTTPErrorProcessor(), GuardedRedirect(),
            ):
                opener.add_handler(handler)
            opener.addheaders = []
            return opener

        def _send(self, request):
            policy.parse(request.url)
            if request_context:
                for key in list(request.headers):
                    if key.lower() in ('cookie','authorization','referer','origin'):
                        del request.headers[key]
                request.headers.update(observed_headers(request_context, request.url))
            return super()._send(request)

    return GuardedRH


def parse_resolves(entries):
    """Explicit per-host numeric addresses, never a private-address exception."""
    result = {}
    for entry in entries:
        try:
            host, ips = entry.split('=', 1)
            host = host.strip().lower().rstrip('.')
            if not host or any(c in host for c in '/:@?# '):
                raise ValueError()
            addresses = tuple(str(ipaddress.ip_address(ip.strip())) for ip in ips.split(','))
            if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
                raise ValueError()
        except ValueError as e:
            raise PolicyError('--resolve 格式为 HOST=公网IP[,公网IP]，不能指定私网或保留地址') from e
        result[host] = addresses
    return result
