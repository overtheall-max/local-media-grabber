"""Offline local media inspection and explicit conversion profiles."""
import json
from pathlib import Path
import subprocess

from .media import MediaError, run_tool, probe, DEMUXERS

TARGETS = ('mp4', 'mkv', 'mov', 'avi', 'webm', 'mp3', 'm4a', 'wav', 'flac', 'alac')
AUDIO = {'mp3', 'm4a', 'wav', 'flac', 'alac'}
EXTENSIONS = {'alac': 'm4a'}


def output_extension(target):
    return EXTENSIONS.get(target, target)


def inspect(path):
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise MediaError('ERR_LOCAL_FILE', '所选文件不存在或不是普通文件')
    raw = run_tool(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file', '-format_whitelist', DEMUXERS,
                    '-show_streams', '-show_format', '-of', 'json', str(path)], 'ERR_LOCAL_FILE', timeout=30)
    try:
        value = json.loads(raw)
        streams = [s for s in value['streams'] if s.get('codec_type') in ('video', 'audio') and
                   not s.get('disposition', {}).get('attached_pic')]
        duration = float(value.get('format', {}).get('duration') or 0)
        if not streams or duration <= 0:
            raise ValueError()
    except (ValueError, KeyError, TypeError) as exc:
        raise MediaError('ERR_LOCAL_FILE', '无法识别有效音视频或时长') from exc
    return {'path': str(path), 'filename': path.name, 'format': value['format'].get('format_name', '未知'),
            'duration': duration, 'bytes': path.stat().st_size,
            'streams': [{'type': s['codec_type'], 'codec': s.get('codec_name'), 'width': s.get('width'),
                         'height': s.get('height')} for s in streams]}


def convert(source, target, work, progress):
    if target not in TARGETS:
        raise MediaError('ERR_CONVERSION_FORMAT', '不支持该转换格式')
    info = inspect(source)
    kinds = {s['type'] for s in info['streams']}
    if ('audio' if target in AUDIO else 'video') not in kinds:
        raise MediaError('ERR_CONVERSION_STREAM', '输入缺少目标格式所需的音频或视频流')
    work.mkdir(mode=0o700)
    dest = work / ('converted.' + output_extension(target))
    args = ['ffmpeg', '-nostdin', '-v', 'error', '-n', '-protocol_whitelist', 'file',
            '-format_whitelist', DEMUXERS, '-i', info['path'], '-map_metadata', '-1', '-map_chapters', '-1']
    if target in AUDIO:
        args += ['-map', '0:a:0', '-vn', '-c:a',
                 {'mp3': 'libmp3lame', 'm4a': 'aac', 'wav': 'pcm_s16le', 'flac': 'flac', 'alac': 'alac'}[target]]
        if target in ('mp3', 'm4a'):
            args += ['-b:a', '192k']
        elif target == 'alac':
            args += ['-movflags', '+faststart']
    else:
        args += ['-map', '0:v:0', '-map', '0:a:0?', '-sn', '-dn']
        if target == 'mkv':
            args += ['-c', 'copy']
        elif target == 'webm':
            args += ['-c:v', 'libvpx-vp9', '-crf', '32', '-b:v', '0', '-deadline', 'good', '-cpu-used', '4', '-c:a', 'libopus']
        elif target == 'avi':
            args += ['-c:v', 'mpeg4', '-q:v', '4', '-c:a', 'libmp3lame']
        else:
            args += ['-c:v', 'libx264', '-preset', 'fast', '-crf', '20', '-pix_fmt', 'yuv420p',
                     '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart']
    args += ['-threads', '2', '-progress', 'pipe:1', '-nostats', str(dest)]
    # No network protocols accepted for local conversion; all input paths are positional args.
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as proc:
        for line in proc.stdout:
            key, _, value = line.strip().partition('=')
            if key == 'out_time_us':
                try:
                    progress(max(0, float(value) / 1_000_000), info['duration'])
                except ValueError:
                    pass
        if proc.wait():
            raise MediaError('ERR_CONVERSION_FAILED', 'FFmpeg 转换失败，原文件未改动；可尝试 MP4 或 MKV')
    expected = {'audio'} if target in AUDIO else kinds
    verification = probe(dest, expected, info['duration'])
    return dest, verification, info
