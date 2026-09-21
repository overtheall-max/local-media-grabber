"""Bounded DNS-over-HTTPS fallback. Never used to authorize private networks."""
import http.client
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
from urllib.parse import urlencode

_CACHE = {}
_LOCK = threading.Lock()


def public_name(host):
    host = host.lower().rstrip('.')
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        return (len(host) <= 253 and '.' in host
                and not host.endswith(('.local', '.localhost', '.internal', '.lan', '.home', '.test', '.invalid'))
                and all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', p) for p in host.split('.')))


def query(host, kind):
    conn = http.client.HTTPSConnection('cloudflare-dns.com', timeout=5,
                                     context=ssl.create_default_context(cafile='/etc/ssl/cert.pem'))
    conn._create_connection = lambda addr, timeout=5, source_address=None: socket.create_connection(('1.1.1.1', 443), timeout)
    try:
        conn.request('GET', '/dns-query?' + urlencode({'name': host, 'type': kind}),
                     headers={'Accept': 'application/dns-json'})
        response = conn.getresponse()
        raw = response.read(65537)
        if response.status != 200 or len(raw) > 65536:
            raise OSError('HTTPS DNS 响应无效')
        return json.loads(raw)
    finally:
        conn.close()


def resolve_public(host):
    host = host.lower().rstrip('.')
    if not public_name(host):
        raise OSError('HTTPS DNS 仅适用于公网域名')
    with _LOCK:
        cached = _CACHE.get(host)
        if cached and cached[0] > time.monotonic():
            return cached[1]
    ips, ttl = [], 300
    for kind, number in [('A', 1), ('AAAA', 28)]:
        name, seen = host, set()
        for _ in range(9):
            if name in seen:
                raise OSError('DNS CNAME 循环')
            seen.add(name)
            result = query(name, kind)
            if result.get('Status') != 0 or result.get('TC'):
                raise OSError('HTTPS DNS 查询失败')
            questions = result.get('Question', [])
            if not any(q.get('name', '').lower().rstrip('.') == name and q.get('type') == number for q in questions):
                raise OSError('DNS 问题不匹配')
            answers = result.get('Answer', [])
            chain = name
            for _ in range(9):
                cnames = [a for a in answers if a.get('type') == 5 and a.get('name', '').lower().rstrip('.') == chain]
                if not cnames:
                    break
                alias = cnames[0]['data'].lower().rstrip('.')
                ttl = min(ttl, max(0, int(cnames[0].get('TTL', 0))))
                if not public_name(alias) or alias in seen or len(seen) > 8:
                    raise OSError('DNS CNAME 链无效')
                chain = alias
                seen.add(chain)
            found = [a for a in answers if a.get('type') == number and a.get('name', '').lower().rstrip('.') == chain]
            for answer in found:
                ip = ipaddress.ip_address(answer['data'])
                if not ip.is_global or ip.version != (4 if number == 1 else 6):
                    raise OSError('HTTPS DNS 返回非公网地址')
                ttl = min(ttl, max(0, int(answer.get('TTL', 0))))
                ips.append(str(ip))
            if found or chain == name:
                break
            seen.discard(chain)
            name = chain
        else:
            raise OSError('DNS CNAME 过长')
    if not ips:
        raise OSError('HTTPS DNS 没有公网地址')
    value = tuple(dict.fromkeys(ips))
    with _LOCK:
        if len(_CACHE) >= 1000:
            _CACHE.clear()
        _CACHE[host] = time.monotonic() + ttl, value
    return value
