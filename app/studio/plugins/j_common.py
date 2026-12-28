"""剪映教學裡常搭音效用的畫面特效（公式自己寫）：放大鏡、預警、火焰邊框、黑線、飛速計算。"""
import math

import cv2
import numpy as np

import registry


def magnifier(frame, c):
    """圓形放大鏡：指定位置放大 1.9 倍，白框。"""
    h, w = frame.shape[:2]
    entry = registry.ENTRIES['magnifier']
    radius = int(min(w, h) * registry.value(entry, c.item, 'size') * min(1.0, c.sec / 0.18 + 0.3))
    cx, cy = int(registry.value(entry, c.item, 'x') * w), int(registry.value(entry, c.item, 'y') * h)
    zoom = 1.9
    matrix = np.array([[zoom, 0, cx * (1 - zoom)], [0, zoom, cy * (1 - zoom)]], np.float32)
    big = cv2.warpAffine(frame, matrix, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    mask = np.zeros((h, w), np.uint8)
    cv2.circle(mask, (cx, cy), radius, 255, -1, cv2.LINE_AA)
    a = mask[..., None].astype(np.float32) / 255
    out = (big * a + frame * (1 - a)).astype(np.uint8)
    cv2.circle(out, (cx, cy), radius, (255, 255, 255), max(w // 200, 2), cv2.LINE_AA)
    return out


def alert(frame, c):
    """預警：四周紅光一閃一閃，上方跳出三角形驚嘆號。"""
    h, w = frame.shape[:2]
    pulse = 0.5 + 0.5 * math.cos(c.sec * math.pi * 4)
    y, x = np.ogrid[0:h, 0:w]
    edge = np.clip(((x / w - 0.5) ** 2 + (y / h - 0.5) ** 2) * 3.2 - 0.25, 0, 1).astype(np.float32)[..., None]
    weight = edge * (0.45 + 0.45 * pulse)
    out = (frame * (1 - weight) + np.array((235, 30, 30), np.float32) * weight).astype(np.uint8)
    size = h * 0.11 * (1 + 0.08 * pulse)
    cx, top = w / 2, h * 0.04
    points = np.array([(cx, top), (cx + size * 0.62, top + size), (cx - size * 0.62, top + size)], np.int32)
    cv2.fillPoly(out, [points], (255, 208, 40), cv2.LINE_AA)
    cv2.polylines(out, [points], True, (40, 20, 0), max(w // 320, 1), cv2.LINE_AA)
    cv2.line(out, (int(cx), int(top + size * 0.34)), (int(cx), int(top + size * 0.66)), (40, 20, 0), max(w // 160, 2), cv2.LINE_AA)
    cv2.circle(out, (int(cx), int(top + size * 0.84)), max(w // 280, 2), (40, 20, 0), -1, cv2.LINE_AA)
    return out


def fire_frame(frame, c):
    """火焰邊框：底部和兩側往上竄的火舌。雜訊上下可接，往上捲不會出現橫紋。"""
    h, w = frame.shape[:2]
    sh, sw = 108, 192
    rng = c.rng(3)
    noise = np.zeros((sh, sw), np.float32)
    for rows, cols, amount, speed in ((6, 9, 0.65, 90), (14, 22, 0.35, 170)):
        grid = rng.random((rows, cols)).astype(np.float32)
        tile = cv2.resize(np.tile(grid, (3, 1)), (sw, sh * 3), interpolation=cv2.INTER_CUBIC)[sh:sh * 2]
        noise += np.roll(tile, -(int(c.sec * speed) % sh), axis=0) * amount
    y, x = np.ogrid[0:sh, 0:sw]
    reach = np.maximum((y / sh - 0.87) / 0.13 * 0.8, (np.abs(x / sw - 0.5) - 0.42) / 0.08 * (0.35 + 0.65 * y / sh))
    heat = np.clip(np.clip(reach, 0, 1) * 1.15 + (noise - 0.55) * 1.9 - 0.12, 0, 1) * np.clip(reach * 3 + 1, 0, 1)
    heat = cv2.resize(heat.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
    colour = np.dstack([np.clip(heat * 2.2, 0, 1) * 255, np.clip(heat * 1.7 - 0.45, 0, 1) * 200, np.clip(heat * 2.5 - 2.0, 0, 1) * 160])
    a = np.clip(heat * 1.4, 0, 0.78)[..., None]
    return np.clip(frame * (1 - a) + colour * a, 0, 255).astype(np.uint8)


def gloom(frame, c):
    """黑線：畫面上方垂下一排深色直線、整片發青（漫畫裡「衰」的表現）。"""
    h, w = frame.shape[:2]
    k = min(c.sec / 0.35, 1.0)
    dim = frame.astype(np.float32) * (1 - 0.28 * k) + np.array((12, 16, 52), np.float32) * 0.28 * k
    lines = np.zeros((h, w), np.float32)
    rng = c.rng(9)
    for i, (jitter, length, thick) in enumerate(rng.random((38, 3))):
        x = int((i + jitter) / 38 * w)
        cv2.line(lines, (x, 0), (x, int(h * (0.16 + 0.3 * length) * k)), 0.85, max(int(w / 640 * (1 + 2.5 * thick)), 1), cv2.LINE_AA)
    a = lines[..., None]
    return np.clip(dim * (1 - a) + np.array((24, 20, 60), np.float32) * a, 0, 255).astype(np.uint8)


def number_rain(frame, c):
    """飛速計算：左右兩側一排排數字快速往下刷。"""
    h, w = frame.shape[:2]
    layer = np.zeros_like(frame)
    rng = c.rng(21)
    scale, step = w / 2400, max(int(h / 18), 8)
    for col, (speed, phase) in enumerate(rng.random((10, 2))):
        x = int(w * (0.015 + 0.043 * col if col < 5 else 0.775 + 0.043 * (col - 5)))
        shift = int((c.sec * (0.6 + speed) + phase) * h) % step
        digits = np.random.default_rng(int(c.sec * 14) * 100 + col).integers(0, 10, h // step + 2)
        for row, digit in enumerate(digits):
            cv2.putText(layer, str(digit), (x, row * step + shift), cv2.FONT_HERSHEY_SIMPLEX, scale * 1.6, (80, 255, 190), max(w // 900, 1), cv2.LINE_AA)
    return cv2.add(frame, layer)


registry.add('overlay', 'magnifier', '放大鏡', 'fx', '重點指示', magnifier, use='把某個地方放大給觀眾看', dur=2.5, cover='whole', hold=True,
             fields=[registry.field('x', '左右位置', 'range', 0.5, 0.0, 1.0, 0.01), registry.field('y', '上下位置', 'range', 0.5, 0.0, 1.0, 0.01),
                     registry.field('size', '鏡片大小', 'range', 0.22, 0.08, 0.45, 0.01)], tags=('最新',))
registry.add('overlay', 'alert', '預警', 'fx', '重點指示', alert, use='踩雷、危險，配警告聲', dur=2.0, cover='whole', tags=('最新',))
registry.add('overlay', 'fire_frame', '火焰邊框', 'fx', '重點指示', fire_frame, use='燃起來、很拚，配火焰聲', dur=2.5, tags=('最新',))
registry.add('overlay', 'gloom', '黑線（衰）', 'fx', '重點指示', gloom, use='失望、翻車，配失敗音', dur=2.0, tags=('最新',))
registry.add('overlay', 'number_rain', '飛速計算', 'fx', '重點指示', number_rain, use='算數字、跑數據', dur=2.5, tags=('最新',))
