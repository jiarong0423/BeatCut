#!/usr/bin/env python3
"""分段快取出片：章節卡、每一鏡、剪過的片段各自一個小影片檔，輸入沒變就沿用，只重做改到的。
用法：segments.py <plan.json>
plan＝{"spec","job","timeline","cards","cache", "audio": 聲音來源影片, "preview": 輸出路徑或 null,
      "final": null 或 {"out", "clips": [[單元, 起, 迄, 速度]], "events": [[起格, 迄格, 字幕, [金色詞]]],
                       "overlays": [{"path","kind","at","dur","mode","x"?,"y"?}]}}
  另有 "footage": [{"name","path","len"}]（自己的影片，接在卡片後面）、final["fx"]: [{name,f0,f1,strength}]、
  "window": {"f0","f1","out","clips","overlays","fx"}（某個特效的預覽小片，只有畫面）。
  clean 段＝某一鏡照目前卡片畫出來、沒有字幕（預覽片由它們接成）；cut 段＝再剪、變速、轉場、疊素材、特效、燒字幕。
  每段關鍵格間隔 10 格（拖時間軸才順），接片時畫面直接複製不重編。成功印 SEGMENTS_OK，失敗印 ERROR 回非零。
  自己的影片加起來超過 LONG：預覽片改用小一號的 light 段；出片要的畫面只從原檔切用到的那幾段（piece 段），不先把整支轉一遍。
"""
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
CANVAS = HERE.parent / 'canvas'
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(CANVAS))
import assemble  # noqa: E402
import burn  # noqa: E402
import core  # noqa: E402
import film_cards  # noqa: E402
import adjust  # noqa: E402
import board  # noqa: E402
import clipfx  # noqa: E402
import fx  # noqa: E402
import machine  # noqa: E402

FPS, SR, W, H = assemble.FPS, assemble.SR, film_cards.W, film_cards.H
WIDE = (W, H)                                     # 圖卡一律畫成橫式；整支都是自己的直式／方形影片時，畫布跟著影片（core.Project.canvas）
ENCODE = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-g', '10', '-threads', '4', '-pix_fmt', 'yuv420p']
RATE = ['-r', str(FPS)]          # 用過 setpts 的出口都要寫明幾格：有些版本的 ffmpeg 改過時間就忘了格率，照 25 格出，會少格
SHARP = [*ENCODE[:ENCODE.index('-crf') + 1], '12', *ENCODE[ENCODE.index('-crf') + 2:]]     # 中間段用高一點的畫質
LONG = 5 * 60 * FPS                               # 自己的影片加起來超過這麼長，就走省時間省空間的做法
SMALL = 720                                       # 長片的預覽片短邊幾點
ROUGH = [*ENCODE[:ENCODE.index('-crf') + 1], '26', '-g', '20', *ENCODE[ENCODE.index('-threads'):]]      # 只給人看著剪，出片不用它
LEAD = 2                                          # 從原檔中間切的時候往前多讀幾秒：畫面停很久的錄影才接得到前一格
DRAWING = ('film_cards.py', 'film_kit.py', 'rank_cards.py', 'card_screens.py', 'motion_lib.py')


def use_canvas(size):
    """開工時設一次：中間每一段都用這個大小，直式影片不會先縮進橫式畫面再放大。"""
    global W, H
    W, H = size
    fx.use_canvas(W, H)


def shaped(key, canvas=None):
    """橫式畫布的指紋和以前一樣（舊快取照用），別的畫布另外算。"""
    w, h = canvas or (W, H)
    return key if (w, h) == WIDE else digest(key, w, h)


def digest(*parts):
    return hashlib.sha1(json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str).encode('utf-8')).hexdigest()[:16]


def stamp(paths):
    return digest([(p.name, p.stat().st_mtime_ns) for p in paths if p.exists()])


def clean_keys(units, shots, cards, chapters):
    """每個單元的內容指紋。章節卡、同章的鏡頭看得到前一鏡最後一格（轉場），換章的鏡頭看不到。"""
    code = stamp([CANVAS / name for name in DRAWING])
    by_id = {s['id']: (i, s) for i, s in enumerate(shots)}
    out = {}
    for unit in units:
        if unit.get('freeze'):
            continue                                        # 定格照來源那段的指紋算
        if unit.get('footage'):
            out[unit['u']] = digest(ENCODE, unit['footage'], unit['len'], Path(unit['path']).stat().st_mtime_ns, *([unit['fit']] if unit.get('fit') else []))
            continue
        index, shot = by_id[unit['shot']]
        previous = shots[index - 1] if index else None
        if previous and not unit['card'] and previous['chapter'] != shot['chapter']:
            previous = None
        out[unit['u']] = digest(code, ENCODE, chapters, unit, shot, cards[shot['id']], previous,
                                cards[previous['id']] if previous else None)
    return out


