"""音量一鍵調好：不用先出片，照現在的剪接把聲音接出來量，算出說話、配樂、音效各該多大聲。只算，不改專案。
說話＝每支影片各自調到 VOICE；配樂＝說話時比說話小 UNDER；音效只動太大聲和聽不到的。已經合適的不動。"""
import copy
import subprocess
import tempfile
from pathlib import Path

import numpy as np

import assemble
import core
import meter
import segments
import sound
import talk

VOICE = -15.0                                          # 說話調到多大聲（LUFS）：加上配樂和音效，整支大約 -14，是 YouTube、IG 的標準
UNDER = 12.0                                           # 要調的配樂，調到說話時小幾 dB；本來就在合適範圍（meter.GAP）的不動
ALONE = 3.0                                            # 沒人說話時，配樂還是比說話小幾 dB
LEAST = 1.5                                            # 說話差不到這麼多就不動
CREST = 4.0                                            # 調大時，最大聲的地方最多超過上限幾 dB（會被壓平一點，再多就聽得出來）
SPOT, SPOT_LOUD, SPOT_FAINT = -8.0, 4.0, 16.0          # 音效：最大聲到 SPOT；太大聲的調到比說話小 4，聽不到的調到比說話小 16
FLOOR = -100.0                                         # 音量拉到很低的配樂也要算得出來，好調回來
NOISY = 10.0                                           # 說話調大超過這麼多，底噪會跟著聽得到


def voice_track(project, state, out):
    """照現在的剪接把主畫面的聲音接成一條（和出片同一套算法），還沒套任何效果。"""
    units = project.units_now(state)
    base = {u['u']: u['base'] for u in units}
    runs = [[base[name] + a, base[name] + b, v] for name, a, b, v in core.resolve_clips(units, state.get('clips') or [])]
    samples = assemble.cut_audio(segments.source_audio(project.base_film(), units), runs)
    segments.write_wav(out, samples)
    return samples


def clamp(value, low, high):
    return max(min(value, high), low)


def shifted(item, move):
    """這條聲音調 move dB 之後的音量；自動調大最多到 +6，使用者自己開得更大的不拉回來。"""
    return float(clamp(round(item['volume'] + move), -40, max(6, item['volume'])))


def peak(samples):
    """最大聲的地方幾 dB（0＝滿）；極短的一下不算。"""
    return 20 * np.log10(max(np.percentile(np.abs(samples).max(axis=1), 99.99), 1) / 32768) if len(samples) else -90.0


def level_of(row, on):
    return meter.whole([v for v, t in zip(row, on) if t])


def measure(project, state, track, folder):
    folder.mkdir()
    return meter.measure(core.compose_command(project, state, track, track, measure=True), project.length(state.get('clips', []), state), folder)


