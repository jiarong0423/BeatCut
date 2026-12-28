"""Comic scenes made only of formulas: noise, distance, angles and grids. No picture files, so every size stays sharp and every colour can be swapped.
Each one is a pure function of the time, so frames can be drawn in any order. The person is put back on top by _comic.finish."""
import math

import cv2
import numpy as np

import registry
from _comic import INK, PAPER, above, beside, canvas, centre, dots, finish, flat, grid, held, mix, outline, paste, pop_in, shape, spiky, unit, wedges, word_layer

PALETTE = {                                                       # name: dark, main, light, accent
    'red': ('紅黃', (120, 10, 34), (232, 38, 56), (255, 214, 0), (255, 252, 240)),
    'blue': ('藍白', (14, 34, 110), (0, 132, 226), (150, 226, 255), (255, 252, 240)),
    'purple': ('紫粉', (44, 14, 84), (126, 52, 206), (255, 150, 214), (255, 252, 240)),
    'green': ('綠黃', (6, 66, 60), (20, 166, 104), (214, 244, 96), (255, 252, 240)),
    'orange': ('橘黃', (130, 30, 10), (255, 110, 20), (255, 214, 60), (255, 252, 240)),
    'mono': ('黑白', (18, 14, 24), (112, 106, 124), (232, 228, 236), (255, 252, 240)),
}


def tint(c):
    return PALETTE[registry.value(registry.ENTRIES[c.item['name']], c.item, 'colour')][1:]


def words(c, default):
    return (registry.value(registry.ENTRIES[c.item['name']], c.item, 'text') or default)[:10]


def scene(frame, c):
    """What every drawing needs: height, width, scale, stepped time, the centre of attention, pixel grids."""
    h, w = frame.shape[:2]
    y, x = grid(h, w)
    return (h, w, unit(frame), held(c.sec), *centre(c, w, h), y, x)


_lattice = {}