class Drawer:
    """需要畫的時候才載入畫圖程式。"""

    def __init__(self, job, cards, spec, shots):
        self.job, self.cards, self.spec, self.shots, self.painter = job, cards, spec, shots, None
        self.total = shots[-1]['frame0'] + shots[-1]['frames']

    def frames(self, unit):
        if self.painter is None:
            self.painter = film_cards.Painter(dict(self.job, burn_sub=False))
            self.painter.data = self.cards
        painter, spec, total = self.painter, self.spec, self.total
        position = next(i for i, s in enumerate(self.shots) if s['id'] == unit['shot'])
        shot, previous = self.shots[position], self.shots[position - 1] if position else None
        last = film_cards.compose(painter, spec, previous, previous['frames'] - 1, total) if previous else None
        if unit['card']:
            first = film_cards.compose(painter, spec, shot, 0, total)
            for step in range(shot['card_frames']):
                yield film_cards.chapter_flip(painter, spec, first, last, shot, step)
            return
        for index in range(shot['frames']):
            plain = film_cards.compose(painter, spec, shot, index, total)
            yield film_cards.transition(painter, spec, plain, last, shot, previous, index)


def finish(temp, out, frames):
    got = assemble.frame_count(temp)
    if got != frames:
        temp.unlink(missing_ok=True)
        raise RuntimeError(f'{out.name} 格數不對：要 {frames}，得到 {got}')
    os.replace(temp, out)


def draw_clean(drawer, unit, out):
    temp = out.with_name(out.stem + '.tmp.mp4')
    fit = [] if (W, H) == WIDE else ['-vf', f'scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black,setsar=1']
    encoder = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{WIDE[0]}x{WIDE[1]}',
                                '-r', str(FPS), '-i', '-', *fit, *ENCODE, str(temp)], stdin=subprocess.PIPE)
    try:
        for frame in drawer.frames(unit):
            encoder.stdin.write(frame.tobytes())
        encoder.stdin.close()
        if encoder.wait(timeout=900):
            raise RuntimeError('影像編碼失敗')
    finally:
        if encoder.poll() is None:
            encoder.kill()
    finish(temp, out, unit['len'])


@lru_cache(maxsize=200)
def aim(path, mtime, canvas):
    """影片比例和畫布差很多時怎麼放：看頭中尾三格的臉，都裁得進去就回裁切中心 (x, y)（0–1）；沒有臉或裁不下回 None（整個放進去、四周模糊）。"""
    w, h = core.shown_size(path)
    k = min(w / canvas[0], h / canvas[1])
    half = canvas[0] * k / w / 2, canvas[1] * k / h / 2
    small = tuple(round(v * 640 / max(w, h) / 2) * 2 for v in (w, h))
    long = core.duration(Path(path))
    faces, looks = [], min(max(3, round(long / 10)), 9)                        # 片子越長多看幾格
    for at in (0.1 + 0.8 * i / (looks - 1) for i in range(looks)):
        found = fx.faces_at(str(path), mtime, long * at, small)
        if found:
            faces.append(max(found, key=lambda b: (b[2] - b[0]) * (b[3] - b[1])))
    if len(faces) < 2:
        return None
    boxes = [(a / small[0], b / small[1], c / small[0], d / small[1]) for a, b, c, d in faces]
    spot = []
    for axis in (0, 1):
        low, high = min(b[axis] for b in boxes), max(b[axis + 2] for b in boxes)
        if high - low > half[axis] * 2:
            return None
        middle = (low + high) / 2
        if axis:                                                               # 上下：臉放在偏上面，頭頂留一點、身體多一點
            middle = max(min(middle + half[1] * 0.25, low - (high - low) * 0.35 + half[1]), high - half[1])
        spot.append(min(max(middle, half[axis]), 1 - half[axis]))
    return tuple(spot)


def softly(w, h):
    """整個放進 w×h，四周用同一張模糊的補滿。"""
    tiny = f'{max(w // 16, 2) * 2}:{max(h // 16, 2) * 2}'
    return (f'split[back][front];[back]scale={tiny}:force_original_aspect_ratio=increase,crop={tiny},boxblur=4:2,scale={w}:{h},eq=brightness=-0.12[soft];'
            f'[front]scale={w}:{h}:force_original_aspect_ratio=decrease[whole];[soft][whole]overlay=(W-w)/2:(H-h)/2')


