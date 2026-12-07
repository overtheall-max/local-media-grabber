"""Ephemeral native WK browser candidates; webpage input never becomes commands."""
from copy import deepcopy
from dataclasses import replace
import threading
import json
import re
import uuid
from urllib.parse import urlsplit

from .browser_proxy import BrowserProxy
from .media import MediaError
from .security import PolicyError
from .sniffer import media_kind
from .request_context import observed_headers


class NativeSniffer:
    def __init__(self, policy):
        self.policy = policy
        self.lock = threading.RLock()
        self.proxy = None
        self.candidates = {}
        self.notices = []

    def start(self):
        with self.lock:
            if not self.proxy:
                self.proxy = BrowserProxy(replace(self.policy, on_notice=self.notice))
            # WebKit can bypass proxies for localhost. Block such requests in the browser too.
            patterns = [r'^[a-z]+://localhost[:/]', r'^[a-z]+://[a-z0-9.-]+\.local(host)?[:/]',
                        r'^[a-z]+://[0-9.]+[:/]', r'^[a-z]+://\[', r'^[a-z]+://[a-z0-9-]+[:/]']
            rules = [{'trigger':{'url-filter':pattern},'action':{'type':'block'}} for pattern in patterns]
            for origin in sorted(self.policy.fixture_origins):
                rules.append({'trigger':{'url-filter':'^'+re.escape(origin)+'/'} ,'action':{'type':'ignore-previous-rules'}})
            return {**self.proxy.config, 'rules':json.dumps(rules), 'fixture_origins':sorted(self.policy.fixture_origins)}

    def notice(self, text):
        with self.lock:
            if text not in self.notices: self.notices.append(text)
            self.notices = self.notices[-5:]

    def snapshot(self):
        with self.lock:
            return {'state':'RUNNING' if self.proxy else 'STOPPED', 'mode':'native', 'error':None,
                    'host':'', 'notices':list(self.notices),
                    'candidates':[deepcopy(c['public']) for c in self.candidates.values()]}

    def analyze(self, entries, cookies, user_agent):
        with self.lock:
            if not self.proxy: raise MediaError('ERR_SOURCE_REQUIRED','请先打开嗅探浏览器')
            result = {}
            seen = set()
            for item in entries[:100]:
                url = item['url']
                try: self.policy.parse(url)
                except PolicyError: continue
                kind = media_kind(url, item.get('mime',''))
                if not kind or url in seen: continue
                seen.add(url)
                p = urlsplit(url)
                origin = p.scheme+'://'+p.netloc
                # Only retain cookies scoped to this actual media host/path.
                scoped = []
                for cookie in cookies:
                    domain = cookie['domain']
                    if domain.startswith('.'):
                        matches = p.hostname == domain[1:] or p.hostname.endswith(domain)
                    else: matches = p.hostname == domain
                    if matches and observed_headers({'origin':origin,'cookies':[cookie]},url).get('Cookie'):
                        scoped.append(cookie)
                headers = {'user-agent':user_agent}
                referer = item.get('referer','')
                try:
                    self.policy.parse(referer)
                    headers['referer'] = referer
                except PolicyError: pass
                # These headers came from a request to this URL, not arbitrary global page state.
                for key,value in item.get('headers',{}).items():
                    if key.lower() in ('authorization','origin','referer'): headers[key.lower()] = value
                duration = item.get('duration')
                title = item.get('title') or '网页媒体'
                context = {'origin':origin,'headers':headers,'cookies':scoped,'kind':kind,'title':title,'duration':duration}
                id_ = uuid.uuid4().hex
                public = {'id':id_,'title':title,'host':p.hostname,'type':kind.upper(),
                          'duration':duration,'status':'待解析格式','size':None}
                result[id_] = {'url':url,'context':context,'public':public}
            self.candidates = result
            return self.snapshot()

    def candidate(self, id_):
        with self.lock:
            if id_ not in self.candidates: raise MediaError('ERR_SOURCE_REQUIRED','候选已失效，请再次分析当前页面')
            return deepcopy(self.candidates[id_])

    def close(self):
        with self.lock:
            proxy,self.proxy=self.proxy,None
            self.candidates.clear(); self.notices.clear()
        if proxy: proxy.close()