def lift_voice(state, spans, track_spans, row, samples):
    """每支有人說話的影片各調到 VOICE。回傳 (說話整體變大幾 dB, 要告訴使用者的話, 有人說話的影片)。"""
    if (state.get('voice') or {}).get('loudnorm'):      # 「響度統一」已經會把說話調到標準，不重複調
        return 0.0, [], [n for n in {n for n, _, _ in track_spans} if n is not None] if spans else []
    on, gain, said, moved, speaking = meter.marks(spans, len(row)), dict((state.get('voice') or {}).get('gain') or {}), [], [], []
    for name in dict.fromkeys(n for n, _, _ in track_spans if n is not None):
        mine = [False] * len(row)
        for n, a, b in track_spans:
            if n == name:                              # 每個數字往前看 0.4 秒：開頭那一點還混著上一段的聲音，不算
                for k in range(round(a / meter.STEP) + (4 if a else 0), min(round(b / meter.STEP), len(row))):
                    mine[k] = True
        long, here = sum(mine), [a and b for a, b in zip(mine, on)]
        level = level_of(row, here)
        if level is None or sum(here) < max(3, min(0.06 * long, 30)):      # 說話不到 6%（也不到 3 秒）：當成沒人說話，原本的聲音不動
            continue
        old = gain.get(name, 0.0)
        speaking.append(name)
        top = peak(np.concatenate([samples[round(a * segments.SR):round(b * segments.SR)] for n, a, b in track_spans if n == name]))
        want = clamp(round(VOICE - level), sound.GAIN[0], min(sound.GAIN[1], np.floor(CREST - 1 - top)))
        if abs(want - old) >= LEAST:
            gain[name] = float(want)
            said.append(f'{"「" + name + "」的" if name and len({n for n, _, _ in track_spans if n is not None}) > 1 else ""}說話調{"大" if want > old else "小"} {abs(want - old):.0f} dB')
            if want < VOICE - level - 2:
                said.append('提醒：這支收音很小聲又有突然很大聲的地方，再調大會破音，先調到這裡')
            elif want > NOISY:
                said.append('提醒：這支原本收音很小聲，底噪會跟著變大；聽得到沙沙聲就打開「降噪」')
        moved.append((gain.get(name, 0.0) - old, sum(here)))
    state['voice'] = {**(state.get('voice') or {}), 'gain': gain}
    return sum(d * n for d, n in moved) / sum(n for _, n in moved) if moved else 0.0, said, speaking


def even_dubs(project, state, row):
    """配音一條一條調到 VOICE；錄得很小聲的也調得上來，但不調到破音。"""
    count, capped, noisy = 0, False, False
    for item in state['audio']:
        if core.sound_kind(project, item) != 'voice':
            continue
        a = round(item['at'] / meter.STEP)
        path = project.asset_path(item['asset'])
        long = item.get('dur') or core.duration(path)
        level = meter.whole(row[a:a + round(long / meter.STEP) + 1])
        if level is None or abs(VOICE - level) < LEAST:
            continue
        want = item['volume'] + VOICE - level
        if want > 6:                                   # 要調很大：先看最大聲的地方還有多少空間；已經開得更大的不拉回來
            raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vn', '-t', str(long), '-ac', '2', '-ar', '48000', '-f', 's16le', '-'], check=True, capture_output=True, timeout=120).stdout
            room = max(np.floor(CREST - 1 - peak(np.frombuffer(raw, np.int16).reshape(-1, 2).astype(np.float32))), 6, item['volume'])
            capped, want = capped or want > room + 2, min(want, room)
        new = float(clamp(round(want), -40, core.LOUDEST))
        if abs(new - item['volume']) >= 1:
            noisy, count, item['volume'] = noisy or new > NOISY, count + 1, new
    said = [f'配音 {count} 段調到一樣大聲' if count > 1 else '配音調到標準大小'] if count else []
    if count and capped:
        said.append('提醒：有配音錄得很小聲又有突然很大聲的地方，再調大會破音，先調到這裡')
    elif noisy:
        said.append('提醒：有配音原本錄得很小聲，底噪會跟著變大；聽得到沙沙聲就靠近麥克風重錄')
    return said


def steady(row):
    """是不是一直都有聲音的配樂；大半時間沒聲音的（例如整條混好的音效）不能照配樂的算法調。"""
    top = max(row, default=FLOOR)
    first = next((k for k, v in enumerate(row) if v > top - 35), 0)
    last = next((k for k in range(len(row) - 1, -1, -1) if row[k] > top - 35), 0)
    return top > FLOOR and sum(v > top - 35 for v in row[first:last + 1]) >= 0.6 * (last + 1 - first)


