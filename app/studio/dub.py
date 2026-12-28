#!/usr/bin/env python3
"""照字幕配音：本機 Kokoro（英文，Apache-2.0），用 BEATCUT_KOKORO 指到的虛擬環境，不連網。
剪輯台用 voices() 列聲音、plan() 排工作；實際合成是另一個程序：
    <kokoro venv>/bin/python dub.py <工作.json>
工作檔＝{"voice", "rows": [[起秒, 迄秒, 字]], "out": wav 路徑}。成功印 DUB_OK，失敗印 ERROR 回非零。
"""
import json
import os
import sys
import wave
from pathlib import Path

KOKORO = Path(os.environ.get('BEATCUT_KOKORO', '~/kokoro')).expanduser()          # 選用：放 Kokoro 虛擬環境的資料夾
MODEL = Path.home() / '.cache' / 'huggingface' / 'hub' / 'models--hexgrad--Kokoro-82M'
ESPEAK = Path('/opt/homebrew')                                                       # 別的系統讓語音套件自己找
PYTHON = KOKORO / 'venv' / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
SAMPLE_RATE = 24000
FASTEST = 1.25          # 超過這個速度 Kokoro 會糊掉（配音台實測的上限）
QUIET = 0.01            # 低於這個振幅算空白（約 -40 dB）
MARGIN = 0.05           # 剪空白後頭尾各留幾秒
LEVEL = -18.0           # 口白平均音量 dBFS（不超過 PEAK）
PEAK = -1.5


def voices():
    """下拉選單：[[代號, 說明]]，只列本機已下載的英文聲音；沒裝配音台就是空的。"""
    table = KOKORO / 'assets' / 'voice_table.json'
    if not table.is_file() or not PYTHON.exists():
        return []
    cached = {p.stem for p in MODEL.glob('snapshots/*/voices/*.pt')}
    rows = json.loads(table.read_text(encoding='utf-8'))
    return [[v['n'], f"{v['n'].split('_')[1].title()}｜{v['acc']}{v['sex']}｜{v['grade']}"]
            for v in rows if v['n'] in cached and v['n'][0] in 'ab']


def sample(voice):
    """試聽樣本（配音台附的），不用跑模型。"""
    path = KOKORO / 'assets' / 'clips5' / f'{voice}.mp3'
    if voice not in [v[0] for v in voices()] or not path.is_file():
        raise ValueError(f'沒有這個聲音的樣本：{voice}')
    return path


def check_rows(rows):
    if not rows:
        raise ValueError('還沒有字幕，先上字幕再配音')
    if any('一' <= char <= '鿿' for row in rows for char in row[2]):
        raise ValueError('Koko 只會唸英文，字幕裡有中文')
    return rows


def command(job):
    """-I：不讓剪輯台資料夾進模組路徑（這裡的 segments.py 會蓋掉語音套件的 segments）。"""
    return [str(PYTHON), '-I', '-B', str(Path(__file__).resolve()), str(job)]


def plan(project, voice):
    """檢查能不能配，寫好工作檔。回傳 {command, env, asset, lines, voice}。"""
    if voice not in [v[0] for v in voices()]:
        raise ValueError(f'沒有這個聲音：{voice}')
    rows = check_rows(project.spoken(project.state()))
    project.assets.mkdir(parents=True, exist_ok=True)
    project.studio.mkdir(parents=True, exist_ok=True)
    number = 1
    while (project.assets / f'dub_{voice}_{number}.wav').exists():
        number += 1
    asset = f'dub_{voice}_{number}.wav'
    job = project.studio / 'dub.json'
    job.write_text(json.dumps({'voice': voice, 'rows': rows, 'out': str(project.assets / asset)}, ensure_ascii=False),
                   encoding='utf-8')
    env = {'HF_HUB_OFFLINE': '1', 'BEATCUT_KILL_FREE': '20'}
    if (ESPEAK / 'lib' / 'libespeak-ng.dylib').is_file():
        env.update(PHONEMIZER_ESPEAK_LIBRARY=str(ESPEAK / 'lib' / 'libespeak-ng.dylib'), ESPEAK_DATA_PATH=str(ESPEAK / 'share' / 'espeak-ng-data'))
    return {'command': command(job),
            'env': env, 'asset': asset, 'lines': len(rows), 'voice': voice}


def speed_for(length, room):
    """唸出來比空檔長就加快，最快 FASTEST 倍；放得下就原速。"""
    return 1.0 if length <= room or room <= 0 else round(min(length / room, FASTEST), 2)


def trim(audio):
    """剪掉一句頭尾的空白（合成出來每句前後約 0.3 秒，疊起來會拖長全片）。"""
    import numpy as np
    loud = np.flatnonzero(np.abs(audio) > QUIET)
    if not len(loud):
        return audio
    pad = int(MARGIN * SAMPLE_RATE)
    return audio[max(loud[0] - pad, 0):loud[-1] + 1 + pad]


def level(audio):
    """整條口白拉到固定音量，峰值不超過 PEAK。"""
    import numpy as np
    voiced = audio[np.abs(audio) > QUIET]
    if not len(voiced):
        return audio
    gain = min(10 ** (LEVEL / 20) / float(np.sqrt(np.mean(voiced ** 2))), 10 ** (PEAK / 20) / float(np.abs(audio).max()))
    return (audio * gain).astype(np.float32)


def place(rows, speak, spans=None):
    """把每一句放到它的起點；前一句還沒唸完就接在後面，不疊聲。speak(字, 速度)＝取樣陣列。"""
    import numpy as np
    total = np.zeros(int(rows[-1][1] * SAMPLE_RATE), dtype=np.float32)
    free = 0
    for i, (start, end, text) in enumerate(rows):
        until = rows[i + 1][0] if i + 1 < len(rows) else end
        audio = trim(speak(text, 1.0))
        speed = speed_for(len(audio) / SAMPLE_RATE, until - start)
        if speed > 1.0:
            audio = trim(speak(text, speed))
        first = max(int(start * SAMPLE_RATE), free)
        if first + len(audio) > len(total):
            total = np.concatenate([total, np.zeros(first + len(audio) - len(total), dtype=np.float32)])
        total[first:first + len(audio)] = audio
        free = first + len(audio)
        if spans is not None:
            spans.append([round(first / SAMPLE_RATE, 3), round(free / SAMPLE_RATE, 3), speed])
    return total


def run(job_path):
    import numpy as np
    from kokoro import KPipeline
    job = json.loads(Path(job_path).read_text(encoding='utf-8'))
    pipe = KPipeline(lang_code=job['voice'][0], device='cpu')

    def speak(text, speed):
        chunks = [np.asarray(audio) for _, _, audio in pipe(text, voice=job['voice'], speed=speed)]
        if not chunks:
            raise RuntimeError(f'唸不出來：{text[:60]}')
        return np.concatenate(chunks).astype(np.float32)

    spans = []
    audio = level(place(job['rows'], speak, spans))
    out = Path(job['out'])
    temp = out.with_suffix('.tmp')
    with wave.open(str(temp), 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes((np.clip(audio, -1, 1) * 32767).astype('<i2').tobytes())
    os.replace(temp, out)
    Path(job_path).with_suffix('.spans.json').write_text(json.dumps(spans), encoding='utf-8')
    print(f"DUB_OK voice={job['voice']} lines={len(job['rows'])} seconds={len(audio) / SAMPLE_RATE:.1f}", flush=True)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('ERROR 用法：dub.py <工作.json>')
    try:
        run(sys.argv[1])
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        print(f'ERROR 配音失敗 {type(error).__name__}: {error}', flush=True)
        sys.exit(3)
