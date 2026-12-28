"""Signature looks of the two traditions: Japanese manga (flash, stream lines, shojo) and American comics (energy dots, cover)."""
import math

import cv2
import numpy as np

import registry
from _comic import (INK, PAPER, above, beside, canvas, centre, dots, finish, flat, grid, held, mix, paste, pop_in, shape,
                                   spiky, unit, wedges, word_layer)


def option(c, key, default):
    entry = registry.ENTRIES[c.item['name']]
    return (registry.value(entry, c.item, key) or default)[:10]


def manga_flash(frame, c):
    """Solid black, a white flash of needle spikes around the person, one hand-lettered sound."""
    h, w = frame.shape[:2]
    s, sec = unit(frame), held(c.sec)
    cx, cy = centre(c, w, h)
    art = canvas(flat(h, w, INK))
    grow = max(pop_in(sec), 0.05) * (1 + 0.02 * math.sin(sec * 11))
    rng, pts, n = np.random.default_rng(41), [], 84
    for k in range(n * 2):
        a = math.pi * k / n
        r = (560 + 330 * rng.random() ** 2) if k % 2 == 0 else 430 + 40 * rng.random()
        pts.append((cx + r * s * grow * math.cos(a), cy + 60 * s + r * s * grow * 1.25 * math.sin(a)))
    cv2.fillPoly(art, [np.round(pts).astype(np.int32)], PAPER, cv2.LINE_AA)
    wedges(art, (cx, cy + 60 * s), 44, 900 * s, PAPER, np.random.default_rng(43), 34 * s)
    layer = word_layer(option(c, 'text', 'ドン！'), max(int(300 * s), 12), INK)
    fit = min(1.0, w * 0.86 / layer.shape[1])
    shake = 5 * s * math.sin(sec * 40) * max(1 - sec / 0.6, 0)
    art = paste(art.astype(np.float32), layer, beside(cx, w, layer.shape[1] * fit) + shake, above(c, h, 330 * s * fit, cy - 400 * s), fit * max(pop_in(sec - 0.08), 0.02), 9)
    return finish(frame, art, c)


def manga_speed(frame, c):
    """Stream lines: long black strokes, thick in the middle and sharp at both ends."""
    h, w = frame.shape[:2]
    s = unit(frame)
    art = canvas(flat(h, w, (250, 249, 245)))
    rng = np.random.default_rng(51)
    y, x = grid(h, w)
    art = canvas(mix(art.astype(np.float32), INK, dots(np.clip(np.abs(y / h - 0.42) * 0.9 - 0.12, 0, 0.5), 16 * s)))
    lane = 40 * s
    for k in range(int(h / lane) + 1):
        for part in range(2):
            long, thick = w * (0.7 + 1.1 * rng.random()), lane * (0.12 + 0.6 * rng.random() ** 2)
            speed, start = w * (3.4 + 2.2 * rng.random()), rng.random()
            lap = w + long
            left = w - ((c.sec * speed + start * lap + part * lap / 2) % lap)
            mid = (k + rng.random()) * lane
            pts = [(left, mid), (left + long * 0.35, mid - thick / 2), (left + long, mid), (left + long * 0.35, mid + thick / 2)]
            cv2.fillPoly(art, [np.round(pts).astype(np.int32)], INK if rng.random() < 0.8 else PAPER, cv2.LINE_AA)
    return finish(frame, art, c)


def sparkle_pts(x, y, r):
    a = np.linspace(0, 2 * math.pi, 48, endpoint=False)
    far = r / (np.abs(np.cos(a)) ** 0.55 + np.abs(np.sin(a)) ** 0.55) ** 1.9 * 1.0
    far[np.arange(48) % 12 == 0] = r
    return np.stack([x + far * np.cos(a), y + far * np.sin(a)], 1)


def flower(img, x, y, r, turn, colour, line):
    petals = [(x + r * 0.62 * math.cos(turn + k * 2 * math.pi / 5), y + r * 0.62 * math.sin(turn + k * 2 * math.pi / 5), math.degrees(turn) + k * 72) for k in range(5)]
    for grow, ink in ((line, INK), (0, colour)):
        for px, py, tilt in petals:
            cv2.ellipse(img, (int(px), int(py)), (max(int(r * 0.52 + grow), 1), max(int(r * 0.36 + grow), 1)), tilt, 0, 360, ink, -1, cv2.LINE_AA)
    cv2.circle(img, (int(x), int(y)), max(int(r * 0.2), 1), (255, 214, 80), -1, cv2.LINE_AA)


def manga_shojo(frame, c):
    h, w = frame.shape[:2]
    s, sec = unit(frame), held(c.sec)
    cx, cy = centre(c, w, h)
    y, x = grid(h, w)
    far = np.hypot(x - cx, y - cy) / max(h, w)
    art = mix(flat(h, w, (255, 246, 250)), (250, 176, 208), np.clip(far * 1.7 - 0.25, 0, 0.8))
    art = canvas(mix(art, (238, 128, 180), dots(np.clip(far * 1.2 - 0.25, 0, 0.5), 18 * s)))
    rng = np.random.default_rng(61)
    for a, b, size in rng.random((12, 3)):                          # soap-bubble light spots
        r = int((50 + 120 * size) * s)
        cv2.circle(art, (int(a * w), int(b * h)), r, (255, 255, 255), max(round(6 * s), 2), cv2.LINE_AA)
    spots = ((0.08, 0.1, 150), (0.95, 0.16, 120), (0.05, 0.46, 120), (0.97, 0.5, 160), (0.8, 0.05, 90), (0.1, 0.8, 140), (0.94, 0.82, 120))
    for k, (a, b, r) in enumerate(spots):
        size = pop_in(sec - k * 0.06, 0.4)
        if size > 0.05:
            flower(art, a * w, b * h, r * s * size, k + 0.12 * math.sin(sec * 2 + k), ((255, 255, 255), (255, 150, 190))[k % 2], max(round(7 * s), 2))
    for a, b, size, phase in rng.random((16, 4)):
        glow = 0.45 + 0.55 * abs(math.sin(sec * 2.4 + phase * 6.28))
        shape(art, sparkle_pts(a * w, b * h, (46 + 70 * size) * s * glow), (255, 255, 255), max(round(4 * s), 2))
    return finish(frame, art, c)