def music_move(row, on, level):
    """這條配樂要調幾 dB（0＝已經合適，不動），以及它現在說話時比沒說話時小幾 dB。"""
    if not steady(row):
        return 0.0, None
    if level is None:                                  # 整支沒人說話：配樂自己到標準音量
        full = meter.whole(row)
        return (0.0 if full is None or abs(VOICE - full) < LEAST else VOICE - full), None
    under = meter.middle([v for v, t in zip(row, on) if t and v > FLOOR])
    alone = meter.middle([v for v, t in zip(row, on) if not t and v > FLOOR])
    dip = None if under is None or alone is None else alone - under
    gap = None if under is None else level - under
    fits = (gap is None or meter.GAP[0] <= gap <= meter.GAP[1]) and (alone is None or alone <= level - ALONE + 1.5)
    if fits:
        return 0.0, dip
    move = 0.0 if gap is None else gap - UNDER
    if alone is not None and alone + move > level - ALONE:                         # 沒人說話時也不蓋過說話；但說話時要還聽得到
        move = max(level - ALONE - alone, -40.0 if gap is None else gap - meter.GAP[1] + 1)
    return move, dip


def set_music(items, rows, on, level):
    """配樂：說話時比說話小 UNDER；沒人說話時也不蓋過說話；整支沒人說話就讓配樂自己到標準音量。回傳調了幾條。"""
    moved = 0
    for item, row in zip(items, rows):
        new = shifted(item, music_move(row, on, level)[0])
        if abs(new - item['volume']) >= 1:
            item['volume'], moved = new, moved + 1
    return moved


def alone(project, item, folder, known):
    """一個音效自己放多大聲（音量 0 dB 時，每 0.1 秒一個數字）和它從成片第幾秒開始。known 記住量過的，同一個檔不重量。"""
    path, lead = core.sound_path(project, item['asset'])
    start, length, since = max(item['at'] - lead, 0.0), item.get('dur') or core.duration(path), item.get('from', 0.0)
    key = (str(path), since, length)
    if key not in known:
        name = f'one{len(known)}'
        subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(since), '-i', str(path), '-vn', '-t', str(length + lead), '-af',
                        f'aresample=48000,aformat=channel_layouts=stereo,apad=pad_dur=0.5,ebur128=metadata=1,ametadata=mode=print:key=lavfi.r128.M:file={name}.loud.txt', '-f', 'null', '-'],
                       check=True, cwd=folder, capture_output=True, timeout=120)
        known[key] = meter.read(folder / f'{name}.loud.txt', length + lead + 0.5)
    return known[key], start


def set_hits(project, state, found, folder, known):
    """音效：蓋過說話的調小，聽不到的調大，其他不動。蓋過說話的不一定是剛開始的那個，可能是前面還沒放完的：一個一個量，找到是誰才調。"""
    moves = {}
    kinds = [core.sound_kind(project, a) for a in state['audio']]
    playing = [a for a, k in zip(state['audio'], kinds) if k == 'sfx'] + [o for o in state['overlays'] if not o.get('off') and o.get('volume') is not None]
    for row in found['sfx']:
        item = next(a for a in state['audio'] if a['asset'] == row['sound'] and abs(a['at'] - row['at']) < 0.02)
        base = found['voice'] if found['voice'] is not None else VOICE
        most = row['loud'] + row['under_voice'] - SPOT_LOUD if row['state'] == 'loud' else SPOT if row['loud'] > SPOT + 1 else None
        if most is not None:
            for one in playing:
                own, start = alone(project, one, folder, known)
                k = round((row['at'] - start) / meter.STEP)
                heard = max(own[max(k, 0):max(k + 10, 0)], default=-120.0) + one['volume']
                if heard > most:
                    moves[id(one)] = (one, min(moves.get(id(one), (one, 0))[1], most - heard))
        elif row['state'] == 'faint' and row['loud'] > meter.SILENT:
            moves.setdefault(id(item), (item, base - SPOT_FAINT - row['loud']))
    smaller = bigger = 0
    for item, move in moves.values():
        new = shifted(item, move)
        if abs(new - item['volume']) >= 1:
            smaller, bigger = smaller + (new < item['volume']), bigger + (new > item['volume'])
            item['volume'] = new
    return [f'{n} 個音效調{way}' for n, way in ((smaller, '小'), (bigger, '大')) if n]


