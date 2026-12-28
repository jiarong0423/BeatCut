"""文字與貼紙共用的進場動畫與擺位（檔名以 _ 開頭＝不是外掛，由外掛自己匯入）。"""
import math

import cv2
import numpy as np

import registry

ANIMS = (('pop', '彈出'), ('fade', '淡入'), ('slide_up', '上滑'), ('zoom', '縮入'), ('typewriter', '打字機'), ('wipe', '擦出'),
         ('shake', '抖動'), ('wave', '波浪'), ('bounce', '跳動'), ('spin', '旋轉'),
         ('blink', '閃爍'), ('pulse', '呼吸放大'), ('grow', '慢慢放大'), ('punch', '重擊放大'), ('heartbeat', '心跳'),
         ('swing', '搖擺'), ('jelly', '果凍'), ('flip', '翻轉'), ('shine', '掃光'), ('rainbow', '彩虹'), ('neon', '霓虹閃'),
         ('glitch', '故障'), ('none', '不動'),
         ('stamp', '蓋章縮入'), ('blur_left', '模糊左入'), ('slide_down', '下滑'), ('sling', '彈弓'), ('roll', '滾入'),
         ('rise', '逐字上升'), ('drop', '逐字落下'), ('gold_dust', '金粉灑落'), ('electric', '電光'))
ENTRANCES = ANIMS[-9:]                    # 進場類：只在開頭動一下
NEON = (1.0, 1.0, 0.3, 1.0, 1.0, 1.0, 0.55, 1.0, 0.2, 1.0, 1.0, 0.75)       # 霓虹燈管的亮度節奏，每格 1/12 秒


