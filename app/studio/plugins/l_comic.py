"""Bold comic looks: burst party, inked background, tapered focus lines. Written from scratch."""
import math

import cv2
import numpy as np

import registry
from _comic import (INK, PAPER, POP, centre, dots, finish, held, ink_lines, lift, mix, pop_in, shape, spiky, unit, wedges)


def comic_ink(frame, c):
    """The real background, redrawn: flat bright colour, dots in the shadows, thick outlines."""
    h, w = frame.shape[:2]
    s = unit(frame)
    small = cv2.resize(frame, (w // 3, h // 3), interpolation=cv2.INTER_AREA)
    table = lift(small)
    hsv = cv2.cvtColor(cv2.bilateralFilter(table[small], 9, 50, 9), cv2.COLOR_RGB2HSV)
    hsv[..., 1] = np.clip(hsv[..., 1].astype(np.float32) * 1.5, 0, 235)
    value = hsv[..., 2].astype(np.float32) / 255
    hsv[..., 2] = np.select([value < 0.25, value < 0.5, value < 0.75], [96, 160, 215], 255)
    art = cv2.resize(cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB), (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    shade = np.clip(0.75 - cv2.resize(cv2.GaussianBlur(value, (0, 0), 3), (w, h)) * 1.3, 0, 0.6)
    art = mix(art, (38, 22, 84), dots(shade, 17 * s) * 0.85)
    art = mix(art, INK, ink_lines(cv2.cvtColor(table[frame], cv2.COLOR_RGB2GRAY), s))
    return finish(frame, art, c)


def comic_party(frame, c):
    """Sunburst, dots growing outward, a big burst behind the head, bold confetti and popping stars."""
    h, w = frame.shape[:2]
    s, sec = unit(frame), held(c.sec)
    cx, cy = centre(c, w, h)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    far, angle = np.hypot(x - cx, y - cy) / max(h, w), np.arctan2(y - cy, x - cx)
    art = np.where((np.sin((angle + sec * 0.12) * 11) > 0)[..., None], np.float32((255, 206, 20)), np.float32((255, 128, 30)))
    art = mix(art, (232, 40, 72), dots(np.clip((far - 0.24) * 1.5, 0, 0.8), 30 * s))
    art = np.ascontiguousarray(art.astype(np.uint8))
    rng, line = c.rng(31), max(round(9 * s), 3)
    grow = pop_in(sec)
    if grow > 0.05:
        jag = spiky(cx, cy + 30 * s, 560 * s * grow, rng, 15, 0.68)
        shape(art, jag, (0, 170, 240), line)
        shape(art, [(cx + (px - cx) * 0.8, cy + (py - cy) * 0.8) for px, py in jag], PAPER, max(line // 2, 2))
    for k in range(7):                                              # small bursts pop, hold, shrink away
        a, b, pick = rng.random(3)
        age = (sec - k * 0.24) % 1.9
        size = pop_in(age) * min(max((1.45 - age) / 0.2, 0), 1)
        px, py = w * (0.1 + 0.8 * a), h * (0.06 + 0.84 * b)
        turn = np.random.default_rng(500 + k)
        if size > 0.05 and sec >= k * 0.24:
            shape(art, spiky(px, py, 105 * s * size, turn, 9, 0.52), POP[int(pick * len(POP))], line)
            cv2.circle(art, (int(px), int(py)), max(int(26 * s * size), 1), PAPER, -1, cv2.LINE_AA)
    for a, b, size, phase, pick in rng.random((34, 5)):             # confetti: large pieces, inked
        py = ((b + sec * 0.3 * (0.6 + size)) % 1.2 - 0.1) * h
        px = (a + 0.03 * math.sin(sec * 2 + phase * 6.28)) * w
        r, spin = (24 + 24 * size) * s, sec * 2.4 + phase * 6.28
        box = cv2.boxPoints(((px, py), (r * 2, max(r * abs(math.cos(spin)), r * 0.35)), math.degrees(spin * 0.6)))
        shape(art, box, POP[int(pick * len(POP))], max(round(6 * s), 2))
    return finish(frame, art, c)


def focus_lines(frame, c):
    """Tapered black and white lines that point at the person."""
    h, w = frame.shape[:2]
    s, at = unit(frame), centre(c, w, h)
    beat = int(c.sec * 6)                                           # same lines, lengths breathe: lively without flashing
    art = frame.copy()
    rng = np.random.default_rng(77)
    push = 1 + 0.06 * math.sin(beat * 2.1)
    wedges(art, at, 26, 400 * s * push, INK, rng, 330 * s)
    wedges(art, at, 20, 440 * s / push, PAPER, rng, 230 * s, max(round(6 * s), 3))
    return finish(frame, art, c)


for key, name, fn, use in (('comic_party', '漫畫慶祝', comic_party, '慶祝、達成、第一名'), ('comic_ink', '漫畫粗線', comic_ink, '背景變漫畫，人保持真實'),
                           ('focus_lines', '漫畫集中線', focus_lines, '強調、震撼')):
    registry.add('overlay', key, name, 'fx', '漫畫', fn, use=use, dur=3.0, cover='matte', hold=True)
    registry.ENTRIES[key]['scene'] = True          # 整個場景重畫：要在裁好的畫面上做，直式才不會被切掉
