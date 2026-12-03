"""Isolated MLX process. Run with the explicitly configured audio Python, never import in UI server."""
import json
import os
from pathlib import Path
import sys
import time
import resource

for key in ('HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE', 'HF_HUB_DISABLE_TELEMETRY'):
    os.environ[key] = '1'


def emit(**event):
    print('AUDIO_EVENT=' + json.dumps(event, ensure_ascii=False), flush=True)


def main():
    request = json.load(sys.stdin)
    cfg = request['voice']
    started = time.monotonic()
    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from mlx_audio.tts.utils import load_model
    model = load_model(cfg['model_path'])
    emit(type='loaded', load_seconds=round(time.monotonic() - started, 2))
    params = cfg.get('parameters', {})
    for segment in request['segments']:
        emit(type='start', id=segment['id'])
        begin = time.monotonic()
        mx.random.seed(int(params.get('seed', 42)))
        chunks, rate = [], None
        options = dict(text=segment['text'], language=cfg.get('language', 'Chinese'),
                       temperature=float(params.get('temperature', .7)),
                       max_tokens=int(params.get('max_tokens', 1600)), verbose=False)
        kind = cfg.get('model_kind', 'base')
        if kind == 'base':
            results = model.generate(**options, ref_audio=cfg['reference_audio'], ref_text=cfg['reference_text'])
        elif kind == 'custom_voice':
            results = model.generate_custom_voice(**options, speaker=cfg['speaker'], instruct=cfg.get('instruct') or None)
        elif kind == 'voice_design':
            results = model.generate_voice_design(**options, instruct=cfg['instruct'])
        else:
            raise ValueError('尚未接入该模型类型')
        for result in results:
            if result.token_count >= int(params.get('max_tokens', 1600)):
                raise ValueError('达到生成长度上限；请缩短本段后重做，未发布可能截断的音频。')
            mx.eval(result.audio)
            chunks.append(np.asarray(result.audio).reshape(-1))
            rate = result.sample_rate
        if not chunks or not rate:
            raise ValueError('模型没有生成音频')
        samples = np.concatenate(chunks)
        if not samples.size or not np.isfinite(samples).all():
            raise ValueError('模型生成的音频无效')
        dest = Path(segment['path'])
        partial = dest.with_suffix('.partial.wav')
        sf.write(str(partial), samples, rate, subtype='PCM_16')
        partial.replace(dest)
        emit(type='done', id=segment['id'], duration=round(len(samples) / rate, 3),
             seconds=round(time.monotonic() - begin, 2))
        del chunks, samples
        mx.clear_cache()
    emit(type='metrics', total_seconds=round(time.monotonic() - started, 2),
         peak_memory_mb=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 ** 2))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        emit(type='error', message=f'{type(exc).__name__}: {str(exc)[:400]}')
        sys.exit(1)
