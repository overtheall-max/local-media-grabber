"""One operation per process. Only the parent may publish a verified artifact."""
import json
from pathlib import Path
import sys

from .engine import Engine, public_format, streams_for
from .media import merge, remux, probe, extract_audio, MediaError
from .security import NetworkPolicy


def emit(kind, **values):
    print(json.dumps(dict(kind=kind, **values)), flush=True)


def main():
    body = json.loads(sys.stdin.readline())
    policy = NetworkPolicy(frozenset(body['policy']['fixture_origins']), body['policy']['dns_overrides'], body['policy']['dns_mode'],
                           on_notice=lambda message: emit('notice', message=message))
    engine = Engine(policy, body.get('request_context'))
    try:
        if body['operation'] == 'convert':
            from .conversion import inspect, convert
            info = inspect(body['source'])
            emit('local_metadata', value=info)
            emit('state', state='CONVERTING')
            def conversion_progress(done, total):
                emit('progress', value={'seconds': done, 'duration': total, 'fraction': min(.99, done / total)})
            candidate, verification, _ = convert(body['source'], body['target'], Path(body['work']), conversion_progress)
            emit('state', state='VERIFYING')
            emit('verified', candidate=candidate.name, probe=verification)
            return
        if body['operation'] == 'playlist':
            emit('playlist', value=engine.playlist(body['url'], body['offset'], body['limit']))
            return
        info = engine.analyze(body['url'])
        emit('metadata', title=str(info.get('title') or 'media')[:500], duration=info.get('duration'),
             formats=[public_format(f) for f in info['formats']])
        if body['operation'] == 'analyze':
            return
        ids = body.get('selection')
        if ids and body.get('signature'):
            current = {str(f['format_id']): public_format(f) for f in info['formats']}
            for previous in body['signature']:
                actual = current.get(previous['format_id'], {})
                if any(actual.get(k) != v for k, v in previous.items()):
                    raise MediaError('ERR_NEEDS_SELECTION', '格式或音轨信息已变化，请重新选择')
        formats = engine.select(info, ids) if ids else engine.choose(info, body.get('selection_policy') or {})
        emit('selected', ids=[str(f['format_id']) for f in formats])
        work = Path(body['work'])
        work.mkdir(mode=0o700)
        emit('state', state='DOWNLOADING')
        def progress(i, n, d):
            if d.get('status') in ('downloading', 'finished'):
                emit('progress', value={'stream': i, 'stream_count': n, 'bytes': d.get('downloaded_bytes', 0),
                     'total': d.get('total_bytes') or d.get('total_bytes_estimate'),
                     'estimated': not bool(d.get('total_bytes')), 'speed': d.get('speed'), 'eta': d.get('eta')})
        paths = engine.download(info, formats, work, progress)
        emit('state', state='POST_PROCESSING')
        audio_mode = body.get('mode', 'video') == 'audio'
        if audio_mode and (len(formats) != 1 or 'audio' not in probe(paths[0], set())['streams']):
            raise MediaError('ERR_NO_AUDIO', '此来源没有可下载的音轨')
        if audio_mode and ('video' in streams_for(formats[0]) or formats[0]['protocol'] in ('m3u8', 'm3u8_native')):
            emit('notice', message='已下载来源并提取音频为 M4A（AAC 192 kbps），最终文件不含视频')
            candidate = work / 'audio.m4a'
            extract_audio(paths[0], candidate)
        elif len(paths) == 2:
            candidate = work / 'merged.mkv'
            merge(paths[0], paths[1], candidate)
        elif formats[0]['protocol'] in ('m3u8', 'm3u8_native'):
            candidate = work / 'remuxed.mkv'
            remux(paths[0], candidate)
        else:
            candidate = paths[0]
        emit('state', state='VERIFYING')
        verification = probe(candidate, {'audio'} if audio_mode else set().union(*(streams_for(f) for f in formats)), info.get('duration'))
        if audio_mode and verification['streams'] != ['audio']:
            raise MediaError('ERR_VERIFY_FAILED', '仅音频产物校验失败，未发布文件')
        emit('verified', candidate=candidate.name, probe=verification)
    except Exception as exc:
        from .core import error_details
        code, message = error_details(exc)
        emit('error', code=code, message=message)


if __name__ == '__main__':
    main()
