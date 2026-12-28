#!/usr/bin/env python3
"""特效公式庫（可套用的素材包）：全部是自己用公開數學式寫的純函式，不含剪映或任何第三方素材檔。

公式來源（只取數學式，不抄程式）：
  - 緩動：Robert Penner 的 easing equations（easeOutBack 常數 1.70158；easeOutBounce 分段常數 7.5625 與 2.75；easeOutElastic 指數衰減乘正弦）。
  - cubic-bezier：W3C CSS Easing Functions Level 1（端點固定 (0,0)、(1,1)，x 控制點限 [0,1]，y 可超出形成回彈）。
  - 彈簧：阻尼諧振子的階躍響應（自己推導，ζ<1 為欠阻尼）。
  - 抖動、閃白、色散、故障、縮放模糊、擦除：常見的參數化做法，參數與式子寫在 CATALOG。
全片規則：特效不得遮臉。overlay 類（色散、閃白、故障）以 protect 矩形原樣還原；motion 類（抖動、衝擊縮放、縮放模糊）以幾何不變量保證保護框
不出畫面、不露邊；transition 類 t=0 等於 a、t=1 等於 b。
用法：
  from fxlib import apply, CATALOG, stats
  out = apply('rgb_split', frame, t, {'amount': 12}, protect=[(x0, y0, x1, y1)])
CLI：python3 -B fxlib.py stats | export <catalog.json>
frame：HxWx3 uint8 的 numpy 陣列；t：0..1 的進度。
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image

# ---------------------------------------------------------------- 緩動（輸入輸出皆 0..1，端點 f(0)=0、f(1)=1）


def _clamp(t):
    return 0.0 if t < 0 else 1.0 if t > 1 else float(t)


def linear(t):
    return _clamp(t)


def in_quad(t):
    t = _clamp(t)
    return t * t


def out_quad(t):
    t = _clamp(t)
    return 1 - (1 - t) ** 2


def in_out_quad(t):
    t = _clamp(t)
    return 2 * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 2 / 2


def in_cubic(t):
    t = _clamp(t)
    return t ** 3


def out_cubic(t):
    t = _clamp(t)
    return 1 - (1 - t) ** 3


def in_out_cubic(t):
    t = _clamp(t)
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def out_quart(t):
    t = _clamp(t)
    return 1 - (1 - t) ** 4


def in_out_sine(t):
    t = _clamp(t)
    return -(math.cos(math.pi * t) - 1) / 2


def out_expo(t):
    t = _clamp(t)
    return 1.0 if t >= 1 else 1 - 2 ** (-10 * t)


def in_back(t, c1=1.70158):
    t = _clamp(t)
    return (c1 + 1) * t ** 3 - c1 * t ** 2


def out_back(t, c1=1.70158):
    t = _clamp(t)
    return 1 + (c1 + 1) * (t - 1) ** 3 + c1 * (t - 1) ** 2


def out_elastic(t):
    t = _clamp(t)
    if t in (0.0, 1.0):
        return t
    return 2 ** (-10 * t) * math.sin((t * 10 - 0.75) * (2 * math.pi) / 3) + 1


def out_bounce(t):
    t = _clamp(t)
    n1, d1 = 7.5625, 2.75
    if t < 1 / d1:
        return n1 * t * t
    if t < 2 / d1:
        t -= 1.5 / d1
        return n1 * t * t + 0.75
    if t < 2.5 / d1:
        t -= 2.25 / d1
        return n1 * t * t + 0.9375
    t -= 2.625 / d1
    return n1 * t * t + 0.984375


def cubic_bezier(t, x1=0.25, y1=0.1, x2=0.25, y2=1.0):
    """CSS cubic-bezier：解 x(s)=t（牛頓法加二分備援），回傳 y(s)。x1、x2 必須在 [0,1]。"""
    if not (0 <= x1 <= 1 and 0 <= x2 <= 1):
        raise ValueError('cubic-bezier 的 x 控制點要在 0..1')
    t = _clamp(t)

    def bx(s):
        return 3 * (1 - s) ** 2 * s * x1 + 3 * (1 - s) * s * s * x2 + s ** 3

    def by(s):
        return 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s * s * y2 + s ** 3

    def dbx(s):
        return 3 * (1 - s) ** 2 * x1 + 6 * (1 - s) * s * (x2 - x1) + 3 * s * s * (1 - x2)

    s = t
    for _ in range(8):
        error = bx(s) - t
        if abs(error) < 1e-7:
            return by(s)
        slope = dbx(s)
        if abs(slope) < 1e-6:
            break
        s -= error / slope
    low, high = 0.0, 1.0
    for _ in range(60):
        s = (low + high) / 2
        if bx(s) < t:
            low = s
        else:
            high = s
    return by(s)


def spring(t, zeta=0.5):
    """阻尼諧振子階躍響應。ω 取使包絡線在 t=1 衰減到 1%（ω=ln(100)/ζ），所以結尾落在 1±0.01，t>=1 取 1。"""
    t = _clamp(t)
    if t >= 1:
        return 1.0
    if not 0 < zeta < 1:
        raise ValueError('spring 的 zeta 要在 0..1（欠阻尼）')
    omega = math.log(100) / zeta
    wd = omega * math.sqrt(1 - zeta * zeta)
    return 1 - math.exp(-zeta * omega * t) * (math.cos(wd * t) + zeta * omega / wd * math.sin(wd * t))


EASINGS = {f.__name__: f for f in (linear, in_quad, out_quad, in_out_quad, in_cubic, out_cubic, in_out_cubic, out_quart,
                                   in_out_sine, out_expo, in_back, out_back, out_elastic, out_bounce, cubic_bezier, spring)}

# ---------------------------------------------------------------- 動作曲線（回傳數值，不碰畫面）


def shake_offset(t, amp=12.0, freq=6.0, decay=4.0, phase=0.0):
    """衰減正弦：A·e^(−k·t)·sin(2π·f·t+φ)。x、y 相位差 π/2，軌跡是橢圓。回傳 (dx, dy) 像素。"""
    envelope = amp * math.exp(-decay * _clamp(t))
    return (envelope * math.sin(2 * math.pi * freq * t + phase), envelope * math.sin(2 * math.pi * freq * t + phase + math.pi / 2))


def punch_scale(t, peak=1.12, decay=6.0):
    """衝擊縮放：第 0 格直接到 peak，之後指數衰減回 1：1+(peak−1)·e^(−k·t)。"""
    return 1 + (peak - 1) * math.exp(-decay * _clamp(t))


def shake_overscan(amp, size):
    """抖動時放大到不露邊所需的最小倍率：1 + 2·amp / 短邊。"""
    return 1 + 2 * amp / min(size)


# ---------------------------------------------------------------- 畫面運算


def _affine(frame, scale, dx, dy):
    """以畫面中心縮放 scale 倍再平移 (dx, dy)。scale≥1 且 |位移| ≤ (scale−1)·短邊/2 時不會露邊。"""
    height, width = frame.shape[:2]
    cx, cy = width / 2, height / 2
    a = 1 / scale
    image = Image.fromarray(frame).transform((width, height), Image.AFFINE,
                                             (a, 0, cx - (cx + dx) * a, 0, a, cy - (cy + dy) * a), resample=Image.BICUBIC)
    return np.asarray(image)


def restore(out, original, rects):
    """保護框內的像素原樣還原（overlay 類的硬保證）。"""
    out = out.copy()
    for x0, y0, x1, y1 in rects or []:
        x0, y0, x1, y1 = int(max(0, x0)), int(max(0, y0)), int(min(out.shape[1], x1)), int(min(out.shape[0], y1))
        out[y0:y1, x0:x1] = original[y0:y1, x0:x1]
    return out


def rgb_split(frame, t, amount=12.0, decay=1.0):
    """色散：R 往右、B 往左位移 amount·(1−t)^decay 像素（邊緣取最近像素）。"""
    shift = int(round(amount * (1 - _clamp(t)) ** decay))
    if shift == 0:
        return frame.copy()
    out = frame.copy()
    out[:, shift:, 0] = frame[:, :-shift, 0]
    out[:, :shift, 0] = frame[:, :1, 0]
    out[:, :-shift, 2] = frame[:, shift:, 2]
    out[:, -shift:, 2] = frame[:, -1:, 2]
    return out


def flash(frame, t, peak=0.85, power=2.0, color=(255, 255, 255)):
    """閃白：疊色 α(t)=peak·(1−t)^power，t=0 最亮。"""
    alpha = peak * (1 - _clamp(t)) ** power
    mixed = frame.astype(np.float32) * (1 - alpha) + np.array(color, np.float32) * alpha
    return np.clip(mixed + 0.5, 0, 255).astype(np.uint8)


def glitch_slices(frame, t, seed=0, slices=8, max_shift=60.0):
    """故障：把畫面切成水平條，各條左右位移 ±max_shift·(1−t)，位移由 seed 決定（同 seed 同結果）。"""
    height = frame.shape[0]
    rng = np.random.default_rng(seed)
    cuts = np.sort(rng.integers(0, height, slices - 1))
    edges = [0, *cuts.tolist(), height]
    out = frame.copy()
    for top, bottom in zip(edges, edges[1:]):
        shift = int(round(rng.uniform(-1, 1) * max_shift * (1 - _clamp(t))))
        if bottom > top and shift:
            out[top:bottom] = np.roll(frame[top:bottom], shift, axis=1)
    return out


def shake(frame, t, amp=12.0, freq=6.0, decay=4.0, phase=0.0):
    dx, dy = shake_offset(t, amp, freq, decay, phase)
    return _affine(frame, shake_overscan(amp, frame.shape[:2][::-1]), dx, dy)


def punch_zoom(frame, t, peak=1.12, decay=6.0):
    return _affine(frame, punch_scale(t, peak, decay), 0, 0)


def zoom_blur(frame, t, strength=0.08, samples=7):
    """縮放模糊：把 1..1+strength·(1−t) 的 samples 個縮放版本平均。t=1 等於原圖。"""
    top = strength * (1 - _clamp(t))
    if top <= 1e-9:
        return frame.copy()
    acc = np.zeros(frame.shape, np.float32)
    for i in range(samples):
        acc += _affine(frame, 1 + top * i / (samples - 1), 0, 0).astype(np.float32)
    return np.clip(acc / samples + 0.5, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- 轉場（a→b，t=0 全 a、t=1 全 b）


def dissolve(a, b, t, easing='in_out_sine'):
    e = EASINGS[easing](t)
    return np.clip(a.astype(np.float32) * (1 - e) + b.astype(np.float32) * e + 0.5, 0, 255).astype(np.uint8)


def wipe(a, b, t, direction='left', feather=40.0, easing='in_out_cubic'):
    """擦除：邊界從 direction 的反側掃過，邊緣羽化 feather 像素。direction：left（由左往右）、right、up、down。"""
    e = EASINGS[easing](t)
    height, width = a.shape[:2]
    horizontal = direction in ('left', 'right')
    length = width if horizontal else height
    axis = np.arange(length, dtype=np.float32)
    edge = e * (length + feather) - feather / 2
    mask = np.clip((edge - axis) / max(feather, 1e-6) + 0.5, 0, 1)
    if direction in ('right', 'down'):
        mask = mask[::-1]
    mask = mask[None, :, None] if horizontal else mask[:, None, None]
    if e <= 0:
        return a.copy()
    if e >= 1:
        return b.copy()
    return np.clip(a * (1 - mask) + b * mask + 0.5, 0, 255).astype(np.uint8)


def push(a, b, t, direction='left', easing='in_out_cubic'):
    """推移：b 從 direction 的反側把 a 推出畫面。"""
    e = EASINGS[easing](t)
    height, width = a.shape[:2]
    if e <= 0:
        return a.copy()
    if e >= 1:
        return b.copy()
    out = np.empty_like(a)
    if direction in ('left', 'right'):
        shift = int(round(e * width))
        if direction == 'left':
            out[:, :shift] = b[:, width - shift:]
            out[:, shift:] = a[:, :width - shift]
        else:
            out[:, width - shift:] = b[:, :shift]
            out[:, :width - shift] = a[:, shift:]
    else:
        shift = int(round(e * height))
        if direction == 'up':
            out[height - shift:] = b[:shift]
            out[:height - shift] = a[shift:]
        else:
            out[:shift] = b[height - shift:]
            out[shift:] = a[:height - shift]
    return out


def iris(a, b, t, center=(0.5, 0.5), feather=30.0, easing='in_out_cubic'):
    """光圈：以 center（0..1 的比例座標）為圓心，b 的圓形範圍由 0 擴到蓋滿畫面。"""
    e = EASINGS[easing](t)
    if e <= 0:
        return a.copy()
    if e >= 1:
        return b.copy()
    height, width = a.shape[:2]
    cx, cy = center[0] * width, center[1] * height
    far = math.hypot(max(cx, width - cx), max(cy, height - cy))
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    dist = np.hypot(xx - cx, yy - cy)
    mask = np.clip((e * (far + feather) - feather / 2 - dist) / max(feather, 1e-6) + 0.5, 0, 1)[..., None]
    return np.clip(a * (1 - mask) + b * mask + 0.5, 0, 255).astype(np.uint8)


def flash_cut(a, b, t, peak=1.0, color=(255, 255, 255)):
    """閃白切換：前半 a 淡入白色、後半白色淡出到 b；t=0 全 a、t=1 全 b。"""
    t = _clamp(t)
    if t <= 0:
        return a.copy()
    if t >= 1:
        return b.copy()
    if t < 0.5:
        return flash_to(a, color, peak * (t / 0.5))
    return flash_to(b, color, peak * ((1 - t) / 0.5))


def flash_to(frame, color, alpha):
    mixed = frame.astype(np.float32) * (1 - alpha) + np.array(color, np.float32) * alpha
    return np.clip(mixed + 0.5, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- 第二批：光效、質感、粒子、更多轉場


def _blur(frame, radius):
    from PIL import ImageFilter
    return np.asarray(Image.fromarray(frame).filter(ImageFilter.GaussianBlur(radius)))


def _screen(frame, layer):
    """濾色混合：255 − (255−f)(255−l)/255，layer 為 0..255 的浮點陣列（可含通道維）。"""
    f = frame.astype(np.float32)
    return np.clip(255 - (255 - f) * (255 - layer) / 255 + 0.5, 0, 255).astype(np.uint8)


def glow(frame, t, strength=0.6, radius=18.0, threshold=180, decay=1.0):
    """光暈：取亮部 (f−th)·255/(255−th)，高斯模糊後濾色疊回，強度 strength·(1−t)^decay。"""
    fade = strength * (1 - _clamp(t)) ** decay
    if fade <= 1e-9:
        return frame.copy()
    bright = np.clip((frame.astype(np.float32) - threshold) * 255.0 / (255 - threshold), 0, 255).astype(np.uint8)
    return _screen(frame, _blur(bright, radius).astype(np.float32) * fade)


def vignette(frame, t, strength=0.55, power=2.2):
    """暈影：邊角變暗，係數 1 − strength·(1−t)·r^power（r＝到中心的正規化距離，角落為 1）。"""
    amount = strength * (1 - _clamp(t))
    if amount <= 1e-9:
        return frame.copy()
    height, width = frame.shape[:2]
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    r = np.hypot((xx - width / 2) / (width / 2), (yy - height / 2) / (height / 2)) / math.sqrt(2)
    factor = 1 - amount * np.clip(r, 0, 1) ** power
    return np.clip(frame.astype(np.float32) * factor[..., None] + 0.5, 0, 255).astype(np.uint8)


def film_grain(frame, t, seed=0, amount=18.0):
    """底片顆粒：灰階高斯雜訊 N(0, amount·(1−t))，同 seed 同結果。"""
    sigma = amount * (1 - _clamp(t))
    if sigma <= 1e-9:
        return frame.copy()
    noise = np.random.default_rng(seed).normal(0, sigma, frame.shape[:2]).astype(np.float32)
    return np.clip(frame.astype(np.float32) + noise[..., None] + 0.5, 0, 255).astype(np.uint8)


def scanlines(frame, t, period=4, depth=0.35):
    """掃描線：每 period 列壓暗 depth·(1−t)。"""
    amount = depth * (1 - _clamp(t))
    if amount <= 1e-9:
        return frame.copy()
    out = frame.astype(np.float32)
    out[::period] *= 1 - amount
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def _pix(frame, block):
    block = int(block)
    if block <= 1:
        return frame.copy()
    height, width = frame.shape[:2]
    small = Image.fromarray(frame).resize((max(1, width // block), max(1, height // block)), Image.BOX)
    return np.asarray(small.resize((width, height), Image.NEAREST))


def pixelate(frame, t, block=24):
    """馬賽克：方塊邊長 1+(block−1)·(1−t)，t=1 等於原圖。"""
    return _pix(frame, round(1 + (block - 1) * (1 - _clamp(t))))


def light_leak(frame, t, color=(255, 140, 60), peak=0.6, power=1.5, spread=0.45):
    """漏光：左側向右指數衰減的色光，濾色疊上，強度 peak·(1−t)^power。"""
    fade = peak * (1 - _clamp(t)) ** power
    if fade <= 1e-9:
        return frame.copy()
    width = frame.shape[1]
    gradient = np.exp(-np.arange(width, dtype=np.float32) / (spread * width))
    layer = gradient[None, :, None] * np.array(color, np.float32)[None, None, :] * fade
    return _screen(frame, layer)


def barrel(frame, t, k=0.25):
    """桶狀變形（鏡頭畸變）：r' = r·(1 + k·(1−t)·r²)，r 為正規化半徑；雙線性取樣，邊緣取最近像素。"""
    amount = k * (1 - _clamp(t))
    if abs(amount) <= 1e-9:
        return frame.copy()
    height, width = frame.shape[:2]
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    nx, ny = (xx - width / 2) / (width / 2), (yy - height / 2) / (height / 2)
    r2 = nx * nx + ny * ny
    sx = np.clip((nx * (1 + amount * r2)) * (width / 2) + width / 2, 0, width - 1)
    sy = np.clip((ny * (1 + amount * r2)) * (height / 2) + height / 2, 0, height - 1)
    x0, y0 = np.floor(sx).astype(int), np.floor(sy).astype(int)
    x1, y1 = np.minimum(x0 + 1, width - 1), np.minimum(y0 + 1, height - 1)
    fx, fy = (sx - x0)[..., None], (sy - y0)[..., None]
    f = frame.astype(np.float32)
    out = (f[y0, x0] * (1 - fx) + f[y0, x1] * fx) * (1 - fy) + (f[y1, x0] * (1 - fx) + f[y1, x1] * fx) * fy
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def vhs_wobble(frame, t, amp=10.0, freq=0.04, seed=0):
    """錄影帶抖動：每列水平位移 amp·(1−t)·sin(2π(freq·y+φ))，φ 由 seed 決定；邊緣取最近像素（不繞回）。"""
    height, width = frame.shape[:2]
    phase = np.random.default_rng(seed).uniform(0, 1)
    shift = np.rint(amp * (1 - _clamp(t)) * np.sin(2 * math.pi * (freq * np.arange(height) + phase))).astype(int)
    if not shift.any():
        return frame.copy()
    cols = np.clip(np.arange(width)[None, :] - shift[:, None], 0, width - 1)
    return frame[np.arange(height)[:, None], cols]


