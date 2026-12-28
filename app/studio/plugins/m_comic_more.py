"""Nine more comic looks. Each paints a background; `finish` puts the person back on top, untouched. Written from scratch."""
import math

import cv2
import numpy as np

import registry
from _comic import (INK, PAPER, above, beside, canvas, centre, dots, finish, flat, grid, held, ink_lines, lift, mix, outline,
                                   paste, pop_in, shape, spiky, unit, wedges, word_layer)


def heart_pts(x, y, r, tilt=0.0):
    t = np.linspace(0, 2 * math.pi, 48, endpoint=False)
    px, py = r * np.sin(t) ** 3, -r * (13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t)) / 16
    return np.stack([x + px * math.cos(tilt) - py * math.sin(tilt), y + px * math.sin(tilt) + py * math.cos(tilt)], 1)


def comic_word(frame, c):
    h, w = frame.shape[:2]
    s, sec = unit(frame), held(c.sec)
    text = (registry.value(registry.ENTRIES['comic_word'], c.item, 'text') or '砰！')[:8]
    cx, cy = centre(c, w, h)
    y, _ = grid(h, w)
    art = canvas(mix(flat(h, w, (0, 172, 232)), (10, 92, 190), dots(np.clip(y / h * 0.9, 0, 0.8), 32 * s)))
    wedges(art, (cx, cy), 18, 520 * s, (255, 236, 90), np.random.default_rng(5), 170 * s, max(round(6 * s), 2))
    grow, rng = pop_in(sec), np.random.default_rng(12)
    wx, wy = beside(cx, w, min(w * 1.24, 1280 * s)), above(c, h, 330 * s, cy - 430 * s)
    if grow > 0.05:
        jag = np.array(spiky(0, 0, 1, rng, 13, 0.72))
        for scale, colour in ((1.0, (240, 44, 66)), (0.84, (255, 214, 0))):
            shape(art, jag * (min(w * 0.62, 640 * s) * grow * scale, 330 * s * grow * scale) + (wx, wy), colour, max(round(9 * s), 3))
        layer = word_layer(text, max(int(250 * s), 12), (240, 44, 66))
        fit = min(1.0, w * 0.8 / layer.shape[1])
        art = paste(art.astype(np.float32), layer, wx, wy, fit * grow * (1 + 0.025 * math.sin(sec * 9)), 7)
    return finish(frame, art, c)


