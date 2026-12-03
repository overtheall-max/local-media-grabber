"""Local ASR: revise a growing utterance, retain uncertain speech, no disk audio."""
import base64
import json
import os
import re
import sys
import time
for key in ('HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE','HF_HUB_DISABLE_TELEMETRY'): os.environ[key]='1'

def emit(**data): print('DICTATION_EVENT='+json.dumps(data,ensure_ascii=False),flush=True)
def value(result,key,default=None):
    return result.get(key,default) if isinstance(result,dict) else getattr(result,key,default)

def transcript_language(detected, selected=''):
    """Qwen returns one language per segment; Whisper returns a string."""
    if selected:return selected
    try:
        from .recognition import LANGUAGES
    except ImportError:
        from recognition import LANGUAGES
    names={v.casefold():k for k,v in LANGUAGES.items()}
    names.update({k:k for k in LANGUAGES})
    candidates=detected if isinstance(detected,(list,tuple)) else [detected]
    for candidate in candidates:
        if isinstance(candidate,str):
            code=names.get(candidate.strip().casefold())
            if code:return code
    return ''

def accepted_text(result):
    """Confidence is a review signal, not authority to delete spoken words."""
    segments=value(result,'segments',[]) or []
    text=value(result,'text','') or ''.join(s.get('text','') for s in segments)
    uncertain=any(s.get('avg_logprob',0)<-1 or s.get('compression_ratio',0)>2.4 or s.get('no_speech_prob',0)>.6 for s in segments)
    return text.strip(), ('这句置信度较低，文字已保留，请核对' if uncertain else '')

def score(result):
    segments=value(result,'segments',[]) or []
    if not accepted_text(result)[0]: return -100
    if not segments:return -10
    return sum(s.get('avg_logprob',-1)-max(0,s.get('compression_ratio',0)-2.4)*.4 for s in segments)/len(segments)

def natural_text(result, ending, language):
    text,_=accepted_text(result)
    words=[w for s in value(result,'segments',[]) or [] for w in s.get('words',[]) if w.get('word','').strip()]
    chinese=language in ('zh','yue','ja')
    terminal='。' if chinese else '.'
    comma='，' if chinese else ','
    # Incomplete word alignment must never drop unaligned words or segments.
    lexical=lambda value:re.sub(r'[\W_]+','',value,flags=re.UNICODE)
    if words and lexical(''.join(w['word'] for w in words))==lexical(text):
        pieces=[];previous_end=None
        for word in words:
            gap=max(0,word.get('start',0)-(previous_end or 0)) if previous_end is not None else 0
            if pieces and gap>=.55:
                tail=''.join(pieces).rstrip()
                if tail and tail[-1] not in '，。！？；：、,.!?;:…\"”’)]）':
                    pieces.append(terminal if gap>=1.0 else comma)
                if gap>=1.8:pieces.append('\n\n')
                elif not chinese:pieces.append(' ')
            pieces.append(word['word'])
            previous_end=word.get('end',word.get('start',0))
        text=''.join(pieces).strip()
    # Never add a full stop just because a transport window reached its limit.
    if text and ending in ('silence','stop') and text[-1] not in '，。！？；：、,.!?;:…\"”’)]）':
        text+=('？' if language in ('zh','yue') and re.search('[吗呢么]$',text) else terminal)
    if language in ('zh','yue'):
        for ascii_mark,full_mark in [(',', '，'),('?', '？'),('!', '！'),(';', '；')]:
            text=re.sub(r'(?<=[\u3400-\u9fff])'+re.escape(ascii_mark),full_mark,text)
    return text

def vocabulary_prompt(text, tokenizer, budget):
    terms=list(dict.fromkeys(t.strip() for t in re.split(r'[\n\r,，、;；]+',text) if t.strip()))
    selected=[]
    for term in terms:
        candidate='，'.join(selected+[term])
        if len(tokenizer.encode(' '+candidate))<=budget:selected.append(term)
    prompt='，'.join(selected)
    note=(f'词表已载入 {len(selected)}/{len(terms)} 条，{len(tokenizer.encode(" "+prompt)) if prompt else 0}/{budget} tokens'
          +(f'；超限 {len(terms)-len(selected)} 条未使用，请按主题拆分词表。' if len(selected)<len(terms) else '。')) if terms else '未使用词表'
    return prompt,note