def saturation_ramp(frame, t, start=0.0, easing='out_quad'):
    """飽和度漸入：飽和度 start+(1−start)·e(t)，灰階用 Rec.601 亮度，t=1 等於原圖。"""
    if _clamp(t) >= 1:
        return frame.copy()
    sat = start + (1 - start) * EASINGS[easing](t)
    f = frame.astype(np.float32)
    gray = (f @ np.array([0.299, 0.587, 0.114], np.float32))[..., None]
    return np.clip(gray + (f - gray) * sat + 0.5, 0, 255).astype(np.uint8)


def particles(frame, t, seed=0, count=60, size=3.0, color=(255, 230, 180), rise=0.35):
    """粒子（光塵）：位置由 seed 決定，向上飄 rise·H·t，不透明度 (1−t)；加法疊色。t=1 等於原圖。"""
    fade = 1 - _clamp(t)
    if fade <= 1e-9:
        return frame.copy()
    from PIL import ImageDraw
    height, width = frame.shape[:2]
    rng = np.random.default_rng(seed)
    xs, ys = rng.uniform(0, width, count), rng.uniform(0, height, count)
    radii = rng.uniform(0.5, 1.0, count) * size
    layer = Image.new('RGB', (width, height), (0, 0, 0))
    draw = ImageDraw.Draw(layer)
    for x, y, r in zip(xs, ys, radii):
        y = (y - rise * height * _clamp(t)) % height
        draw.ellipse((x - r, y - r, x + r, y + r), fill=tuple(int(c * fade) for c in color))
    layer = _blur(np.asarray(layer), 1.2).astype(np.float32)
    return np.clip(frame.astype(np.float32) + layer + 0.5, 0, 255).astype(np.uint8)


