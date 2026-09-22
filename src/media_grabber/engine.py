from __future__ import annotations

import copy
import functools
import re
from pathlib import Path
from urllib.parse import urlsplit

from yt_dlp import YoutubeDL
from yt_dlp.downloader.http import HttpFD
from yt_dlp.downloader.dash import DashSegmentsFD
from yt_dlp.downloader.hls import HlsFD
from yt_dlp.version import __version__ as YTDLP_VERSION

from .media import MediaError
from .security import NetworkPolicy, handler_for

SUPPORTED = {'http', 'https', 'm3u8_native', 'm3u8', 'http_dash_segments'}
AUDIO_EXTS = {'m4a', 'mp3', 'aac', 'opus', 'ogg', 'wav', 'flac'}


class QuietLogger:
    # Do not retain third-party messages: they include signed URLs and headers.
    def debug(self, message): pass
    def info(self, message): pass
    def warning(self, message): pass
    def error(self, message): pass


class GuardedYDL(YoutubeDL):
    def __init__(self, policy, params, request_context=None):
        self.request_context = request_context
        self.policy = policy
        super().__init__(params)

    @functools.cached_property
    def _request_director(self):
        return self.build_request_director([handler_for(self.policy, self.request_context)])


def streams_for(fmt):
    streams = set()
    if fmt.get('vcodec') != 'none' and (fmt.get('vcodec') or fmt.get('ext') not in AUDIO_EXTS):
        streams.add('video')
    if fmt.get('acodec') != 'none' and (fmt.get('acodec') or fmt.get('ext') in AUDIO_EXTS):
        streams.add('audio')
    return streams


def audio_possible(fmt):
    return 'audio' in streams_for(fmt) or (fmt.get('acodec') is None and 'video' in streams_for(fmt))


def public_format(fmt):
    keys = ('format_id', 'ext', 'protocol', 'vcodec', 'acodec', 'width', 'height', 'fps', 'tbr', 'filesize', 'filesize_approx', 'language', 'format_note', 'language_preference')
    result = {key: fmt.get(key) for key in keys}
    result['format_id'] = str(fmt['format_id'])
    result['original_audio'] = bool(re.search(r'\boriginal\b', str(fmt.get('format_note') or ''), re.I))
    result['streams'] = sorted(streams_for(fmt))
    result['audio_possible'] = audio_possible(fmt)
    result['drm_state'] = 'CONFIRMED_DRM' if fmt.get('has_drm') is True else 'UNKNOWN'
    result['supported'] = fmt.get('protocol') in SUPPORTED and fmt.get('has_drm') is not True
    return result


