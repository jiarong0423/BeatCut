"""氛圍（下雪下雨花瓣…）、畫風（素描漫畫…）、人物背景。氛圍粒子的位置由固定亂數＋經過秒數決定，重做一樣。"""
import math

import cv2
import numpy as np

import registry

add = registry.add


def heart(img, x, y, r, colour):
    t = np.linspace(0, 2 * math.pi, 40)
    pts = np.stack([x + r * np.sin(t) ** 3, y - r * (13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t)) / 16], 1)
    cv2.fillPoly(img, [pts.astype(np.int32)], colour, cv2.LINE_AA)


def star(img, x, y, r, colour, turn=0.0, points=5, inner=0.45):
    pts = []
    for k in range(points * 2):
        a = turn + math.pi * k / points - math.pi / 2
        rr = r if k % 2 == 0 else r * inner
        pts.append([x + rr * math.cos(a), y + rr * math.sin(a)])
    cv2.fillPoly(img, [np.array(pts, np.int32)], colour, cv2.LINE_AA)


def falling(frame, c, count, speed, sway, draw, salt, up=False):
    """從上往下（或下往上）飄的粒子。draw(img, x, y, 尺寸係數, 相位, rng 值)。"""
    h, w = frame.shape[:2]
    rng = c.rng(salt)
    xs, ys, sizes, phases, picks = (rng.random(count) for _ in range(5))
    out = frame.copy()
    for k in range(count):
        depth = 0.45 + sizes[k] * 0.55
        travel = ys[k] + c.sec * speed * depth
        y = (travel % 1.15) - 0.075
        if up:
            y = 1 - y
        x = (xs[k] + sway * math.sin(c.sec * 1.7 + phases[k] * 6.28)) % 1
        draw(out, x * w, y * h, depth * w / 1920, c.sec * 2 + phases[k] * 6.28, picks[k])
    return out


PINK, GOLD, RED = (255, 168, 196), (255, 214, 102), (238, 70, 96)
BRIGHT = ((255, 92, 92), (255, 202, 74), (84, 200, 138), (92, 164, 255), (190, 120, 255), (255, 140, 200))


def petal(img, x, y, s, a, pick):
    cv2.ellipse(img, (int(x), int(y)), (max(int(17 * s), 1), max(int(9 * s * (0.35 + abs(math.sin(a)))), 1)), a * 40, 0, 360,
                (255, 176 + int(pick * 40), 204), -1, cv2.LINE_AA)


def confetti_bit(img, x, y, s, a, pick):
    box = cv2.boxPoints(((x, y), (22 * s, max(11 * s * abs(math.sin(a * 2)), 2)), a * 70))
    cv2.fillPoly(img, [box.astype(np.int32)], BRIGHT[int(pick * len(BRIGHT))], cv2.LINE_AA)