def letterbox(frame, t, bar=0.12):
    """黑邊：上下各 bar·H·(1−t) 的黑帶，隨 t 收起，t=1 等於原圖。"""
    height = frame.shape[0]
    size = int(round(bar * height * (1 - _clamp(t))))
    if size <= 0:
        return frame.copy()
    out = frame.copy()
    out[:size] = 0
    out[height - size:] = 0
    return out


def push_in(frame, t, zoom=0.1, easing='in_out_sine'):
    """緩推（Ken Burns）：倍率 1+zoom·e(t)，倍率恆 ≥1，不露邊。"""
    return _affine(frame, 1 + zoom * EASINGS[easing](t), 0, 0)


def _box(img, k, axis):
    """沿 axis 的均值模糊（cumsum 做法，邊緣取最近像素）。"""
    if k <= 1:
        return img
    left = k // 2
    widths = [(0, 0)] * img.ndim
    widths[axis] = (left, k - 1 - left)
    cum = np.cumsum(np.pad(img, widths, mode='edge'), axis=axis, dtype=np.float64)
    zero_shape = list(cum.shape)
    zero_shape[axis] = 1
    cum = np.concatenate([np.zeros(zero_shape), cum], axis=axis)
    upper = np.take(cum, np.arange(k, cum.shape[axis]), axis=axis)
    lower = np.take(cum, np.arange(0, cum.shape[axis] - k), axis=axis)
    return (upper - lower) / k


def whip_pan(a, b, t, direction='left', blur=80.0, easing='in_out_cubic'):
    """甩鏡：推移加沿移動方向的模糊，模糊長度 blur·sin(π·e)，兩端為 0。"""
    e = EASINGS[easing](t)
    moved = push(a, b, t, direction, easing)
    if e <= 0 or e >= 1:
        return moved
    k = int(round(blur * math.sin(math.pi * e)))
    axis = 1 if direction in ('left', 'right') else 0
    return np.clip(_box(moved.astype(np.float32), k, axis) + 0.5, 0, 255).astype(np.uint8)