def comic_power(frame, c):
    """Cosmic energy: hot light around the person, crowded by clusters of black dots."""
    h, w = frame.shape[:2]
    s, sec = unit(frame), held(c.sec)
    cx, cy = centre(c, w, h)
    y, x = grid(h, w)
    far = np.hypot(x - cx, y - cy) / (1000 * s)
    art = flat(h, w, (255, 244, 170))
    for edge, colour in ((0.42, (255, 196, 20)), (0.62, (255, 92, 60)), (0.86, (206, 30, 130)), (1.1, (84, 20, 140))):
        art = mix(art, colour, np.clip((far - edge + 0.05 * np.sin(np.arctan2(y - cy, x - cx) * 9 + sec * 3)) * 60, 0, 1))
    art = canvas(art)
    rng = np.random.default_rng(71)
    for group in range(46):
        px, py = rng.random() * w - cx, rng.random() * h - cy
        drift = 1 + 0.05 * math.sin(sec * 4 + group)
        push = max(1.0, 430 * s / max(math.hypot(px, py), 1))        # leave the glow around the person clear
        gx, gy = cx + px * push * drift, cy + py * push * drift
        for a, b, size in rng.random((11, 3)):
            r = (12 + 52 * size ** 2) * s * (1 + 0.12 * math.sin(sec * 7 + a * 9))
            cv2.circle(art, (int(gx + (a - 0.5) * 230 * s), int(gy + (b - 0.5) * 190 * s)), max(int(r), 1), INK, -1, cv2.LINE_AA)
    return finish(frame, art, c)


def comic_cover(frame, c):
    """Newsstand cover: masthead behind the head, corner box, burst."""
    h, w = frame.shape[:2]
    s, sec = unit(frame), held(c.sec)
    cx, cy = centre(c, w, h)
    y, x = grid(h, w)
    split = (y - h * 0.5) + (x - w * 0.5) * 0.45
    art = np.where((split > 0)[..., None], np.float32((226, 34, 52)), np.float32((0, 150, 220)))
    art = mix(art, INK, np.clip(8 * s - np.abs(split) * 0.9 + 0.5, 0, 1))
    art = mix(art, (120, 10, 40), dots(np.clip(split / h * 1.3, 0, 0.7), 28 * s))
    art = mix(art, (150, 226, 255), dots(np.clip(-split / h * 1.1 - 0.05, 0, 0.6), 28 * s))
    art = canvas(art)
    shape(art, np.array(spiky(0, 0, 1, np.random.default_rng(3), 14, 0.74)) * (560 * s, 620 * s) * max(pop_in(sec), 0.02) + (cx, cy + 40 * s), (255, 236, 150), max(round(10 * s), 3))
    art = art.astype(np.float32)
    layer = word_layer(option(c, 'text', '超級主角'), max(int(330 * s), 12), (236, 30, 50))
    fit = w * 0.94 / layer.shape[1]
    fit = min(fit, 1.15)
    drop = (1 - min(sec / 0.3, 1)) ** 2 * h * 0.3
    art = canvas(paste(art, layer, beside(cx, w, layer.shape[1] * fit), above(c, h, 330 * s * fit, cy - 380 * s) - drop, fit, 0))
    x0, y0, x1, y1 = (int(v) for v in (34 * s, h - 250 * s, 34 * s + 190 * s, h - 40 * s))
    shape(art, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], PAPER, max(round(8 * s), 2))
    art = paste(art.astype(np.float32), word_layer('NO.1', max(int(66 * s), 8), (226, 34, 52)), (x0 + x1) / 2, (y0 + y1) / 2, 1, 0)
    return finish(frame, art, c)


for key, name, group, fn, use, text in (
        ('manga_flash', '日漫閃光', '日系漫畫', manga_flash, '震驚、登場', 'ドン！'), ('manga_speed', '日漫速度線', '日系漫畫', manga_speed, '衝刺、趕時間', None),
        ('manga_shojo', '少女漫畫', '日系漫畫', manga_shojo, '心動、漂亮', None), ('comic_power', '宇宙能量', '美系漫畫', comic_power, '變強、超能力', None),
        ('comic_cover', '漫畫封面', '美系漫畫', comic_cover, '開場、自我介紹', '超級主角')):
    registry.add('overlay', key, name, 'fx', group, fn, use=use, dur=3.0, cover='matte', hold=True,
                 fields=[registry.field('text', '文字', 'text', text)] if text else [])
    registry.ENTRIES[key]['scene'] = True          # 整個場景重畫：要在裁好的畫面上做，直式才不會被切掉
