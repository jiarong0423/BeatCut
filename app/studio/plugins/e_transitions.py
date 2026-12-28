"""轉場：fn(a, b, t, c)，a＝前一個畫面、b＝新畫面、t 0..1。不變量：t=0 等於 a、t=1 等於 b。"""
import math

import cv2
import numpy as np

import registry


def ease(t):
    return t * t * (3 - 2 * t)


def mix(a, b, w):
    w = min(max(w, 0.0), 1.0)
    return cv2.addWeighted(a, 1 - w, b, w, 0)


def through(a, b, t, colour):
    flat = np.full_like(a, colour)
    return mix(a, flat, t * 2) if t < 0.5 else mix(flat, b, t * 2 - 1)


def affine(img, scale=1.0, deg=0.0, dx=0.0, dy=0.0):
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), deg, scale)
    m[0, 2] += dx * w
    m[1, 2] += dy * h
    return cv2.warpAffine(img, m, (w, h), borderMode=cv2.BORDER_REFLECT)


def slide(a, b, t, dx, dy):
    """兩張一起推：新畫面從 (dx, dy) 的反方向頂進來。"""
    h, w = a.shape[:2]
    k = ease(t)
    ox, oy = int(round(dx * w * k)), int(round(dy * h * k))
    out = np.zeros_like(a)
    for img, x, y in ((a, ox, oy), (b, ox - dx * w, oy - dy * h)):
        x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, w), min(y + h, h)
        if x1 > x0 and y1 > y0:
            out[y0:y1, x0:x1] = img[y0 - y:y1 - y, x0 - x:x1 - x]
    return out


def shape_reveal(a, b, t, points):
    """形狀從中心長大；points(半徑) 回傳多邊形頂點（相對中心）。"""
    if t >= 1:
        return b
    h, w = a.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    poly = points(t * t * math.hypot(w, h) * 1.25) + np.array([w / 2, h / 2])
    if t > 0:
        cv2.fillPoly(mask, [poly.astype(np.int32)], 255, cv2.LINE_AA)
    m = mask[..., None].astype(np.float32) / 255
    return (a * (1 - m) + b * m).astype(np.uint8)


def heart_points(r):
    s = np.linspace(0, 2 * math.pi, 80)
    return np.stack([np.sin(s) ** 3, -(13 * np.cos(s) - 5 * np.cos(2 * s) - 2 * np.cos(3 * s) - np.cos(4 * s)) / 16], 1) * r


def star_points(r):
    return np.array([[math.cos(math.pi * k / 5 - math.pi / 2), math.sin(math.pi * k / 5 - math.pi / 2)] for k in range(10)]) * \
        np.array([r * 1.4 if k % 2 == 0 else r * 0.7 for k in range(10)])[:, None]


def diamond_points(r):
    return np.array([[0, -r], [r, 0], [0, r], [-r, 0]], np.float64)


def zoom_in(a, b, t):
    return mix(affine(a, 1 + 1.2 * ease(t)), affine(b, 0.6 + 0.4 * ease(t)), ease(t))


def zoom_out(a, b, t):
    return mix(affine(a, 1 - 0.4 * ease(t)), affine(b, 2.2 - 1.2 * ease(t)), ease(t))


def spin(a, b, t):
    bump = 1 + 0.45 * math.sin(math.pi * t)
    return affine(a, bump, -180 * ease(t)) if t < 0.5 else affine(b, bump, 180 * (1 - ease(t)))


def blur(a, b, t):
    out = mix(a, b, ease(t))
    sigma = math.sin(math.pi * t) * a.shape[1] / 60
    return cv2.GaussianBlur(out, (0, 0), sigma) if sigma > 0.3 else out


def distort(a, b, t, field):
    """扭一下再換：field(nx, ny, 半徑, 強度) 回傳新的取樣座標（-1..1）。"""
    power = math.sin(math.pi * t)
    img = mix(a, b, ease(t))
    if power < 1e-3:
        return img
    h, w = a.shape[:2]
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    nx, ny = (x - w / 2) / (h / 2), (y - h / 2) / (h / 2)
    sx, sy = field(nx, ny, np.hypot(nx, ny), power)
    return cv2.remap(img, (sx * h / 2 + w / 2).astype(np.float32), (sy * h / 2 + h / 2).astype(np.float32), cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REFLECT)