def zipformer_hotwords(terms, tokens):
    """This model uses single-character pieces plus UTF-8 byte fallback."""
    encoded=[];accepted=[];rejected=[]
    for term in terms:
        pieces=[]
        for char in term:
            if char.isspace():
                if pieces and pieces[-1]!='▁':pieces.append('▁')
            elif char in tokens:pieces.append(char)
            else:pieces.extend(f'<0x{byte:02X}>' for byte in char.encode('utf-8'))
        if not pieces or not all(p in tokens for p in pieces):rejected.append(term);continue
        accepted.append(term);encoded.append(' '.join(pieces))
        # SentencePiece may include the boundary marker in the initial character.
        if '▁'+pieces[0] in tokens:encoded.append(' '.join(['▁'+pieces[0]]+pieces[1:]))
        elif '▁' in tokens:encoded.append(' '.join(['▁']+pieces))
    return encoded,accepted,rejected

def main():
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import numpy as np
    from recognition import LANGUAGES
    from speech_activity import SpeechActivity
    cfg=json.loads(sys.stdin.readline());engine=cfg.get('engine','whisper')
    root=Path(cfg.get('resources') or Path(cfg['model']).parent)
    begin=time.monotonic();vad=SpeechActivity(cfg.get('vad_model') or root/'silero_vad.onnx')
    terms=list(dict.fromkeys(t.strip() for t in re.split(r'[\n\r,，、;；]+',cfg.get('prompt','')) if t.strip()))
    punctuation=None;hotwords=[]
    if engine=='zipformer':
        import sherpa_onnx as sherpa
        import tempfile
        path=Path(cfg['model'])
        tokens={line.rsplit(maxsplit=1)[0] for line in (path/'tokens.txt').read_text().splitlines()}
        encoded,hotwords,rejected=zipformer_hotwords(terms,tokens)
        # The API consumes tokenized phrases, not the source TXT verbatim.
        with tempfile.NamedTemporaryFile(mode='w+',suffix='.txt') as file:
            file.write('\n'.join(encoded));file.flush()
            model=sherpa.OnlineRecognizer.from_transducer(tokens=str(path/'tokens.txt'),
                encoder=str(path/'encoder.int8.onnx'),decoder=str(path/'decoder.onnx'),joiner=str(path/'joiner.int8.onnx'),
                num_threads=2,model_type='zipformer2',decoding_method='modified_beam_search' if hotwords else 'greedy_search',
                hotwords_file=file.name if hotwords else '',modeling_unit='cjkchar',hotwords_score=1.5)
        note=(f'Zipformer 热词偏置：载入 {len(hotwords)}/{len(terms)} 条。' if terms else '未使用词表')
        if rejected:note+=' 字表不支持：'+'、'.join(rejected)[:300]
        punct_path=Path(cfg['punctuation_model']) if cfg.get('punctuation_model') else root/'sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12-int8'/'model.int8.onnx'
        if punct_path.is_file():punctuation=sherpa.OfflinePunctuation(sherpa.OfflinePunctuationConfig(model=sherpa.OfflinePunctuationModelConfig(ct_transformer=str(punct_path),num_threads=2)))
    else:
        from mlx_audio.stt.utils import load_model
        model=load_model(cfg['model'])
        if engine=='qwen3_asr':
            # Deliberate latency budget, not a claimed model context limit.
            glossary,note=vocabulary_prompt(cfg.get('prompt',''),model._tokenizer,1024)
            hotwords=glossary.split('，') if glossary else []
            note='Qwen 上下文提示（听写延迟预算1024 tokens）：'+note
        else:
            tokenizer=model.get_tokenizer(language=cfg['language'] or 'zh',task=cfg.get('task','transcribe'))
            budget=model.dims.n_text_ctx//2-1
            style='你好，今天怎么样？我们先说明问题，再讨论具体的方法。' if cfg['language'] in ('','zh','yue') else ''
            glossary,note=vocabulary_prompt(cfg.get('prompt',''),tokenizer,budget-len(tokenizer.encode(' '+style+' ')))
            base_prompt=' '.join(p for p in (style,glossary) if p)
    emit(type='ready',load_seconds=round(time.monotonic()-begin,2),vocabulary_note=note)
    utterances={};clocks={};last_speech={}
    for line in sys.stdin:
        item=json.loads(line);start=time.monotonic();source=item.get('source','microphone')
        ending=item.get('ending','stop');raw=base64.b64decode(item['pcm'])
        origin=clocks.get(source,0);clocks[source]=origin+len(raw)//2
        phrase=utterances.get(source)
        if phrase is None:
            phrase={'id':item['id'],'pcm':b'','origin':origin,'stream':model.create_stream() if engine=='zipformer' else None,'pause_before':0}
        phrase['pcm']+=raw
        audio=np.frombuffer(phrase['pcm'],dtype='<i2').astype(np.float32)/32768
        activity=vad.inspect(audio)
        final=ending!='limit' or len(audio)>=24*16000
        if activity:
            first,last=activity
            phrase['pause_before']=max(0,(phrase['origin']+first-last_speech.get(source,phrase['origin']+first))/16000)
            if len(audio)-last>=12800:final=True;ending='silence'
        result={'text':'','language':cfg['language'] or ''};warning=''
        if engine=='zipformer':
            stream=phrase['stream'];stream.accept_waveform(16000,np.frombuffer(raw,dtype='<i2').astype(np.float32)/32768)
            if final:
                stream.accept_waveform(16000,np.zeros(12800,dtype=np.float32));stream.input_finished()
            while model.is_ready(stream):model.decode_stream(stream)
            if activity:
                text=model.get_result(stream)
                if final and text and punctuation:
                    punctuated=punctuation.add_punctuation(text)
                    # A punctuation model must not delete or substitute recognized words.
                    lexical=lambda s:re.sub(r'[\W_]+','',s,flags=re.UNICODE)
                    if lexical(text)==lexical(punctuated):text=punctuated
                result={'text':text,'language':'zh'}
        elif activity:
            if engine=='qwen3_asr':
                result=model.generate(audio,language=LANGUAGES.get(cfg['language']),hotwords=hotwords or None,
                                      max_tokens=512,temperature=0.,verbose=False)
            else:
                options=dict(language=cfg['language'] or None,task=cfg.get('task','transcribe'),verbose=None,temperature=0.,
                             condition_on_previous_text=False,no_speech_threshold=None,word_timestamps=True)
                result=model.generate(audio,initial_prompt=base_prompt or None,**options)
                text,warning=accepted_text(result)
                if not text or warning:
                    retry=model.generate(audio,initial_prompt=base_prompt or None,**(options|{'temperature':.2}))
                    if score(retry)>score(result):result=retry
        text,warning=accepted_text(result)
        # Music can trigger VAD. Empty ASR output is normal, never a session error.
        if not text:warning=''
        language='en' if cfg.get('task')=='translate' else transcript_language(value(result,'language'),cfg['language'])
        text=natural_text(result,ending if final else 'limit',language)
        emit(type='text',id=item['id'],segment_id=phrase['id'],revision=item['id'],text=text,
             language=language,warning=warning,final=final,ending=ending,pause_before=phrase['pause_before'],
             seconds=round(time.monotonic()-start,2))
        if final:
            utterances.pop(source,None)
            if activity:last_speech[source]=phrase['origin']+activity[1]
        else:utterances[source]=phrase

if __name__=='__main__':
    try:main()
    except Exception as exc:
        emit(type='error',message=str(exc)[:400]);sys.exit(1)
