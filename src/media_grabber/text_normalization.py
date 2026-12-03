"""Normalize Chinese script locally using the macOS text transform."""
import ctypes
from functools import lru_cache


@lru_cache(maxsize=1)
def _core_foundation():
    cf = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
    pointer, index, encoding = ctypes.c_void_p, ctypes.c_long, ctypes.c_uint32
    signatures = {
        'CFStringCreateWithBytes': ([pointer, ctypes.c_char_p, index, encoding, ctypes.c_bool], pointer),
        'CFStringCreateMutableCopy': ([pointer, index, pointer], pointer),
        'CFStringTransform': ([pointer, pointer, pointer, ctypes.c_bool], ctypes.c_bool),
        'CFStringGetLength': ([pointer], index),
        'CFStringGetMaximumSizeForEncoding': ([index, encoding], index),
        'CFStringGetCString': ([pointer, ctypes.c_char_p, index, encoding], ctypes.c_bool),
        'CFRelease': ([pointer], None),
    }
    for name, (args, result) in signatures.items():
        function = getattr(cf, name)
        function.argtypes, function.restype = args, result
    return cf


def normalize_transcript(text, language, output='simplified'):
    # Do not change Japanese kanji or guess the language from the characters.
    if language != 'zh' or not text or output == 'original':
        return text
    cf, utf8, owned = _core_foundation(), 0x08000100, []
    try:
        def string(value):
            raw = value.encode('utf-8')
            result = cf.CFStringCreateWithBytes(None, raw, len(raw), utf8, False)
            if not result:
                raise RuntimeError('无法创建中文转换文本')
            owned.append(result)
            return result
        original = string(text)
        mutable = cf.CFStringCreateMutableCopy(None, 0, original)
        if not mutable:
            raise RuntimeError('无法创建中文转换缓冲区')
        owned.append(mutable)
        transform = 'Simplified-Traditional' if output == 'traditional' else 'Traditional-Simplified'
        if not cf.CFStringTransform(mutable, None, string(transform), False):
            raise RuntimeError('中文简体转换失败')
        size = cf.CFStringGetMaximumSizeForEncoding(cf.CFStringGetLength(mutable), utf8) + 1
        output = ctypes.create_string_buffer(size)
        if not cf.CFStringGetCString(mutable, output, size, utf8):
            raise RuntimeError('无法读取中文转换结果')
        return output.value.decode('utf-8')
    finally:
        for value in reversed(owned):
            cf.CFRelease(value)
