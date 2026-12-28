#!/usr/bin/env python3
"""自動擺位：看這段時間裡人實際在哪，算出大字、貼紙放得下的最大尺寸和位置。位置不寫死。

spot() 是純函式：給「人碰過的地方」和素材的長寬比，回傳 {'scale', 'x', 'y'}（x、y 是左上角，都是畫面的 0～1）。
先後順序：完全不碰到人 → 只避開頭（可以壓到衣服）→ 再縮小一點避開頭 → 真的沒空位才挑最不擋頭的地方。
直接執行：autoplace.py <計畫.json>，印出結果（剪輯台會自己叫）。
"""
import json
import sys
from pathlib import Path

import numpy as np

LIMITS = {'word': (0.36, 0.86, 0.46), 'sticker': (0.14, 0.34, 0.18), 'image': (0.18, 0.45, 0.24)}       # (最小, 最大, 不碰到人時至少要多大才甘願)
CELLS = 108                # 短邊切成幾格來找
GAP = 0.018                # 和人至少隔多少（短邊的比例）
CAPTION = {True: (0.68, 0.84), False: (0.80, 0.97)}        # 字幕帶：直式、橫式
SAFE = {True: (0.05, 0.02, 0.94, 0.80), False: (0.03, 0.04, 0.97, 0.96)}      # 左、上、右、下；直式的數字見 safezone.py


def total(mask, w, h):
    """每個左上角位置的 w×h 方框裡，蓋到幾格。"""
    s = np.zeros((mask.shape[0] + 1, mask.shape[1] + 1), np.int64)
    s[1:, 1:] = mask.astype(np.int64).cumsum(0).cumsum(1)
    return s[h:, w:] - s[:-h, w:] - s[h:, :-w] + s[:-h, :-w]


def spot(size, aspect, person, head, kind='word', taken=()):
    """size＝成片 (寬, 高)；aspect＝素材 寬／高；person、head＝0/1 遮罩（任何大小，整段時間的聯集）；taken＝這段時間別的小窗 [左, 上, 右, 下]。"""
    import cv2
    width, height = size
    tall = height > width
    k = CELLS / min(size)
    gw, gh = round(width * k), round(height * k)
    small = lambda m: cv2.resize(np.asarray(m, np.float32), (gw, gh), interpolation=cv2.INTER_AREA) > 0.02
    grow = np.ones((2 * max(round(GAP * CELLS), 1) + 1,) * 2, np.uint8)
    person, head = (cv2.dilate(small(m).astype(np.uint8), grow) > 0 for m in (person, head))
    closed = np.zeros((gh, gw), bool)
    left, top, right, bottom = SAFE[tall]
    closed[:, :int(np.ceil(left * gw))] = closed[:, int(right * gw):] = True
    closed[:int(np.ceil(top * gh))] = closed[int(bottom * gh):] = True
    closed[int(CAPTION[tall][0] * gh):int(np.ceil(CAPTION[tall][1] * gh))] = True
    for a, b, c, d in taken:
        closed[max(int(b * gh), 0):max(int(np.ceil(d * gh)), 0), max(int(a * gw), 0):max(int(np.ceil(c * gw)), 0)] = True
    low, high, fair = LIMITS[kind]
    if head.any():
        ys, xs = np.nonzero(head)
        aim = ((xs.min() + xs.max()) / 2, ys.min())                      # 頭頂正上方；貼紙放頭旁邊
    else:
        aim = (gw / 2, gh * 0.3)

    def search(block, least):
        for scale in np.arange(high, least - 1e-9, -0.02):
            w, h = max(round(scale * gw), 1), max(round(scale * gw / aspect), 1)
            if w > gw or h > gh:
                continue
            free = total(block, w, h) == 0
            if free.any():
                y, x = np.nonzero(free)
                cost = np.abs(x + w / 2 - aim[0]) + 0.6 * np.abs(y + h - aim[1])
                i = int(np.argmin(cost))
                return round(float(scale), 3), x[i], y[i]
        return None

    found = search(closed | person, fair) or search(closed | head, low) or search(closed | head, low * 0.55)
    if found is None:                                                    # 頭佔滿畫面：最小尺寸，挑最不擋頭的
        w, h = max(round(low * gw), 1), max(min(round(low * gw / aspect), gh), 1)
        bad = total(head, w, h) * 4 + total(closed, w, h)
        y, x = np.unravel_index(int(np.argmin(bad)), bad.shape)
        found = low, x, y
    scale, x, y = found
    return {'scale': scale, 'x': round(float(x) / gw, 4), 'y': round(float(y) / gh, 4)}