def place_filter(canvas, size=None, path=None, fit=''):
    """自己的影片怎麼放進畫布（只管位置大小）。fit＝core.Project.placing 算好的放法：blur 整個放進去、四周模糊；black 補黑邊；crop 裁滿；空白＝自動。
    自動：橫式畫布補黑邊（4:3 的直播之後還要認黑邊）。跟著出片比例的畫布：比例差不多就填滿；
    差很多（直式影片出方形、分鏡板的直式字卡配一支橫的影片）就跟著臉裁，沒有臉就整個放進去、四周用同一張模糊的補滿。"""
    w, h = size or canvas
    if fit == 'blur':
        return softly(w, h)
    if fit == 'black' or tuple(canvas) == WIDE:
        return f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black'
    fill = f'scale={w}:{h}:force_original_aspect_ratio=increase'
    if path:
        have = core.shown_size(path)
        if abs(math.log(have[0] / have[1]) - math.log(canvas[0] / canvas[1])) > 0.08:
            spot = aim(str(path), Path(path).stat().st_mtime_ns, tuple(canvas))
            if spot is None and fit == 'crop':
                return f'{fill},crop={w}:{h}'
            if spot is None:
                return softly(w, h)
            return f"{fill},crop={w}:{h}:'min(max(iw*{spot[0]:.4f}-ow/2,0),iw-ow)':'min(max(ih*{spot[1]:.4f}-oh/2,0),ih-oh)'"
    return f'{fill},crop={w}:{h}'


def footage_filter(canvas, size=None, path=None, fit=''):
    """place_filter 再加上 30fps 和補滿最後一格。size＝實際要算多大（即時預覽用小的）。"""
    return f'{place_filter(canvas, size, path, fit)},setsar=1,fps={FPS},tpad=stop_mode=clone:stop_duration=1'


def from_file(unit):
    """使用者自己的影片（不是分鏡板做的頂替小片）。"""
    return bool(unit.get('footage')) and not board.is_still(unit['footage'])


def is_long(units):
    return sum(u['len'] for u in units if from_file(u)) > LONG


def small_size(canvas):
    k = min(SMALL / min(canvas), 1)
    return tuple(round(v * k / 2) * 2 for v in canvas)


def light_name(key, canvas):
    return f'light-{digest(key, small_size(canvas), ROUGH)}.mp4'


def steady_filter(canvas, unit, size=None):
    """長片用：第 0 格一定對到檔案的開頭，從中間切才會和整支轉的時候同一格。"""
    return footage_filter(canvas, size, unit['path'], unit.get('fit', '')).replace(f'fps={FPS}', f'fps={FPS}:start_time=0')


def draw_light(unit, canvas, out, drawn=None):
    """預覽用的小一號畫面。drawn＝已經畫好的大張那一段（卡片、定格）；自己的影片直接讀原檔。"""
    temp, size = out.with_name(out.stem + '.tmp.mp4'), small_size(canvas)
    shape = f'scale={size[0]}:{size[1]},setsar=1' if drawn else steady_filter(canvas, unit, size)
    assemble.run(['ffmpeg', '-y', '-v', 'error', '-i', str(drawn or unit['path']), '-an', '-vf', shape, '-frames:v', str(unit['len']), *ROUGH, str(temp)],
                 timeout=3600)
    finish(temp, out, unit['len'])


