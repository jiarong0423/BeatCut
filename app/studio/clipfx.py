"""片段工具：鏡像、旋轉、裁切放大、倒放、定格。跟「調節」一樣跟著那一鏡走，另存一支衍生檔，原檔不動。"""
import re
import shutil
import tempfile
from pathlib import Path

import assemble
import machine

W, H, FPS = 1920, 1080, 30
FIELDS = {'flip': (False, True), 'vflip': (False, True), 'rotate': (0, 90, 180, 270), 'zoom': (1.0, 3.0),
          'panx': (-1.0, 1.0), 'pany': (-1.0, 1.0), 'reverse': (False, True)}
DEFAULTS = {'flip': False, 'vflip': False, 'rotate': 0, 'zoom': 1.0, 'panx': 0.0, 'pany': 0.0, 'reverse': False}
FREEZE = re.compile(r'z:(.+)@(\d+)x(\d+)')
CHUNK = 60                                        # 倒放一次最多放進記憶體的格數


def clean(values):
    """只收認得的欄位與範圍；等於預設的拿掉。
    marks＝按下倒放那一刻的切點（單元內格數）：每一塊在原地倒放，切開過的片段才不會拿到另一頭的畫面。"""
    if not isinstance(values, dict) or set(values) - set(FIELDS) - {'marks'}:
        raise ValueError(f'畫面工具的欄位只有 {", ".join(FIELDS)}')
    out = {}
    marks = values.get('marks', [])
    if not isinstance(marks, list) or len(marks) > 500 or any(type(m) is not int or m < 0 for m in marks):
        raise ValueError('marks 要是最多 500 個切點格數')
    if marks and values.get('reverse') is True:
        out['marks'] = sorted(set(marks))
    for key, value in values.items():
        if key == 'marks':
            continue
        if key in ('flip', 'vflip', 'reverse'):
            if not isinstance(value, bool):
                raise ValueError(f'{key} 只能是 true 或 false')
        elif key == 'rotate':
            if value not in FIELDS[key]:
                raise ValueError('旋轉只能是 0、90、180、270')
        else:
            low, high = FIELDS[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise ValueError(f'{key} 要在 {low}–{high} 之間')
            value = round(float(value), 3)
        if value != DEFAULTS[key]:
            out[key] = value
    if ('panx' in out or 'pany' in out) and 'zoom' not in out:
        out.pop('panx', None)
        out.pop('pany', None)
    return out


def filters(values, size=(W, H)):
    """畫面幾何的 ffmpeg 濾鏡（不含倒放）。size＝畫布大小。"""
    chain, (w, h) = [], size
    if values.get('flip'):
        chain.append('hflip')
    if values.get('vflip'):
        chain.append('vflip')
    turn = values.get('rotate', 0)
    if turn == 180:
        chain.append('hflip,vflip')
    elif turn:
        chain.append(f"transpose={1 if turn == 90 else 2},scale={w}:{h}:force_original_aspect_ratio=decrease,"
                     f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black")
    zoom = values.get('zoom', 1.0)
    if zoom > 1:
        cw, ch = int(w / zoom) // 2 * 2, int(h / zoom) // 2 * 2
        x = round((w - cw) * (0.5 + values.get('panx', 0.0) / 2))
        y = round((h - ch) * (0.5 + values.get('pany', 0.0) / 2))
        chain.append(f'crop={cw}:{ch}:{x}:{y},scale={w}:{h}:flags=lanczos')
    return ','.join([*chain, 'setsar=1'])


def render(source, out, values, frames, encode, size=(W, H)):
    """source → out（格數不變）。倒放分段做，記憶體不會隨片長增加。"""
    shape = filters(values, size)
    if not values.get('reverse'):
        assemble.run(['ffmpeg', '-y', '-v', 'error', '-i', str(source), '-vf', shape, '-an', '-frames:v', str(frames), *encode, str(out)], timeout=3600)
        return
    temp = Path(tempfile.mkdtemp(prefix='rev_', dir=Path(out).parent))
    edges = [0, *(m for m in values.get('marks', []) if 0 < m < frames), frames]
    try:
        order = []
        for lo, hi in zip(edges, edges[1:]):                                # 一塊一塊原地倒放
            parts = []
            for start in range(lo, hi, CHUNK):
                count = min(CHUNK, hi - start)
                part = temp / f'{start:06d}.mp4'
                assemble.run(['ffmpeg', '-y', '-v', 'error', '-ss', f'{max(start - 0.25, 0) / FPS:.6f}', '-i', str(source), '-frames:v',
                              str(count), '-vf', f'trim=end_frame={count},reverse,{shape}', '-an', *encode, str(part)], timeout=900)
                parts.append(part)
            order += reversed(parts)
        listing = temp / 'list.txt'
        listing.write_text(''.join(map(machine.concat_line, order)), encoding='utf-8')
        assemble.run(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(listing), '-c', 'copy', str(out)], timeout=900)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


# ── 即時預覽用：同樣的規則，一格一格在記憶體裡做 ────────
def source_frame(values, n, length):
    """倒放之後，第 n 格是原本的第幾格（每一塊原地倒放，和 render 同一套切點）。"""
    if not values.get('reverse'):
        return n
    edges = [0, *(m for m in values.get('marks', []) if 0 < m < length), length]
    lo, hi = next((a, b) for a, b in zip(edges, edges[1:]) if a <= n < b)
    return lo + hi - 1 - n


def window(values, w, h):
    """裁切放大取哪一塊：(x, y, 寬, 高)，單位和 w、h 一樣。"""
    zoom = values.get('zoom', 1.0)
    cw, ch = w / zoom, h / zoom
    return (w - cw) * (0.5 + values.get('panx', 0.0) / 2), (h - ch) * (0.5 + values.get('pany', 0.0) / 2), cw, ch


def apply(frame, values, size):
    """一格 RGB 套鏡像、旋轉、裁切放大（和 filters 同順序），縮成 size。"""
    import cv2
    import numpy as np
    if values.get('flip'):
        frame = frame[:, ::-1]
    if values.get('vflip'):
        frame = frame[::-1]
    h, w = frame.shape[:2]
    turn = values.get('rotate', 0)
    if turn == 180:
        frame = frame[::-1, ::-1]
    elif turn:
        turned = np.rot90(frame, -1 if turn == 90 else 1)
        k = min(w / h, h / w)
        tw, th = max(round(h * k), 1), max(round(w * k), 1)
        canvas = np.zeros((h, w, 3), np.uint8)
        x, y = (w - tw) // 2, (h - th) // 2
        canvas[y:y + th, x:x + tw] = cv2.resize(np.ascontiguousarray(turned), (tw, th), interpolation=cv2.INTER_AREA)
        frame = canvas
    if values.get('zoom', 1.0) > 1:
        x, y, cw, ch = window(values, w, h)
        frame = frame[round(y):max(round(y + ch), round(y) + 1), round(x):max(round(x + cw), round(x) + 1)]
    frame = np.ascontiguousarray(frame)
    if frame.shape[1::-1] != tuple(size):
        smaller = size[0] < frame.shape[1]
        frame = cv2.resize(frame, tuple(size), interpolation=cv2.INTER_AREA if smaller else cv2.INTER_CUBIC)
    return frame


def carry(box, values, aspect):
    """原畫面上的框（0～1）在套過畫面工具之後落在哪；完全跑出畫面回 None。aspect＝畫布寬／高。"""
    x0, y0, x1, y1 = box
    turn = values.get('rotate', 0)
    if bool(values.get('flip')) != (turn == 180):
        x0, x1 = 1 - x1, 1 - x0
    if bool(values.get('vflip')) != (turn == 180):
        y0, y1 = 1 - y1, 1 - y0
    if turn in (90, 270):
        x0, y0, x1, y1 = (1 - y1, x0, 1 - y0, x1) if turn == 90 else (y0, 1 - x1, y1, 1 - x0)
        k = min(aspect, 1 / aspect)
        wide, high = k / aspect, k * aspect                                 # 轉過來的畫面佔畫布多寬、多高
        x0, x1 = ((1 - wide) / 2 + v * wide for v in (x0, x1))
        y0, y1 = ((1 - high) / 2 + v * high for v in (y0, y1))
    x, y, cw, ch = window(values, 1.0, 1.0)
    x0, y0, x1, y1 = (x0 - x) / cw, (y0 - y) / ch, (x1 - x) / cw, (y1 - y) / ch
    if x1 <= 0 or y1 <= 0 or x0 >= 1 or y0 >= 1:
        return None
    return max(x0, 0.0), max(y0, 0.0), min(x1, 1.0), min(y1, 1.0)


def freeze_name(unit, frame, length):
    return f'z:{unit}@{frame}x{length}'


def parse_freeze(name):
    found = FREEZE.fullmatch(str(name))
    if not found:
        raise ValueError(f'定格代號不對：{name}')
    return found[1], int(found[2]), int(found[3])


def freeze(source, frame, out, length, encode):
    """source 的第 frame 格停 length 格。"""
    assemble.run(['ffmpeg', '-y', '-v', 'error', '-ss', f'{max(frame - 0.25, 0) / FPS:.6f}', '-i', str(source), '-vf',
                  f'trim=end_frame=1,loop=loop=-1:size=1:start=0,setpts=N/{FPS}/TB', '-an', '-r', str(FPS), '-frames:v', str(length), *encode, str(out)],
                 timeout=900)
