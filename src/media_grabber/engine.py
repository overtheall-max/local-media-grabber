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
    def __init__(self, policy, params):
        self.policy = policy
        super().__init__(params)

    @functools.cached_property
    def _request_director(self):
        return self.build_request_director([handler_for(self.policy)])


def streams_for(fmt):
    streams = set()
    if fmt.get('vcodec') != 'none' and (fmt.get('vcodec') or fmt.get('ext') not in AUDIO_EXTS):
        streams.add('video')
    if fmt.get('acodec') != 'none' and (fmt.get('acodec') or fmt.get('ext') in AUDIO_EXTS):
        streams.add('audio')
    return streams


def public_format(fmt):
    keys = ('format_id', 'ext', 'protocol', 'vcodec', 'acodec', 'width', 'height', 'fps', 'tbr', 'filesize', 'filesize_approx')
    result = {key: fmt.get(key) for key in keys}
    result['format_id'] = str(fmt['format_id'])
    result['streams'] = sorted(streams_for(fmt))
    result['drm_state'] = 'CONFIRMED_DRM' if fmt.get('has_drm') is True else 'UNKNOWN'
    result['supported'] = fmt.get('protocol') in SUPPORTED and fmt.get('has_drm') is not True
    return result


class Engine:
    def __init__(self, policy=None):
        self.policy = policy or NetworkPolicy()

    def ydl(self):
        return GuardedYDL(self.policy, {
            'quiet': True, 'no_warnings': True, 'logger': QuietLogger(), 'noplaylist': True,
            'extract_flat': 'in_playlist', 'skip_download': True, 'cachedir': False,
            'socket_timeout': 20, 'retries': 0, 'fragment_retries': 0, 'extractor_retries': 0,
            'proxy': '', 'js_runtimes': {}, 'remote_components': set(),
            'check_formats': False, 'allow_unplayable_formats': False,
        })

    def analyze(self, url):
        self.policy.parse(url)
        with self.ydl() as ydl:
            info = ydl.extract_info(url, download=False)
        if not info:
            raise MediaError('ERR_UNSUPPORTED_SITE', '没有可解析的单视频')
        if info.get('_type') in ('playlist', 'multi_video') or 'entries' in info:
            raise MediaError('ERR_UNSUPPORTED_SITE', 'V0.1 不支持播放列表，请输入单视频 URL')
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