def zoom_through(a, b, t, zoom=0.6, easing='in_out_cubic'):
    """穿越縮放：a 放大 1+zoom·e 並淡出，b 從 1+zoom·(1−e) 縮回 1 並淡入。"""
    e = EASINGS[easing](t)
    if e <= 0:
        return a.copy()
    if e >= 1:
        return b.copy()
    za, zb = _affine(a, 1 + zoom * e, 0, 0).astype(np.float32), _affine(b, 1 + zoom * (1 - e), 0, 0).astype(np.float32)
    return np.clip(za * (1 - e) + zb * e + 0.5, 0, 255).astype(np.uint8)


def blinds(a, b, t, strips=8, axis='rows', feather=0.05, easing='in_out_cubic'):
    """百葉窗：切成 strips 條，每條各自揭開前 e 的比例。axis：rows（橫條）或 cols（直條）。"""
    e = EASINGS[easing](t)
    if e <= 0:
        return a.copy()
    if e >= 1:
        return b.copy()
    height, width = a.shape[:2]
    length = height if axis == 'rows' else width
    local = (np.arange(length, dtype=np.float32) * strips / length) % 1.0
    mask = np.clip((e * (1 + feather) - feather / 2 - local) / max(feather, 1e-6) + 0.5, 0, 1)
    mask = mask[:, None, None] if axis == 'rows' else mask[None, :, None]
    return np.clip(a * (1 - mask) + b * mask + 0.5, 0, 255).astype(np.uint8)


def radial_wipe(a, b, t, feather=0.02, easing='in_out_cubic'):
    """時鐘擦除：從 12 點鐘順時針揭開，角度（圈）正規化到 0..1。"""
    e = EASINGS[easing](t)
    if e <= 0:
        return a.copy()
    if e >= 1:
        return b.copy()
    height, width = a.shape[:2]
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    angle = (np.arctan2(xx - width / 2, -(yy - height / 2)) % (2 * math.pi)) / (2 * math.pi)
    mask = np.clip((e * (1 + feather) - feather / 2 - angle) / max(feather, 1e-6) + 0.5, 0, 1)[..., None]
    return np.clip(a * (1 - mask) + b * mask + 0.5, 0, 255).astype(np.uint8)


def pixel_dissolve(a, b, t, block=32):
    """馬賽克轉場：前半 a 的方塊由 1 放大到 block，後半 b 的方塊由 block 縮回 1。"""
    t = _clamp(t)
    if t <= 0:
        return a.copy()
    if t >= 1:
        return b.copy()
    if t < 0.5:
        return _pix(a, round(1 + (block - 1) * (t / 0.5)))
    return _pix(b, round(1 + (block - 1) * ((1 - t) / 0.5)))


def slide_over(a, b, t, direction='left', easing='out_cubic'):
    """滑蓋：a 不動，b 從 direction 邊滑進並蓋住 a。"""
    e = EASINGS[easing](t)
    if e <= 0:
        return a.copy()
    if e >= 1:
        return b.copy()
    height, width = a.shape[:2]
    out = a.copy()
    if direction in ('left', 'right'):
        shift = int(round(e * width))
        if direction == 'left':
            out[:, :shift] = b[:, width - shift:]
        else:
            out[:, width - shift:] = b[:, :shift]
    else:
        shift = int(round(e * height))
        if direction == 'up':
            out[height - shift:] = b[:shift]
        else:
            out[:shift] = b[height - shift:]
    return out


# ---------------------------------------------------------------- 臉部權重遮罩（疊加類以臉為權重；臉部特效只作用在臉）


def face_mask(shape, rects, pad=1.3, feather=0.35):
    """每張臉一個橢圓權重遮罩（0..1）：橢圓半軸＝框寬高的一半×pad，橢圓內為 1（精確），向外在 feather（橢圓半徑倍數）內線性降到 0。
    多張臉取最大值。shape＝(高, 寬) 或 frame.shape。"""
    height, width = shape[:2]
    mask = np.zeros((height, width), np.float32)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    for x0, y0, x1, y1 in rects or []:
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        rx, ry = max((x1 - x0) / 2 * pad, 1e-3), max((y1 - y0) / 2 * pad, 1e-3)
        d = np.hypot((xx - cx) / rx, (yy - cy) / ry)
        mask = np.maximum(mask, np.clip((1 + feather - d) / max(feather, 1e-6), 0, 1))
    return mask


def apply_weighted(name, frame, t, mask, mode='background', params=None, face_weight=1.0, frame_b=None):
    """以臉部權重 mask 混合特效結果。
    mode='background'：特效作用在背景，臉權重 face_weight（1＝臉完全不動，0.5＝臉受一半特效）；
    mode='face_only'：特效只作用在臉（臉權重 face_weight），背景原樣。
    只用於 overlay 與 motion 類（單畫面）；motion 類先檢查保護框，這裡不做幾何保證。"""
    entry = CATALOG[name]
    if entry['kind'] not in ('overlay', 'motion'):
        raise ValueError(f'{name} 不是單畫面特效，不能用臉部權重')
    if mode not in ('background', 'face_only'):
        raise ValueError("mode 要是 'background' 或 'face_only'")
    if mode == 'face_only' and not entry['face_only_ok']:
        raise ValueError(f'{name} 不適合只套臉（作用在畫面邊緣或位置），請用 background 模式')
    p = {**entry['params'], **(params or {})}
    fx = entry['fn'](frame, t, **p).astype(np.float32)
    weight = (mask * face_weight)[..., None]
    base = frame.astype(np.float32)
    out = fx * (1 - weight) + base * weight if mode == 'background' else fx * weight + base * (1 - weight)
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- 第三批：色彩、模糊、扭曲、更多轉場


def chromatic_radial(frame, t, amount=10.0, decay=1.0):
    """徑向色散：R 向外、B 向內取樣，位移隨離中心距離線性增加，邊緣中點位移 amount·(1−t)^decay 像素。"""
    a = amount * (1 - _clamp(t)) ** decay / (frame.shape[1] / 2)
    if a <= 1e-9:
        return frame.copy()
    height, width = frame.shape[:2]
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    dx, dy = xx - width / 2, yy - height / 2
    out = frame.copy()
    for channel, sign in ((0, 1), (2, -1)):
        sx = np.clip(np.rint(xx + dx * a * sign), 0, width - 1).astype(int)
        sy = np.clip(np.rint(yy + dy * a * sign), 0, height - 1).astype(int)
        out[..., channel] = frame[sy, sx, channel]
    return out


def blur_in(frame, t, radius=12.0, decay=1.0):
    """模糊淡入：高斯模糊半徑 radius·(1−t)^decay，t=1 等於原圖。"""
    r = radius * (1 - _clamp(t)) ** decay
    return frame.copy() if r < 0.3 else _blur(frame, r)


def invert_flash(frame, t, peak=1.0, power=2.0):
    """負片閃：與反相畫面混合，α=peak·(1−t)^power。"""
    a = peak * (1 - _clamp(t)) ** power
    if a <= 1e-9:
        return frame.copy()
    f = frame.astype(np.float32)
    return np.clip(f * (1 - a) + (255 - f) * a + 0.5, 0, 255).astype(np.uint8)


def posterize(frame, t, levels=4):
    """色階分離：每通道量化成 levels 階，與原圖以 s=(1−t) 混合。"""
    s = 1 - _clamp(t)
    if s <= 1e-9:
        return frame.copy()
    f = frame.astype(np.float32)
    n = max(int(levels), 2)
    q = np.rint(f / 255 * (n - 1)) * 255 / (n - 1)
    return np.clip(f * (1 - s) + q * s + 0.5, 0, 255).astype(np.uint8)


