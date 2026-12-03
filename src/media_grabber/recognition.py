"""Capabilities of the local recognition engines (not TTS engines)."""
LANGUAGES = {'en': 'English', 'zh': 'Chinese', 'de': 'German', 'es': 'Spanish', 'ru': 'Russian', 'ko': 'Korean', 'fr': 'French', 'ja': 'Japanese', 'pt': 'Portuguese', 'tr': 'Turkish', 'pl': 'Polish', 'ca': 'Catalan', 'nl': 'Dutch', 'ar': 'Arabic', 'sv': 'Swedish', 'it': 'Italian', 'id': 'Indonesian', 'hi': 'Hindi', 'fi': 'Finnish', 'vi': 'Vietnamese', 'he': 'Hebrew', 'uk': 'Ukrainian', 'el': 'Greek', 'ms': 'Malay', 'cs': 'Czech', 'ro': 'Romanian', 'da': 'Danish', 'hu': 'Hungarian', 'ta': 'Tamil', 'no': 'Norwegian', 'th': 'Thai', 'ur': 'Urdu', 'hr': 'Croatian', 'bg': 'Bulgarian', 'lt': 'Lithuanian', 'la': 'Latin', 'mi': 'Maori', 'ml': 'Malayalam', 'cy': 'Welsh', 'sk': 'Slovak', 'te': 'Telugu', 'fa': 'Persian', 'lv': 'Latvian', 'bn': 'Bengali', 'sr': 'Serbian', 'az': 'Azerbaijani', 'sl': 'Slovenian', 'kn': 'Kannada', 'et': 'Estonian', 'mk': 'Macedonian', 'br': 'Breton', 'eu': 'Basque', 'is': 'Icelandic', 'hy': 'Armenian', 'ne': 'Nepali', 'mn': 'Mongolian', 'bs': 'Bosnian', 'kk': 'Kazakh', 'sq': 'Albanian', 'sw': 'Swahili', 'gl': 'Galician', 'mr': 'Marathi', 'pa': 'Punjabi', 'si': 'Sinhala', 'km': 'Khmer', 'sn': 'Shona', 'yo': 'Yoruba', 'so': 'Somali', 'af': 'Afrikaans', 'oc': 'Occitan', 'ka': 'Georgian', 'be': 'Belarusian', 'tg': 'Tajik', 'sd': 'Sindhi', 'gu': 'Gujarati', 'am': 'Amharic', 'yi': 'Yiddish', 'lo': 'Lao', 'uz': 'Uzbek', 'fo': 'Faroese', 'ht': 'Haitian Creole', 'ps': 'Pashto', 'tk': 'Turkmen', 'nn': 'Nynorsk', 'mt': 'Maltese', 'sa': 'Sanskrit', 'lb': 'Luxembourgish', 'my': 'Myanmar', 'bo': 'Tibetan', 'tl': 'Tagalog', 'mg': 'Malagasy', 'as': 'Assamese', 'tt': 'Tatar', 'haw': 'Hawaiian', 'ln': 'Lingala', 'ha': 'Hausa', 'ba': 'Bashkir', 'jw': 'Javanese', 'su': 'Sundanese', 'yue': 'Cantonese'}
LANGUAGES['tl'] = 'Filipino'

LANGUAGE_LABELS = dict(LANGUAGES, **{'':'自动识别','zh':'中文','en':'英语','yue':'粤语','ja':'日语','ko':'韩语','fr':'法语','de':'德语','es':'西班牙语','ru':'俄语','pt':'葡萄牙语','it':'意大利语','ar':'阿拉伯语','hi':'印地语','id':'印度尼西亚语','th':'泰语','vi':'越南语','tr':'土耳其语','ms':'马来语','nl':'荷兰语','sv':'瑞典语','da':'丹麦语','fi':'芬兰语','pl':'波兰语','cs':'捷克语','tl':'菲律宾语','fa':'波斯语','el':'希腊语','ro':'罗马尼亚语','hu':'匈牙利语','mk':'马其顿语'})

def output_capabilities(languages, translate=False):
    outputs=[{'value':'original','label':'原语种','languages':languages}]
    chinese=[lang for lang in languages if lang in ('','zh','yue')]
    if chinese:
        outputs += [{'value':'simplified','label':'中文简体','languages':chinese},
                    {'value':'traditional','label':'中文繁体','languages':chinese}]
    if translate:outputs.append({'value':'translate_en','label':'翻译为英语','languages':languages})
    return {'recognition_language_labels':{k:LANGUAGE_LABELS.get(k,k) for k in languages},
            'recognition_outputs':outputs}

def whisper_capabilities(config):
    vocab=config.get('n_vocab',0)
    languages=['']+list(LANGUAGES)[:vocab-51766] if vocab>=51865 else ['en']
    turbo=config.get('n_text_layer')==4 and config.get('n_audio_layer')==32
    return {'recognition_languages':languages, **output_capabilities(languages,translate=vocab>=51865 and not turbo)}

def model_info(path, config, engine):
    qwen = engine == 'qwen3_asr'
    weights = any(path.glob('*.safetensors')) if qwen else True
    large = '1.7b' in path.name.lower()
    name = ('Qwen3-ASR ' + ('1.7B' if large else '0.6B')) if qwen else ('Zipformer XL · 中文流式' if 'xlarge' in path.name else 'Zipformer · 快速流式中文')
    languages = [''] + ([k for k,v in LANGUAGES.items() if v in config.get('support_languages',[])] if qwen else ['zh'])
    note = ('约2秒更新，按完整语句修订；TXT作为上下文热词提示，不保证强制替换。' if qwen else
            '约0.5秒送入流式识别；支持中文。TXT启用热词偏置，按模型字表及UTF-8回退编码词条。')
    return dict(path=str(path), name=name, kind=engine, capabilities=['dictation'], available=False,
                recognition_available=weights, recognition_engine=engine, recognition_languages=languages,
                recognition_default=qwen and large, chunk_seconds=2 if qwen else .5,
                supports_vocabulary=weights, whisper_vocab=0, dictation_note=note,
                reason='用于语音识别，不能生成配音', speakers=[], **output_capabilities(languages))