def draw_piece(unit, lo, hi, out):
    """自己的影片只切第 lo..hi 格，直接從原檔轉成畫布大小。"""
    temp, start = out.with_name(out.stem + '.tmp.mp4'), max(lo // FPS - LEAD, 0)       # 從整秒開始讀：24 格的影片換算成 30 格時，取捨才和整支轉的一樣
    assemble.run(['ffmpeg', '-y', '-v', 'error', *(['-ss', str(start)] if start else []), '-i', unit['path'], '-an', '-vf',
                  f"{steady_filter((W, H), unit)},trim=start_frame={lo - start * FPS},setpts=PTS-STARTPTS", *RATE, '-frames:v', str(hi - lo), *ENCODE, str(temp)],
                 timeout=3600)
    finish(temp, out, hi - lo)


def draw_footage(unit, out):
    """自己的影片轉成畫布大小、30fps，長度剛好 len 格。"""
    temp = out.with_name(out.stem + '.tmp.mp4')
    if board.is_still(unit.get('footage')) and not board.is_moving(unit['footage']):                  # 分鏡板的靜止小片：每一格都一樣，只壓一秒再原樣接滿
        second = out.with_name(out.stem + '.one.mp4')
        assemble.run(['ffmpeg', '-y', '-v', 'error', '-i', unit['path'], '-an', '-vf', footage_filter((W, H), path=unit['path'], fit=unit.get('fit', '')), '-frames:v', str(FPS), *ENCODE, '-bf', '0', str(second)], timeout=600)
        assemble.run(['ffmpeg', '-y', '-v', 'error', '-stream_loop', '-1', '-i', str(second), '-c', 'copy', '-frames:v', str(unit['len']), str(temp)], timeout=600)
        second.unlink()
        finish(temp, out, unit['len'])
        return
    assemble.run(['ffmpeg', '-y', '-v', 'error', '-i', unit['path'], '-an', '-vf',
                  footage_filter((W, H), path=unit['path'], fit=unit.get('fit', '')), '-frames:v', str(unit['len']), *ENCODE, str(temp)],
                 timeout=3600)
    finish(temp, out, unit['len'])


def overlay_chain(overlays, start, seconds, first_input, video):
    """這一段看得到的素材：回傳 (ffmpeg 輸入參數, 濾鏡, 最後的影像標籤)。"""
    inputs, chains, index = [], [], first_input
    for item in overlays:
        a, b = max(item['at'], start), min(item['at'] + item['dur'], start + seconds)
        if b - a < 0.5 / FPS:
            continue
        if item['kind'] == 'image':
            inputs += ['-loop', '1', '-framerate', str(FPS), '-t', f'{b - a:.3f}', '-i', item['path']]
        else:
            offset = a - item['at'] + item.get('from', 0.0)
            if item.get('seconds'):                          # 影片比放的長度短：停在最後一格，不要消失
                offset = min(offset, max(item['seconds'] - 2 / FPS, 0))
            inputs += ['-ss', f'{offset:.3f}', '-t', f'{b - a:.3f}', '-i', item['path']]
        if item['mode'] == 'broll':                          # B-roll：裁滿整個畫面，人聲照走
            shape, place = f'scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}', '0:0'
        elif item['mode'] == 'full':
            shape, place = (f'scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black',
                            '0:0')
        else:
            shape, place = f"scale={round(item['scale'] * W / 2) * 2 if item.get('scale') else 520}:-2", 'W-w-48:64'
            if 'x' in item:
                place = f"{round(item['x'] * W)}:{round(item['y'] * H)}"
        if item.get('chroma'):                              # 綠幕／藍幕去背
            colour = '0x00D000' if item['chroma'] == 'green' else '0x0047BB'
            shape = f'chromakey={colour}:0.16:0.08,' + shape.replace(':black', ':black@0')
        chains.append(f'[{index}:v]{shape},setsar=1,setpts=PTS-STARTPTS+{a - start:.3f}/TB[m{index}]')
        chains.append(f"[{video}][m{index}]overlay={place}:eof_action={'pass' if item['kind'] == 'image' else 'repeat'}:"
                      f"enable='between(t,{a - start:.3f},{b - start - 0.001:.3f})'[v{index}]")
        video = f'v{index}'
        index += 1
    return inputs, chains, video, index


def cut_segment(source, a, b, speed, events, overlays, start, out, encode=ENCODE):
    """source 的第 a..b 格，變速後疊素材、燒字幕。events 以本段第 0 格起算；start＝本段在成片的起始秒。"""
    frames = assemble.out_frames(a, b, speed)
    temp = out.with_name(out.stem + '.tmp.mp4')
    head = f'setpts=(PTS-STARTPTS)/{speed},fps={FPS},tpad=stop_mode=clone:stop_duration=1' if speed != 1 else 'setpts=PTS-STARTPTS'
    inputs, chains, video, count = overlay_chain(overlays, start, frames / FPS, 1, 'v0')
    chains = [f'[0:v]{head}[v0]', *chains]
    if events:
        inputs += ['-f', 'rawvideo', '-pix_fmt', 'rgba', '-s', f'{W}x{burn.BAND}', '-r', str(FPS), '-i', 'pipe:0']
        chains.append(f'[{video}][{count}:v]overlay=0:{burn.BAND_TOP}:eof_action=pass[sub]')
        video = 'sub'
    command = ['ffmpeg', '-y', '-v', 'error', '-ss', f'{max(a - 0.25, 0) / FPS:.6f}', '-t', f'{(b - a) / FPS:.6f}',
               '-i', str(source), *inputs, '-filter_complex', ';'.join(chains), '-map', f'[{video}]',
               *RATE, '-frames:v', str(frames), *encode, str(temp)]
    if not events:
        assemble.run(command, timeout=900)
    else:
        process = subprocess.Popen(command, stdin=subprocess.PIPE)
        blank, at = bytes(W * burn.BAND * 4), 0
        try:
            for x, y, text, words in [*events, [frames, frames, '', []]]:
                for _ in range(max(x - at, 0)):
                    process.stdin.write(blank)
                line = burn.strip(text, words) if y > x else blank
                for _ in range(y - x):
                    process.stdin.write(line)
                at = max(at, y)
            process.stdin.close()
            if process.wait(timeout=900):
                raise RuntimeError('燒字幕編碼失敗')
        finally:
            if process.poll() is None:
                process.kill()
    finish(temp, out, frames)


def apply_fx(source, out, items, anchors, footage, frames, encode):
    temp = out.with_name(out.stem + '.tmp.mp4')
    fx.render(source, temp, items, anchors, footage, encode)
    finish(temp, out, frames)


def visible(overlays, at, frames):
    """成片第 at 格起這一段看得到的素材。"""
    start = at / FPS
    return [o for o in overlays if o['at'] < start + frames / FPS and o['at'] + o['dur'] > start]


def local_fx(effects, at, frames):
    """這一段碰得到的特效，改成以本段第 0 格起算（進度仍照整個區間）。"""
    return [dict(e, f0=e['f0'] - at, f1=e['f1'] - at) for e in effects if e['f0'] < at + frames and e['f1'] > at]


def anchor_of(clips, frame):
    """成片第 frame 格是主軌的哪個單元、第幾格（轉場要拿它當「前一個畫面」）。"""
    at = 0
    for name, a, b, speed in clips:
        frames = assemble.out_frames(a, b, speed)
        if frame < at + frames:
            return name, min(a + int((max(frame, at) - at) * speed), b - 1)
        at += frames
    raise ValueError(f'成片沒有第 {frame} 格')


def render_part(source, a, b, speed, at, events, overlays, items, anchors, footage, out):
    """成片第 at 格起的一段。順序：主軌畫面 → 轉場 → 疊加素材 → 特效 → 字幕。items 以本段起算。"""
    frames, start = assemble.out_frames(a, b, speed), at / FPS
    moves = [e for e in items if fx.kind(e['name']) == 'transition']
    others = [e for e in items if fx.kind(e['name']) != 'transition']
    stages = []
    if moves:
        stages.append(lambda i, o, enc: cut_segment(i, a, b, speed, [], [], start, o, enc))
        stages.append(lambda i, o, enc: apply_fx(i, o, moves, anchors, footage, frames, enc))
        if overlays:
            stages.append(lambda i, o, enc: cut_segment(i, 0, frames, 1.0, [], overlays, start, o, enc))
    else:
        stages.append(lambda i, o, enc: cut_segment(i, a, b, speed, [], overlays, start, o, enc))
    if others:
        stages.append(lambda i, o, enc: apply_fx(i, o, others, {}, footage, frames, enc))
    if events:
        stages.append(lambda i, o, enc: cut_segment(i, 0, frames, 1.0, events, [], 0.0, o, enc))
    current, temps = source, []
    try:
        for number, stage in enumerate(stages, 1):
            last = number == len(stages)
            target = out if last else out.with_name(f'{out.stem}.{number}.tmp.mp4')
            if not last:
                temps.append(target)
            stage(current, target, ENCODE if last else SHARP)
            current = target
    finally:
        for temp in temps:
            temp.unlink(missing_ok=True)


def place_elements(effects, clips, frame_of):
    """每個文字／貼紙在分段算圖前先定好一個位置：看整段期間畫面上的臉，整個避開。
    各段自己定位的話，跨切點、定格、轉場的字會中途跳位。"""
    total = sum(assemble.out_frames(a, b, speed) for _, a, b, speed in clips)
    placed = []
    for item in effects:
        if fx.kind(item['name']) != 'element':
            placed.append(item)
            continue
        faces = []
        for frame in fx.sample_frames(item['f0'], min(item['f1'], total)):
            name, index = anchor_of(clips, frame)
            path, _, index = frame_of(name, index)
            faces += fx.faces_at(str(path), path.stat().st_mtime, index / FPS)
        placed.append(dict(item, spot=fx.spot_for(item['name'], item, faces)))
    return placed


def move_anchors(items, clips, at, frame_of):
    """本段每個轉場要的前一格：回傳 (指紋清單, 取畫面的函式)。"""
    moves = [e for e in items if fx.kind(e['name']) == 'transition']
    spots = [frame_of(*anchor_of(clips, max(e['f0'] + at - 1, 0))) for e in moves]
    return [[key, index] for _, key, index in spots], lambda: {n: fx.grab(path, index) for n, (path, _, index) in enumerate(spots)}


def sound_of(path):
    """影片或聲音檔的 48k 立體聲；沒有聲音軌回空陣列。"""
    if not core.has_audio(path):
        return np.zeros((0, 2), dtype='<i2')
    raw = assemble.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vn', '-ac', '2', '-ar', str(SR), '-f', 's16le', '-'])
    return np.frombuffer(raw, dtype='<i2').reshape(-1, 2)


def source_audio(audio, units):
    """主軌素材的聲音：卡片底片一段，後面接每支自己影片的聲音，每段對齊到整格。"""
    footage = [u for u in units if u.get('footage')]
    still = [u for u in units if u.get('freeze')]
    cards = units[-1]['base'] + units[-1]['len'] - sum(u['len'] for u in footage + still)
    pieces = []
    for path, frames in [(audio, cards), *[(u['path'], u['len']) for u in footage], *[(None, u['len']) for u in still]]:
        samples = sound_of(path)[:frames * assemble.PER_FRAME] if path else np.zeros((0, 2), dtype='<i2')
        pieces += [samples, np.zeros((frames * assemble.PER_FRAME - len(samples), 2), dtype='<i2')]
    return np.concatenate(pieces)


def write_wav(path, samples):
    with wave.open(str(path), 'wb') as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(SR)
        handle.writeframes(samples.astype('<i2').tobytes())


def note_of(path):
    """影片檔裡記的字（concat 的 note）；沒有回空字串。"""
    if not path.is_file():
        return ''
    return assemble.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags=comment', '-of', 'csv=p=0', str(path)]).decode().strip()


def concat(parts, sound, out, copy_sound, note=''):
    """段落無損串接再配上聲音；sound＝None 只接畫面。note＝記在檔案裡的字。"""
    temp = Path(tempfile.mkdtemp(prefix='join_', dir=out.parent))
    try:
        listing = temp / 'list.txt'
        listing.write_text(''.join(map(machine.concat_line, parts)), encoding='utf-8')
        target = temp / 'out.mp4'
        audio = [] if sound is None else ['-map', '1:a', *(['-c:a', 'copy'] if copy_sound else ['-c:a', 'aac', '-b:a', '192k'])]
        assemble.run(['ffmpeg', '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', str(listing),
                      *([] if sound is None else ['-i', str(sound)]), '-map', '0:v', '-c:v', 'copy', *audio,
                      *(['-metadata', f'comment={note}'] if note else []), '-movflags', '+faststart', str(target)])
        os.replace(target, out)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def build(plan):
    spec = core.read_json(plan['spec'])
    job = core.read_json(plan['job'])
    shots = core.read_json(plan['timeline'])
    cards = core.read_json(plan['cards'])
    cache = Path(plan['cache'])
    cache.mkdir(parents=True, exist_ok=True)
    burn.LOOK = plan.get('substyle') or None
    canvas = tuple(plan.get('canvas') or WIDE)
    use_canvas(canvas)
    units = core.Project.units(None, shots, plan.get('footage') or [], plan.get('freeze') or [])
    keys = {name: shaped(key) for name, key in clean_keys(units, shots, cards, spec['chapters']).items()}
    by_name = {u['u']: u for u in units}
    drawer = Drawer(job, cards, spec, shots)
    drawn = 0
    long = is_long(units)
    sliced = {u['u'] for u in units if long and from_file(u)}      # 這幾支不整支轉，出片用到哪段切哪段
    whole, pieces = dict(keys), set()                       # whole＝還沒調色之前的指紋
    files, raw, graded = {}, {}, {}                         # 調節／畫面工具改過的單元：另存一支，後面的剪接、轉場、特效都拿它
    looks = plan.get('look') or {}
    for u in units:                                         # 定格排在最後，來源的指紋這時已經算好
        name = u['u']
        if u.get('freeze'):
            keys[name] = whole[name] = digest(ENCODE, name, keys[u['freeze']['of']])
        files[name] = raw[name] = cache / f"clean-{keys[name]}.mp4"
        values, look = adjust.effective(plan.get('adjust'), name), looks.get(name) or {}
        if values or look:
            graded[name] = (values, look)
            keys[name] = digest(keys[name], values, look, stamp([HERE / 'adjust.py', HERE / 'clipfx.py']))
            files[name] = cache / f"adj-{keys[name]}.mp4"

    def grade(name, source, out, frames, encode, look, k=1.0):
        values = graded[name][0]
        temp = out.with_name(out.stem + '.tmp.mp4')
        if look:
            turned = out.with_name(out.stem + '.look.tmp.mp4')
            clipfx.render(source, turned, look, frames, SHARP if values else encode, (W, H))
        if values:
            adjust.render(turned if look else source, temp, values, encode, k)
            if look:
                turned.unlink()
        else:
            turned.replace(temp)
        finish(temp, out, frames)
        print(f'SEGMENT_ADJUSTED {name}', flush=True)

    def fetch(name, a, b):
        """這一段的第 a..b 格在哪個檔：(檔案, 指紋, 檔案的第 0 格是這一段的第幾格, 檔案幾格)。"""
        nonlocal drawn
        unit = by_name[name]
        if name not in sliced:
            return clean(name), keys[name], 0, unit['len']
        values, look = graded.get(name, ({}, {}))
        if look.get('reverse'):                             # 倒放是一塊一塊原地倒：整塊一起切
            edges = [0, *(m for m in look.get('marks', []) if 0 < m < unit['len']), unit['len']]
            a, b = max(e for e in edges if e <= a), min(e for e in edges if e >= b)
            look = dict(look, marks=[m - a for m in edges if a < m < b])
        key = digest(whole[name], a, b, ENCODE)
        source = path = cache / f'piece-{key}.mp4'
        if name in graded:
            key = digest(key, values, look, stamp([HERE / 'adjust.py', HERE / 'clipfx.py']))
            path = cache / f'piece-{key}.mp4'
        if not path.is_file():
            if not source.is_file():
                draw_piece(unit, a, b, source)
                drawn += 1
                print(f'SEGMENT_DRAWN {name} {a}-{b}', flush=True)
            if name in graded:
                grade(name, source, path, b - a, ENCODE, look)
        pieces.update((source, path))
        return path, key, a, b - a

    def frame_of(name, index):
        """某一格在哪個檔的第幾格：(檔案, 指紋, 第幾格)。"""
        path, key, start, _ = fetch(name, index, index + 1)
        return path, key, index - start

    lights = {u['u']: (cache / light_name(whole[u['u']], canvas), cache / light_name(keys[u['u']], canvas)) for u in units} if long else {}

    def light(name):
        """預覽用的小一號那一段。"""
        nonlocal drawn
        plain, done = lights[name]
        if not done.is_file():
            if not plain.is_file():
                if name not in sliced:
                    clean(name)
                draw_light(by_name[name], canvas, plain, None if name in sliced else raw[name])
                drawn += name in sliced
                print(f'SEGMENT_LIGHT {name}', flush=True)
            if name in graded:
                use_canvas(small_size(canvas))
                try:
                    grade(name, plain, done, by_name[name]['len'], ROUGH, graded[name][1], W / canvas[0])
                finally:
                    use_canvas(canvas)
        return done

    def clean(name):
        nonlocal drawn
        if not files[name].is_file():
            unit = by_name[name]
            if not raw[name].is_file():
                if unit.get('freeze'):
                    temp = raw[name].with_name(raw[name].stem + '.tmp.mp4')
                    source, _, index = frame_of(unit['freeze']['of'], unit['freeze']['frame'])
                    clipfx.freeze(source, index, temp, unit['len'], ENCODE)
                    finish(temp, raw[name], unit['len'])
                elif unit.get('footage'):
                    draw_footage(unit, raw[name])
                else:
                    draw_clean(drawer, unit, raw[name])
                drawn += 1
                print(f'SEGMENT_DRAWN {name}', flush=True)
            if name in graded:
                grade(name, raw[name], files[name], unit['len'], ENCODE, graded[name][1])
        return files[name]

    window = plan.get('window')
    if window:
        build_window(window, by_name, fetch, frame_of)
        print(f'SEGMENTS_OK drawn={drawn} window=1', flush=True)
        return
    for unit in units:
        if unit['u'] not in sliced:
            clean(unit['u'])
    total = units[-1]['base'] + units[-1]['len']
    audio = Path(plan['audio'])
    own = any(u.get('footage') or u.get('freeze') for u in units)
    if plan.get('preview'):
        out = Path(plan['preview'])
        parts = [light(u['u']) if long else files[u['u']] for u in units]
        mark = digest([p.name for p in parts], stamp([audio]), total)
        if note_of(out.with_name('preview.mp4')) == mark:   # 跟現在這支一模一樣（只是出片）：不用再接一次
            out.unlink(missing_ok=True)
            print('PREVIEW_SAME', flush=True)
        elif own:                                           # 自己影片的聲音要接上去
            sound = out.with_name(out.stem + '.wav')
            write_wav(sound, source_audio(audio, units))
            try:
                concat(parts, sound, out, False, mark)
            finally:
                sound.unlink(missing_ok=True)
        else:
            concat(parts, audio, out, True, mark)
        if out.is_file() and assemble.frame_count(out) != total:
            raise RuntimeError('預覽片格數不對')
    only = plan.get('clean')
    if only:                                                 # 遮擋閘門用：先出乾淨版（沒有字幕、疊加素材、畫面上的文字）量臉與人物，之後才燒正式片
        style = digest(stamp([HERE / 'burn.py', HERE / 'typeset.py', CANVAS / 'film_cards.py']), burn.LOOK)
        effects = [e for e in only['fx'] if fx.kind(e['name']) == 'motion']      # 只留會改變人物位置的鏡頭動作；文字貼紙、疊加特效、改臉都不放
        engine, parts, at = (stamp(core.engine_files()) if effects else ''), [], 0
        for name, a, b, speed in only['clips']:
            frames = assemble.out_frames(a, b, speed)
            items = local_fx(effects, at, frames)
            unit = by_name[name]
            source, key, start, size = fetch(name, a, b)
            a, b = a - start, b - start
            if a == 0 and b == size and speed == 1 and not items:
                parts.append(source)
            else:
                part = cache / f'cut-{digest(key, a, b, speed, [], [], items, [], engine, style, ENCODE)}.mp4'
                if not part.is_file():
                    render_part(source, a, b, speed, at, [], [], items, {}, bool(unit.get('footage')), part)
                parts.append(part)
            at += frames
        concat(parts, None, Path(only['out']), False)
        if assemble.frame_count(Path(only['out'])) != at:
            raise RuntimeError(f'乾淨版格數不對：要 {at}，得到 {assemble.frame_count(Path(only["out"]))}')
        print(f'SEGMENTS_OK drawn={drawn} clean={at}', flush=True)
        return
    final, made = plan.get('final'), 0
    if final:
        style = digest(stamp([HERE / 'burn.py', HERE / 'typeset.py', CANVAS / 'film_cards.py']), burn.LOOK)
        effects = place_elements(final.get('fx') or [], final['clips'], frame_of)
        engine = stamp(core.engine_files()) if effects else ''
        parts, clear, runs, at = [], [], [], 0             # clear＝給版型取景看的版本（沒打碼、沒改臉）

        def part_of(name, a, b, speed, at, events, seen, items):
            nonlocal made
            unit = by_name[name]
            source, key, start, size = fetch(name, a, b)
            a, b = a - start, b - start
            if a == 0 and b == size and speed == 1 and not events and not seen and not items:
                return source
            spots, anchors = move_anchors(items, final['clips'], at, frame_of)
            stamped = [dict(o, seen=Path(o['path']).stat().st_mtime_ns, at=round(o['at'] - at / FPS, 3)) for o in seen]
            part = cache / f'cut-{digest(key, a, b, speed, events, stamped, items, spots, engine, style, ENCODE)}.mp4'
            if not part.is_file():
                render_part(source, a, b, speed, at, events, seen, items, anchors(), bool(unit.get('footage')), part)
                made += 1
                print(f'SEGMENT_CUT {name} {len(parts) + 1}/{len(final["clips"])}', flush=True)
            return part

        for name, a, b, speed in final['clips']:
            unit = by_name[name]
            frames = assemble.out_frames(a, b, speed)
            events = [[max(x, at) - at, min(y, at + frames) - at, text, words]
                      for x, y, text, words in final['events'] if x < at + frames and y > at]
            seen = visible(final['overlays'], at, frames)
            items = local_fx(effects, at, frames)
            parts.append(part_of(name, a, b, speed, at, events, seen, items))
            if final.get('detect'):
                rest = [e for e in items if not fx.content_only(e['name'])]
                clear.append(parts[-1] if rest == items else part_of(name, a, b, speed, at, events, seen, rest))
            runs.append([unit['base'] + a, unit['base'] + b, speed])
            at += frames
        out = Path(final['out'])
        sound = out.with_name(out.stem + '.wav')
        write_wav(sound, assemble.cut_audio(source_audio(audio, units), runs))
        try:
            concat(parts, sound, out, False)
        finally:
            sound.unlink(missing_ok=True)
        if assemble.frame_count(out) != at:
            raise RuntimeError(f'成片格數不對：要 {at}，得到 {assemble.frame_count(out)}')
        if final.get('detect'):
            concat(clear, None, Path(final['detect']), False)
        for old in cache.glob('cut-*.mp4'):                 # 這次用不到的舊段清掉（都能重做）
            if old not in parts and old not in clear:
                old.unlink()
        for old in cache.glob('piece-*.mp4'):
            if old not in pieces:
                old.unlink()
    keep = {f for name in files if name not in sliced for f in (files[name], raw[name])} | {f for pair in lights.values() for f in pair}
    for old in [*cache.glob('clean-*.mp4'), *cache.glob('adj-*.mp4'), *cache.glob('light-*.mp4')]:
        if old not in keep:
            old.unlink()
    print(f'SEGMENTS_OK drawn={drawn} cut={made} units={len(units)}', flush=True)


def build_window(window, by_name, fetch, frame_of):
    """某個特效的預覽小片：成片第 f0..f1 格的畫面（疊素材、特效都算好，沒有字幕與聲音）。"""
    out = Path(window['out'])
    temp = Path(tempfile.mkdtemp(prefix='win_', dir=out.parent))
    try:
        parts, at = [], 0
        effects = place_elements([e for e in window['fx'] if e['f0'] < window['f1'] and e['f1'] > window['f0']], window['clips'], frame_of)
        for name, a, b, speed in window['clips']:
            frames = assemble.out_frames(a, b, speed)
            lo, hi = max(window['f0'], at), min(window['f1'], at + frames)
            if lo < hi:
                x = min(a + int((lo - at) * speed), b - 1)
                y = min(max(a + round((hi - at) * speed), x + 1), b)
                length = assemble.out_frames(x, y, speed)
                items = local_fx(effects, lo, length)
                _, anchors = move_anchors(items, window['clips'], lo, frame_of)
                source, _, start, _ = fetch(name, x, y)
                part = temp / f'{len(parts):03d}.mp4'
                render_part(source, x - start, y - start, speed, lo, [], visible(window['overlays'], lo, length), items, anchors(),
                            bool(by_name[name].get('footage')), part)
                parts.append(part)
            at += frames
        if not parts:
            raise ValueError('這個特效在成片範圍外')
        concat(parts, None, out, False)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        build(json.loads(Path(argv[0]).read_text(encoding='utf-8')))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'ERROR {type(error).__name__}: {error}', flush=True)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
