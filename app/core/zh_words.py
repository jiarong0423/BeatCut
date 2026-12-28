"""中文斷詞：用系統內建的（離線、不下載）——macOS 是 CFStringTokenizer，Windows 10 以上和 Linux 是 ICU，把逐字時間併成逐詞時間，分行才不會把詞切開。"""
import ctypes
import ctypes.util
import re
import sys


class _Range(ctypes.Structure):
    _fields_ = [('location', ctypes.c_long), ('length', ctypes.c_long)]


def _library():
    path = ctypes.util.find_library('CoreFoundation')
    if not path:
        raise OSError('這台機器沒有 CoreFoundation')
    cf = ctypes.CDLL(path)
    cf.CFStringCreateWithCharacters.restype = ctypes.c_void_p
    cf.CFStringCreateWithCharacters.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long]
    cf.CFStringTokenizerCreate.restype = ctypes.c_void_p
    cf.CFStringTokenizerCreate.argtypes = [ctypes.c_void_p, ctypes.c_void_p, _Range, ctypes.c_ulong, ctypes.c_void_p]
    cf.CFStringTokenizerAdvanceToNextToken.restype = ctypes.c_ulong
    cf.CFStringTokenizerAdvanceToNextToken.argtypes = [ctypes.c_void_p]
    cf.CFStringTokenizerGetCurrentTokenRange.restype = _Range
    cf.CFStringTokenizerGetCurrentTokenRange.argtypes = [ctypes.c_void_p]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    return cf


def _icu():
    """系統的 ICU：回傳 找函式(名字)。Linux 的函式名後面帶版本號（ubrk_open_74），Windows 和 macOS 不帶。"""
    if sys.platform == 'win32':
        path = 'icu.dll'
    elif sys.platform == 'darwin':
        path = '/usr/lib/libicucore.dylib'
    else:
        path = ctypes.util.find_library('icuuc')
    if not path:
        raise OSError('這台機器沒有內建的斷詞（Linux 裝 libicu 就有）')
    lib = ctypes.CDLL(path)
    number = re.search(r'\.so\.(\d+)', path)
    tail = f'_{number.group(1)}' if number else ''
    return lambda name: getattr(lib, name + tail)


def _icu_starts(raw, units):
    """ICU 斷詞：每個詞的起點（UTF-16 位置）。標點和空白不算詞。"""
    find = _icu()
    try:
        begin, step, kind, close = find('ubrk_open'), find('ubrk_next'), find('ubrk_getRuleStatus'), find('ubrk_close')
    except AttributeError as error:
        raise OSError(f'這台機器的 ICU 不能用：{error}') from error
    begin.restype = ctypes.c_void_p
    begin.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int32, ctypes.POINTER(ctypes.c_int)]
    for call in (step, kind):
        call.restype, call.argtypes = ctypes.c_int32, [ctypes.c_void_p]
    close.restype, close.argtypes = None, [ctypes.c_void_p]
    buf, status = ctypes.create_string_buffer(raw, len(raw) + 2), ctypes.c_int(0)
    words = begin(1, b'zh', buf, units, ctypes.byref(status))              # 1＝照詞切
    if not words or status.value > 0:                                       # 大於 0＝失敗
        raise OSError(f'斷詞器建立失敗（ICU {status.value}）')
    out, last = [], 0
    try:
        while (here := step(words)) >= 0:
            if kind(words) >= 100:                                          # 100 以上才是字詞或數字
                out.append(last)
            last = here
    finally:
        close(words)
    return out


def word_starts(text):
    """回傳每個詞在 text 裡的起始位置（以字元計）。"""
    raw = text.encode('utf-16-le')
    units = len(raw) // 2
    # UTF-16 位置 → 字元位置（超出基本平面的字佔兩個單位）
    at, k = {}, 0
    for i, c in enumerate(text):
        at[k] = i
        k += 2 if ord(c) > 0xFFFF else 1
    if sys.platform != 'darwin':
        asks = [m.start() for m in re.finditer(r'(.)[不沒]\1', text)]            # 有沒有、會不會：ICU 會從中間切開，當成一個詞
        inside = {i for k in asks for i in (k + 1, k + 2)}
        return sorted({at[k] for k in _icu_starts(raw, units) if k in at} - inside | set(asks))
    cf = _library()
    buf = ctypes.create_string_buffer(raw, len(raw))
    string = cf.CFStringCreateWithCharacters(None, buf, units)
    tokenizer = cf.CFStringTokenizerCreate(None, string, _Range(0, units), 0, None) if string else None
    if not tokenizer:
        raise OSError('斷詞器建立失敗')
    starts = []
    try:
        while cf.CFStringTokenizerAdvanceToNextToken(tokenizer):
            location = cf.CFStringTokenizerGetCurrentTokenRange(tokenizer).location
            if location in at:
                starts.append(at[location])
    finally:
        cf.CFRelease(tokenizer)
        cf.CFRelease(string)
    return starts


def merge(words):
    """words：[{'text','s','e'(,'wid')}]（中文常是一字一個）。回傳按詞併好的同格式清單；沒被當成詞的字元（標點）併給前一個詞。
    輸入帶 wid 時，輸出每個詞另帶 w0／w1（併進來的第一個與最後一個正本詞號）。"""
    text = ''.join(w['text'] for w in words)
    if not text:
        return []
    owner = [k for k, w in enumerate(words) for _ in w['text']]
    token_starts, k = set(), 0                              # 辨識給的詞界；一個辨識詞不再切開（例如「有沒有」「一個」）
    for w in words:
        token_starts.add(k)
        k += len(w['text'])
    cuts = sorted({0, *(c for c in word_starts(text) if c in token_starts)})
    # 標點不是詞：斷詞器跳過它，所以自然併在前一段
    out = []
    for a, b in zip(cuts, cuts[1:] + [len(text)]):
        item = {'text': text[a:b], 's': words[owner[a]]['s'], 'e': words[owner[b - 1]]['e']}
        if 'wid' in words[owner[a]] and 'wid' in words[owner[b - 1]]:      # 正本詞號：併成的詞涵蓋 w0..w1（含端點）
            item.update(w0=words[owner[a]]['wid'], w1=words[owner[b - 1]]['wid'])
        out.append(item)
    return out