def swirl(nx, ny, r, power):
    angle = power * 4.0 * np.exp(-r)
    return nx * np.cos(angle) - ny * np.sin(angle), nx * np.sin(angle) + ny * np.cos(angle)


def wave(nx, ny, r, power):
    push = 1 + power * 0.12 * np.sin(r * 22 - power * 8) / np.maximum(r, 0.15)
    return nx * push, ny * push


def cube(a, b, t):
    """兩面立方體往左轉。"""
    if t <= 0:
        return a
    if t >= 1:
        return b
    h, w = a.shape[:2]
    k = ease(t)
    out = np.zeros_like(a)
    edge = w * (1 - k)
    depth = math.sin(math.pi * k) * h * 0.12
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    for img, quad, light in ((a, [[0, depth * k], [edge, 0], [edge, h], [0, h - depth * k]], 1 - 0.45 * k),
                             (b, [[edge, 0], [w, depth * (1 - k)], [w, h - depth * (1 - k)], [edge, h]], 0.55 + 0.45 * k)):
        face = cv2.warpPerspective((img * light).astype(np.uint8), cv2.getPerspectiveTransform(src, np.float32(quad)), (w, h))
        mask = np.zeros((h, w), np.uint8)
        cv2.fillPoly(mask, [np.array(quad, np.int32)], 255)
        out[mask > 0] = face[mask > 0]
    return out


def page_turn(a, b, t):
    """前一頁往左掀開，露出下一頁。"""
    if t <= 0:
        return a
    if t >= 1:
        return b
    h, w = a.shape[:2]
    fold = int(w * (1 - ease(t)))
    out = b.copy()
    out[:, :fold] = a[:, :fold]
    back = min(int((w - fold) * 0.5), fold)
    if back > 1:
        flap = a[:, fold - back:fold][:, ::-1].astype(np.float32) * 0.35 + 190 * 0.65
        flap *= (0.75 + 0.25 * np.linspace(0, 1, back))[None, :, None]
        out[:, fold - back:fold] = flap.astype(np.uint8)
    shade = min(int(w * 0.04), w - fold)
    if shade > 1:
        out[:, fold:fold + shade] = (out[:, fold:fold + shade] * np.linspace(0.5, 1, shade)[None, :, None]).astype(np.uint8)
    return out


