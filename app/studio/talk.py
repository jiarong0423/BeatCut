"""聽哪幾秒有人在說話。用 faster-whisper 內附的小模型（跟著套件裝好，不另外下載），只在這台電腦跑。沒裝就回 None，由呼叫的人改看音量大小。"""
import json
import subprocess
import sys

import numpy as np

SR = 16000
PAUSE_MS, PAD_MS = 200, 30                             # 停頓超過 0.2 秒就分開算；前後各留 0.03 秒
MOST, HUSH = 0.5, 12.0                                 # 口白：一半以上在說話，停頓的地方至少小 12 dB（有人唱的歌，停頓時還有伴奏）


def spans(path):
    """影片或聲音檔 → [[起秒, 迄秒]]；[] ＝沒有人說話；None＝這台電腦聽不了。另開一個程式聽：那個套件和 OpenCV 放在同一個程式裡會打架。"""
    return ask(path)


def is_narration(path):
    """這個聲音檔是不是口白（配音）：大半時間在說話，停下來時沒有音樂。None＝這台電腦聽不了。"""
    return ask(path, 'narration')


def ask(path, *more):
    done = subprocess.run([sys.executable, '-B', __file__, str(path), *more], capture_output=True, text=True, timeout=900)
    if done.returncode:                                # 套件改版、模型檔壞掉：退回看音量大小，要留痕
        print('WARN 聽不出哪裡有人說話，改看音量大小：', done.stderr.strip()[-200:], file=sys.stderr)
        return None
    return json.loads(done.stdout.splitlines()[-1])


def narration(samples, found):
    talking = np.zeros(len(samples) // (SR // 10) + 1, bool)
    for a, b in found:
        talking[int(a * 10):int(b * 10) + 1] = True
    if not found or sum(b - a for a, b in found) < MOST * len(samples) / SR:
        return False
    size = len(samples) // (SR // 10)                  # 每 0.1 秒一格，算各格多大聲
    loud = 20 * np.log10(np.sqrt((samples[:size * (SR // 10)].reshape(size, -1) ** 2).mean(axis=1)) + 1e-6)
    talking = talking[:size]
    near = talking | np.roll(talking, 1) | np.roll(talking, -1)      # 說話前後那一格不算停頓
    return bool(near.all() or np.median(loud[talking]) - np.median(loud[~near]) >= HUSH)


def listen(path, kind='spans'):
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
    except ImportError:
        return None
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vn', '-ac', '1', '-ar', str(SR), '-f', 's16le', '-'],
                         capture_output=True, check=True, timeout=600).stdout
    samples = np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768
    if len(samples) < SR * (0.1 if kind == 'spans' else 0.4):       # 不到 0.4 秒的短音效不會是口白
        return [] if kind == 'spans' else False
    found = get_speech_timestamps(samples, VadOptions(min_silence_duration_ms=PAUSE_MS, speech_pad_ms=PAD_MS))
    found = [[round(s['start'] / SR, 2), round(s['end'] / SR, 2)] for s in found]
    return found if kind == 'spans' else narration(samples, found)


if __name__ == '__main__':
    print(json.dumps(listen(*sys.argv[1:])))
