"""量聲音：說話、配樂、音效分開量各多大（LUFS），用白話說哪裡太大聲、哪裡聽不到。只量，不改任何設定。
出片時混音後自動跑一次，結果寫在 studio/loudness.json。"""
import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import machine
import talk

GAP = (9.0, 20.0)                                      # 有人說話時，配樂要比說話小幾 dB：小於 9 會搶話，大於 20 幾乎聽不到
SILENT, TALK = -60.0, 16.0                             # 低於這個算沒聲音；比說話中位小 16 dB 以內算「正在說話」
STEP = 0.1
DUCK_FROM, DUCK_BY = 30.5, 7 / 8                       # 自動壓低的設定（core.compose_command：threshold 0.03、ratio 8）換算：說話比 -30.5 大的部分，配樂小下去 7/8
VOICE = (-21.0, -9.0)                                  # 說話多大聲算合適：比 -21 小要一直調大手機音量，比 -9 大很吵


def stems(chains, main, sounds, groups, total):
    """把混音拆開各自量：main 原片、dub 配音、music0 music1… 每條配樂各一份、sfx 音效。groups 和 sounds 一樣長，寫 voice（配音）、music 或 sfx；total 片長（秒）。回傳 (濾鏡, 輸出參數)。"""
    chains, out = list(chains), []
    of = {g: [s for s, k in zip(sounds, groups) if k == g] for g in ('voice', 'music', 'sfx')}
    for name, labels in [('main', [main]), ('dub', of['voice']), *((f'music{i}', [s]) for i, s in enumerate(of['music'])), ('sfx', of['sfx'])]:
        if not labels:
            continue
        join = ''
        if len(labels) > 1:                            # 用一條整支長的無聲當底：沒有它，ffmpeg 混很多短聲音時偶爾（約 2%）會提早收掉，後面的全量成沒聲音
            chains.append(f'anullsrc=r=48000:cl=stereo:d={total:.3f}[{name}_floor]')
            labels, join = [f'[{name}_floor]', *labels], f'amix=inputs={len(labels) + 1}:normalize=0:duration=first,'
        chains.append(f'{"".join(labels)}{join}ebur128=metadata=1,ametadata=mode=print:key=lavfi.r128.M:file={name}.loud.txt[{name}]')
        out += ['-map', f'[{name}]', '-f', 'null', '-']
    return chains, out


def read(path, total):
    """ebur128 每 0.1 秒一個數字（往前看 0.4 秒）。"""
    row = [-120.0] * (int(total / STEP) + 1)
    if path.is_file():
        for at, value in re.findall(r'pts_time:([\d.]+)\s+lavfi\.r128\.M=(\S+)', path.read_text(encoding='utf-8')):
            k = round(float(at) / STEP)
            if k < len(row) and value not in ('nan', '-inf'):
                row[k] = float(value)
    return row


def measure(command, total, folder):
    """跑一次量測：{'main', 'dub', 'sfx': 數列, 'music': [每條配樂的數列]}。"""
    folder = Path(folder)
    with machine.fits(command) as command:
        subprocess.run(command, check=True, cwd=folder, capture_output=True, timeout=600)
    music = sorted(folder.glob('music*.loud.txt'), key=lambda p: int(p.name[5:].split('.')[0]))
    return {**{n: read(folder / f'{n}.loud.txt', total) for n in ('main', 'dub', 'sfx')}, 'music': [read(p, total) for p in music]}


def together(rows):
    """幾條聲音同時放有多大聲（能量相加）。"""
    return [round(10 * math.log10(sum(10 ** (v / 10) for v in at)), 1) for at in zip(*rows)]


def whole(row):
    """一段聲音整體多大聲（LUFS，平台用的算法：太小聲的地方不算進去）。沒聲音回 None。"""
    power = [10 ** (v / 10) for v in row if v > -70]
    if not power:
        return None
    gate = sum(power) / len(power) / 10
    kept = [p for p in power if p >= gate]
    return round(10 * math.log10(sum(kept) / len(kept)), 1)


def marks(spans, size):
    """[[起秒, 迄秒]] → 每 0.1 秒一個真假。每個數字是往前看 0.4 秒量的，所以開頭 0.3 秒不算。"""
    on = [False] * size
    for a, b in spans:
        a = min(a + 0.3, (a + b) / 2)
        for k in range(max(round(a / STEP), 0), min(round(b / STEP) + 1, size)):
            on[k] = True
    return on


def voices(main, dub, spans):
    """原片和配音合成「說話」一條。spans＝原片哪幾秒有人說話；None＝不知道，有聲音就當在說話。回傳 (數列, 每 0.1 秒有沒有人在說話或 None)。"""
    if spans is None:
        return together([main, dub]), None
    told, level = marks(spans, len(main)), middle([v for v in dub if v > SILENT])
    dubbed = [level is not None and v > level - TALK for v in dub]
    return [max(m if t else -120.0, d) for m, t, d in zip(main, told, dub)], [a or b for a, b in zip(told, dubbed)]


def runs(on, least=0.5):
    """有人說話的時段 [[起秒, 迄秒]]；停不到 least 秒的連在一起。頁面預覽照這個把配樂壓低。"""
    out = []
    for k, t in enumerate(on):
        if t and out and k * STEP - 0.3 - out[-1][1] <= least:
            out[-1][1] = round(k * STEP, 1)
        elif t:
            out.append([round(max(k * STEP - 0.3, 0), 1), round(k * STEP, 1)])
    return out


