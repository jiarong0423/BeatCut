#!/usr/bin/env python3
"""自動字幕：自己的影片 → 本機聽寫（core/asr.json 角色 source，不上雲）→ 逐詞時間 → 一行一行的字幕。
用法（剪輯台會自己叫）：captions.py <影片> <輸出.json> [asr.json menu 裡的角色]
長片一次聽 PIECE 秒，邊聽邊存（done: false、upto: 聽到第幾秒）；中途停下來，再跑一次就從那裡接著聽。
成功印 CAPTIONS_OK，失敗印 ERROR 回非零。聽寫要載約 2.5 GB 的模型：自帶看門狗，
常駐記憶體超過 PEAK_LIMIT_MB（評估表推估 4.1 GB 的 1.2 倍）或可用記憶體低於 FREE_FLOOR% 就停。
斷行（lines）是純函式，改斷行規則不用重聽。
"""
import importlib.util
import json
import logging
import math
import os
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

import hant
import machine

HERE = Path(__file__).resolve().parent


def sibling(folder, name):
    """照檔案路徑載入別處的模組，不把整個資料夾塞進 sys.path（免得同名的檔案撞在一起）。"""
    spec = importlib.util.spec_from_file_location(f'captions_{name}', folder / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


zh_words = sibling(HERE.parent / 'core', 'zh_words')

MAX_CHARS = 18          # 一行最多幾個字（再長就在詞的邊界切開）
MAX_LATIN = 42          # 英文一行最多幾個字元（按單字換行）
PAUSE = 0.35            # 停頓超過幾秒就換行
HOLD = 0.4              # 講完之後字幕多留幾秒（不蓋到下一句）
MAX_SECONDS = 3 * 3600   # 一支最長
PIECE = 600             # 一次拿幾秒去聽：再長的片記憶體也一樣
SAVE_EVERY = 15         # 幾秒存一次
PEAK_LIMIT_MB = 4900
FREE_FLOOR = 20
STOPS = '。？！?!，、；,;'
TRIM = ' 　。，、；：,.;:'
log = logging.getLogger('captions')


def characters(segments):
    """逐字時間：[(字, 起秒, 迄秒, 是不是段落開頭)]；一個詞裡的字平均分時間。"""
    out = []
    for segment in segments:
        head = True
        for start, end, word in segment.get('words') or [[segment['s'], segment['e'], segment['text']]]:
            if not word:
                continue
            step = max(end - start, 0.0) / len(word)
            for i, char in enumerate(word):
                out.append((char, start + step * i, start + step * (i + 1), head))
                head = False
    return out


def clean(chars):
    return ''.join(c[0] for c in chars).strip(TRIM)


def boundaries(text):
    """可以切開的位置（詞的開頭）；斷詞不能用時每個字都可以切。"""
    try:
        return set(zh_words.word_starts(text))
    except (OSError, ValueError) as error:
        log.warning('斷詞不能用，改用逐字切：%s', error)
        return set(range(len(text)))


def split(chars, fits):
    """太長的一句在詞的邊界切半：停頓大的優先，其次靠中間。"""
    text = clean(chars)
    if len(chars) < 2 or (len(text) <= MAX_CHARS and (not text or fits(text))):
        return [chars]
    whole = ''.join(c[0] for c in chars)
    spots = [i for i in boundaries(whole) if 0 < i < len(chars) and chars[i][0] not in TRIM + STOPS
             and not whole[:i].rstrip()[-1:].isdigit()          # 數字和後面的單位不拆（12｜月）
             and not (whole[i - 1] in '這那哪每幾一' and whole[i] in '個些種樣台輛支次件條位間家')]      # 這｜個
    spots = spots or list(range(1, len(chars)))
    middle = len(chars) / 2
    cut = max(spots, key=lambda i: (chars[i][1] - chars[i - 1][2]) * 4 - abs(i - middle) / len(chars))
    return split(chars[:cut], fits) + split(chars[cut:], fits)


def phrases(chars, fits):
    """照段落、停頓、標點分句；太短的併回前一句，太長的切開。"""
    groups = []
    for char in chars:
        new = (not groups or char[3] or char[1] - groups[-1][-1][2] > PAUSE or groups[-1][-1][0] in STOPS)
        if new:
            groups.append([])
        groups[-1].append(char)
    merged = []
    for group in groups:
        before = merged[-1] if merged else None
        if (before and group[0][1] - before[-1][2] <= PAUSE and before[-1][0] not in '。？！?!'
                and min(len(clean(before)), len(clean(group))) <= 3 and len(clean(before + group)) <= MAX_CHARS
                and fits(clean(before + group))):
            merged[-1] = before + group
        else:
            merged.append(group)
    return [part for group in merged for part in split(group, fits)]


def menu():
    """剪輯台的聽寫下拉選單：[{'role', 'label', 'language'}]，定義在 core/asr.json。"""
    with open(HERE.parent / 'core' / 'asr.json', encoding='utf-8') as handle:
        rows = json.load(handle)['menu']
    asr = sibling(HERE.parent / 'core', 'asr')
    return [dict(row, here=asr.here(row['role'])) for row in rows]


def model_of(role):
    return sibling(HERE.parent / 'core', 'asr').role(role)['model']


def has_chinese(segments):
    return any('\u4e00' <= char <= '\u9fff' for segment in segments
               for word in (segment.get('words') or [[0, 0, segment['text']]]) for char in word[2])


def latin_phrases(segments, fits):
    """英文：整個單字排一行，停頓、句尾或太長就換行。回傳 [(字幕, 起秒, 迄秒)]。"""
    out, words = [], []

    def close():
        if words:
            out.append((' '.join(w[2] for w in words).strip(TRIM), words[0][0], words[-1][1]))
            words.clear()

    for segment in segments:
        for start, end, word in segment.get('words') or [[segment['s'], segment['e'], segment['text']]]:
            word = word.strip()
            if not word:
                continue
            joined = ' '.join([w[2] for w in words] + [word])
            if words and (start - words[-1][1] > PAUSE or words[-1][2][-1] in '.?!' or len(joined) > MAX_LATIN
                          or not fits(joined)):
                close()
            words.append((start, end, word))
        close()
    return out


def lines(segments, frames, fits, fps=30):
    """[[起格, 迄格, 字幕]]：依序、不重疊、不超出影片長度。"""
    if has_chinese(segments):
        found = [(clean(g), g[0][1], g[-1][2]) for g in phrases(characters(segments), fits)]
    else:
        found = latin_phrases(segments, fits)
    out = []
    for text, first, last in found:
        if not text:
            continue
        start = max(int(first * fps), out[-1][1] if out else 0)
        end = min(max(math.ceil(last * fps - 1e-6), start + 3), frames)
        if end <= start:
            continue
        out.append([start, end, text])
    for i, row in enumerate(out):
        limit = out[i + 1][0] if i + 1 < len(out) else frames
        row[1] = min(row[1] + int(HOLD * fps), max(limit, row[1]))
    return out


def length_of(video):
    done = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(video)], check=True, capture_output=True, text=True, timeout=60)
    return float(done.stdout)