class Engine:
    def __init__(self, policy=None, request_context=None):
        self.request_context = request_context or {}
        self.policy = policy or NetworkPolicy()

    def ydl(self, **overrides):
        params = {
            'quiet': True, 'no_warnings': True, 'logger': QuietLogger(), 'noplaylist': True,
            'extract_flat': 'in_playlist', 'skip_download': True, 'cachedir': False,
            'socket_timeout': 20, 'retries': 0, 'fragment_retries': 0, 'extractor_retries': 0,
            'proxy': '', 'js_runtimes': {}, 'remote_components': set(),
            'check_formats': False, 'allow_unplayable_formats': False,
        }
        params.update(overrides)
        return GuardedYDL(self.policy, params, self.request_context)

    def analyze(self, url):
        self.policy.parse(url)
        if self.request_context:
            return self.analyze_observed(url)
        try:
            with self.ydl() as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as primary:
            text = str(primary).lower()
            if any(word in text for word in ('drm', '403', '401', 'sign in', 'login', 'captcha', 'private', '本地', '私有')):
                raise
            try:
                with self.ydl() as ydl:
                    info = ydl.extract_info(url, download=False, force_generic_extractor=True)
            except Exception:
                raise primary
            if self.policy.on_notice:
                self.policy.on_notice('主解析路线不可用，已切换通用媒体解析路线')
        if not info:
            raise MediaError('ERR_UNSUPPORTED_SITE', '没有可解析的单视频')
        if info.get('_type') in ('playlist', 'multi_video') or 'entries' in info:
            raise MediaError('ERR_UNSUPPORTED_SITE', '请使用播放列表入口预览和勾选')
        if info.get('is_live') or info.get('live_status') in ('is_live', 'is_upcoming', 'post_live'):
            raise MediaError('ERR_UNSUPPORTED_SITE', 'V0.1 不支持直播或尚未完成的直播')
        if info.get('has_drm') is True:
            raise MediaError('ERR_DRM_DETECTED', '检测到 DRM，停止处理')
        formats = info.get('formats') or ([info] if info.get('url') else [])
        usable = []
        for index, fmt in enumerate(formats):
            if fmt.get('ext') == 'mhtml' or not fmt.get('url'):
                continue
            fmt.setdefault('format_id', str(index))
            fmt.setdefault('protocol', urlsplit(fmt['url']).scheme)
            if streams_for(fmt):
                usable.append(fmt)
        if not usable:
            raise MediaError('ERR_UNSUPPORTED_SITE', '未找到可选择的媒体格式')
        info['formats'] = usable
        return info

    def analyze_observed(self, url):
        kind = self.request_context['kind']
        title = self.request_context.get('title') or '网页媒体'
        with self.ydl() as ydl:
            if kind in ('hls', 'dash'):
                with ydl.urlopen(url) as response:
                    body = response.read(2_000_001)
                if len(body)>2_000_000:
                    raise MediaError('ERR_MANIFEST_INVALID','媒体清单过大')
                raw=body.decode('utf-8','strict')
                if re.search(r'ContentProtection|widevine|playready|skd:|KEYFORMAT=', raw, re.I):
                    raise MediaError('ERR_DRM_DETECTED','检测到媒体保护标记，停止下载')
                if kind=='hls' and re.search(r'#EXT-X-(?:SESSION-)?KEY:.*METHOD=(?!NONE)',raw):
                    raise MediaError('ERR_UNSUPPORTED_SITE','暂不支持加密 HLS')
                if kind=='dash' and re.search(r'type=["\']dynamic',raw):
                    raise MediaError('ERR_UNSUPPORTED_SITE','暂不支持直播清单')
                info=ydl.extract_info(url,download=False,force_generic_extractor=True)
                if not info or info.get('is_live') or 'entries' in info:
                    raise MediaError('ERR_UNSUPPORTED_SITE','暂不支持此媒体清单或直播')
                info['title']=title
                if info.get('has_drm') or any(f.get('has_drm') for f in info.get('formats',[])):
                    raise MediaError('ERR_DRM_DETECTED','检测到受保护格式，停止下载')
                return info
        # MIME-verified HTTP candidate: no guessed webpage extractor or signed URL title.
        fmt={'format_id':'observed','url':url,'ext':kind,'protocol':urlsplit(url).scheme}
        if kind in AUDIO_EXTS: fmt.update(vcodec='none')
        return {'id':'observed','title':title,'duration':self.request_context.get('duration'),'formats':[fmt]}

    def playlist(self, url, offset=0, limit=50):
        self.policy.parse(url)
        if not 0 <= offset < 1000 or not 1 <= limit <= 200:
            raise MediaError('ERR_INVALID_LIST', '列表分页超出范围')
        end = min(1000, offset + limit)
        with self.ydl(noplaylist=False, extract_flat='in_playlist', lazy_playlist=True,
                      playlist_items=f'{offset + 1}:{end}', ignoreerrors=True) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info or 'entries' not in info:
                raise MediaError('ERR_INVALID_LIST', '此地址没有播放列表')
            entries = []
            for index, item in enumerate(info['entries']):
                if len(entries) >= limit:
                    break
                item = item or {}
                source = item.get('url') or item.get('webpage_url') or ''
                if not source and item.get('formats'):
                    source = item['formats'][0].get('url') or ''
                if item.get('ie_key') == 'Youtube' and item.get('id'):
                    source = 'https://www.youtube.com/watch?v=' + item['id']
                try:
                    self.policy.parse(source)
                    available = item.get('availability') not in ('private', 'premium_only', 'subscriber_only', 'needs_auth')
                except ValueError:
                    source, available = '', False
                entries.append({'duration': item.get('duration'), 'ext': item.get('ext'), 'index': item.get('playlist_index') or offset + index + 1,
                                'title': str(item.get('title') or '不可用条目')[:500],
                                'source_url': source, 'available': available})
            return {'title': str(info.get('title') or '播放列表')[:500], 'entries': entries,
                    'has_more': len(entries) == limit and end < 1000, 'next_offset': end}

    def choose(self, info, policy):
        usable = [f for f in info['formats'] if public_format(f)['supported']]
        cap = policy.get('height', 720)
        language = policy.get('language', 'original')
        if policy.get('mode') == 'audio':
            candidates = [f for f in usable if audio_possible(f)]
            def language_matches(f):
                return (public_format(f)['original_audio'] if language == 'original' else
                        f.get('language') == language or str(f.get('language') or '').startswith(language + '-'))
            matching_audio = [f for f in candidates if language_matches(f)]
            # Unlabelled, single-language sources require no language guess.
            if not matching_audio and language == 'original' and candidates and all(not f.get('language') for f in candidates):
                matching_audio = candidates
            if not matching_audio:
                raise MediaError('ERR_NEEDS_SELECTION' if candidates else 'ERR_NO_AUDIO',
                                 '无法确定音轨语言，请手动选择' if candidates else '此来源没有可下载的音轨')
            audio = max(matching_audio, key=lambda f: (streams_for(f) == {'audio'},
                        f.get('abr') or f.get('tbr') or 0, f.get('protocol') in ('http', 'https')))
            return self.select(info, [str(audio['format_id'])])
        videos = [f for f in usable if 'video' in streams_for(f) and (f.get('height') or 0) <= cap]
        if not videos:
            raise MediaError('ERR_NEEDS_SELECTION', '没有符合分辨率上限的格式，请手动选择')
        def matching(f):
            if language == 'original':
                return public_format(f)['original_audio']
            return f.get('language') == language or str(f.get('language') or '').startswith(language + '-')
        audios = [f for f in usable if streams_for(f) == {'audio'} and matching(f)]
        combined = [f for f in videos if 'audio' in streams_for(f) and matching(f)]
        video_only = [f for f in videos if streams_for(f) == {'video'}]
        def video_rank(f):
            return (f.get('height') or 0, f.get('protocol') in ('http', 'https'),
                    str(f.get('vcodec') or '').startswith(('avc', 'h264')), f.get('tbr') or 0)
        if video_only and audios:
            video = max(video_only, key=video_rank)
            audio = max(audios, key=lambda f: f.get('tbr') or 0)
            return self.select(info, [str(video['format_id']), str(audio['format_id'])])
        if combined:
            video = max(combined, key=video_rank)
            return self.select(info, [str(video['format_id'])])
        # A genuinely video-only source needs no audio decision.
        if video_only and not any('audio' in streams_for(f) for f in usable):
            video = max(video_only, key=video_rank)
            return self.select(info, [str(video['format_id'])])
        raise MediaError('ERR_NEEDS_SELECTION', '无法确定所需音轨，请查看语言后手动选择')

    def select(self, info, ids):
        if not 1 <= len(ids) <= 2 or len(ids) != len(set(ids)):
            raise MediaError('ERR_INVALID_FORMAT', '请选择一个格式，或一个视频格式加一个音频格式')
        by_id = {str(f['format_id']): f for f in info['formats']}
        if any(i not in by_id for i in ids):
            raise MediaError('ERR_INVALID_FORMAT', '格式不属于本次解析结果，请重新分析')
        formats = [by_id[i] for i in ids]
        for fmt in formats:
            if fmt.get('has_drm') is True:
                raise MediaError('ERR_DRM_DETECTED', '所选格式受 DRM 保护')
            if fmt.get('protocol') not in SUPPORTED or not re.fullmatch(r'[a-zA-Z0-9]{1,8}', fmt.get('ext') or ''):
                raise MediaError('ERR_UNSUPPORTED_SITE', '首版无法安全处理此下载协议或容器')
        if len(formats) == 2:
            formats.sort(key=lambda f: 'video' not in streams_for(f))
            if streams_for(formats[0]) != {'video'} or streams_for(formats[1]) != {'audio'}:
                raise MediaError('ERR_INVALID_FORMAT', '组合必须是纯视频 + 纯音频；合一格式无需再加音轨')
        return formats

    def download(self, info, formats, work: Path, progress):
        paths = []
        with self.ydl() as ydl:
            for index, fmt in enumerate(formats):
                item = copy.deepcopy(fmt)
                item.update({'id': info.get('id', 'media'), 'title': info.get('title', 'media'),
                             'is_live': False, 'extractor_key': info.get('extractor_key')})
                item.setdefault('http_headers', info.get('http_headers') or {})
                proto = item['protocol']
                if proto in ('http', 'https'):
                    cls = HttpFD
                elif proto == 'http_dash_segments':
                    cls = DashSegmentsFD
                else:
                    # Freeze the exact manifest checked here, so HlsFD cannot re-fetch
                    # a changed manifest and fall back to unguarded FFmpeg networking.
                    with ydl.urlopen(item['url']) as res:
                        body = res.read(2_000_001)
                        item['url'] = res.url
                    if len(body) > 2_000_000:
                        raise MediaError('ERR_MANIFEST_INVALID', '清单过大')
                    manifest = body.decode('utf-8', 'strict')
                    if '#EXTM3U' not in manifest or '#EXT-X-ENDLIST' not in manifest:
                        raise MediaError('ERR_UNSUPPORTED_SITE', '仅支持已结束的普通 HLS 媒体清单')
                    if re.search(r'#EXT-X-(?:SESSION-)?KEY:.*METHOD=(?!NONE)', manifest):
                        raise MediaError('ERR_UNSUPPORTED_SITE', '首版不处理加密 HLS；未断言它一定是 DRM')
                    if not HlsFD.can_download(manifest, item):
                        raise MediaError('ERR_UNSUPPORTED_SITE', '该 HLS 特性超出安全原生下载范围')
                    item['hls_media_playlist_data'] = manifest
                    cls = HlsFD
                params = {'quiet': True, 'noprogress': True, 'retries': 0, 'fragment_retries': 0,
                          'skip_unavailable_fragments': False, 'continuedl': False,
                          'overwrites': False, 'concurrent_fragment_downloads': 1,
                          'external_downloader': 'native', 'hls_prefer_native': True}
                downloader = cls(ydl, params)
                downloader.add_progress_hook(lambda d, i=index: progress(i + 1, len(formats), d))
                dest = work / f'stream-{index}.{item["ext"]}'
                ok, _ = downloader.download(str(dest), item)
                if not ok:
                    raise MediaError('ERR_DOWNLOAD_FAILED', '引擎未完成下载')
                paths.append(dest)
        return paths