def tear(a, b, t):
    """撕紙：鋸齒裂口把前一頁往兩邊扯開。"""
    if t <= 0:
        return a
    if t >= 1:
        return b
    h, w = a.shape[:2]
    rng = np.random.default_rng(11)
    ys = np.linspace(0, h, 46)
    xs = w / 2 + rng.uniform(-w * 0.03, w * 0.03, len(ys))
    line = np.interp(np.arange(h), ys, xs).astype(int)
    shift = int(ease(t) * (w * 0.56))
    out = b.copy()
    columns = np.arange(w)[None, :]
    rim = max(w // 160, 2)
    for sign in (-1, 1):
        moved = columns - sign * shift
        inside = (moved >= 0) & (moved < w)
        side = (moved < line[:, None]) if sign < 0 else (moved >= line[:, None])
        keep = inside & side
        edge = keep & (np.abs(moved - line[:, None]) < rim)
        rows, cols = np.nonzero(keep)
        out[rows, cols] = a[rows, cols - sign * shift]
        out[edge] = (240, 238, 232)
    return out


def stretch(a, b, t):
    k = ease(t)
    h, w = a.shape[:2]
    img, grow = (a, 1 + 3 * min(k * 2, 1)) if k < 0.5 else (b, 1 + 3 * min((1 - k) * 2, 1))
    m = np.float32([[grow, 0, w / 2 * (1 - grow)], [0, 1, 0]])
    return cv2.warpAffine(img, m, (w, h), borderMode=cv2.BORDER_REFLECT)


def jolt(a, b, t):
    power = math.sin(math.pi * t)
    img = a if t < 0.5 else b
    if power < 0.02:
        return img
    return affine(img, 1 + 0.18 * power, 3 * math.sin(t * 41) * power, 0.03 * math.sin(t * 53) * power, 0.04 * math.sin(t * 67) * power)


def film_burn(a, b, t):
    out = mix(a, b, ease(t))
    power = math.sin(math.pi * t)
    if power < 1e-3:
        return out
    h, w = a.shape[:2]
    y, x = np.ogrid[0:h // 4, 0:w // 4]
    glow = np.zeros((h // 4, w // 4), np.float32)
    for cx, cy, r in ((0.15 + 0.5 * t, 0.35, 0.45), (0.9 - 0.3 * t, 0.7, 0.35), (0.5, 0.1 + 0.6 * t, 0.3)):
        glow += np.exp(-(((x - cx * w / 4) ** 2 + (y - cy * h / 4) ** 2) / (r * w / 4) ** 2))
    glow = cv2.resize(np.clip(glow * power * 1.1, 0, 1), (w, h))[..., None]
    light = out + glow * np.array((255, 150, 50), np.float32) + glow ** 3 * 120
    return np.clip(light, 0, 255).astype(np.uint8)


def stripes(a, b, t):
    h, w = a.shape[:2]
    out = a.copy()
    bars = 12
    for k in range(bars):
        x0, x1 = k * w // bars, (k + 1) * w // bars
        local = min(max(t * 1.6 - k / bars * 0.6, 0.0), 1.0)
        drop = int(round(h * ease(local)))
        if drop:
            out[:drop, x0:x1] = b[h - drop:, x0:x1]
    return out


for key, name, group, use, fn, dur in (
        ('fade_black', '閃黑', '基礎', '換章節、時間過去', lambda a, b, t, c: through(a, b, t, (0, 0, 0)), 0.6),
        ('fade_white', '白場', '基礎', '回憶、夢', lambda a, b, t, c: through(a, b, t, (255, 255, 255)), 0.6),
        ('soft_blur', '模糊', '基礎', '柔和換場', lambda a, b, t, c: blur(a, b, t), 0.6),
        ('zoom_in', '推近', '運鏡', '深入下一層', lambda a, b, t, c: zoom_in(a, b, t), 0.5),
        ('zoom_back', '拉遠', '運鏡', '退回全局', lambda a, b, t, c: zoom_out(a, b, t), 0.5),
        ('spin', '旋轉', '運鏡', '熱鬧換場', lambda a, b, t, c: spin(a, b, t), 0.6),
        ('jolt', '抖動切', '運鏡', '衝擊、重拍', lambda a, b, t, c: jolt(a, b, t), 0.4),
        ('slide_left', '左推', '滑動', '下一項', lambda a, b, t, c: slide(a, b, t, -1, 0), 0.5),
        ('slide_right', '右推', '滑動', '回上一項', lambda a, b, t, c: slide(a, b, t, 1, 0), 0.5),
        ('slide_up', '上推', '滑動', '榜單往下看', lambda a, b, t, c: slide(a, b, t, 0, -1), 0.5),
        ('slide_down', '下推', '滑動', '掉下新話題', lambda a, b, t, c: slide(a, b, t, 0, 1), 0.5),
        ('stripes', '直條落下', '分割', '清單翻新', lambda a, b, t, c: stripes(a, b, t), 0.7),
        ('tear', '撕紙', '分割', '推翻、揭穿', lambda a, b, t, c: tear(a, b, t), 0.6),
        ('heart_cut', '心形', '蒙版', '喜歡、推薦', lambda a, b, t, c: shape_reveal(a, b, t, heart_points), 0.7),
        ('star_cut', '星形', '蒙版', '亮點登場', lambda a, b, t, c: shape_reveal(a, b, t, star_points), 0.7),
        ('diamond_cut', '菱形', '蒙版', '俐落換場', lambda a, b, t, c: shape_reveal(a, b, t, diamond_points), 0.6),
        ('swirl', '漩渦', '扭曲', '捲進下一段', lambda a, b, t, c: distort(a, b, t, swirl), 0.8),
        ('water', '水波', '扭曲', '回想、恍神', lambda a, b, t, c: distort(a, b, t, wave), 0.8),
        ('stretch', '拉伸', '扭曲', '快速換場', lambda a, b, t, c: stretch(a, b, t), 0.4),
        ('cube', '立方體', '立體', '換大項', lambda a, b, t, c: cube(a, b, t), 0.7),
        ('page_turn', '翻頁', '立體', '下一章', lambda a, b, t, c: page_turn(a, b, t), 0.8),
        ('film_burn', '膠片燃燒', '光效', '回憶、電影感', lambda a, b, t, c: film_burn(a, b, t), 0.9)):
    registry.add('transition', key, name, 'trans', group, fn, use=use, dur=dur)