def read(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def working(out):
    """正在寫哪一份：第一次聽、接著聽就寫正本（聽好的馬上能用）；已經聽完的要重聽，先寫旁邊，聽完才換掉。"""
    out = Path(out)
    before = read(out)
    return out.with_suffix('.again') if before and before.get('done', True) else out


def unfinished(path, size, model=None):
    """聽到一半的那一份（同一支影片、同一個模型才能接）；沒有就回 None。"""
    data = read(path)
    return data if data and not data.get('done', True) and data.get('size') == size and model in (None, data.get('model')) else None


def pieces(transcribe, total, start=0.0, piece=PIECE):
    """從 start 聽到 total，一次一塊。transcribe(起秒, 長秒) 回一句一句（時間從 0 算）。每句給 (這句, 聽到第幾秒)；一塊聽完給 (None, 下一塊從哪開始)。
    一塊的最後一句可能被切斷：不收，從它的開頭接著聽。"""
    at = start
    while at < total - 0.05:
        size = min(piece, total - at)
        last, ahead = at + size >= total - 0.05, None
        for s in transcribe(at, size):
            if not last and s['e'] > size - 1 and s['s'] > 1:
                ahead = at + s['s']
                break
            yield {'s': round(s['s'] + at, 2), 'e': round(s['e'] + at, 2), 'text': s['text'], 'words': [[round(a + at, 2), round(b + at, 2), w] for a, b, w in s['words']]}, at + s['e']
        at = total if last else ahead if ahead is not None else at + size - 0.5
        yield None, at


def watch(stop, wav):
    """看門狗：超過上限就整個程序退出（暫存檔在系統暫存夾，下面先清）。"""
    loadshed = sibling(HERE.parent / 'pipeline', 'loadshed')
    while not stop.wait(2.0):
        peak = machine.peak_mb()
        free = loadshed.free_pct()
        if peak > PEAK_LIMIT_MB or (free is not None and free < FREE_FLOOR):
            print(f'ERROR 聽寫停下：記憶體峰值 {peak:.0f} MB、可用 {free}%（上限 {PEAK_LIMIT_MB} MB、{FREE_FLOOR}%）', flush=True)
            Path(wav).unlink(missing_ok=True)
            os._exit(3)


def samples(wav):
    """自己讀剛抽好的聲音（16 kHz 單聲道），不靠聽寫套件去開檔：它用的解碼套件換版本就打不開。"""
    with wave.open(str(wav), 'rb') as handle:
        return np.frombuffer(handle.readframes(handle.getnframes()), '<i2').astype(np.float32) / 32768


def listen(video, out, role='source'):
    asr = sibling(HERE.parent / 'core', 'asr')
    video, out = Path(video), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    target, wav, stop, began = working(out), out.parent / 'hearing.wav', threading.Event(), time.time()
    threading.Thread(target=watch, args=(stop, wav), daemon=True).start()
    try:
        language = next((m['language'] for m in menu() if m['role'] == role), 'zh')
        total, size = length_of(video), video.stat().st_size
        model, opts = asr.load(role)
        before = unfinished(target, size, opts['model']) or {}
        segments, saved = before.get('segments', []), time.time()
        taiwan = hant.Taiwan()
        beam = opts['long_beam'] if total > PIECE else opts['beam']

        def transcribe(at, seconds):
            # first_pts=0：聲音比畫面晚開始的檔，前面補靜音，時間才對得上畫面
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', f'{at:.3f}', '-t', f'{seconds:.3f}', '-i', str(video), '-vn', '-ac', '1', '-ar', '16000',
                            '-af', 'aresample=async=1:first_pts=0', str(wav)], check=True, capture_output=True, text=True, timeout=600)
            found, _ = model.transcribe(samples(wav), language=language, beam_size=beam, word_timestamps=True, vad_filter=True, condition_on_previous_text=False)
            for s in found:
                yield taiwan({'s': s.start, 'e': s.end, 'text': s.text.strip(), 'words': [[w.start, w.end, w.word] for w in (s.words or [])]})

        def keep(upto, done):
            temp = target.with_suffix('.tmp')
            temp.write_text(json.dumps({'video': video.name, 'size': size, 'model': opts['model'], 'done': done, 'upto': round(upto, 2), 'total': round(total, 2),
                                        'segments': segments}, ensure_ascii=False), encoding='utf-8')
            temp.replace(target)

        for one, upto in pieces(transcribe, total, before.get('upto', 0.0)):
            if one:
                segments.append(one)
            print(f'HEARD {min(round(upto / max(total, 0.1) * 100), 100)}', flush=True)
            if time.time() - saved > SAVE_EVERY or one is None:
                keep(one['e'] if one else upto, False)
                saved = time.time()
        keep(total, True)
        if target != out:
            target.replace(out)
    finally:
        stop.set()
        wav.unlink(missing_ok=True)
    peak = round(machine.peak_mb())
    print(f'CAPTIONS_OK video={video.name} audio={total:.1f}s run={time.time() - began:.1f}s '
          f'segments={len(segments)} peak_mb={peak}', flush=True)


def main(argv):
    if len(argv) not in (2, 3):
        print('ERROR 用法：captions.py <影片> <輸出.json> [角色]', file=sys.stderr)
        return 2
    try:
        listen(*argv)
    except subprocess.CalledProcessError as error:
        print(f'ERROR 抽不出聲音：{(error.stderr or "").strip()[-200:]}', flush=True)
        return 3
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'ERROR 聽寫失敗 {type(error).__name__}: {error}', flush=True)
        return 3
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