def place(layer, c, x, y, anim, angle=0.0, scale=1.0):
    """照動畫把圖層變形，中心放在 (x, y)（畫面比例）。回傳 (圖層, 左上 x, 左上 y)。"""
    tempo = float(c.get('tempo', 1.0) or 1.0)              # 動畫速度：只改動作快慢，出現多久不變
    sec, left = c.sec * tempo, (c.n - c.i) / registry.FPS
    alpha, dx, dy = 1.0, 0.0, 0.0
    scale *= min(c.w, c.h) / registry.H                 # 看短邊：16:9 和原本一樣，直式不會縮成一半
    k = min(sec / 0.3, 1.0)
    if anim == 'pop':
        scale *= max(1 - math.exp(-sec * 16) * math.cos(sec * 22), 0.05)
    elif anim == 'fade':
        alpha = min(sec / 0.4, 1.0)
    elif anim == 'slide_up':
        dy, alpha = (1 - k) ** 2 * 0.09 * c.h, k
    elif anim == 'zoom':
        scale, alpha = scale * (1 + 0.9 * (1 - k) ** 2), k
    elif anim == 'shake':
        dx, dy = math.sin(sec * 61) * c.w * 0.004, math.cos(sec * 47) * c.h * 0.005
    elif anim == 'bounce':
        dy = -abs(math.sin(sec * math.pi * 2)) * c.h * 0.025
    elif anim == 'spin':
        angle += (1 - k) ** 2 * 270
        scale *= max(k, 0.05)
    elif anim == 'stamp':                                # 從大縮到定位、落下時壓一下
        t = min(sec / 0.2, 1.0)
        scale, alpha = scale * (2.4 - 1.4 * t ** 2 if t < 1 else 1 - 0.08 * math.exp(-(sec - 0.2) * 14) * math.cos((sec - 0.2) * 34)), min(t * 1.6, 1.0)
    elif anim == 'blur_left':
        dx, alpha = (1 - k) ** 3 * 0.22 * c.w, min(k * 1.4, 1.0)
    elif anim == 'slide_down':
        dy, alpha = -(1 - k) ** 2 * 0.1 * c.h, k
    elif anim == 'sling':                                # 從左邊彈進來、過頭、再回來
        dx, alpha = -0.4 * c.w * math.exp(-sec * 7) * math.cos(sec * 15), min(sec / 0.08, 1.0)
    elif anim == 'roll':
        r = min(sec / 0.5, 1.0)
        dx, alpha = -(1 - r) ** 2 * 0.4 * c.w, min(r * 2, 1.0)
        angle += (1 - r) ** 2 * 360
    sx, sy = 1.0, 1.0
    # 下面這幾種整段時間都在動（進場先彈一下，之後循環）
    if anim in ('blink', 'pulse', 'heartbeat', 'swing', 'jelly', 'shine', 'rainbow', 'neon', 'glitch'):
        scale *= max(1 - math.exp(-sec * 16) * math.cos(sec * 22), 0.05)
    if anim == 'blink':
        alpha = 1.0 if sec % 0.56 < 0.36 else 0.12
    elif anim == 'pulse':
        scale *= 1 + 0.14 * math.sin(sec * 2 * math.pi / 0.9)
    elif anim == 'grow':
        scale, alpha = scale * (0.7 + 0.55 * min(c.i * tempo / max(c.n - 1, 1), 1.0)), min(sec / 0.2, 1.0)
    elif anim == 'punch':
        scale *= 1 + 0.75 * math.exp(-(sec % 1.0) * 10)
    elif anim == 'heartbeat':
        beat = sec % 0.9
        scale *= 1 + 0.24 * math.exp(-((beat - 0.1) / 0.06) ** 2) + 0.16 * math.exp(-((beat - 0.32) / 0.06) ** 2)
    elif anim == 'swing':
        angle += 11 * math.sin(sec * 2 * math.pi / 1.1)
    elif anim == 'jelly':
        k_ = 0.16 * math.sin(sec * 13) * (0.35 + 0.65 * math.exp(-(sec % 1.2) * 3))
        sx, sy = 1 + k_, 1 - k_
    elif anim == 'flip':
        sx = max(abs(math.cos(sec * math.pi / 0.9)), 0.04)
    out = _paint(layer, anim, sec)
    if anim == 'blur_left' and k < 1:
        smear = int((1 - k) ** 2 * out.shape[1] * 0.16) | 1
        out = cv2.copyMakeBorder(out, 0, 0, smear, smear, cv2.BORDER_CONSTANT, value=(0, 0, 0, 0))
        out = cv2.blur(out, (smear, 1))
    if anim in ('rise', 'drop'):
        out = _letters(out, anim, sec, len(c.get('text', '') or '') or 6)
    if anim in ('gold_dust', 'electric') and sec < 1.2:
        out = _sparks(out, anim, sec)
    if abs(sx - 1) > 1e-3 or abs(sy - 1) > 1e-3:
        out = cv2.resize(out, (max(int(out.shape[1] * sx), 2), max(int(out.shape[0] * sy), 2)), interpolation=cv2.INTER_LINEAR)
    if anim in ('typewriter', 'wipe'):
        shown = min(sec / (1.0 if anim == 'typewriter' else 0.45), 1.0)
        if anim == 'typewriter':
            steps = max(len(c.get('text', '') or '') or 8, 1)
            shown = math.floor(shown * steps + 1e-6) / steps
        out = out.copy()
        out[:, int(out.shape[1] * shown):, 3] = 0
    elif anim == 'wave':
        h, w = layer.shape[:2]
        room = max(h // 8, 2)
        big = cv2.copyMakeBorder(layer, room, room, 0, 0, cv2.BORDER_CONSTANT, value=(0, 0, 0, 0))
        mx, my = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h + 2 * room, dtype=np.float32))
        my = my + (room * 0.8 * np.sin(mx / max(h * 0.45, 1) - sec * 7)).astype(np.float32)
        out = cv2.remap(big, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    if abs(scale - 1) > 1e-3 or abs(angle) > 1e-3:
        h, w = out.shape[:2]
        a = math.radians(angle)
        nw = max(int(abs(w * math.cos(a)) * scale + abs(h * math.sin(a)) * scale) + 2, 2)
        nh = max(int(abs(w * math.sin(a)) * scale + abs(h * math.cos(a)) * scale) + 2, 2)
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, scale)
        m[0, 2] += (nw - w) / 2
        m[1, 2] += (nh - h) / 2
        out = cv2.warpAffine(out, m, (nw, nh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    if left < 0.2 and c.n > registry.FPS // 2:
        alpha *= max(left / 0.2, 0.0)
    if alpha < 1:
        out = out.copy()
        out[..., 3] = (out[..., 3] * alpha).astype(np.uint8)
    return out, int(round(x * c.w + dx - out.shape[1] / 2)), int(round(y * c.h + dy - out.shape[0] / 2))


def _letters(layer, anim, sec, count):
    """一段一段進場：圖層依字數直切，後面的字晚一點動。"""
    count = max(min(count, 24), 1)
    h, w = layer.shape[:2]
    room = h
    out = np.zeros((h + 2 * room, w, 4), np.uint8)
    inked = np.flatnonzero(layer[..., 3].max(axis=0) > 110)      # 照實際有字的寬度切，陰影邊不算
    left, right = (int(inked[0]), int(inked[-1]) + 1) if len(inked) else (0, w)
    edges = np.linspace(left, right, count + 1).round().astype(int)
    edges[0], edges[-1] = 0, w
    for i, (a, b) in enumerate(zip(edges[:-1], edges[1:])):
        t = min(max((sec - i * 0.06) / 0.28, 0.0), 1.0)
        if t <= 0 or b <= a:
            continue
        if anim == 'rise':
            shift = int((1 - t) ** 2 * room * 0.8)
        else:                                                   # 落下、著地彈一下
            shift = int(-(1 - t) ** 2 * room + (math.sin(t * math.pi * 3) * (1 - t) * room * 0.22))
        top = room + shift
        piece = layer[:, a:b].copy()
        piece[..., 3] = (piece[..., 3] * min(t * 2, 1.0)).astype(np.uint8)
        out[top:top + h, a:b] = piece
    return out


def _sparks(layer, anim, sec):
    """字的周圍灑金粉或打電光（只在進場那一秒左右），固定亂數、重算一樣。"""
    h, w = layer.shape[:2]
    pad = max(h // 2, 8)
    out = cv2.copyMakeBorder(layer, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(0, 0, 0, 0))
    big_h, big_w = out.shape[:2]
    fade = max(1 - sec / 1.2, 0.0)
    over = np.zeros((big_h, big_w, 4), np.uint8)
    if anim == 'gold_dust':
        rng = np.random.default_rng(11)
        for x, y, speed, size in rng.random((140, 4)):
            px, py = int(x * big_w), int((y * 0.7 - 0.2 + sec * (0.25 + 0.5 * speed)) * big_h)
            if 0 <= py < big_h:
                cv2.circle(over, (px, py), max(int((1 + 2.6 * size) * h / 120), 1), (255, 214, 96, int(255 * fade)), -1, cv2.LINE_AA)
    else:
        rng = np.random.default_rng(100 + int(sec * 18))
        thick = max(h // 60, 1)
        for _ in range(5):
            x, y = int(rng.integers(0, big_w)), int(rng.integers(0, big_h))
            points = [(x, y)]
            for _ in range(5):
                x, y = x + int(rng.integers(-h // 3, h // 3 + 1)), y + int(rng.integers(-h // 4, h // 4 + 1))
                points.append((x, y))
            cv2.polylines(over, [np.array(points, np.int32)], False, (120, 200, 255, int(255 * fade)), thick * 3, cv2.LINE_AA)
            cv2.polylines(over, [np.array(points, np.int32)], False, (255, 255, 255, int(255 * fade)), thick, cv2.LINE_AA)
    a = over[..., 3:].astype(np.float32) / 255
    under = out[..., 3:].astype(np.float32) / 255
    alpha = a + under * (1 - a)
    rgb = (over[..., :3] * a + out[..., :3] * under * (1 - a)) / np.maximum(alpha, 1e-6)
    return np.dstack([rgb, alpha * 255]).astype(np.uint8)


def _paint(layer, anim, sec):
    """改像素的動畫：掃光、彩虹、霓虹閃、故障。只動圖層裡有字的地方，透明度形狀不變（故障的切片例外）。"""
    if anim not in ('shine', 'rainbow', 'neon', 'glitch'):
        return layer
    out = layer.copy()
    h, w = out.shape[:2]
    if anim == 'shine':
        at = (sec % 1.2) / 1.2 * (w + h * 2) - h                       # 斜的亮帶由左掃到右
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        band = np.clip(1 - np.abs(xx + (yy - h / 2) * 0.6 - at) / max(h * 0.42, 1), 0, 1)[..., None]
        out[..., :3] = (out[..., :3] + (255 - out[..., :3].astype(np.float32)) * band * 0.95).astype(np.uint8)
    elif anim == 'rainbow':
        hsv = cv2.cvtColor(out[..., :3], cv2.COLOR_RGB2HSV)
        xx = np.arange(w, dtype=np.float32)[None, :]
        hue = np.broadcast_to((xx / max(w, 1) * 120 + sec * 150) % 180, (h, w))
        lit = hsv[..., 2] > 90                                          # 深色描邊留著，亮的字換色
        hsv[..., 0] = np.where(lit, hue, hsv[..., 0]).astype(np.uint8)
        hsv[..., 1] = np.where(lit, np.maximum(hsv[..., 1], 190), hsv[..., 1])
        out[..., :3] = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
    elif anim == 'neon':
        level = NEON[int(sec * 12) % len(NEON)]
        out[..., :3] = (out[..., :3] * level).astype(np.uint8)
        out[..., 3] = (out[..., 3] * (0.45 + 0.55 * level)).astype(np.uint8)
    elif anim == 'glitch' and sec % 0.6 < 0.2:
        rng = np.random.default_rng(int(sec * 30))
        shift = max(w // 40, 3)
        base = out.copy()
        out[..., 0] = np.roll(base[..., 0], shift, axis=1)
        out[..., 2] = np.roll(base[..., 2], -shift, axis=1)
        out[..., 3] = np.maximum(base[..., 3], np.maximum(np.roll(base[..., 3], shift, axis=1), np.roll(base[..., 3], -shift, axis=1)))
        for _ in range(4):
            top = int(rng.integers(0, max(h - 4, 1)))
            tall = int(rng.integers(3, max(h // 6, 4)))
            out[top:top + tall] = np.roll(out[top:top + tall], int(rng.integers(-shift * 3, shift * 3 + 1)), axis=1)
    return out


def position_fields(y):
    return [registry.field('tempo', '動畫速度', 'range', 1.0, 0.25, 3.0, 0.25),
            registry.field('x', '左右位置', 'range', 0.5, 0.0, 1.0), registry.field('y', '上下位置', 'range', y, 0.0, 1.0)]
