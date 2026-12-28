"""Shared drawing tools for the comic looks: ink, halftone dots, burst shapes, focus lines, sticker edge.
Written from scratch. Ink lines use a difference of Gaussians (Winnemoeller 2012). All sizes follow the long side of the picture."""
import math

import cv2
import numpy as np
from PIL import Image, ImageDraw

import cutout, fonts, registry

unit = registry.unit

INK, PAPER = (18, 14, 24), (255, 252, 240)
POP = ((255, 214, 0), (255, 72, 88), (0, 178, 255), (255, 255, 255), (60, 214, 130), (255, 120, 200))
FRAME = 1 / 12                                                     # drawn on twos, like hand animation


def held(sec):
    return math.floor(sec / FRAME + 1e-6) * FRAME


def pop_in(age, length=0.28):
    """0 -> overshoot -> 1."""
    t = min(max(age / length, 0), 1)
    return 1 + 2.2 * (t - 1) ** 3 + 1.2 * (t - 1) ** 2 if t > 0 else 0.0


def centre(c, w, h):
    if not c.faces:
        return w * 0.5, h * 0.4
    box = np.asarray(c.faces[0]['box'] if isinstance(c.faces[0], dict) else c.faces[0][0], float).ravel()
    step = max(w, h) / 24                                          # coarse grid: the burst must not tremble with the face box
    return round((box[0] + box[2]) / 2 / step) * step, round((box[1] + box[3]) / 2 / step) * step


def dots(tone, cell, turn=math.pi / 4):
    """Halftone: tone 0..1 -> dot coverage 0..1 on a tilted grid; darker tone, bigger dot."""
    h, w = tone.shape
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    u, v = (x * math.cos(turn) + y * math.sin(turn)) / cell, (y * math.cos(turn) - x * math.sin(turn)) / cell
    far = np.hypot(u - np.round(u), v - np.round(v))
    return np.clip((0.72 * np.sqrt(np.clip(tone, 0, 1)) - far) * cell + 0.5, 0, 1) * (tone > 0.02)


def mix(base, colour, a):
    return base + (np.asarray(colour, np.float32) - base) * a[..., None]


def shape(img, pts, colour, line):
    pts = np.round(np.asarray(pts)).astype(np.int32)
    cv2.polylines(img, [pts], True, INK, line * 2, cv2.LINE_AA)
    cv2.fillPoly(img, [pts], colour, cv2.LINE_AA)


def spiky(x, y, r, rng, points=12, inner=0.6):
    turn, out = rng.random() * 6.28, []
    for k in range(points * 2):
        a = turn + math.pi * k / points
        rr = r * (0.85 + 0.3 * rng.random()) if k % 2 == 0 else r * inner
        out.append((x + rr * math.cos(a), y + rr * math.sin(a)))
    return out


def wedges(img, at, count, inner, colour, rng, wide, ink=0):
    """Focus lines: fat at the edge of the picture, a point near the person."""
    reach = max(img.shape[:2]) * 1.2
    for k in range(count):
        a = 2 * math.pi * (k + rng.random() * 0.7) / count
        start, half = inner * (0.9 + 0.6 * rng.random()), wide * (0.4 + 0.9 * rng.random()) / 2
        tip = (at[0] + math.cos(a) * start, at[1] + math.sin(a) * start * 1.25)
        far = (at[0] + math.cos(a) * reach, at[1] + math.sin(a) * reach)
        side = (-math.sin(a) * half, math.cos(a) * half)
        pts = np.round([tip, (far[0] + side[0], far[1] + side[1]), (far[0] - side[0], far[1] - side[1])]).astype(np.int32)
        if ink:
            cv2.polylines(img, [pts], True, INK, ink * 2, cv2.LINE_AA)
        cv2.fillPoly(img, [pts], colour, cv2.LINE_AA)


def ink_lines(grey, s):
    """0..1 ink. Worked at a fixed small size, so lines stay bold and fine texture drops out."""
    h, w = grey.shape
    k = 640 / max(h, w)
    small = cv2.resize(grey, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA).astype(np.float32)
    small = cv2.bilateralFilter(small, 7, 40, 5)
    edge = cv2.GaussianBlur(small, (0, 0), 1.6) - cv2.GaussianBlur(small, (0, 0), 3.4)
    mark = (edge < -3.2).astype(np.uint8)
    count, blobs, stats, _ = cv2.connectedComponentsWithStats(mark, 8)
    keep = np.flatnonzero(stats[:, cv2.CC_STAT_AREA] >= 45)
    mark = np.isin(blobs, keep[keep > 0]).astype(np.float32)
    return np.clip((cv2.resize(cv2.GaussianBlur(mark, (0, 0), 1.0), (w, h), interpolation=cv2.INTER_CUBIC) - 0.3) * 4, 0, 1)


def lift(small):
    """Lookup table that brings dark footage up to a printable brightness."""
    level = max(float(small.mean()) / 255, 0.02)
    power = min(max(math.log(0.46) / math.log(level), 0.4), 1.0) if level < 0.46 else 1.0
    return (np.linspace(0, 1, 256) ** power * 255).astype(np.uint8)