_SEPIA = np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]], np.float32)


def sepia(frame, t, strength=1.0):
    """復古棕褐：標準棕褐矩陣，強度 strength·(1−t)。"""
    a = strength * (1 - _clamp(t))
    if a <= 1e-9:
        return frame.copy()
    f = frame.astype(np.float32)
    return np.clip(f * (1 - a) + (f @ _SEPIA.T) * a + 0.5, 0, 255).astype(np.uint8)


def _hue_matrix(degrees):
    theta = math.radians(degrees)
    t_yiq = np.array([[0.299, 0.587, 0.114], [0.596, -0.274, -0.322], [0.211, -0.523, 0.312]], np.float64)
    rot = np.array([[1, 0, 0], [0, math.cos(theta), -math.sin(theta)], [0, math.sin(theta), math.cos(theta)]], np.float64)
    return (np.linalg.inv(t_yiq) @ rot @ t_yiq).astype(np.float32)


def hue_shift(frame, t, degrees=180.0):
    """色相旋轉：YIQ 色彩空間旋轉 degrees·(1−t) 度。"""
    angle = degrees * (1 - _clamp(t))
    if abs(angle) <= 1e-6:
        return frame.copy()
    return np.clip(frame.astype(np.float32) @ _hue_matrix(angle).T + 0.5, 0, 255).astype(np.uint8)


def mirror(frame, t):
    """鏡像：右半邊換成左半邊的鏡射，與原圖以 s=(1−t) 混合。"""
    s = 1 - _clamp(t)
    if s <= 1e-9:
        return frame.copy()
    width = frame.shape[1]
    half = width // 2
    flipped = frame.copy()
    flipped[:, width - half:] = frame[:, :half][:, ::-1]
    return np.clip(frame.astype(np.float32) * (1 - s) + flipped.astype(np.float32) * s + 0.5, 0, 255).astype(np.uint8)


def ripple(frame, t, amp=10.0, wavelength=50.0, speed=2.0):
    """水波紋：沿半徑方向位移 amp·(1−t)·sin(2πr/λ − 2π·speed·t)，邊緣取最近像素。"""
    s = 1 - _clamp(t)
    if s * amp <= 1e-6:
        return frame.copy()
    height, width = frame.shape[:2]
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    dx, dy = xx - width / 2, yy - height / 2
    r = np.hypot(dx, dy) + 1e-6
    disp = amp * s * np.sin(2 * math.pi * r / wavelength - 2 * math.pi * speed * t)
    sx = np.clip(np.rint(xx + dx / r * disp), 0, width - 1).astype(int)
    sy = np.clip(np.rint(yy + dy / r * disp), 0, height - 1).astype(int)
    return frame[sy, sx]


def tilt_shift(frame, t, radius=10.0, band=0.25):
    """移軸模糊：水平中帶（高度 ±band）保持清晰，向上下漸模糊，強度 (1−t)。"""
    s = 1 - _clamp(t)
    if s <= 1e-9:
        return frame.copy()
    height = frame.shape[0]
    yy = np.arange(height, dtype=np.float32)
    w = np.clip((np.abs(yy - height / 2) / height - band) / max(0.5 - band, 1e-6), 0, 1)[:, None, None] * s
    blurred = _blur(frame, radius).astype(np.float32)
    return np.clip(frame.astype(np.float32) * (1 - w) + blurred * w + 0.5, 0, 255).astype(np.uint8)


def neon_edge(frame, t, strength=1.0, gain=3.0, color=(80, 220, 255)):
    """霓虹描邊：灰階中央差分梯度強度 → 疊色，強度 strength·(1−t)。"""
    a = strength * (1 - _clamp(t))
    if a <= 1e-9:
        return frame.copy()
    gray = frame.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    pad = np.pad(gray, 1, mode='edge')
    gx = (pad[1:-1, 2:] - pad[1:-1, :-2]) / 2
    gy = (pad[2:, 1:-1] - pad[:-2, 1:-1]) / 2
    mag = np.clip(np.hypot(gx, gy) * gain / 50, 0, 1)[..., None]
    return np.clip(frame.astype(np.float32) + np.array(color, np.float32) * mag * a + 0.5, 0, 255).astype(np.uint8)


def light_streak(frame, t, length=0.35, peak=0.7, threshold=200, tint=(150, 190, 255)):
    """橫向光條（變形鏡頭光暈）：亮部亮度沿水平方向拉長 length·寬 像素，染 tint 後濾色疊上。"""
    fade = peak * (1 - _clamp(t))
    if fade <= 1e-9:
        return frame.copy()
    f = frame.astype(np.float32)
    bright = np.clip((f - threshold) * 255.0 / (255 - threshold), 0, 255).mean(axis=2)
    k = max(1, int(round(length * frame.shape[1])))
    streak = _box(bright[..., None], k, 1)[..., 0]
    layer = streak[..., None] / 255.0 * np.array(tint, np.float32) * fade
    return _screen(frame, layer)


def rock_scale(angle_rad, size):
    """搖擺旋轉不露邊所需倍率：cosA + sinA·max(寬/高, 高/寬)。"""
    width, height = size
    a = abs(angle_rad)
    return math.cos(a) + math.sin(a) * max(width / height, height / width)


def rock_angle(t, deg=3.0, freq=4.0, decay=3.0):
    return math.radians(deg) * math.exp(-decay * _clamp(t)) * math.sin(2 * math.pi * freq * t)


def rock(frame, t, deg=3.0, freq=4.0, decay=3.0):
    """搖擺旋轉：θ=deg·e^(−k·t)·sin(2πf·t)，以最大角度計算的倍率放大，不露邊。"""
    height, width = frame.shape[:2]
    theta = rock_angle(t, deg, freq, decay)
    scale = rock_scale(math.radians(deg), (width, height))
    cx, cy = width / 2, height / 2
    a, b = math.cos(theta) / scale, math.sin(theta) / scale
    d, e = -math.sin(theta) / scale, math.cos(theta) / scale
    image = Image.fromarray(frame).transform((width, height), Image.AFFINE, (a, b, cx - (a * cx + b * cy), d, e, cy - (d * cx + e * cy)),
                                             resample=Image.BICUBIC)
    return np.asarray(image)


def split_open(a, b, t, easing='in_out_cubic'):
    """對開門：a 分成左右兩半向兩側滑開，露出 b。"""
    e = EASINGS[easing](t)
    if e <= 0:
        return a.copy()
    if e >= 1:
        return b.copy()
    width = a.shape[1]
    half = width // 2
    shift = int(round(e * half))
    out = b.copy()
    if shift < half:
        out[:, :half - shift] = a[:, shift:half]
        out[:, width - half + shift:] = a[:, width - half:width - shift]
    return out


def glitch_cut(a, b, t, seed=0, slices=8, max_shift=60.0):
    """故障切換：前半 a 的故障強度由 0 升到 1，後半 b 的故障強度由 1 降到 0。"""
    t = _clamp(t)
    if t <= 0:
        return a.copy()
    if t >= 1:
        return b.copy()
    if t < 0.5:
        return glitch_slices(a, 1 - t / 0.5, seed=seed, slices=slices, max_shift=max_shift)
    return glitch_slices(b, (t - 0.5) / 0.5, seed=seed + 1, slices=slices, max_shift=max_shift)


# ---------------------------------------------------------------- 目錄與統計

CATALOG = {}


def _register(name, category, fn, formula, params, invariant, kind):
    CATALOG[name] = {'category': category, 'kind': kind, 'formula': formula, 'params': params, 'invariant': invariant, 'fn': fn}


