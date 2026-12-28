"""轉場（續）：fn(a, b, t, c)，a＝前一個畫面、b＝新畫面、t 0..1。不變量：t=0 等於 a、t=1 等於 b、不改輸入。
多數是同一個公式：一張「到達時間」場 pos（0..1），在 t 時間點 pos 小於進度的地方換成新畫面（sweep）；
差別只在 pos 長什麼樣（直線、斜線、同心圓、格子、雜訊、亮度……）。其餘是自己的小公式。"""
import math

import cv2
import numpy as np

import registry

FEATHER = 0.05            # 換場邊緣的柔邊（占進度）


def ease(t):
    return t * t * (3 - 2 * t)


def blend(a, b, m):
    """m 是 HxW（0..1）：m=0 逐字等於 a、m=1 逐字等於 b。"""
    af = a.astype(np.float32)
    return np.clip(af + (b.astype(np.float32) - af) * m[..., None], 0, 255).astype(np.uint8)


def norm(pos):
    lo, hi = float(pos.min()), float(pos.max())
    return np.clip((pos - lo) / (hi - lo), 0.0, 1.0) if hi > lo else np.zeros_like(pos)


def sweep(a, b, t, pos, feather=FEATHER):
    if t <= 0:
        return a
    if t >= 1:
        return b
    k = ease(t)
    return blend(a, b, np.clip((k * (1 + feather) - pos) / feather, 0.0, 1.0).astype(np.float32))


def grid(a):
    h, w = a.shape[:2]
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    return x / w, y / h, w, h


FIELDS = {}


def field(key, build):
    """pos 場只算一次（同尺寸重複用）。"""
    def make(a):
        token = (key, a.shape[:2])
        if token not in FIELDS:
            FIELDS[token] = build(a).astype(np.float32)
        return FIELDS[token]
    return make


def f_left(a):
    x, y, w, h = grid(a)
    return norm(x)


def f_right(a):
    x, y, w, h = grid(a)
    return norm(1 - x)


def f_top(a):
    x, y, w, h = grid(a)
    return norm(y)


def f_bottom(a):
    x, y, w, h = grid(a)
    return norm(1 - y)


def f_diag(a):
    x, y, w, h = grid(a)
    return norm(x + y)


def f_diag2(a):
    x, y, w, h = grid(a)
    return norm(x + 1 - y)


def f_edges(a):                      # 四周往中心收攏
    x, y, w, h = grid(a)
    return norm(1 - np.hypot((x - 0.5) * w, (y - 0.5) * h))


def f_barn(a):                       # 從中間往左右展開
    x, y, w, h = grid(a)
    return norm(np.abs(x - 0.5))


def f_barn_close(a):                 # 從左右兩側往中間合攏
    x, y, w, h = grid(a)
    return norm(0.5 - np.abs(x - 0.5))


def f_barn_v(a):                     # 從中間往上下展開
    x, y, w, h = grid(a)
    return norm(np.abs(y - 0.5))


def f_rows(a):
    x, y, w, h = grid(a)
    return norm((y * 10) % 1.0)


def f_cols(a):
    x, y, w, h = grid(a)
    return norm((x * 12) % 1.0)


def f_checker(a):
    x, y, w, h = grid(a)
    ix, iy = np.floor(x * 16), np.floor(y * 9)
    return norm(((ix + iy) % 2) * 0.5 + ((x * 16) % 1.0 + (y * 9) % 1.0) * 0.25)