def middle(values):
    values = sorted(values)
    return round(values[len(values) // 2], 1) if values else None


def judge(voice, music, sfx, hits, on=None):
    """三條數列＋音效時間 [(名字, 秒)] → 數字與建議。on＝每 0.1 秒有沒有人在說話（不給就看音量猜）。todo＝有幾處要調；fit＝說話時配樂的合適範圍；頁面照這些畫，自己不判斷。"""
    level = middle([v for v, t in zip(voice, on or voice) if v > SILENT and t])
    on = [level is not None and v > level - TALK for v in voice] if on is None else [t and level is not None for t in on]
    under = middle([m for m, t in zip(music, on) if t and m > SILENT])
    alone = middle([m for m, t in zip(music, on) if not t and m > SILENT])
    say, rows, music_state, music_say = [], [], '', ''
    voice_state = '' if level is None else 'faint' if level < VOICE[0] else 'loud' if level > VOICE[1] else 'ok'
    if voice_state in ('faint', 'loud'):
        say.append('說話太小聲' if voice_state == 'faint' else '說話太大聲')
    if level is not None and under is not None:
        gap = level - under
        music_state = 'loud' if gap < GAP[0] else 'faint' if gap > GAP[1] else 'ok'
        if music_state == 'loud':
            music_say = f'配樂搶到說話：只比說話小 {gap:.0f} dB，建議再調小 {GAP[0] + 3 - gap:.0f} dB' if gap >= 0 else f'配樂蓋過說話：大了 {-gap:.0f} dB，建議調小 {GAP[0] + 3 - gap:.0f} dB'
        elif music_state == 'faint':
            music_say = f'說話時配樂幾乎聽不到：小了 {gap:.0f} dB，建議調大 {gap - GAP[1] + 3:.0f} dB'
        if music_say:
            say.append(music_say)
    starts = [max(round(at / STEP), 0) for _, at in hits]
    for name, at in hits:
        a = max(round(at / STEP), 0)
        b = min([a + 10, len(sfx)] + [s for s in starts if s > a + 2])         # 看後面 1 秒，但只到下一個音效開始：別人的聲音不算在它頭上
        if a >= b:
            continue
        top = max(sfx[a:b])
        talk = [v for v, t in zip(voice[a:b], on[a:b]) if t]
        near = middle(talk) if len(talk) >= (b - a) / 2 else None        # 這段有一半以上在說話才比
        row = {'sound': name, 'at': round(at, 2), 'loud': round(top, 1), 'under_voice': None if near is None else round(near - top, 1)}
        row.update(state='ok', say='')
        rows.append(row)
        if near is not None and top > near:
            row.update(state='loud', say=f'蓋過說話，建議調小 {top - near + 3:.0f} dB')
        elif top < (level if level is not None else -14) - 22:
            row.update(state='faint', say='幾乎聽不到')
        if row['say']:
            say.append(f'{at:.1f} 秒的音效 {name} {row["say"]}')
    more = alone is not None or under is not None or bool(rows)
    fine = '聲音大小都在合適範圍' if level is not None and more else '只有說話的聲音，沒有配樂或音效可以比' if level is not None else '沒有人說話，沒有要讓開的聲音' if more else '這支片沒有量到聲音'
    return {'voice': level, 'voice_state': voice_state, 'music_under_voice': under, 'music_alone': alone, 'music_state': music_state, 'music_say': music_say,
            'fit': None if level is None else [round(level - GAP[1], 1), round(level - GAP[0], 1)], 'sfx': rows, 'todo': len(say), 'say': say or [fine]}


def verdict(got, spans, hits):
    """measure 的結果 → judge 的數字與建議。"""
    voice, on = voices(got['main'], got['dub'], spans)
    music = together(got['music']) if got['music'] else [-120.0] * len(voice)
    found = judge(voice, music, got['sfx'], [tuple(h) for h in hits], on)
    level = middle([v for v in voice if v > SILENT]) if on is None else None      # 自動壓低看的是原片和配音的說話聲
    told = [level is not None and v > level - TALK for v in voice] if on is None else on
    level = middle([v for v, t in zip(voice, told) if t])
    return {**found, 'whole': whole(together([got['main'], got['dub'], music, got['sfx']])),
            'talk': runs(told), 'dip': 0 if level is None else round(min(max((level + DUCK_FROM) * DUCK_BY, 0), 40), 1)}


def main(plan):
    plan = Path(plan)
    job = json.loads(plan.read_text(encoding='utf-8'))
    folder = plan.parent
    try:
        with tempfile.TemporaryDirectory() as apart:
            got = measure(job['command'], job['total'], apart)
        found = verdict(got, talk.spans(job['film']) if job.get('film') else None, job['hits'])
        found.update(mix=job.get('mix'), music=job.get('music') or '')                               # 量的時候聲音是怎麼排的：之後改過就知道數字舊了
        (folder / 'loudness.json').write_text(json.dumps(found, ensure_ascii=False), encoding='utf-8')
        print('LOUDNESS', found['voice'], found['music_under_voice'], found['music_alone'], '；'.join(found['say'][:3]))
    except (subprocess.SubprocessError, OSError) as error:      # 量不到不擋出片
        (folder / 'loudness.json').unlink(missing_ok=True)
        print('量不到聲音大小，不影響出片：', (getattr(error, 'stderr', b'') or b'').decode(errors='replace')[-300:] or error)


if __name__ == '__main__':
    main(sys.argv[1])