_EASE_FORMULAS = {
    'linear': 't', 'in_quad': 't²', 'out_quad': '1−(1−t)²', 'in_out_quad': 't<½: 2t²；否則 1−(−2t+2)²/2',
    'in_cubic': 't³', 'out_cubic': '1−(1−t)³', 'in_out_cubic': 't<½: 4t³；否則 1−(−2t+2)³/2', 'out_quart': '1−(1−t)⁴',
    'in_out_sine': '−(cos(πt)−1)/2', 'out_expo': '1−2^(−10t)', 'in_back': '(c+1)t³−c·t²，c=1.70158',
    'out_back': '1+(c+1)(t−1)³+c(t−1)²，c=1.70158', 'out_elastic': '2^(−10t)·sin((10t−0.75)·2π/3)+1',
    'out_bounce': '四段二次曲線，常數 7.5625 與 2.75', 'cubic_bezier': 'W3C：P0=(0,0)、P3=(1,1)，解 x(s)=t 取 y(s)',
    'spring': '1−e^(−ζωt)(cos ω_d t + ζω/ω_d·sin ω_d t)，ω=ln100/ζ',
}
for _name, _fn in EASINGS.items():
    _register(_name, 'easing', _fn, _EASE_FORMULAS[_name], {}, 'f(0)=0；f(1)=1', 'easing')

_register('shake', 'motion', shake, 'offset=A·e^(−k·t)·sin(2πf·t+φ)；倍率=1+2A/短邊',
          {'amp': 12.0, 'freq': 6.0, 'decay': 4.0, 'phase': 0.0}, '位移 ≤ (倍率−1)·短邊/2（不露邊）；保護框不出畫面', 'motion')
_register('punch_zoom', 'motion', punch_zoom, 'scale=1+(peak−1)·e^(−k·t)', {'peak': 1.12, 'decay': 6.0},
          '倍率 ≥ 1 且遞減；保護框不出畫面', 'motion')
_register('zoom_blur', 'motion', zoom_blur, 'mean_i scale(1+strength·(1−t)·i/(n−1))', {'strength': 0.08, 'samples': 7},
          't=1 等於原圖；保護框不出畫面', 'motion')
_register('rgb_split', 'overlay', rgb_split, 'R 右移、B 左移 amount·(1−t)^decay 像素', {'amount': 12.0, 'decay': 1.0},
          't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('flash', 'overlay', flash, 'α=peak·(1−t)^p，疊色', {'peak': 0.85, 'power': 2.0}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('glitch_slices', 'overlay', glitch_slices, '水平條位移 ±max·(1−t)，seed 決定', {'seed': 0, 'slices': 8, 'max_shift': 60.0},
          't=1 等於原圖；同 seed 同結果；保護框內像素原樣', 'overlay')
_register('dissolve', 'transition', dissolve, '(1−e)·a+e·b', {'easing': 'in_out_sine'}, 't=0 等於 a；t=1 等於 b', 'transition')
_register('wipe', 'transition', wipe, '邊界 e·(L+feather)−feather/2，羽化遮罩', {'direction': 'left', 'feather': 40.0, 'easing': 'in_out_cubic'},
          't=0 等於 a；t=1 等於 b', 'transition')
_register('push', 'transition', push, 'b 以 e·寬（高）位移推出 a', {'direction': 'left', 'easing': 'in_out_cubic'}, 't=0 等於 a；t=1 等於 b', 'transition')
_register('iris', 'transition', iris, '圓形遮罩半徑 e·(最遠角距+feather)', {'center': (0.5, 0.5), 'feather': 30.0, 'easing': 'in_out_cubic'},
          't=0 等於 a；t=1 等於 b', 'transition')
_register('flash_cut', 'transition', flash_cut, '前半 a→白，後半 白→b', {'peak': 1.0}, 't=0 等於 a；t=1 等於 b', 'transition')

