"""Constrain observed credentials to their original origin and cookie paths."""
import time
from urllib.parse import urlsplit


def observed_headers(context, url):
    p=urlsplit(url)
    if p.scheme+'://'+p.netloc != context.get('origin'): return {}
    result={k:v for k,v in context.get('headers',{}).items()
            if k.lower() in ('referer','origin','user-agent','authorization') and '\r' not in v and '\n' not in v}
    cookies=[]
    for c in context.get('cookies',[]):
        domain=c.get('domain','').lstrip('.')
        path=c.get('path','/')
        request_path=p.path or '/'
        if not (p.hostname==domain or p.hostname.endswith('.'+domain)): continue
        if request_path != path and not request_path.startswith(path.rstrip('/')+'/'): continue
        if c.get('secure') and p.scheme!='https': continue
        if c.get('expires',-1)>0 and c['expires']<time.time(): continue
        if any(ch in c.get('name','')+c.get('value','') for ch in '\r\n;'): continue
        cookies.append(c['name']+'='+c['value'])
    if cookies: result['Cookie']='; '.join(cookies)
    return result