def trimmed(path):
    """素材四周的透明邊不算大小：回傳 (看得見的寬／高, [左, 上, 寬] 佔整張圖的比例, 整張圖寬／高)。"""
    from PIL import Image
    with Image.open(path) as image:
        box = image.convert('RGBA').getchannel('A').point(lambda v: 255 if v > 12 else 0).getbbox() or (0, 0, *image.size)
        w, h = image.size
    return (box[2] - box[0]) / (box[3] - box[1]), (box[0] / w, box[1] / h, (box[2] - box[0]) / w), w / h


def fit(path, size, person, head, kind, taken=(), moving=None):
    """spot() 找的是看得見的部分，換算回整張圖要放的大小與左上角。moving＝會動的設定：連動的範圍一起找，動起來也不碰到人。"""
    import motion2d
    aspect, (left, top, wide), whole = trimmed(path)
    off_x, off_y, more_w, more_h = motion2d.room(moving or {}, (1000.0, 1000.0 / aspect))
    got = spot(size, aspect * more_w / more_h, person, head, kind, taken)
    got['scale'] /= more_w                                                # 找到的是「動的範圍」，換回靜止時的大小和位置
    got['x'] -= off_x * got['scale']
    got['y'] -= off_y * got['scale'] * size[0] / aspect / size[1]
    scale = got['scale'] / wide
    if scale > 1:                                                         # 剪輯台的大小上限是整個畫面寬
        scale = 1.0
    tall = scale * size[0] / whole / size[1]
    x, y = got['x'] - left * scale, got['y'] - top * tall
    return {'mode': 'corner', 'scale': round(scale, 3), 'x': round(min(max(x, 0), 1 - scale), 4), 'y': round(min(max(y, 0), max(1 - tall, 0)), 4)}


def look(pictures, people):
    """看每一格：回傳 (人碰過的地方, 頭碰過的地方, (寬, 高), 看到人的格數)。頭＝臉框往上往旁邊放大，再加上那一帶的頭髮。"""
    person = head = size = None
    seen = 0
    for frame in pictures:
        h, w = frame.shape[:2]
        if person is None:
            person, head, size = np.zeros((h, w), bool), np.zeros((h, w), bool), (w, h)
        faces = people.faces(frame)
        if not faces:
            continue
        seen += 1
        matte = people.matte(frame) > 0.4
        person |= matte
        for a, b, c, d in faces:
            fw, fh = c - a, d - b
            area = (slice(int(max(b - 0.7 * fh, 0)), int(min(d + 0.15 * fh, h))), slice(int(max(a - 0.6 * fw, 0)), int(min(c + 0.6 * fw, w))))
            head[area] |= matte[area]
            head[int(max(b - 0.25 * fh, 0)):int(min(d + 0.05 * fh, h)), int(max(a, 0)):int(min(c, w))] = True
    return person | head, head, size, seen


def main(argv):
    import fx
    import reframe
    plan = json.loads(Path(argv[0]).read_text(encoding='utf-8'))
    person, head, size, seen = look(reframe.pictures(plan['layout'], plan['source'], plan['frames'], plan['total'], plan.get('canvas')), fx.People())
    print(json.dumps(dict(fit(plan['asset'], size, person, head, plan['kind'], plan['taken'], plan.get('moving')), seen=seen, looked=len(plan['frames']))))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