def bubble(img, x, y, s, a, pick):
    r = max(int((14 + 40 * pick) * s), 3)
    cv2.circle(img, (int(x), int(y)), r, (205, 232, 255), max(int(2.5 * s), 1), cv2.LINE_AA)
    cv2.circle(img, (int(x - r * 0.35), int(y - r * 0.35)), max(r // 6, 1), (255, 255, 255), -1, cv2.LINE_AA)


def snow(f, c):
    return falling(f, c, 170, 0.14, 0.02, lambda im, x, y, s, a, p: cv2.circle(im, (int(x), int(y)), max(int((3 + 6 * p) * s), 1), (245, 248, 255), -1, cv2.LINE_AA), 1)


def rain(f, c):
    drops = falling(f, c, 260, 1.5, 0.0, lambda im, x, y, s, a, p: cv2.line(im, (int(x), int(y)), (int(x - 10 * s), int(y + 62 * s)), (190, 214, 240), max(int(2 * s), 1), cv2.LINE_AA), 2)
    return cv2.addWeighted(f, 0.3, drops, 0.7, 0)


def stars(f, c):
    h, w = f.shape[:2]
    rng = c.rng(3)
    out = f.copy()
    for x, y, size, phase in rng.random((60, 4)):
        glow = max(math.sin(c.sec * 5 + phase * 6.28), 0) ** 2
        if glow > 0.05:
            star(out, x * w, y * h, (6 + 20 * size) * glow * w / 1920, (255, 244, 190), points=4, inner=0.22)
    return out


def fireworks(f, c):
    h, w = f.shape[:2]
    layer = np.zeros_like(f)
    rng = c.rng(4)
    for k, (x, y, delay, pick) in enumerate(rng.random((9, 4))):
        age = (c.sec - delay * 0.4 - k * 0.28) % 2.6
        if age > 1.1:
            continue
        colour = BRIGHT[int(pick * len(BRIGHT))]
        centre = (w * (0.1 + 0.8 * x), h * (0.1 + 0.45 * y))
        reach = w * 0.11 * (1 - math.exp(-age * 4))
        fade = 1 - age / 1.1
        for a in np.linspace(0, 2 * math.pi, 34, endpoint=False):
            end = (centre[0] + reach * math.cos(a), centre[1] + reach * math.sin(a) + age * age * h * 0.06)
            start = (centre[0] + (end[0] - centre[0]) * 0.75, centre[1] + (end[1] - centre[1]) * 0.75)
            cv2.line(layer, (int(start[0]), int(start[1])), (int(end[0]), int(end[1])), tuple(int(v * fade) for v in colour), max(int(w / 480), 1), cv2.LINE_AA)
    glow = cv2.GaussianBlur(layer, (0, 0), max(w / 240, 1))
    return cv2.add(cv2.add(f, layer), glow)


def bokeh(f, c):
    h, w = f.shape[:2]
    small = np.zeros((h // 4, w // 4, 3), np.uint8)
    rng = c.rng(5)
    for x, y, size, phase, pick in rng.random((26, 5)):
        colour = ((255, 196, 110), (255, 150, 180), (150, 190, 255))[int(pick * 3)]
        pulse = 0.5 + 0.5 * math.sin(c.sec * 1.6 + phase * 6.28)
        cv2.circle(small, (int((x + 0.02 * math.sin(c.sec * 0.5 + phase * 6)) * w / 4), int(y * h / 4)), int((8 + 26 * size) * w / 1920),
                   tuple(int(v * (0.25 + 0.4 * pulse)) for v in colour), -1, cv2.LINE_AA)
    return cv2.add(f, cv2.resize(cv2.GaussianBlur(small, (0, 0), 1.6), (w, h)))


for key, name, use, fn in (
        ('snow', '下雪', '冬天、安靜、浪漫', snow),
        ('rain', '下雨', '低落、轉折', rain),
        ('petals', '花瓣', '春天、美好', lambda f, c: falling(f, c, 70, 0.16, 0.05, petal, 6)),
        ('hearts', '愛心', '喜歡、感謝訂閱', lambda f, c: falling(f, c, 42, 0.2, 0.03, lambda im, x, y, s, a, p: heart(im, x, y, (12 + 24 * p) * s, RED if p < 0.5 else PINK), 7, up=True)),
        ('sparkle', '星光', '亮點、驚喜', stars),
        ('fireworks', '煙花', '慶祝、第一名', fireworks),
        ('confetti', '彩帶', '慶祝、達成', lambda f, c: falling(f, c, 130, 0.33, 0.03, confetti_bit, 8)),
        ('bubbles', '泡泡', '可愛、輕鬆', lambda f, c: falling(f, c, 46, 0.14, 0.025, bubble, 9, up=True)),
        ('bokeh', '光斑', '溫柔、夜景感', bokeh)):
    add('overlay', key, name, 'fx', '氛圍', fn, use=use, dur=3.0)


def gray(frame):
    return cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)


def sketch(f, c):
    g = gray(f)
    k = max(f.shape[1] // 90, 3)
    soft = cv2.GaussianBlur(255 - g, (0, 0), k / 3)
    lines = cv2.divide(g, 255 - soft, scale=256)
    lines = (np.power(lines / 255, 2.2) * 255).astype(np.uint8)
    return cv2.cvtColor(lines, cv2.COLOR_GRAY2RGB)


def comic(f, c):
    h, w = f.shape[:2]
    small = cv2.bilateralFilter(cv2.resize(f, (w // 2, h // 2)), 7, 60, 7)
    flat = (cv2.resize(small, (w, h)) // 48) * 48 + 24
    edges = cv2.adaptiveThreshold(cv2.medianBlur(gray(f), 5), 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 9, 6)
    return cv2.bitwise_and(flat.astype(np.uint8), flat.astype(np.uint8), mask=edges)


def oil(f, c):
    h, w = f.shape[:2]
    small = cv2.resize(f, (w // 3, h // 3), interpolation=cv2.INTER_AREA)
    for _ in range(2):
        small = cv2.medianBlur(small, 7)
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    hsv[..., 1] = np.clip(hsv[..., 1] * 1.25, 0, 255)
    hsv[..., 2] = (hsv[..., 2] // 20) * 20 + 10
    return cv2.resize(cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB), (w, h), interpolation=cv2.INTER_CUBIC)


def thermal(f, c):
    return cv2.applyColorMap(gray(f), cv2.COLORMAP_INFERNO)[..., ::-1].copy()


def night(f, c):
    g = cv2.equalizeHist(gray(f)).astype(np.float32)
    g = np.clip(g + c.rng(c.i).normal(0, 12, g.shape), 0, 255)
    h, w = g.shape
    y, x = np.ogrid[0:h, 0:w]
    fall = np.clip(1.35 - np.hypot((x - w / 2) / (w / 2), (y - h / 2) / (h / 2)), 0, 1)
    g = g * fall
    return np.stack([g * 0.18, g, g * 0.28], -1).astype(np.uint8)


def emboss(f, c):
    g = cv2.filter2D(gray(f), -1, np.array([[-2, -1, 0], [-1, 1, 1], [0, 1, 2]], np.float32))
    return cv2.cvtColor(g, cv2.COLOR_GRAY2RGB)


def halftone(f, c):
    h, w = f.shape[:2]
    cell = max(w // 160, 4)
    small = cv2.resize(f, (w // cell, h // cell), interpolation=cv2.INTER_AREA)
    y, x = np.mgrid[0:h, 0:w]
    dist = np.hypot((x % cell) - cell / 2 + 0.5, (y % cell) - cell / 2 + 0.5)
    colour = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
    radius = cell * 0.68 * np.sqrt(1 - gray(colour) / 255 * 0.65)
    return np.where((dist <= radius)[..., None], colour, np.full_like(f, 244))


for key, name, use, fn in (
        ('sketch', '素描', '草稿、回想', sketch), ('comic', '漫畫', '誇張、有戲', comic), ('oil', '油畫', '藝術感', oil),
        ('thermal', '熱成像', '科技、偵測', thermal), ('night_vision', '夜視', '偷窺、調查', night),
        ('emboss', '浮雕', '冷硬、結構', emboss), ('halftone', '網點印刷', '雜誌、普普風', halftone)):
    add('overlay', key, name, 'fx', '畫風', fn, use=use, dur=2.0, hold=True)


def backdrop(colour):
    return lambda f, c: np.full_like(f, colour)


def gradient(f, c):
    h, w = f.shape[:2]
    mix = (np.linspace(0, 1, w)[None, :] + np.linspace(0, 1, h)[:, None]) / 2
    shift = 0.5 + 0.5 * math.sin(c.sec * 0.8)
    a, b = np.array((88, 66, 214), np.float32), np.array((236, 92, 140), np.float32)
    return (a + (b - a) * (mix * 0.7 + shift * 0.3)[..., None]).astype(np.uint8)


def rays(f, c):
    h, w = f.shape[:2]
    y, x = np.ogrid[0:h, 0:w]
    angle = np.arctan2(y - h * 0.55, x - w / 2) + c.sec * 0.35
    on = (np.sin(angle * 16) > 0)[..., None]
    return np.where(on, np.full_like(f, (255, 196, 40)), np.full_like(f, (250, 122, 34)))


def speed_lines(f, c):
    h, w = f.shape[:2]
    out = f.copy()
    rng = c.rng(c.i)
    for a in rng.random(90) * 2 * math.pi:
        inner = 0.30 + rng.random() * 0.2
        p = lambda r: (int(w / 2 + math.cos(a) * w * r), int(h / 2 + math.sin(a) * w * r))
        cv2.line(out, p(inner), p(0.8), (255, 255, 255), int(rng.integers(1, max(w // 320, 2))), cv2.LINE_AA)
    return out


for key, name, use, fn in (
        ('bg_blur', '背景虛化', '讓人凸出來', lambda f, c: cv2.GaussianBlur(f, (0, 0), f.shape[1] / 90)),
        ('bg_mono', '背景黑白', '人彩色、背景黑白', lambda f, c: cv2.cvtColor(gray(f), cv2.COLOR_GRAY2RGB)),
        ('bg_black', '背景換黑', '聚焦在人', backdrop((8, 9, 12))),
        ('bg_white', '背景換白', '乾淨、形象照感', backdrop((246, 247, 250))),
        ('bg_gradient', '背景換漸層', '換氣氛', gradient),
        ('bg_rays', '背景放射光', '登場、誇張', rays),
        ('spotlight', '聚光燈', '只打亮人', lambda f, c: (f * 0.22).astype(np.uint8))):
    add('overlay', key, name, 'fx', '人物背景', fn, use=use + '（要有人或自己的影片）', dur=3.0, cover='person', hold=True)
add('overlay', 'speed_lines', '速度線', 'fx', '動感', speed_lines, use='衝刺、震撼', dur=1.0)