def comic_manga(frame, c):
    h, w = frame.shape[:2]
    s = unit(frame)
    small = cv2.resize(frame, (w // 3, h // 3), interpolation=cv2.INTER_AREA)
    grey = lift(small)[cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)]
    calm = cv2.GaussianBlur(grey, (0, 0), 7 * s).astype(np.float32) / 255
    art = mix(flat(h, w, (250, 249, 245)), INK, dots(np.select([calm < 0.22, calm < 0.42, calm < 0.6], [0.85, 0.42, 0.16], 0.0), 15 * s))
    art = canvas(mix(art, INK, ink_lines(grey, s)))
    wedges(art, centre(c, w, h), 26, 640 * s, INK, np.random.default_rng(9), 120 * s)
    return finish(frame, art, c)


def comic_print(frame, c):
    """Three ink plates that do not line up."""
    h, w = frame.shape[:2]
    s = unit(frame)
    small = cv2.resize(frame, (w // 3, h // 3), interpolation=cv2.INTER_AREA)
    bright = lift(small)[cv2.GaussianBlur(frame, (0, 0), 3 * s)].astype(np.float32) / 255
    mean = bright.mean(2, keepdims=True)
    bright = np.clip(mean + (bright - mean) * 1.9, 0, 1)
    art, slip = np.ones((h, w, 3), np.float32), 15 * s * (1 + 0.15 * math.sin(held(c.sec) * 5))
    for k, (dx, dy, turn) in enumerate(((-slip, 0, 0.26), (slip, slip * 0.4, 1.3), (0, -slip, 0.0))):
        plate = cv2.warpAffine(1 - bright[..., k], np.float32([[1, 0, dx], [0, 1, dy]]), (w, h), borderMode=cv2.BORDER_REPLICATE)
        art[..., k] *= 1 - 0.95 * dots(plate, 19 * s, turn)
    art = mix(art * np.float32(PAPER), INK, ink_lines(lift(small)[cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)], s))
    return finish(frame, art, c)


def comic_gloom(frame, c):
    h, w = frame.shape[:2]
    s, sec = unit(frame), held(c.sec)
    y, _ = grid(h, w)
    fall = min(sec / 0.5, 1)
    art = canvas(mix(flat(h, w, (150, 142, 196)), (74, 62, 128), dots(np.clip(0.95 - y / h * 1.1, 0, 0.9), 30 * s)))
    rng, step = np.random.default_rng(21), 62 * s
    for k in range(int(w / step) + 2):
        x, long, half = (k + 0.3 * rng.random()) * step, h * (0.22 + 0.42 * rng.random()) * fall, step * (0.18 + 0.22 * rng.random())
        long *= 1 + 0.05 * math.sin(sec * 3 + k)
        shape(art, [(x - half, -20 * s), (x + half, -20 * s), (x + half * 0.2, long), (x - half * 0.2, long)], (34, 26, 66), 1)
    for k in range(3):                                              # small floating spirals
        ox, oy = w * (0.14, 0.86, 0.2)[k], h * (0.5, 0.42, 0.74)[k]
        t = np.linspace(0.6, 15, 90)
        pts = np.stack([ox + 5.2 * s * t * np.cos(t + sec * 2), oy + 5.2 * s * t * np.sin(t + sec * 2)], 1).round().astype(np.int32)
        cv2.polylines(art, [pts], False, INK, max(round(20 * s), 4), cv2.LINE_AA)
        cv2.polylines(art, [pts], False, PAPER, max(round(9 * s), 2), cv2.LINE_AA)
    return finish(frame, art, c)


def comic_love(frame, c):
    h, w = frame.shape[:2]
    s, sec = unit(frame), held(c.sec)
    cx, cy = centre(c, w, h)
    y, x = grid(h, w)
    far = np.hypot(x - cx, y - cy) / max(h, w)
    art = canvas(mix(flat(h, w, (255, 196, 216)), (255, 112, 160), dots(np.clip(far * 1.5 - 0.2, 0, 0.8), 34 * s)))
    shape(art, heart_pts(cx, cy - 20 * s, 560 * s * pop_in(sec) * (1 + 0.03 * math.sin(sec * 7)) + 1), (255, 240, 244), max(round(10 * s), 3))
    rng = np.random.default_rng(33)
    for a, b, size, phase, pick in rng.random((17, 5)):
        py = (1.15 - (b + sec * 0.22 * (0.6 + size)) % 1.3) * h
        px = (a + 0.03 * math.sin(sec * 1.8 + phase * 6.28)) * w
        r, tilt = (44 + 62 * size) * s, 0.35 * math.sin(sec * 1.5 + phase * 6.28)
        shape(art, heart_pts(px, py, r, tilt), ((238, 44, 84), (255, 92, 140), (255, 255, 255))[int(pick * 3)], max(round(8 * s), 3))
        cv2.ellipse(art, (int(px - r * 0.42), int(py - r * 0.42)), (max(int(r * 0.16), 1), max(int(r * 0.1), 1)), -40, 0, 360, PAPER, -1, cv2.LINE_AA)
    return finish(frame, art, c)


def bolt_pts(x0, y0, x1, y1, wide, rng, steps=6):
    """A zigzag that is fat at the top and ends in a point."""
    along = np.linspace(0, 1, steps + 1)
    left, right = [], []
    for k, t in enumerate(along):
        jump = 0 if k in (0, steps) else (1 if k % 2 else -1) * wide * (0.9 + 0.6 * rng.random())
        x, y, half = x0 + (x1 - x0) * t + jump, y0 + (y1 - y0) * t, wide * (1 - t) ** 0.7 / 2
        left.append((x - half, y))
        right.append((x + half, y - (wide * 0.35 if 0 < k < steps else 0)))
    return left + right[::-1]


def comic_bolt(frame, c):
    h, w = frame.shape[:2]
    s, sec = unit(frame), held(c.sec)
    cx, cy = centre(c, w, h)
    y, x = grid(h, w)
    far = np.hypot(x - cx, y - cy) / max(h, w)
    art = canvas(mix(flat(h, w, (106, 62, 214)), (38, 20, 104), dots(np.clip(far * 1.7 - 0.1, 0, 0.85), 32 * s)))
    shift = int(sec / 0.5)                                          # new bolts twice a second: no strobing
    for k, (top, foot) in enumerate(((0.12, 0.05), (0.42, 0.2), (0.74, 0.84), (0.95, 0.93))):
        rng = np.random.default_rng(700 + k + 10 * ((shift + k) // 2))
        grow = pop_in(sec - k * 0.1)
        if grow <= 0.05:
            continue
        end = h * (0.42 + 0.4 * rng.random()) * min(grow, 1)
        pts = bolt_pts(w * (top + 0.06 * rng.random()), -40 * s, w * foot, end, 105 * s, rng)
        shape(art, pts, (255, 222, 20), max(round(11 * s), 3))
    return finish(frame, art, c)


def comic_echo(frame, c):
    """Colour rings that keep the shape of the person and travel outward."""
    h, w = frame.shape[:2]
    s = unit(frame)
    if c.mask is None:
        cx, cy = centre(c, w, h)
        y, x = grid(h, w)
        away = np.maximum(np.hypot(x - cx, y - cy) - 260 * s, 0)
    else:
        away = cv2.GaussianBlur(outline(c.mask, s)[1], (0, 0), 5 * s)
    wide = 96 * s
    phase = away / wide - held(c.sec) * 1.3
    ring = np.floor(phase)
    colours = np.array([(255, 72, 88), (255, 206, 20), (0, 178, 255), (255, 120, 200), (60, 214, 130)], np.float32)
    art = colours[(ring % len(colours)).astype(int)]
    inside = phase - ring
    art = mix(art, INK, np.clip(8 * s - np.minimum(inside, 1 - inside) * wide + 0.5, 0, 1))
    art = mix(art, PAPER, dots(np.clip(inside - 0.35, 0, 0.5), 17 * s) * 0.55 * (np.minimum(inside, 1 - inside) * wide > 9 * s))
    return finish(frame, art, c)


def comic_aura(frame, c):
    """Flame that hugs the outline: tongues point up and flicker on twos."""
    h, w = frame.shape[:2]
    s, sec = unit(frame), held(c.sec)
    cx, cy = centre(c, w, h)
    y, x = grid(h, w)
    art = canvas(mix(flat(h, w, (36, 52, 140)), (16, 18, 62), dots(np.clip(0.9 - y / h, 0.1, 0.85), 32 * s)))
    wedges(art, (cx, cy), 20, 760 * s, (86, 130, 255), np.random.default_rng(int(sec * 4)), 90 * s)
    art = art.astype(np.float32)
    if c.mask is None:
        away = np.maximum(np.hypot(x - cx, (y - cy) * 0.8) - 280 * s, 0)
    else:
        away = cv2.GaussianBlur(outline(c.mask, s)[1], (0, 0), 6 * s)
    turn = np.arctan2(x - cx, -(y - cy - 260 * s))                  # 0 = straight up
    saw = lambda n, p: 2 * np.abs(((turn * n / (2 * math.pi) + p) % 1) - 0.5)
    tongue = (0.55 * saw(17, sec * 0.9) + 0.45 * saw(29, -sec * 1.3)) ** 1.3
    reach = (60 + 250 * tongue * (0.45 + 0.55 * np.clip(np.cos(turn), 0, 1))) * s * max(pop_in(sec, 0.35), 0.01)
    for scale, colour in ((1.0, (255, 112, 20)), (0.68, (255, 208, 20)), (0.38, (255, 250, 214))):
        art = mix(art, INK, np.clip(reach * scale + 10 * s * (scale == 1.0) - away + 0.5, 0, 1))
        art = mix(art, colour, np.clip(reach * scale - away + 0.5, 0, 1))
    return finish(frame, art, c)


TINTS = (((70, 16, 40), (255, 150, 150)), ((10, 40, 90), (120, 226, 255)), ((70, 44, 0), (255, 226, 90)), ((26, 14, 74), (210, 170, 255)),
         ((0, 56, 44), (150, 246, 190)))


def comic_panels(frame, c):
    """A comic page behind the person: slanted panels, each a tinted close-up of the same moment."""
    h, w = frame.shape[:2]
    s, sec = unit(frame), held(c.sec)
    cx, cy = centre(c, w, h)
    grey = lift(cv2.resize(frame, (w // 3, h // 3)))[cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)]
    art = flat(h, w, PAPER)
    gap, line = 15 * s, max(round(9 * s), 3)
    rows = ((0.0, 0.0, 0.30, 0.24, 0.56), (0.30, 0.24, 0.62, 0.68, 0.46), (0.62, 0.68, 1.0, 1.0, 0.54))   # left top, right top, left foot, right foot, split
    n = 0
    for lt, rt, lf, rf, split in rows:
        at = lambda x, top: (lt + (rt - lt) * x if top else lf + (rf - lf) * x) * h
        for x0, x1 in ((0.0, split), (split, 1.0)):
            lean = 0.05
            a, b = (x0 + lean if x0 else 0.0), (x1 + lean if x1 < 1 else 1.0)
            e, f = (x0 - lean if x0 else 0.0), (x1 - lean if x1 < 1 else 1.0)
            quad = np.float32([(a * w + gap, at(a, True) + gap), (b * w - gap, at(b, True) + gap),
                               (f * w - gap, at(f, False) - gap), (e * w + gap, at(e, False) - gap)])
            slide = (1 - min(max((sec - n * 0.08) / 0.25, 0), 1)) ** 2 * w * (-1 if x0 == 0 else 1)
            quad[:, 0] += slide
            zoom = (2.1, 1.5, 2.6, 1.8, 1.4, 2.3)[n]
            mid = quad.mean(0)
            look = (cx, cy + (0, 120, -40, 60, 0, 30)[n] * s)
            move = np.float32([[zoom, 0, mid[0] - look[0] * zoom], [0, zoom, mid[1] - look[1] * zoom]])
            view = cv2.warpAffine(grey, move, (w, h), borderMode=cv2.BORDER_REFLECT)
            dark, light = TINTS[n % len(TINTS)]
            tone = view.astype(np.float32) / 255
            ink = np.maximum(dots(np.clip(0.95 - tone * 1.25, 0, 0.9), 15 * s), (tone < 0.16).astype(np.float32))
            hole = np.zeros((h, w), np.uint8)
            cv2.fillPoly(hole, [quad.round().astype(np.int32)], 255, cv2.LINE_AA)
            alpha = hole.astype(np.float32)[..., None] / 255
            art = art * (1 - alpha) + mix(flat(h, w, light), dark, ink) * alpha
            art = np.ascontiguousarray(art)
            cv2.polylines(art, [quad.round().astype(np.int32)], True, INK, line, cv2.LINE_AA)
            n += 1
    return finish(frame, art, c)


for key, name, fn, use, fields in (
        ('comic_word', '漫畫大字', comic_word, '驚嘆、重點', [registry.field('text', '文字', 'text', '砰！')]),
        ('comic_manga', '黑白漫畫', comic_manga, '回憶、嚴肅', []), ('comic_print', '錯版印刷', comic_print, '復古、潮', []),
        ('comic_gloom', '崩潰黑線', comic_gloom, '傻眼、低落', []), ('comic_love', '漫畫愛心', comic_love, '喜歡、感謝', []),
        ('comic_bolt', '漫畫閃電', comic_bolt, '震驚、反轉', []), ('comic_echo', '彩色疊影', comic_echo, '登場、帥氣', []),
        ('comic_aura', '漫畫爆氣', comic_aura, '認真、變強', []), ('comic_panels', '漫畫分鏡', comic_panels, '開場、章節', [])):
    registry.add('overlay', key, name, 'fx', '漫畫', fn, use=use, dur=3.0, cover='matte', hold=True, fields=fields)
    registry.ENTRIES[key]['scene'] = True          # 整個場景重畫：要在裁好的畫面上做，直式才不會被切掉