def f_noise(a):
    h, w = a.shape[:2]
    rng = np.random.default_rng(7)
    small = rng.random((h // 6 + 1, w // 6 + 1)).astype(np.float32)
    return norm(cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR))


def f_dots(a):
    x, y, w, h = grid(a)
    cell = 72.0
    px, py = x * w, y * h
    dx = (px % cell) - cell / 2
    dy = (py % cell) - cell / 2
    return norm(np.hypot(dx, dy) / (cell * 0.7072) + (np.hypot(px - w / 2, py - h / 2) / np.hypot(w, h)) * 0.35)


def f_wave(a):
    x, y, w, h = grid(a)
    return norm(x + 0.07 * np.sin(y * 6 * math.pi))


def luma_of(a):
    return norm(cv2.GaussianBlur(a.astype(np.float32).mean(axis=2), (0, 0), 4) / 255.0)


def with_field(build, feather=FEATHER):
    maker = field(build.__name__, build)
    return lambda a, b, t, c: sweep(a, b, t, maker(a), feather)


def luma_bright(a, b, t, c):             # 亮的地方先換
    return sweep(a, b, t, 1 - luma_of(a), 0.12)


def luma_dark(a, b, t, c):               # 暗的地方先換
    return sweep(a, b, t, luma_of(a), 0.12)


def pixelate(a, b, t, c):
    img = a if t < 0.5 else b
    size = 1 + int(round(70 * math.sin(math.pi * t)))
    if size <= 1:
        return img
    h, w = img.shape[:2]
    small = cv2.resize(img, (max(w // size, 1), max(h // size, 1)), interpolation=cv2.INTER_AREA)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)


def flip(a, b, t, vertical):
    if t <= 0:
        return a
    if t >= 1:
        return b
    h, w = a.shape[:2]
    img, scale = (a, math.cos(math.pi * t)) if t < 0.5 else (b, -math.cos(math.pi * t))
    scale = max(scale, 0.02)
    if vertical:
        m = np.float32([[1, 0, 0], [0, scale, h / 2 * (1 - scale)]])
    else:
        m = np.float32([[scale, 0, w / 2 * (1 - scale)], [0, 1, 0]])
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))


def rgb_split(a, b, t, c):
    if t <= 0:
        return a
    if t >= 1:
        return b
    shift = int(round(56 * math.sin(math.pi * t) * a.shape[1] / 1920))
    mixed = cv2.addWeighted(a, 1 - ease(t), b, ease(t), 0)
    if shift == 0:
        return mixed
    out = mixed.copy()
    out[..., 0] = np.roll(mixed[..., 0], -shift, axis=1)       # B 往左
    out[..., 2] = np.roll(mixed[..., 2], shift, axis=1)        # R 往右
    return out


def whip_up(a, b, t, c):
    """往上甩：兩張一起往上推，中間加垂直動態模糊。"""
    if t <= 0:
        return a
    if t >= 1:
        return b
    h, w = a.shape[:2]
    k = ease(t)
    off = int(round(k * h))
    out = np.concatenate([a, b], axis=0)[off:off + h]
    size = 1 + 2 * int(round(60 * math.sin(math.pi * t) * h / 1080))
    if size > 1:
        out = cv2.blur(out, (1, size))
    return out


def out_bounce(t):
    if t < 1 / 2.75:
        return 7.5625 * t * t
    if t < 2 / 2.75:
        t -= 1.5 / 2.75
        return 7.5625 * t * t + 0.75
    if t < 2.5 / 2.75:
        t -= 2.25 / 2.75
        return 7.5625 * t * t + 0.9375
    t -= 2.625 / 2.75
    return 7.5625 * t * t + 0.984375


def drop_in(a, b, t, c):
    """新畫面從上方掉下來，落地彈兩下。"""
    if t <= 0:
        return a
    if t >= 1:
        return b
    h = a.shape[0]
    y = int(round(-h * (1 - out_bounce(t))))
    out = a.copy()
    if y < 0:
        out[:h + y] = a[:h + y]
        out[:] = a
        out[0:h + y if h + y > 0 else 0] = b[-y:] if h + y > 0 else out[0:0]
    else:
        out[y:] = b[:h - y]
    return out


def through(a, b, t, colour):
    flat = np.full_like(a, colour)
    w = t * 2 if t < 0.5 else t * 2 - 1
    base, top = (a, flat) if t < 0.5 else (flat, b)
    return cv2.addWeighted(base, 1 - w, top, w, 0)


def vignette_cut(a, b, t, c):
    img = a if t < 0.5 else b
    power = math.sin(math.pi * t)
    if power < 1e-3:
        return img
    h, w = img.shape[:2]
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.hypot((x - w / 2) / (w / 2), (y - h / 2) / (h / 2)) / math.sqrt(2)
    return np.clip(img.astype(np.float32) * (1 - power * np.clip(r * 1.4, 0, 1))[..., None] * (1 - 0.6 * power), 0, 255).astype(np.uint8)


def letterbox_cut(a, b, t, c):
    """上下黑幕合起來，再打開露出新畫面。"""
    img = (a if t < 0.5 else b).copy()
    h = img.shape[0]
    bar = int(round(h / 2 * math.sin(math.pi * t)))
    if bar > 0:
        img[:bar] = 0
        img[h - bar:] = 0
    return img


def strobe(a, b, t, c):
    return b if int(t * 7) % 2 else a


for key, name, group, use, fn, dur in (
        ('wipe_left', '左擦入', '擦除', '往右看下一項', with_field(f_left), 0.5),
        ('wipe_right', '右擦入', '擦除', '往左看上一項', with_field(f_right), 0.5),
        ('wipe_top', '上擦入', '擦除', '往下揭開', with_field(f_top), 0.5),
        ('wipe_bottom', '下擦入', '擦除', '往上揭開', with_field(f_bottom), 0.5),
        ('wipe_diag', '左上斜擦', '擦除', '斜著換場、有速度感', with_field(f_diag), 0.6),
        ('wipe_diag2', '左下斜擦', '擦除', '斜著換場、有速度感', with_field(f_diag2), 0.6),
        ('wave_wipe', '波浪擦', '擦除', '輕鬆、旅行感', with_field(f_wave), 0.7),
        ('edges_in', '四周收攏', '蒙版', '聚焦到中間', with_field(f_edges), 0.7),
        ('barn_open', '中間展開', '分割', '開門見山', with_field(f_barn), 0.6),
        ('barn_close', '兩側合攏', '分割', '收尾、合上', with_field(f_barn_close), 0.6),
        ('barn_v', '上下展開', '分割', '電影開場', with_field(f_barn_v), 0.6),
        ('blinds_row', '橫條百葉', '分割', '清單、列表換頁', with_field(f_rows, 0.12), 0.7),
        ('blinds_col', '直條百葉', '分割', '清單、列表換頁', with_field(f_cols, 0.12), 0.7),
        ('checker', '棋盤', '分割', '俏皮、遊戲感', with_field(f_checker, 0.1), 0.8),
        ('noise_dissolve', '雜訊溶解', '溶解', '復古、顆粒感', with_field(f_noise, 0.12), 0.7),
        ('dots', '圓點展開', '溶解', '可愛、波普', with_field(f_dots, 0.1), 0.8),
        ('luma_bright', '亮部先換', '溶解', '回憶、光感', luma_bright, 0.8),
        ('luma_dark', '暗部先換', '溶解', '神祕、夜景', luma_dark, 0.8),
        ('mosaic_cut', '馬賽克過場', '扭曲', '遊戲、數位感', pixelate, 0.6),
        ('rgb_cut', '色散切', '扭曲', '科技、故障感', rgb_split, 0.5),
        ('whip_up', '上甩', '運鏡', '往下一段、有動感', whip_up, 0.45),
        ('flip_h', '左右翻面', '立體', '正反面、前後對比', lambda a, b, t, c: flip(a, b, t, False), 0.7),
        ('flip_v', '上下翻面', '立體', '正反面、前後對比', lambda a, b, t, c: flip(a, b, t, True), 0.7),
        ('drop_in', '掉落彈跳', '運鏡', '搞笑、重點落下', drop_in, 0.8),
        ('fade_warm', '暖光閃', '光效', '溫暖回憶', lambda a, b, t, c: through(a, b, t, (70, 170, 255)), 0.6),
        ('fade_cool', '冷光閃', '光效', '科技、冷靜', lambda a, b, t, c: through(a, b, t, (255, 190, 90)), 0.6),
        ('vignette_cut', '暗角切', '光效', '收束注意力', vignette_cut, 0.6),
        ('letterbox_cut', '黑幕閉合', '光效', '電影感結尾', letterbox_cut, 0.7),
        ('strobe_cut', '頻閃切換', '光效', '節奏點、音樂卡點', strobe, 0.35)):
    registry.add('transition', key, name, 'trans', group, fn, use=use, dur=dur)