_register('glow', 'overlay', glow, '亮部取出→高斯模糊→濾色，強度 strength·(1−t)^decay', {'strength': 0.6, 'radius': 18.0, 'threshold': 180, 'decay': 1.0}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('vignette', 'overlay', vignette, '係數 1−strength·(1−t)·r^power', {'strength': 0.55, 'power': 2.2}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('film_grain', 'overlay', film_grain, '灰階高斯雜訊 N(0, amount·(1−t))', {'seed': 0, 'amount': 18.0}, 't=1 等於原圖；同 seed 同結果；保護框內像素原樣', 'overlay')
_register('scanlines', 'overlay', scanlines, '每 period 列壓暗 depth·(1−t)', {'period': 4, 'depth': 0.35}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('pixelate', 'overlay', pixelate, '方塊邊長 1+(block−1)·(1−t)', {'block': 24}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('light_leak', 'overlay', light_leak, '左側指數衰減色光濾色，強度 peak·(1−t)^power', {'color': (255, 140, 60), 'peak': 0.6, 'power': 1.5, 'spread': 0.45}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('barrel', 'overlay', barrel, "r'=r·(1+k·(1−t)·r²)，雙線性取樣", {'k': 0.25}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('vhs_wobble', 'overlay', vhs_wobble, '每列位移 amp·(1−t)·sin(2π(f·y+φ))', {'amp': 10.0, 'freq': 0.04, 'seed': 0}, 't=1 等於原圖；同 seed 同結果；保護框內像素原樣', 'overlay')
_register('saturation_ramp', 'overlay', saturation_ramp, '飽和度 start+(1−start)·e(t)，Rec.601 亮度', {'start': 0.0, 'easing': 'out_quad'}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('particles', 'overlay', particles, 'seed 決定位置，上飄 rise·H·t，不透明度 1−t，加法疊色', {'seed': 0, 'count': 60, 'size': 3.0, 'color': (255, 230, 180), 'rise': 0.35}, 't=1 等於原圖；同 seed 同結果；保護框內像素原樣', 'overlay')
_register('letterbox', 'overlay', letterbox, '上下黑帶 bar·H·(1−t)', {'bar': 0.12}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('push_in', 'motion', push_in, '倍率 1+zoom·e(t)', {'zoom': 0.1, 'easing': 'in_out_sine'}, '倍率 ≥ 1；保護框不出畫面', 'motion')
_register('whip_pan', 'transition', whip_pan, '推移＋沿軸均值模糊，長度 blur·sin(π·e)', {'direction': 'left', 'blur': 80.0, 'easing': 'in_out_cubic'}, 't=0 等於 a；t=1 等於 b', 'transition')
_register('zoom_through', 'transition', zoom_through, 'a 放大 1+z·e 淡出，b 由 1+z·(1−e) 縮回淡入', {'zoom': 0.6, 'easing': 'in_out_cubic'}, 't=0 等於 a；t=1 等於 b', 'transition')
_register('blinds', 'transition', blinds, '切 n 條，每條揭開前 e 的比例', {'strips': 8, 'axis': 'rows', 'feather': 0.05, 'easing': 'in_out_cubic'}, 't=0 等於 a；t=1 等於 b', 'transition')
_register('radial_wipe', 'transition', radial_wipe, '12 點鐘順時針，角度（圈）< e 處為 b', {'feather': 0.02, 'easing': 'in_out_cubic'}, 't=0 等於 a；t=1 等於 b', 'transition')
_register('pixel_dissolve', 'transition', pixel_dissolve, '前半 a 方塊 1→block，後半 b 方塊 block→1', {'block': 32}, 't=0 等於 a；t=1 等於 b', 'transition')
_register('slide_over', 'transition', slide_over, 'a 不動，b 從 direction 邊滑進蓋住', {'direction': 'left', 'easing': 'out_cubic'}, 't=0 等於 a；t=1 等於 b', 'transition')

_register('chromatic_radial', 'overlay', chromatic_radial, 'R 向外、B 向內徑向取樣，邊緣中點位移 amount·(1−t)^decay', {'amount': 10.0, 'decay': 1.0}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('blur_in', 'overlay', blur_in, '高斯模糊半徑 radius·(1−t)^decay', {'radius': 12.0, 'decay': 1.0}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('invert_flash', 'overlay', invert_flash, '與反相混合 α=peak·(1−t)^power', {'peak': 1.0, 'power': 2.0}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('posterize', 'overlay', posterize, '量化 levels 階，與原圖以 (1−t) 混合', {'levels': 4}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('sepia', 'overlay', sepia, '棕褐矩陣，強度 strength·(1−t)', {'strength': 1.0}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('hue_shift', 'overlay', hue_shift, 'YIQ 色相旋轉 degrees·(1−t)', {'degrees': 180.0}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('mirror', 'overlay', mirror, '右半換成左半鏡射，與原圖以 (1−t) 混合', {}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('ripple', 'overlay', ripple, '半徑方向位移 amp·(1−t)·sin(2πr/λ−2π·speed·t)', {'amp': 10.0, 'wavelength': 50.0, 'speed': 2.0}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('tilt_shift', 'overlay', tilt_shift, '中帶清晰、上下漸模糊，強度 (1−t)', {'radius': 10.0, 'band': 0.25}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('neon_edge', 'overlay', neon_edge, '灰階梯度強度疊色，強度 strength·(1−t)', {'strength': 1.0, 'gain': 3.0, 'color': (80, 220, 255)}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('light_streak', 'overlay', light_streak, '亮部沿水平拉長 length·寬，染色濾色疊上', {'length': 0.35, 'peak': 0.7, 'threshold': 200, 'tint': (150, 190, 255)}, 't=1 等於原圖；保護框內像素原樣', 'overlay')
_register('rock', 'motion', rock, 'θ=deg·e^(−k·t)·sin(2πf·t)，倍率 cosA+sinA·max(W/H,H/W)', {'deg': 3.0, 'freq': 4.0, 'decay': 3.0}, '倍率不露邊；保護框不出畫面', 'motion')
_register('split_open', 'transition', split_open, '左右半邊向兩側滑開露出 b', {'easing': 'in_out_cubic'}, 't=0 等於 a；t=1 等於 b', 'transition')
_register('glitch_cut', 'transition', glitch_cut, '前半 a 故障升強、後半 b 故障降弱', {'seed': 0, 'slices': 8, 'max_shift': 60.0}, 't=0 等於 a；t=1 等於 b', 'transition')


# 臉部模式（只套臉）適用的特效：作用在整張畫面邊緣或位置的（暈影、鏡頭畸變、光塵粒子、黑邊）與動作類，套在臉上沒有意義。
FACE_ONLY_OK = {'rgb_split', 'flash', 'glitch_slices', 'glow', 'film_grain', 'scanlines', 'pixelate', 'light_leak', 'vhs_wobble', 'saturation_ramp',
                'blur_in', 'invert_flash', 'posterize', 'sepia', 'hue_shift', 'neon_edge'}
for _name, _entry in CATALOG.items():
    _entry['face_only_ok'] = _name in FACE_ONLY_OK


# ---------------------------------------------------------------- 外掛（熱抽換）：把新特效放進 library/effects/*.py，不改核心檔
# 外掛檔必須定義 PLUGIN 字典：name、kind（overlay／motion／transition）、fn、formula、invariant、params，
# 可選 face_only_ok（只套臉是否有意義）、rect_after（motion 必備：保護框變換後位置）。
# 載入時先過不變量閘門，不過就拒絕並回報原因；重載只處理檔案時間變動的外掛，檔案消失的外掛自動卸載。內建特效不可被外掛覆蓋。
# 注意：外掛是會被執行的 Python 檔，只載入自己的 library 資料夾。
import importlib.util
import re

PLUGIN_DIR = Path(__file__).resolve().parent / 'library' / 'effects'
_PLUGINS = {}   # 檔案路徑 → {'name': str, 'mtime': float}
_NAME_RE = re.compile(r'^[a-z][a-z0-9_]*$')


def _check_plugin(spec, builtin_names):
    """外掛不變量閘門，回傳問題清單（空＝通過）。"""
    problems = []
    for key in ('name', 'kind', 'fn', 'formula', 'invariant'):
        if key not in spec:
            problems.append(f'缺欄位 {key}')
    if problems:
        return problems
    if not isinstance(spec['name'], str) or not _NAME_RE.match(spec['name']):
        return ['name 要是小寫英數底線，且以字母開頭']
    if spec['name'] in builtin_names:
        return [f"name {spec['name']} 與內建特效重名（內建不可被覆蓋）"]
    if spec['kind'] not in ('overlay', 'motion', 'transition'):
        return ['kind 要是 overlay、motion 或 transition']
    if not callable(spec['fn']):
        return ['fn 不是函式']
    if not spec['formula'] or not spec['invariant']:
        return ['formula 與 invariant 不可空白']
    params = spec.get('params', {})
    if not isinstance(params, dict):
        return ['params 要是字典']
    rng = np.random.default_rng(11)
    a = rng.integers(0, 256, (36, 64, 3), dtype=np.uint8)
    b = rng.integers(0, 256, (36, 64, 3), dtype=np.uint8)
    fn, kind = spec['fn'], spec['kind']
    try:
        a_copy = a.copy()
        if kind == 'transition':
            out0, out1, mid = fn(a, b, 0.0, **params), fn(a, b, 1.0, **params), fn(a, b, 0.5, **params)
            for label, out in (('t=0', out0), ('t=1', out1), ('t=0.5', mid)):
                if not isinstance(out, np.ndarray) or out.shape != a.shape or out.dtype != np.uint8:
                    problems.append(f'轉場 {label} 輸出要是同尺寸 uint8 陣列')
            if not problems and np.abs(out0.astype(int) - a).max() > 1:
                problems.append('轉場 t=0 必須等於 a')
            if not problems and np.abs(out1.astype(int) - b).max() > 1:
                problems.append('轉場 t=1 必須等於 b')
        else:
            mid, end = fn(a, 0.3, **params), fn(a, 1.0, **params)
            for label, out in (('t=0.3', mid), ('t=1', end)):
                if not isinstance(out, np.ndarray) or out.shape != a.shape or out.dtype != np.uint8:
                    problems.append(f'{label} 輸出要是同尺寸 uint8 陣列')
            if not problems and kind == 'overlay' and np.abs(end.astype(int) - a).max() > 1:
                problems.append('overlay 在 t=1 必須等於原圖')
            if not problems and not np.array_equal(fn(a, 0.3, **params), mid):
                problems.append('同輸入兩次輸出不同（需用固定 seed）')
            if kind == 'motion':
                hook = spec.get('rect_after')
                if not callable(hook):
                    problems.append('motion 外掛要提供 rect_after(rect, t, params, size)')
                else:
                    for i in range(21):
                        x0, y0, x1, y1 = hook((0, 0, 64, 36), i / 20, {**params}, (64, 36))
                        if x0 > 1e-6 or y0 > 1e-6 or x1 < 64 - 1e-6 or y1 < 36 - 1e-6:
                            problems.append(f'motion 在 t={i / 20:.2f} 露出畫面邊緣')
                            break
        if not np.array_equal(a, a_copy):
            problems.append('外掛改動了輸入陣列（要複製後再改）')
    except Exception as error:  # 外掛的任何例外都只回報，不中斷載入
        problems.append(f'執行失敗：{type(error).__name__}: {error}')
    return problems


def unload_plugins():
    """卸載所有外掛（測試或重置用）。"""
    for info in _PLUGINS.values():
        CATALOG.pop(info['name'], None)
    _PLUGINS.clear()


def load_plugins(directory=None):
    """載入／重載外掛資料夾，回傳報告 [{file, name, status, problems}]。status：ok、unchanged、rejected、removed。"""
    folder = Path(directory) if directory else PLUGIN_DIR
    report = []
    builtin = {n for n, e in CATALOG.items() if not e.get('plugin')}
    seen = set()
    for path in sorted(folder.glob('*.py')) if folder.is_dir() else []:
        key = str(path)
        seen.add(key)
        mtime = path.stat().st_mtime
        known = _PLUGINS.get(key)
        if known and known['mtime'] == mtime:
            report.append({'file': path.name, 'name': known['name'], 'status': 'unchanged', 'problems': []})
            continue
        if known:
            CATALOG.pop(known['name'], None)
            _PLUGINS.pop(key, None)
        try:
            module_spec = importlib.util.spec_from_file_location(f'effects_plugin_{path.stem}', path)
            module = importlib.util.module_from_spec(module_spec)
            module_spec.loader.exec_module(module)
            spec = getattr(module, 'PLUGIN')
        except Exception as error:
            report.append({'file': path.name, 'name': None, 'status': 'rejected', 'problems': [f'讀取失敗：{type(error).__name__}: {error}']})
            continue
        others = builtin | {i['name'] for k, i in _PLUGINS.items() if k != key}
        problems = _check_plugin(spec, others)
        if problems:
            report.append({'file': path.name, 'name': spec.get('name') if isinstance(spec, dict) else None, 'status': 'rejected', 'problems': problems})
            continue
        _register(spec['name'], spec['kind'], spec['fn'], spec['formula'], dict(spec.get('params', {})), spec['invariant'], spec['kind'])
        entry = CATALOG[spec['name']]
        entry.update({'plugin': True, 'source': str(path), 'face_only_ok': bool(spec.get('face_only_ok', False)) and spec['kind'] == 'overlay'})
        if spec['kind'] == 'motion':
            entry['rect_after'] = spec['rect_after']
        _PLUGINS[key] = {'name': spec['name'], 'mtime': mtime}
        report.append({'file': path.name, 'name': spec['name'], 'status': 'ok', 'problems': []})
    for key in [k for k in _PLUGINS if k not in seen and Path(k).parent == folder]:
        info = _PLUGINS.pop(key)
        CATALOG.pop(info['name'], None)
        report.append({'file': Path(key).name, 'name': info['name'], 'status': 'removed', 'problems': []})
    return report


def rect_after(name, rect, t, params, size):
    """motion 類特效之後保護框在畫面上的位置（矩形的近似外框）。size＝(寬, 高)。"""
    p = {**CATALOG[name]['params'], **(params or {})}
    if CATALOG[name].get('rect_after'):
        return tuple(CATALOG[name]['rect_after'](rect, t, p, size))
    width, height = size
    if name == 'shake':
        scale = shake_overscan(p['amp'], size)
        dx, dy = shake_offset(t, p['amp'], p['freq'], p['decay'], p['phase'])
    elif name == 'punch_zoom':
        scale, dx, dy = punch_scale(t, p['peak'], p['decay']), 0.0, 0.0
    elif name == 'zoom_blur':
        scale, dx, dy = 1 + p['strength'] * (1 - _clamp(t)), 0.0, 0.0
    elif name == 'rock':
        scale, dx, dy = rock_scale(math.radians(p['deg']), size), 0.0, 0.0
        theta = rock_angle(t, p['deg'], p['freq'], p['decay'])
        cx, cy = width / 2, height / 2
        corners = [((x - cx) * scale, (y - cy) * scale) for x, y in ((rect[0], rect[1]), (rect[2], rect[1]), (rect[0], rect[3]), (rect[2], rect[3]))]
        rotated = [(u * math.cos(theta) - v * math.sin(theta) + cx, u * math.sin(theta) + v * math.cos(theta) + cy) for u, v in corners]
        xs, ys = [c[0] for c in rotated], [c[1] for c in rotated]
        return (min(xs), min(ys), max(xs), max(ys))
    elif name == 'push_in':
        scale, dx, dy = 1 + p['zoom'] * EASINGS[p['easing']](t), 0.0, 0.0
    else:
        return tuple(rect)
    cx, cy = width / 2, height / 2
    x0, y0, x1, y1 = rect
    return ((x0 - cx) * scale + cx + dx, (y0 - cy) * scale + cy + dy, (x1 - cx) * scale + cx + dx, (y1 - cy) * scale + cy + dy)


def motion_safe(name, rects, params, size, samples=60):
    """不變量：motion 類特效整段時間內，所有保護框都留在畫面內。回傳 (是否安全, 最壞出界像素)。"""
    width, height = size
    worst = 0.0
    for i in range(samples + 1):
        t = i / samples
        for rect in rects:
            x0, y0, x1, y1 = rect_after(name, rect, t, params, size)
            worst = max(worst, -x0, -y0, x1 - width, y1 - height)
    return worst <= 1e-6, max(worst, 0.0)


def apply(name, frame, t, params=None, protect=None, frame_b=None):
    """套用一個 overlay／motion 特效（單畫面）或 transition（需 frame_b）。overlay 的保護框內像素一律原樣還原。"""
    entry = CATALOG.get(name)
    if entry is None:
        raise KeyError(f'沒有這個特效：{name}')
    p = {**entry['params'], **(params or {})}
    if entry['kind'] == 'easing':
        raise ValueError(f'{name} 是緩動曲線，不是畫面特效；用 EASINGS[name](t)')
    if entry['kind'] == 'transition':
        if frame_b is None:
            raise ValueError(f'{name} 是轉場，需要 frame_b')
        return entry['fn'](frame, frame_b, t, **p)
    out = entry['fn'](frame, t, **p)
    if entry['kind'] == 'overlay':
        return restore(out, frame, protect)
    if protect:
        safe, worst = motion_safe(name, protect, params, frame.shape[:2][::-1])
        if not safe:
            raise ValueError(f'{name} 會讓保護框出畫面 {worst:.1f} 像素，請降低幅度')
    return out


def stats():
    """數量統計：總數、各類數量、各類名單。"""
    by_category = {}
    for name, entry in CATALOG.items():
        by_category.setdefault(entry['category'], []).append(name)
    return {'total': len(CATALOG), 'by_category': {k: len(v) for k, v in by_category.items()}, 'names': by_category}


def export(path):
    rows = {name: {k: v for k, v in entry.items() if k != 'fn'} for name, entry in CATALOG.items()}
    Path(path).write_text(json.dumps({'stats': stats(), 'effects': rows}, ensure_ascii=False, indent=1, default=list), encoding='utf-8')


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ['stats']:
        s = stats()
        print(f"EFFECTS_TOTAL {s['total']}")
        for category, count in s['by_category'].items():
            print(f"  {category}: {count}  {', '.join(s['names'][category])}")
        return 0
    if len(args) == 2 and args[0] == 'export':
        export(args[1])
        print(f'EXPORTED {args[1]} total={stats()["total"]}')
        return 0
    if args and args[0] == 'plugins':
        report = load_plugins(args[1] if len(args) > 1 else None)
        bad = [r for r in report if r['status'] == 'rejected']
        for r in report:
            print(f"PLUGIN {r['status']:9s} {r['file']} {r['name'] or ''} {'；'.join(r['problems'])}")
        print(f"PLUGINS total={len(report)} rejected={len(bad)}")
        return 1 if bad else 0
    print('用法：fxlib.py stats | export <catalog.json> | plugins [資料夾]', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