def noise(h, w, cell, seed, dx=0.0, dy=0.0, layers=3):
    """Smooth 0..1 noise that can scroll for ever (the lattice wraps). Worked at a quarter of the size."""
    if seed not in _lattice:
        _lattice[seed] = np.random.default_rng(seed).random((64, 64)).astype(np.float32)
    y, x = np.mgrid[0:h // 4 + 1, 0:w // 4 + 1].astype(np.float32) * 4
    out, weight = np.zeros(y.shape, np.float32), 0.0
    for k in range(layers):
        size, part = cell / 2 ** k, 0.5 ** k
        u, v = np.mod((x + dx) / size + 7.3 * k, 64), np.mod((y + dy) / size + 3.1 * k, 64)
        out += part * cv2.remap(_lattice[seed], u, v, cv2.INTER_CUBIC, borderMode=cv2.BORDER_WRAP)
        weight += part
    return cv2.resize(out / weight, (w, h), interpolation=cv2.INTER_CUBIC)


def bands(art, value, steps, line):
    """Flat colours with an ink line between them, like a cel: steps = [(threshold, colour), ...] from low to high."""
    small = cv2.resize(value, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    slope = np.hypot(cv2.Sobel(small, cv2.CV_32F, 1, 0), cv2.Sobel(small, cv2.CV_32F, 0, 1)) / 32
    slope = np.maximum(cv2.resize(cv2.GaussianBlur(slope, (0, 0), 1.5), value.shape[::-1]), 1e-5)
    for level, colour in steps:
        away = (value - level) / slope                             # pixels from the contour
        art = mix(art, INK, np.clip(away + line + 0.5, 0, 1))
        art = mix(art, colour, np.clip(away + 0.5, 0, 1))
    return art


def stamp(art, layer, x, y, scale, degrees=0.0):
    """Like paste, but only touches the part of the picture that is covered. Changes art (uint8) in place."""
    h, w = art.shape[:2]
    lh, lw = layer.shape[:2]
    half = int(math.hypot(lw, lh) * scale / 2) + 3
    x0, y0, x1, y1 = max(int(x) - half, 0), max(int(y) - half, 0), min(int(x) + half, w), min(int(y) + half, h)
    if x1 <= x0 or y1 <= y0 or scale <= 0.01:
        return
    turn = cv2.getRotationMatrix2D((lw / 2, lh / 2), degrees, scale)
    turn[:, 2] += (x - lw / 2 - x0, y - lh / 2 - y0)
    flags = cv2.INTER_AREA if scale < 0.5 else cv2.INTER_LINEAR
    put = cv2.warpAffine(layer.astype(np.float32), turn, (x1 - x0, y1 - y0), flags=flags)
    a = put[..., 3:] / 255
    art[y0:y1, x0:x1] = np.clip(art[y0:y1, x0:x1] * (1 - a) + put[..., :3] * a, 0, 255).astype(np.uint8)


def title(art, c, text, colour, size, cx, cy, h, w, s, sec, tilt=0.0):
    """One big word over the person's head."""
    layer = word_layer(text, max(int(size * s), 12), colour)
    fit = min(1.0, w * 0.88 / layer.shape[1])
    return paste(art.astype(np.float32), layer, beside(cx, w, layer.shape[1] * fit), above(c, h, size * 1.1 * s * fit, cy - 400 * s), fit * max(pop_in(sec - 0.08), 0.02), tilt)


def line_width(s, size):
    return max(round(size * s), 2)


# ---------------------------------------------------------------- patterns
def ink_splash(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    cy = cy + 160 * s
    art = mix(flat(h, w, paper), light, dots(np.clip(np.abs(y / h - 0.5) * 1.1 - 0.16, 0, 0.5), 22 * s))
    rng, grow = np.random.default_rng(101), max(pop_in(sec, 0.35), 0.02)
    turn = np.linspace(0, 2 * math.pi, 721)[:-1]
    for ink, reach, seed in ((main, 1.16, 1), (dark, 0.9, 2)):
        r = np.ones(720) + 0.05 * np.sin(turn * 5 + seed)
        for at, long, thin in zip(rng.random(26) * 2 * math.pi, rng.random(26) ** 1.6, rng.random(26)):      # thrown fingers of ink
            r += (0.12 + 0.75 * long) * np.exp(-(np.angle(np.exp(1j * (turn - at))) / (0.035 + 0.05 * thin)) ** 2)
        r *= 520 * s * reach * grow
        cv2_art = canvas(art)
        cv2.fillPoly(cv2_art, [np.round(np.stack([cx + r * np.cos(turn), cy + 1.25 * r * np.sin(turn)], 1)).astype(np.int32)], ink, cv2.LINE_AA)
        for a, far, size in rng.random((46, 3)):                    # loose drops, smaller when further out
            d = (620 + 760 * far) * s * reach * grow
            cv2.circle(cv2_art, (int(cx + d * math.cos(a * 6.283)), int(cy + 1.25 * d * math.sin(a * 6.283))), max(int((44 * size ** 2 + 6) * (1.15 - 0.6 * far) * s), 1), ink, -1, cv2.LINE_AA)
        art = cv2_art.astype(np.float32)
    return finish(frame, art, c)


def spiral(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    r = np.hypot(x - cx, (y - cy) * 0.9) + 1
    phase = 3 * np.arctan2(y - cy, x - cx) + 7.5 * np.log(r / (60 * s)) - sec * 6
    wave = np.sin(phase) + 0.12 * np.sin(phase * 2 + 1)
    edge = np.clip(wave * r / 9 + 0.5, 0, 1)
    art = mix(flat(h, w, paper), dark, edge)
    art = mix(art, main, dots(np.clip(r / (1500 * s) - 0.12, 0, 0.6), 24 * s) * edge)
    return finish(frame, mix(art, light, dots(np.clip(r / (1700 * s) - 0.2, 0, 0.5), 24 * s) * (1 - edge)), c)


def seigaiha(frame, c):
    """Traditional Japanese wave pattern: rows of nested circles, each row covering the one behind."""
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    art, r = canvas(flat(h, w, main)), 132 * s
    for row in range(int(h / (r * 0.5)) + 4):
        push = (row % 2) * r + math.sin(sec * 2.2 + row * 0.55) * 22 * s
        lift = math.sin(sec * 2.6 + row * 0.9) * 10 * s
        for col in range(-1, int(w / (2 * r)) + 2):
            at = (int(col * 2 * r + push), int(row * r * 0.5 + lift))
            for k, ink in ((1.0, INK), (0.94, paper), (0.77, main), (0.6, paper), (0.42, dark), (0.24, light)):
                cv2.circle(art, at, max(int(r * k), 1), ink, -1, cv2.LINE_AA)
    return finish(frame, art, c)


def retro_rays(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    r, a = np.hypot(x - cx, y - cy), np.arctan2(y - cy, x - cx) + sec * 0.35
    side = np.sin(a * 12)
    art = mix(flat(h, w, light), main, np.clip(side * r / 12 + 0.5, 0, 1))
    art = mix(art, INK, np.clip(5 * s - np.abs(side) * r / 12 + 0.5, 0, 1))
    art = canvas(mix(art, dark, dots(np.clip(r / (1500 * s) - 0.3, 0, 0.62), 26 * s)))
    pulse = 1 + 0.04 * math.sin(sec * 7)
    for size, ink in ((610, main), (540, paper)):
        shape(art, np.array(spiky(0, 0, 1, np.random.default_rng(5), 26, 0.88)) * size * s * pulse * max(pop_in(sec), 0.02) + (cx, cy + 60 * s), ink, line_width(s, 9))
    return finish(frame, art, c)


def pop_dots(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    r = np.hypot(x - cx, y - cy) / (1000 * s)
    ripple = 0.34 + 0.3 * np.sin(r * 11 - sec * 6) * np.clip(1.4 - r, 0.25, 1)
    art = mix(flat(h, w, light), main, dots(np.clip(ripple, 0, 0.9), 58 * s))
    return finish(frame, mix(art, INK, dots(np.clip(r * 0.7 - 0.42, 0, 0.45), 58 * s, math.pi / 4 + 0.26)), c)


def brush_band(frame, c):
    """Three dry-brush strokes sweep in behind the person."""
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    art = mix(flat(h, w, paper), light, dots(np.clip(y / h * 0.5 - 0.1, 0, 0.35), 20 * s))
    for k, (up, thick, ink) in enumerate(((-250, 190, main), (190, 250, dark), (640, 170, main))):
        path = cy + up * s + (x - w / 2) * -0.2 + 26 * s * np.sin(x / (240 * s) + k * 2)
        across = (y - path) / (thick * s)                          # -1..1 over the stroke
        hair = noise(h, w, 9 * s + 4, 11 + k, layers=1) * 0.35 + noise(h, w, 60 * s, 14 + k) * 0.3
        streak = cv2.resize(np.random.default_rng(21 + k).random((max(h // 6, 2), 1)).astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
        head = w * 1.25 * min(max((sec - k * 0.1) / 0.32, 0), 1) ** 0.7 - w * 0.1
        along = (x if k % 2 == 0 else w - x) + (hair - 0.3) * 260 * s
        dry = np.clip(along / w - 0.45, 0, 1) * 1.1
        inside = np.clip((1 - np.abs(across) - hair * 0.35) * 9, 0, 1) * np.clip((head - along) / (6 * s), 0, 1)
        art = mix(art, ink, inside * np.clip((streak * 0.7 + hair * 0.8 - dry) * 9 + 0.8, 0, 1))
    return finish(frame, art, c)


# ---------------------------------------------------------------- weather and matter
def toon_fire(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    turb = noise(h, w, 210 * s, 31, dy=sec * 900 * s) * 0.75 + noise(h, w, 90 * s, 32, dx=60 * s * math.sin(sec * 3), dy=sec * 1300 * s, layers=2) * 0.25
    heat = y / h * 0.95 - 0.3
    if c.mask is not None:                                          # the fire also climbs off the person
        heat = np.maximum(heat, 0.5 - outline(c.mask, s)[1] / (520 * s))
    value = heat + (turb - 0.5) * 1.5
    art = mix(flat(h, w, dark), INK, np.clip(0.75 - y / h, 0, 0.75))
    art = bands(art, value.astype(np.float32), [(0.18, main), (0.42, light), (0.66, paper)], 7 * s)
    return finish(frame, art, c)


def toon_smoke(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    art = canvas(mix(flat(h, w, main), dark, dots(np.clip(0.75 - y / h, 0, 0.6), 26 * s)))
    for depth, (base, fill, shade) in enumerate(((0.34, light, main), (0.5, paper, light), (0.68, light, main), (0.86, paper, light))):
        rng, puffs = np.random.default_rng(41 + depth), []
        for k in range(15):
            a, b, size = rng.random(3)
            swell = 1 + 0.12 * math.sin(sec * 3 + k * 1.7)
            puffs.append((int(((k + a) / 14 * 1.2 - 0.1) * w), int((base + 0.09 * b) * h + (1 - min(sec / 0.4, 1)) ** 2 * h * 0.7 - 24 * s * math.sin(sec * 1.6 + k)), int((120 + 130 * size) * s * swell)))
        cv2.rectangle(art, (0, min(p[1] for p in puffs) + int(90 * s)), (w, h), fill, -1)
        for px, py, r in sorted(puffs, key=lambda p: p[1]):         # one puff in front of the other, each with its own ink line and shaded belly
            cv2.circle(art, (px, py), r + line_width(s, 9), INK, -1, cv2.LINE_AA)
            cv2.circle(art, (px, py), max(r, 1), shade, -1, cv2.LINE_AA)
            cv2.circle(art, (px - int(r * 0.1), py - int(r * 0.12)), max(int(r * 0.85), 1), fill, -1, cv2.LINE_AA)
    return finish(frame, art, c)


def toon_rain(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    art = mix(flat(h, w, main), dark, np.clip(1.05 - y / h * 1.2, 0, 1))
    art = canvas(mix(art, light, dots(np.clip(y / h * 0.8 - 0.3, 0, 0.4), 20 * s)))
    rng = np.random.default_rng(51)
    for k, (a, b, long, thick, speed) in enumerate(rng.random((120, 5))):
        size = (130 + 300 * long) * s
        run = (b + sec * (1.8 + 1.4 * speed)) % 1 * (h + 2 * size) - size
        px, wide = (a * 1.3 - 0.05) * w - run * 0.22, (2 + 6 * thick) * s
        cv2.fillPoly(art, [np.round([(px, run), (px - size * 0.22 + wide, run + size), (px - size * 0.22 - wide, run + size)]).astype(np.int32)], paper if k % 3 else INK, cv2.LINE_AA)
    for k, (a, b, phase) in enumerate(rng.random((22, 3))):           # rings where drops land
        age = (sec * 2.2 + phase) % 1
        cv2.ellipse(art, (int(a * w), int((0.8 + 0.2 * b) * h)), (max(int(90 * age * s), 1), max(int(26 * age * s), 1)), 0, 0, 360, paper, line_width(s, 7 * (1 - age)), cv2.LINE_AA)
    return finish(frame, art, c)


def space(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    cloud = noise(h, w, 430 * s, 61, dx=sec * 40 * s, layers=4) + 0.12 * np.sin((x + y * 0.6) / (420 * s))
    art = mix(flat(h, w, (10, 8, 30)), dark, np.clip(cloud * 1.7 - 0.45, 0, 1))
    art = mix(art, main, np.clip(cloud * 5 - 2.7, 0, 0.9))
    art = canvas(mix(art, light, dots(np.clip(cloud * 3.4 - 2.0, 0, 0.6), 18 * s)))
    rng = np.random.default_rng(62)
    for a, b, size, phase in rng.random((150, 4)):
        glow = 0.5 + 0.5 * abs(math.sin(sec * 2 + phase * 6.283))
        cv2.circle(art, (int(a * w), int(b * h)), max(int((1.5 + 6 * size ** 4) * s * glow), 1), PAPER, -1, cv2.LINE_AA)
    for (a, b, r, body, ring) in ((0.84, 0.15, 135, main, light), (0.12, 0.62, 74, light, None)):
        px, py, r = int(a * w), int(b * h + 14 * s * math.sin(sec * 1.5 + a * 9)), int(r * s)
        if ring:
            cv2.ellipse(art, (px, py), (int(r * 1.9), int(r * 0.52)), -18, 0, 360, INK, line_width(s, 40), cv2.LINE_AA)
            cv2.ellipse(art, (px, py), (int(r * 1.9), int(r * 0.52)), -18, 0, 360, ring, line_width(s, 22), cv2.LINE_AA)
        cv2.circle(art, (px, py), r + line_width(s, 8), INK, -1, cv2.LINE_AA)
        cv2.circle(art, (px, py), max(r, 1), body, -1, cv2.LINE_AA)
        cv2.ellipse(art, (px, py), (int(r * 0.74), int(r * 0.74)), 0, 190, 260, PAPER, line_width(s, 12), cv2.LINE_AA)
        if ring:                                                    # the front half of the ring passes over the planet
            cv2.ellipse(art, (px, py), (int(r * 1.9), int(r * 0.52)), -18, 12, 168, INK, line_width(s, 40), cv2.LINE_AA)
            cv2.ellipse(art, (px, py), (int(r * 1.9), int(r * 0.52)), -18, 10, 170, ring, line_width(s, 22), cv2.LINE_AA)
    return finish(frame, art, c)


# ---------------------------------------------------------------- force
def glass(frame, c):
    """The real background breaks: every shard shows it from a slightly different place."""
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    rng, points = np.random.default_rng(71), []
    for k, (a, r) in enumerate(rng.random((58, 2))):
        far = (90 + 1500 * r ** 1.5) * s
        points.append((cx + far * math.cos(a * 6.283), cy + far * math.sin(a * 6.283)))
    small_y, small_x = y[::2, ::2], x[::2, ::2]
    near, second, owner = np.full(small_x.shape, 1e9, np.float32), np.full(small_x.shape, 1e9, np.float32), np.zeros(small_x.shape, np.int32)
    for k, (px, py) in enumerate(points):
        d = np.hypot(small_x - px, small_y - py)
        closer = d < near
        second = np.where(closer, near, np.minimum(second, d))
        owner, near = np.where(closer, k, owner), np.where(closer, d, near)
    crack = cv2.resize(second - near, (w, h), interpolation=cv2.INTER_LINEAR)
    owner = cv2.resize(owner.astype(np.float32), (w, h), interpolation=cv2.INTER_NEAREST).astype(np.int32)
    push = min(max(pop_in(sec, 0.3), 0), 1.2)
    off = (rng.random((len(points), 2)).astype(np.float32) - 0.5) * 230 * s * push
    art = cv2.remap(frame, x + off[owner, 0], y + off[owner, 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT).astype(np.float32)
    tone = rng.random(len(points)).astype(np.float32)[owner]
    art = mix(art, main, 0.42 * push * (tone > 0.5))
    art = mix(art, paper, 0.5 * push * (tone < 0.16))
    art = mix(art, dark, 0.45 * push * np.float32((tone > 0.16) & (tone < 0.34)))
    art = mix(art, INK, np.clip(11 * s * push - crack + 0.5, 0, 1))
    return finish(frame, mix(art, paper, np.clip(4.5 * s * push - crack + 0.5, 0, 1)), c)


def shock_ring(frame, c):
    """Rings run out from the person once a second and bend whatever is behind them."""
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    dy, dx = y - cy, x - cx
    r = np.hypot(dx, dy) + 1
    rings = [age for age in ((c.sec - k * 0.34) % 1.02 for k in range(3) if c.sec >= k * 0.34) if age < 1]
    bend = sum((np.exp(-((r - age * 1500 * s) / (90 * s)) ** 2) * (1 - age) for age in rings), np.zeros_like(r))
    art = cv2.remap(frame, x - dx / r * bend * 110 * s, y - dy / r * bend * 110 * s, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT).astype(np.float32)
    art = art * 0.55 + np.float32(dark) * 0.45
    art = mix(art, main, dots(np.clip(r / (1500 * s) - 0.18, 0, 0.6), 24 * s))
    for age in rings:
        away = np.abs(r - age * 1500 * s)
        wobble = 10 * s * np.sin(np.arctan2(dy, dx) * 24)
        thick = 74 * s * (1 - age * 0.7)
        art = mix(art, INK, np.clip(thick + 9 * s - away + wobble + 0.5, 0, 1))
        art = mix(art, light, np.clip(thick - away + wobble + 0.5, 0, 1))
        art = mix(art, paper, np.clip(thick * 0.45 - away + wobble + 0.5, 0, 1))
    return finish(frame, art, c)


def electric(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    away = outline(c.mask, s)[1] if c.mask is not None else np.maximum(np.hypot((x - cx) / 0.8, y - cy) - 330 * s, 0)
    art = mix(flat(h, w, (10, 8, 26)), dark, np.clip(1.1 - away / (900 * s), 0, 1))
    art = canvas(mix(art, main, dots(np.clip(0.62 - away / (620 * s), 0, 0.62), 22 * s)))
    rng, bolts = np.random.default_rng(int(sec * 12) % 97 + 200), []
    for k in range(15):
        a = 2 * math.pi * (k + rng.random()) / 15
        reach, bend, points = (560 + 800 * rng.random()) * s, a, []
        px, py = cx + 200 * s * math.cos(a), cy + 240 * s * math.sin(a)
        for step in range(11):
            points.append((px, py))
            bend = a + rng.normal(0, 0.62)
            px, py = px + reach / 10 * math.cos(bend), py + reach / 10 * math.sin(bend)
            if step in (4, 7):
                twig = [(px, py)]
                for _ in range(3):
                    twig.append((twig[-1][0] + reach / 13 * math.cos(bend + 0.8 + rng.normal(0, 0.4)), twig[-1][1] + reach / 13 * math.sin(bend + 0.8 + rng.normal(0, 0.4))))
                bolts.append((twig, 0.5))
        bolts.append((points, 1.0))
    for wide, ink in ((40, main), (24, light), (10, PAPER)):
        for points, size in bolts:
            cv2.polylines(art, [np.round(points).astype(np.int32)], False, ink, line_width(s, wide * size), cv2.LINE_AA)
    return finish(frame, art, c)


def menace(frame, c):
    """The rumbling sound of a dangerous person: letters hang in the air and tremble."""
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    fog = noise(h, w, 330 * s, 91, dy=sec * 160 * s)
    art = mix(flat(h, w, main), dark, np.clip(1.25 - y / h * 1.2 + (fog - 0.5) * 1.1, 0, 1))
    art = canvas(mix(art, INK, dots(np.clip(np.hypot(x - cx, y - cy) / (1500 * s) - 0.22 + (fog - 0.5) * 0.5, 0, 0.7), 24 * s)))
    letters = words(c, 'ゴ')
    spots = ((0.13, 0.13, 250), (0.86, 0.2, 300), (0.1, 0.36, 200), (0.9, 0.47, 230), (0.12, 0.6, 270), (0.88, 0.74, 250), (0.14, 0.84, 220))
    for k, (a, b, size) in enumerate(spots):
        layer = word_layer(letters[k % len(letters)], max(int(size * s), 10), light if k % 2 else main)
        rng = np.random.default_rng(int(sec * 12) * 11 + k)
        shake = (rng.random(2) - 0.5) * 16 * s
        stamp(art, layer, a * w + shake[0], b * h + shake[1], max(pop_in(sec - k * 0.07), 0.02), -12 + 6 * (k % 3))
    return finish(frame, art, c)


# ---------------------------------------------------------------- ideas
def versus(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    other = (0, 120, 220) if main[0] > main[2] else (232, 38, 56)
    tall = h >= w
    along, across = (x / w, y - h * 0.5) if tall else (y / h, x - w * 0.5)
    cut = across + (along - 0.5) * -0.34 * (w if tall else h) + 46 * s * (np.abs(np.mod(along * 7, 2) - 1) * 2 - 1)
    slam = (1 - min(sec / 0.25, 1)) ** 2 * 900 * s
    art = np.where((cut > 0)[..., None], np.float32(main), np.float32(other))
    streak = np.mod((y if tall else x) / (54 * s) + np.sin((x if tall else y) / (900 * s)) * 1.4, 1)
    art = mix(art, INK, dots(np.clip(np.abs(cut) / (1500 * s) - 0.06, 0, 0.6), 26 * s) * 0.8)
    art = mix(art, paper, 0.2 * np.float32(streak < 0.16))
    art = mix(art, INK, np.clip(40 * s + slam - np.abs(cut) + 0.5, 0, 1))
    art = mix(art, light, np.clip(28 * s + slam - np.abs(cut) + 0.5, 0, 1))
    art = mix(art, paper, np.clip(12 * s + slam - np.abs(cut) + 0.5, 0, 1))
    return finish(frame, title(art, c, words(c, 'VS'), light, 400, cx, cy, h, w, s, sec, 8), c)


def hexfield(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    size = 74 * s                                                   # nearest hexagon: compare two shifted rectangular grids
    gx, gy = size * 3 ** 0.5, size * 3
    ax, ay = np.mod(x, gx) - gx / 2, np.mod(y, gy) - gy / 2
    bx, by = np.mod(x + gx / 2, gx) - gx / 2, np.mod(y + gy / 2, gy) - gy / 2
    first = ax * ax + ay * ay < bx * bx + by * by
    ox, oy = np.where(first, ax, bx), np.where(first, ay, by)
    rim = size * 3 ** 0.5 / 2 - np.maximum(np.abs(ox), np.abs(ox) * 0.5 + np.abs(oy) * 3 ** 0.5 / 2)       # pixels from the edge of its cell
    far = np.hypot(x - ox - cx, y - oy - cy) / (1000 * s)
    pulse = np.exp(-((np.mod(far - sec * 1.1, 1.0) - 0.5) / 0.16) ** 2)
    art = mix(flat(h, w, INK), dark, np.clip(1.15 - far * 0.7, 0.25, 1))
    art = mix(art, main, pulse * 0.95 * np.clip(rim / (3 * s), 0, 1))
    art = mix(art, light, np.clip(pulse * 1.7 - 0.95, 0, 1) * np.clip((rim - 16 * s) / (2 * s), 0, 1))
    return finish(frame, mix(art, light, np.clip(4 * s - rim + 0.5, 0, 1) * np.clip(0.3 + pulse, 0, 1)), c)


def level_up(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    cell = max(int(18 * s), 2)                                      # drawn small, then blown up without smoothing: honest pixels
    sh, sw = -(-h // cell), -(-w // cell)
    small = np.zeros((sh, sw, 3), np.uint8)
    for row in range(sh):
        small[row] = np.array(dark) + (np.array(main) - np.array(dark)) * (row * 8 // sh) / 7
    rng = np.random.default_rng(111)
    for k, (a, b, big) in enumerate(rng.random((20, 3))):
        r, speed = 2 + int(3 * big), 0.45 + 0.6 * big
        px, py = int(a * sw), int((1 - (b + sec * speed) % 1) * (sh + 20)) - 6
        ink = tuple(int(v) for v in (light if k % 3 else paper))
        for step in range(r + 1):
            cv2.line(small, (px - step, py + step), (px + step, py + step), ink, 1)
        cv2.rectangle(small, (px - r // 3, py + r + 1), (px + r // 3, py + 2 * r + 1), ink, -1)
    art = np.repeat(np.repeat(small, cell, 0), cell, 1)[:h, :w]
    return finish(frame, title(art, c, words(c, 'LEVEL UP!'), light if sum(light) < 620 else main, 230, cx, cy - 6 * s * round(math.sin(sec * 8)), h, w, s, sec), c)


def coin_rain(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    r, a = np.hypot(x - cx, y - cy), np.arctan2(y - cy, x - cx) - sec * 0.3
    art = mix(flat(h, w, main), light, np.clip(np.sin(a * 10) * r / 14 + 0.5, 0, 1) * np.clip(1.2 - r / (1300 * s), 0, 1))
    art = canvas(mix(art, dark, dots(np.clip(r / (1400 * s) - 0.3, 0, 0.6), 24 * s)))
    rng = np.random.default_rng(121)
    for k, (px, start, size, speed, phase) in enumerate(sorted(rng.random((46, 5)).tolist(), key=lambda v: v[2])):
        big = (34 + 74 * size) * s
        fall = (start + sec * (0.55 + 0.5 * size)) % 1 * (h + 4 * big) - 2 * big
        face, at = abs(math.cos(sec * 5 * (0.6 + speed) + phase * 6.283)), (int(px * w), int(fall))
        side = max(int(big * max(face, 0.12)), 1)
        edge = line_width(s, 6)
        cv2.ellipse(art, (at[0] + int(big * 0.16), at[1]), (side + edge, int(big) + edge), 0, 0, 360, INK, -1, cv2.LINE_AA)
        cv2.ellipse(art, (at[0] + int(big * 0.13), at[1]), (side, int(big)), 0, 0, 360, (214, 130, 0), -1, cv2.LINE_AA)
        cv2.ellipse(art, at, (side + edge, int(big) + edge), 0, 0, 360, INK, -1, cv2.LINE_AA)
        cv2.ellipse(art, at, (side, int(big)), 0, 0, 360, (255, 206, 40), -1, cv2.LINE_AA)
        cv2.ellipse(art, at, (max(int(side * 0.74), 1), int(big * 0.74)), 0, 0, 360, (255, 240, 150), edge, cv2.LINE_AA)
        cv2.rectangle(art, (at[0] - max(int(side * 0.13), 1), at[1] - int(big * 0.4)), (at[0] + max(int(side * 0.13), 1), at[1] + int(big * 0.4)), (190, 104, 0), -1)
    return finish(frame, art, c)


def questions(frame, c):
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    fog = np.hypot(x - cx, y - cy) / (1500 * s)
    art = canvas(mix(flat(h, w, light), main, dots(np.clip(fog * 0.9 - 0.12, 0, 0.6), 30 * s)))
    rng, mark = np.random.default_rng(131), words(c, '？')
    layers = [word_layer(ch, max(int(300 * s), 12), ink) for ch in dict.fromkeys(mark) for ink in (main, dark)]
    for k in range(17):
        a, size, phase = rng.random(3)
        run = ((k / 17 + sec * 0.16) % 1)
        px = (0.5 + (0.24 + 0.27 * a) * (1 if k % 2 else -1)) * w + 34 * s * math.sin(sec * 2 + phase * 6)
        stamp(art, layers[k % len(layers)], px, (1.08 - 1.16 * run) * h, (0.34 + 0.66 * size) * max(pop_in(sec - 0.03 * k), 0.02), 24 * math.sin(sec * 2.4 + phase * 6))
    return finish(frame, art, c)


def silhouette(frame, c):
    """First only a black shape, then a flash, then the person."""
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    shown = c.sec >= 1.0
    r, a = np.hypot(x - cx, y - cy), np.arctan2(y - cy, x - cx)
    art = mix(flat(h, w, light if shown else main), main if shown else dark, np.clip(np.sin(a * 14 + sec * (0.4 if shown else 1.6)) * r / 14 + 0.5, 0, 1))
    art = canvas(mix(art, INK, dots(np.clip(r / (1500 * s) - 0.28, 0, 0.6), 26 * s)))
    wedges(art, (cx, cy), 40, 720 * s, INK if shown else light, np.random.default_rng(int(sec * 12) % 5 + 141), 26 * s)
    if shown or c.mask is None:
        out = finish(frame, art, c).astype(np.float32)
        return canvas(mix(out, PAPER, np.full((h, w), max(1 - (c.sec - 1.0) / 0.2, 0) if shown else 0.0, np.float32)))
    soft, away = outline(c.mask, s)
    art = mix(art.astype(np.float32), PAPER, np.clip(12 * s - away + 0.5, 0, 1))
    art = mix(art, INK, np.clip((cv2.GaussianBlur(soft, (0, 0), max(2 * s, 0.8)) - 0.42) * 12, 0, 1))
    return canvas(frame + (art - frame) * c.strength)


def notebook(frame, c):
    """Lined paper with pen doodles that are redrawn a few times a second."""
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    art = canvas(flat(h, w, (255, 253, 244)))
    for k in range(int(h / (62 * s)) + 1):
        cv2.line(art, (0, int(k * 62 * s)), (w, int(k * 62 * s)), (176, 208, 232), line_width(s, 3), cv2.LINE_AA)
    cv2.line(art, (int(110 * s), 0), (int(110 * s), h), (240, 120, 130), line_width(s, 4), cv2.LINE_AA)
    for k in range(int(h / (190 * s)) + 1):
        cv2.circle(art, (int(48 * s), int((90 + k * 190) * s)), int(20 * s), (206, 206, 214), -1, cv2.LINE_AA)
    rng, beat = np.random.default_rng(151), int(sec * 5)
    t = np.linspace(0, 1, 40)
    star = np.array([(math.sin(k * 4 * math.pi / 5), -math.cos(k * 4 * math.pi / 5)) for k in range(6)])
    heart = np.stack([16 * np.sin(t * 6.283) ** 3, -(13 * np.cos(t * 6.283) - 5 * np.cos(t * 12.566) - 2 * np.cos(t * 18.85) - np.cos(t * 25.13))], 1) / 17
    curl = np.stack([(0.15 + 0.85 * t) * np.cos(t * 15), (0.15 + 0.85 * t) * np.sin(t * 15)], 1)
    arrow = np.array([(-1, 0.5), (-0.3, -0.25), (0.8, -0.3), (0.4, -0.65), (0.8, -0.3), (0.45, 0.1)])
    zig = np.array([(-1, 0.3), (-0.6, -0.3), (-0.2, 0.3), (0.2, -0.3), (0.6, 0.3), (1, -0.3)])
    drawings, inks = (star, heart, curl, arrow, zig), (main, dark, INK, main, light if sum(light) < 520 else dark)
    spots = ((0.24, 0.07), (0.62, 0.05), (0.9, 0.12), (0.17, 0.25), (0.88, 0.3), (0.2, 0.45), (0.92, 0.5), (0.18, 0.66), (0.9, 0.7), (0.2, 0.88), (0.86, 0.9))
    for k, (a, b) in enumerate(spots):
        show = min(max((sec - k * 0.07) / 0.3, 0), 1)
        line, size = drawings[k % 5], (62 + 34 * rng.random()) * s
        line = line[:max(int(len(line) * show), 1)]
        jitter = np.random.default_rng(beat * 31 + k).normal(0, 0.035, line.shape)
        cv2.polylines(art, [np.round((line + jitter) * size + (a * w, b * h)).astype(np.int32)], False, inks[k % 5], line_width(s, 10), cv2.LINE_AA)
    return finish(frame, art, c)


def blueprint(frame, c):
    """An engineer's drawing: contour lines follow the person's real outline."""
    h, w, s, sec, cx, cy, y, x = scene(frame, c)
    dark, main, light, paper = tint(c)
    base = tuple((np.array(dark) * 0.45 + np.array(main) * 0.55).astype(int).tolist())
    art, tile = flat(h, w, base), 54 * s
    for step, thick, strong in ((tile, 1.2, 0.2), (tile * 5, 2.6, 0.42)):
        near = np.minimum(np.abs(np.mod(x - cx + step / 2, step) - step / 2), np.abs(np.mod(y - cy + step / 2, step) - step / 2))
        art = mix(art, paper, strong * np.clip(thick * s - near + 0.5, 0, 1))
    away = outline(c.mask, s)[1] if c.mask is not None else np.maximum(np.hypot((x - cx) / 0.8, y - cy) - 330 * s, 0)
    sweep = np.arctan2(y - cy, x - cx)
    drawn = np.clip(((sec / 0.9) * 2 * math.pi - (sweep + math.pi)) * 6, 0, 1)
    dash = np.float32(np.sin(sweep * 70 + sec * 4) > -0.25)
    for k, off in enumerate((70, 140, 230)):
        art = mix(art, paper if k else light, np.clip((6 - k) * s - np.abs(away - off * s) + 0.5, 0, 1) * drawn * (dash if k % 2 else 1))
    art = canvas(art)
    for k, (a, b, deg) in enumerate(((0.12, 0.12, 0), (0.88, 0.2, 90), (0.1, 0.6, 180))):
        at, r = (int(a * w), int(b * h)), int(92 * s)
        cv2.circle(art, at, r, paper, line_width(s, 4), cv2.LINE_AA)
        cv2.ellipse(art, at, (int(r * 0.66), int(r * 0.66)), 0, deg + sec * 120, deg + sec * 120 + 230, light, line_width(s, 7), cv2.LINE_AA)
        cv2.line(art, (at[0] - int(r * 1.3), at[1]), (at[0] + int(r * 1.3), at[1]), paper, line_width(s, 2), cv2.LINE_AA)
        cv2.line(art, (at[0], at[1] - int(r * 1.3)), (at[0], at[1] + int(r * 1.3)), paper, line_width(s, 2), cv2.LINE_AA)
    return finish(frame, art, c)


SCENES = (   # key, name, group, function, use, first colour, lettering
    ('manga_splash', '墨汁潑灑', '日系漫畫', ink_splash, '帥氣登場、耍狠', 'red', None),
    ('manga_spiral', '暈眩漩渦', '日系漫畫', spiral, '頭暈、被洗腦、太複雜', 'mono', None),
    ('manga_waves', '和風海浪', '日系漫畫', seigaiha, '日本、旅遊、傳統', 'blue', None),
    ('manga_brush', '毛筆大筆刷', '日系漫畫', brush_band, '氣勢、宣言', 'red', None),
    ('manga_menace', '壓迫感', '日系漫畫', menace, '不妙、狠角色來了', 'purple', 'ゴ'),
    ('manga_silhouette', '剪影登場', '日系漫畫', silhouette, '先黑影、再揭曉是誰', 'red', None),
    ('comic_rays', '復古放射', '美系漫畫', retro_rays, '介紹產品、重點', 'red', None),
    ('comic_dots', '普普圓點波', '美系漫畫', pop_dots, '活潑、輕鬆聊', 'blue', None),
    ('comic_shock', '衝擊波', '美系漫畫', shock_ring, '重擊、重大消息', 'orange', None),
    ('comic_versus', '對決', '美系漫畫', versus, '比較、二選一', 'red', 'VS'),
    ('comic_glass', '玻璃碎裂', '美系漫畫', glass, '打破迷思、心碎', 'blue', None),
    ('comic_fire', '漫畫火焰', '漫畫自然', toon_fire, '生氣、熱血、爆紅', 'orange', None),
    ('comic_smoke', '漫畫煙霧', '漫畫自然', toon_smoke, '爆炸後、搞砸了', 'mono', None),
    ('comic_rain', '漫畫大雨', '漫畫自然', toon_rain, '難過、慘', 'blue', None),
    ('comic_electric', '全身電流', '漫畫自然', electric, '震驚、充滿電', 'blue', None),
    ('comic_space', '漫畫宇宙', '漫畫自然', space, '腦袋放空、想通了', 'purple', None),
    ('comic_level', '像素升級', '漫畫情境', level_up, '進步、解鎖', 'green', 'LEVEL UP!'),
    ('comic_coins', '金幣雨', '漫畫情境', coin_rain, '賺錢、省錢', 'orange', None),
    ('comic_questions', '滿頭問號', '漫畫情境', questions, '聽不懂、疑惑', 'purple', '？'),
    ('comic_notebook', '筆記塗鴉', '漫畫情境', notebook, '教學、整理重點', 'red', None),
    ('comic_blueprint', '設計藍圖', '漫畫情境', blueprint, '解釋原理、規劃', 'blue', None),
    ('comic_hex', '能量護盾', '漫畫情境', hexfield, '科技、保護、AI', 'blue', None),
)
for key, name, group, fn, use, first, text in SCENES:
    fields = [registry.field('colour', '配色', 'select', first, options=[(k, v[0]) for k, v in PALETTE.items()])]
    if text:
        fields.append(registry.field('text', '文字', 'text', text))
    registry.add('overlay', key, name, 'fx', group, fn, use=use, dur=3.0, cover='matte', hold=True, fields=fields)
    registry.ENTRIES[key]['scene'] = True          # drawn for the cropped picture, so vertical video is never cut off
