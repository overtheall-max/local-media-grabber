from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import unicodedata

# Files reaching FFmpeg must be media, not playlists that open other local files.
DEMUXERS = 'mov,matroska,webm,avi,flv,mpeg,mpegts,ogg,asf,mp3,wav,flac,aac,ac3,aiff'


class MediaError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def safe_title(title):
    s = unicodedata.normalize('NFC', str(title))
    s = re.sub(r'[/\\:\x00-\x1f\x7f]', '_', s).strip(' .')
    while len(s.encode('utf-8')) > 160:
        s = s[:-1]
    return s or 'media'


def run_tool(args, code, timeout=120):
    try:
        result = subprocess.run(args, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as e:
        raise MediaError(code, '媒体工具超时，未交付文件') from e
    if result.returncode:
        # Never expose raw stderr: it may contain sensitive metadata or a signed URL.
        raise MediaError(code, f'媒体工具失败（退出码 {result.returncode}）')
    return result.stdout


def probe(path: Path, expected: set[str], expected_duration=None):
    if not path.is_file() or path.is_symlink() or path.stat().st_size == 0:
        raise MediaError('ERR_VERIFY_FAILED', '产物不存在、为空或不是普通文件')
    raw = run_tool(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file', '-format_whitelist', DEMUXERS,
                    '-show_streams', '-show_format', '-of', 'json', str(path)], 'ERR_VERIFY_FAILED')
    try:
        info = json.loads(raw)
        streams = [s for s in info.get('streams', []) if not s.get('disposition', {}).get('attached_pic')]
        valid = {s['codec_type'] for s in streams
                 if s.get('codec_name') not in (None, 'unknown') and (
                     s.get('codec_type') == 'audio' and int(s.get('sample_rate', 0)) > 0
                     or s.get('codec_type') == 'video' and s.get('width', 0) > 0 and s.get('height', 0) > 0)}
        duration = float(info.get('format', {}).get('duration') or 0)
    except (ValueError, TypeError, KeyError) as e:
        raise MediaError('ERR_VERIFY_FAILED', 'ffprobe 返回无效媒体信息') from e
    if not valid or not expected <= valid or duration <= 0:
        raise MediaError('ERR_VERIFY_FAILED', '产物缺少预期有效媒体流或时长无效')
    if expected_duration and abs(duration - expected_duration) > max(2, expected_duration * .05):
        raise MediaError('ERR_VERIFY_FAILED', '产物时长与解析结果不一致')
    return {'streams': sorted(valid), 'duration': duration, 'bytes': path.stat().st_size,
            'format': info.get('format', {}).get('format_name')}


def merge(video: Path, audio: Path, target: Path):
    run_tool(['ffmpeg', '-nostdin', '-v', 'error', '-n', '-protocol_whitelist', 'file', '-format_whitelist', DEMUXERS,
              '-i', str(video), '-protocol_whitelist', 'file', '-format_whitelist', DEMUXERS, '-i', str(audio),
              '-map', '0:v:0', '-map', '1:a:0', '-c', 'copy', str(target)], 'ERR_FFMPEG_FAILED')


def remux(source: Path, target: Path):
    run_tool(['ffmpeg', '-nostdin', '-v', 'error', '-n', '-protocol_whitelist', 'file', '-format_whitelist', DEMUXERS,
              '-i', str(source), '-map', '0:v?', '-map', '0:a?', '-c', 'copy', str(target)], 'ERR_FFMPEG_FAILED')


def publish(source: Path, root: Path, title: str):
    stem = safe_title(title)
    ext = source.suffix
    if not re.fullmatch(r'\.[a-zA-Z0-9]{1,8}', ext):
        raise MediaError('ERR_VERIFY_FAILED', '媒体扩展名无效')
    for n in range(10000):
        name = f'{stem}{"" if n == 0 else f" ({n})"}{ext}'
        dest = root / name
        try:
            # Atomic no-clobber: unlike rename(), link() refuses existing targets.
            os.link(source, dest, follow_symlinks=False)
        except FileExistsError:
            continue
        return dest
    raise MediaError('ERR_PERMISSION_DENIED', '同名文件过多，无法安全保存')


def extract_audio(source: Path, target: Path):
    run_tool(['ffmpeg', '-nostdin', '-v', 'error', '-n', '-protocol_whitelist', 'file',
              '-format_whitelist', DEMUXERS,
              '-i', str(source), '-map', '0:a:0', '-vn', '-sn', '-dn',
              '-map_metadata', '-1', '-c:a', 'aac', '-b:a', '192k', str(target)],
             'ERR_FFMPEG_FAILED', timeout=3600)