def fix(project, state):
    """回傳 {'state': 調好的專案, 'say': 做了什麼, 'loudness': 調好之後的數字（格式和出片時量的一樣）}。"""
    before, state, said = project.check_state(state), copy.deepcopy(state), []
    with tempfile.TemporaryDirectory(prefix='balance_') as d:
        folder, track = Path(d), Path(d) / 'voice.wav'
        samples = voice_track(project, state, track)
        spans, track_spans = talk.spans(track), project.voice_spans(state)
        kinds = [core.sound_kind(project, a) for a in state['audio']]
        voice = state.get('voice') or {}
        plain = measure(project, dict(state, voice={**voice, 'gain': {}}, audio=[a for a, k in zip(state['audio'], kinds) if k == 'voice'], overlays=[]), track, folder / 'plain')
        if spans is None:                              # 聽不出有沒有人說話：有配音就當原片只是現場聲，沒有就照音量猜
            level = None if 'voice' in kinds else meter.middle([v for v in plain['main'] if v > meter.SILENT])
            spans = [] if level is None else meter.runs([v > level - meter.TALK for v in plain['main']], 0.2)
        shift, words, speaking = lift_voice(state, spans, track_spans, plain['main'], samples)
        said += words + even_dubs(project, state, plain['dub'])
        del samples
        music = [a for a, k in zip(state['audio'], kinds) if k == 'music']
        for item, kind in zip(state['audio'], kinds):  # 說話變大多少，音效跟著變：原本的搭配不變
            if shift and (kind == 'sfx' or kind == 'music'):
                item['volume'] = shifted(item, shift)

        def look(name):
            facts = project.mix_facts(state)
            got = measure(project, state, track, folder / name)
            found = meter.verdict(got, spans, facts['hits'])
            return got, found, meter.voices(got['main'], got['dub'], spans)[1], found['voice']

        got, found, on, level = look('first')
        if level is not None and 'voice' in kinds and not speaking:                # 有配音、原片只是現場聲：現場聲不能搶過配音
            under = meter.middle([v for v, t in zip(got['main'], on) if t and v > meter.SILENT])
            if under is not None and level - under < meter.GAP[0]:
                down, gain = round(UNDER - (level - under)), (state.get('voice') or {}).get('gain') or {}
                state['voice'] = {**(state.get('voice') or {}), 'gain': {**gain, **{n: float(clamp(gain.get(n, 0.0) - down, *sound.GAIN)) for n in {n for n, _, _ in track_spans if n is not None}}}}
                said.append(f'原片的現場聲調小 {down} dB，不蓋過配音')
        if level is not None:                          # 有人說話（原片或配音）；配樂要調、又沒有先壓低過的，打開自動壓低；自己已經弄好的不碰
            opened = 0
            for item, row in zip(music, got['music']):
                move, dip = music_move(row, on, level)
                if move and dip is not None and dip < 4 and not item.get('duck'):
                    item['duck'], opened = True, opened + 1
            if opened:
                said.append('打開「說話、配音時自動壓低配樂」')
                got, found, on, level = look('duck')
        songs, moves, known = 0, [], {}
        for turn in range(3):                          # 幾個聲音疊在一起時，調一次不一定剛好：最多三次
            here, hits = set_music(music, got['music'], on, level), set_hits(project, state, found, folder, known)
            songs, moves = songs + here, moves or hits
            if not here and not hits:
                break
            got, found, on, level = look(f'turn{turn}')
        if songs:
            said.append('配樂調到標準音量' if level is None else '配樂調到比說話小，聽得到又不搶話')
        said += moves
        state = project.check_state(state)
        facts = project.mix_facts(state)
        facts.pop('hits')
    changed = any(state[k] != before[k] for k in ('audio', 'voice'))
    if not speaking and found['voice'] is None and not music and not found['sfx']:
        said = ['沒聽到有人說話，也沒有配樂或音效，沒有要調的']
    elif not changed:
        said = ['都剛好，沒有要調的']
    return {'state': state, 'changed': changed, 'say': said, 'loudness': {**found, **facts}}