def outline(mask, s):
    """(smoothed mask, distance in pixels from the person's outline)"""
    soft = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 7 * s)
    return soft, cv2.distanceTransform((soft <= 0.4).astype(np.uint8), cv2.DIST_L2, 5)


def finish(frame, art, c):
    """Person back on top. Order matters: cut, pull the edge in, wash out old background colour, then add the paper and ink edge."""
    s, art = unit(frame), np.array(art, np.float32)
    if c.mask is None:
        return np.clip(frame + (art - frame) * c.strength, 0, 255).astype(np.uint8)
    h, w = c.mask.shape
    here = cutout.box_of(c.mask > 0.02, 60 * s)                     # away from the person the drawing stays as it is
    if here is None:
        return np.clip(frame + (art - frame) * c.strength, 0, 255).astype(np.uint8)
    pad = max(int(30 * s), 4)                                       # work past the picture's edge, so no paper line grows along it
    soft = cv2.copyMakeBorder(cv2.GaussianBlur(c.mask[here].astype(np.float32), (0, 0), 3 * s), pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    solid = (soft > 0.5).astype(np.uint8)
    _, bits, size, _ = cv2.connectedComponentsWithStats(solid, 8)
    solid[(size[:, cv2.CC_STAT_AREA] < h * w * 0.003)[bits]] = 0      # flecks the cut-out took for the person: no white rim around them
    count, blobs, stats, _ = cv2.connectedComponentsWithStats(1 - solid, 4)
    area = stats[:, cv2.CC_STAT_AREA].astype(np.int64)
    rows, cols = here
    for side, inside in ((blobs[0], rows.start > 0), (blobs[-1], rows.stop < h), (blobs[:, 0], cols.start > 0), (blobs[:, -1], cols.stop < w)):
        if inside:                                                  # goes on outside this part: open background, not a gap
            area[np.unique(side)] = h * w
    area[0] = h * w
    solid[(area < h * w * 0.0012)[blobs]] = 1                       # pinholes are not background
    gap = (area < h * w * 0.02)[blobs] & (solid == 0)               # a gap between arm and body: no paper rim inside
    trim = 4 * s
    smooth = lambda x: cv2.GaussianBlur(x, (0, 0), max(2.2 * s, 0.8))
    keep = np.clip(smooth(cv2.distanceTransform(solid, cv2.DIST_L2, 5) - cv2.distanceTransform(1 - solid, cv2.DIST_L2, 5)) - trim + 0.5, 0, 1)
    body = (keep > 0.5).astype(np.uint8)
    away = smooth(cv2.distanceTransform(1 - body, cv2.DIST_L2, 5) - cv2.distanceTransform(body, cv2.DIST_L2, 5))
    inner = (slice(pad, -pad), slice(pad, -pad))
    keep, away = keep[inner], np.where(gap, 1e3, away)[inner].astype(np.float32)
    part = mix(art[here], INK, np.clip(22 * s - away + 0.5, 0, 1))
    part = mix(part, PAPER, np.clip(14 * s - away + 0.5, 0, 1))
    whole = np.zeros((h, w), np.float32)
    whole[here] = keep
    person = cutout.clean_colour(frame, whole)[here].astype(np.float32)
    art[here] = part + (person - part) * keep[..., None]
    if c.strength != 1:
        art = frame + (art - frame) * c.strength
    return np.clip(art, 0, 255).astype(np.uint8)


def flat(h, w, colour):
    return np.full((h, w, 3), colour, np.float32)


def canvas(art):
    return np.ascontiguousarray(np.clip(art, 0, 255).astype(np.uint8))


def grid(h, w):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    return y, x


def word_layer(text, size, colour):
    """Heavy lettering: colour, white rim, ink rim."""
    font, edge = fonts.load('noto', size), max(size // 9, 2)
    w, h = int(font.getlength(text)) + edge * 6, int(size * 1.35) + edge * 6
    image = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for width, ink in ((edge * 2, INK), (edge, PAPER), (0, colour)):
        draw.text((w / 2, h / 2), text, font=font, fill=(*ink, 255), anchor='mm', stroke_width=width, stroke_fill=(*ink, 255))
    return np.asarray(image)


def above(c, h, tall, fallback):
    """Middle line for lettering of this height: over the hair when the person is known, never off the picture."""
    if c.mask is not None:
        rows = np.flatnonzero((c.mask > 0.5).mean(1) > 0.02)
        if len(rows):
            fallback = rows[0] - tall * 0.62
    return max(fallback, tall * 0.62)


def beside(cx, w, wide):
    """Middle of lettering this wide: over the person's head, never off the picture."""
    half = min(wide * 0.5 + w * 0.03, w * 0.5)
    return min(max(cx, half), w - half)


def paste(art, layer, x, y, scale, degrees):
    """Centre an RGBA layer at (x, y), scaled and turned."""
    h, w = art.shape[:2]
    turn = cv2.getRotationMatrix2D((layer.shape[1] / 2, layer.shape[0] / 2), degrees, scale)
    turn[:, 2] += (x - layer.shape[1] / 2, y - layer.shape[0] / 2)
    put = cv2.warpAffine(layer.astype(np.float32), turn, (w, h), flags=cv2.INTER_LINEAR)
    a = put[..., 3:] / 255
    return art * (1 - a) + put[..., :3] * a
