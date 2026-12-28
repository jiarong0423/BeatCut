#!/usr/bin/env python3
"""內建圖卡的科技控制台風畫法：同一份卡片資料，16:9 與 9:16 各自排版（不是把橫的縮進直的）。

draw(card, shown, layout, accent) → RGBA 圖層，蓋在 reframe.Console 的背景上。
shown＝每一項目前的不透明度（順序同 rank_cards.items_of），只淡入，不彈、不動。
"""
import json
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

import reframe
from reframe import DIM, WHITE, draw_text, fit_lines, text_width

CANVAS = Path(__file__).resolve().parent.parent / 'canvas'
ICONS = CANVAS / 'rank_data' / 'icons'
FILL, EDGE = (14, 23, 40, 238), (170, 195, 230, 60)
TONES = {'red': (255, 122, 108), 'green': (102, 220, 140), 'gold': (255, 196, 90)}


@lru_cache(maxsize=96)
def picture(name, size):
    path = ICONS / f'{name}.png'
    if not path.is_file():
        return None
    image = Image.open(path).convert('RGBA')
    image = image.crop(image.getbbox())
    scale = size / max(image.size)
    return image.resize((max(int(image.width * scale), 1), max(int(image.height * scale), 1)), Image.LANCZOS)


class Board:
    """一張卡的畫布。part(k) 之間畫的東西整塊用 k 淡入。"""

    def __init__(self, layout, accent):
        self.l, self.u, self.accent = layout, layout.u, accent
        self.image = Image.new('RGBA', (layout.w, layout.h), (0, 0, 0, 0))
        u = self.u
        if layout.tall:                                  # 內容區：進度條與字幕之間
            self.x0, self.x1 = 70 * u, layout.w - 70 * u
            self.y0, self.y1 = layout.steps_y + 110 * u, layout.h * 0.70
        else:
            self.x0, self.x1 = 130 * u, layout.w - 130 * u
            self.y0, self.y1 = layout.steps_y + 76 * u, layout.h * 0.80
        self.cx = layout.w / 2

    def part(self, k, paint):
        if k <= 0.02:
            return
        layer = Image.new('RGBA', self.image.size, (0, 0, 0, 0))
        paint(layer, ImageDraw.Draw(layer))
        if k < 1:
            layer.putalpha(layer.getchannel('A').point(lambda v: int(v * k)))
        self.image.alpha_composite(layer)

    def text(self, layer, xy, string, size, fill=WHITE, limit=None, key='noto', lines=1, anchor='mm', marked=()):
        """一段字（自動縮字、換行、不出界）；回傳實際佔的高度。"""
        if not string:
            return 0
        limit = limit or self.x1 - self.x0
        rows, size = fit_lines(string, key, size * self.u, limit, lines, int(20 * self.u))
        x, y = xy
        y -= (len(rows) - 1) * size * 0.64
        for row in rows:
            draw_text(layer, (x, y), row, key, size, tuple(fill) + (255,), marked, self.accent + (255,), anchor=anchor)
            y += size * 1.28
        return len(rows) * size * 1.28

    def box(self, layer, rect, edge, strong=False, radius=18):
        u = self.u
        shade = Image.new('RGBA', layer.size, (0, 0, 0, 0))
        x0, y0, x1, y1 = rect
        ImageDraw.Draw(shade).rounded_rectangle([x0 + 6 * u, y0 + 14 * u, x1 + 6 * u, y1 + 14 * u], radius * u, fill=(3, 8, 16, 120))
        pad = 40 * u
        region = (max(int(x0 - pad), 0), max(int(y0 - pad), 0), min(int(x1 + pad), layer.width), min(int(y1 + pad), layer.height))
        layer.alpha_composite(shade.crop(region).filter(ImageFilter.GaussianBlur(12 * u)), region[:2])
        ImageDraw.Draw(layer).rounded_rectangle(rect, radius * u, fill=FILL, outline=tuple(edge) + (255 if strong else 120,),
                                               width=max(int((4 if strong else 2) * u), 1))

    def corners(self, layer, rect):
        u, pen = self.u, ImageDraw.Draw(layer)
        x0, y0, x1, y1 = rect
        for x, y, dx, dy in ((x0 - 10 * u, y0 - 10 * u, 1, 1), (x1 + 10 * u, y1 + 10 * u, -1, -1)):
            pen.line([x, y, x + dx * 34 * u, y], fill=self.accent + (255,), width=max(int(3 * u), 2))
            pen.line([x, y, x, y + dy * 34 * u], fill=self.accent + (255,), width=max(int(3 * u), 2))

    def icon(self, layer, name, cx, cy, size):
        image = picture(name, int(size * self.u)) if name else None
        if image:
            layer.alpha_composite(image, (int(cx - image.width / 2), int(cy - image.height / 2)))

    def chip(self, layer, cx, cy, string, size=38, colour=None, limit=None):
        u, colour = self.u, colour or self.accent
        px = size * u
        limit = limit or (self.x1 - self.x0)
        while px > 18 * u and text_width(string, 'noto', px) + 44 * u > limit:
            px -= 2
        w, h = text_width(string, 'noto', px) + 44 * u, px + 30 * u
        ImageDraw.Draw(layer).rounded_rectangle([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], 12 * u,
                                               fill=tuple(colour) + (38,), outline=tuple(colour) + (220,), width=max(int(2 * u), 1))
        draw_text(layer, (cx, cy), string, 'noto', px, WHITE + (255,))
        return w

    def title(self, string, k):
        """卡片標題；回傳標題下緣。"""
        u = self.u
        bottom = self.y0 + (150 if self.l.tall else 104) * u

        def paint(layer, pen):
            self.text(layer, (self.cx, self.y0 + (62 if self.l.tall else 42) * u), string, 70 if self.l.tall else 62,
                      self.accent, lines=2 if self.l.tall else 1)
            y = bottom - 8 * u
            pen.line([self.cx - 70 * u, y, self.cx + 70 * u, y], fill=self.accent + (200,), width=max(int(4 * u), 2))
        self.part(k, paint)
        return bottom + 30 * u


def tone_of(board, item, default=None):
    tone = item.get('tone') if isinstance(item, dict) else None
    return TONES.get(tone, default or board.accent)


def label(item):
    return item['text'] if isinstance(item, dict) else item


def latest(shown):
    seen = [i for i, k in enumerate(shown) if k > 0.02]
    return seen[-1] if seen else -1


# ── 各版型 ────────────────────────────────────────────
def _name(b, card, shown):
    u, tall = b.u, b.l.tall
    mid = (b.y0 + b.y1) / 2

    def head(layer, pen):
        b.icon(layer, card.get('icon'), b.cx, mid - (330 if tall else 270) * u, 190 if tall else 150)
        b.text(layer, (b.cx, mid - (160 if tall else 140) * u), card.get('owner', ''), 46, DIM, key='pixel')
        b.text(layer, (b.cx, mid - 10 * u), card['name'], 160, WHITE, key='noto', lines=2 if tall else 1)
        pen.line([b.cx - 260 * u, mid + 110 * u, b.cx + 260 * u, mid + 110 * u], fill=b.accent + (255,), width=max(int(4 * u), 2))
    b.part(shown[0], head)
    chips = [label(c) for c in card.get('chips', [])]
    limit = (b.x1 - b.x0) / max(len(chips), 1) - 30 * u
    widths = [min(text_width(c, 'noto', 42 * u) + 44 * u, limit) for c in chips]
    x = b.cx - (sum(widths) + 30 * u * (len(chips) - 1)) / 2
    for i, text in enumerate(chips):
        centre = x + widths[i] / 2
        b.part(shown[i + 1], lambda layer, pen: b.chip(layer, centre, mid + (220 if tall else 200) * u, text, 42, limit=limit))
        x += widths[i] + 30 * u


def _number(b, card, shown):
    u, tall = b.u, b.l.tall
    top = b.title(card.get('title', ''), shown[0])
    lines = card.get('lines', [])
    if tall:
        panel = (b.x0, top + 40 * u, b.x1, top + 760 * u)
        big_xy, icon_xy, note_top = (b.cx, top + 540 * u), (b.cx, top + 210 * u), panel[3] + 90 * u
    else:
        panel = (b.cx - 620 * u, top + 10 * u, b.cx + 620 * u, b.y1 - 190 * u)
        big_xy = (b.cx + (130 if card.get('icon') else 0) * u, (panel[1] + panel[3]) / 2 + 40 * u)
        icon_xy, note_top = (panel[0] + 150 * u, big_xy[1]), panel[3] + 70 * u

    def head(layer, pen):
        b.box(layer, panel, b.accent)
        b.corners(layer, panel)
        b.text(layer, (big_xy[0], big_xy[1] - 150 * u), card.get('label', ''), 46, DIM, panel[2] - panel[0] - 80 * u)
        b.icon(layer, card.get('icon'), icon_xy[0], icon_xy[1], 190 if tall else 200)
        b.text(layer, (big_xy[0], big_xy[1] + 20 * u), card['big'], 230 if tall else 240, b.accent,
               panel[2] - panel[0] - (110 if tall else 480) * u, key='dela')
    b.part(shown[0], head)
    for i, line in enumerate(lines):
        b.part(shown[i + 1], lambda layer, pen: b.text(layer, (b.cx, note_top + i * 92 * u), label(line), 58 if i == 0 else 40,
                                                        WHITE if i == 0 else DIM, lines=2))


def _word(b, card, shown):
    u, tall = b.u, b.l.tall
    top = b.title(card.get('title', ''), shown[0])
    colour = TONES.get(card.get('tone', 'red'), b.accent)
    height = (520 if tall else 320) * u
    panel = (b.x0 + (0 if tall else 200 * u), top + (50 if tall else 20) * u, b.x1 - (0 if tall else 200 * u), 0)
    panel = panel[:3] + (panel[1] + height,)

    def head(layer, pen):
        b.box(layer, panel, colour, True)
        b.corners(layer, panel)
        has = bool(card.get('icon'))
        if tall:
            b.icon(layer, card.get('icon'), b.cx, panel[1] + 170 * u, 200)
            b.text(layer, (b.cx, panel[1] + (370 if has else 260) * u), card['big'], 140, colour, panel[2] - panel[0] - 80 * u, lines=2)
        else:
            b.icon(layer, card.get('icon'), panel[0] + 160 * u, (panel[1] + panel[3]) / 2, 170)
            b.text(layer, (b.cx + (110 if has else 0) * u, (panel[1] + panel[3]) / 2), card['big'], 140, colour,
                   panel[2] - panel[0] - (400 if has else 120) * u, lines=2)
    b.part(shown[0], head)
    for i, line in enumerate(card.get('lines', [])):
        b.part(shown[i + 1], lambda layer, pen: b.text(layer, (b.cx, panel[3] + (90 + i * 96) * u), label(line),
                                                        56 if i == 0 else 40, WHITE if i == 0 else DIM, lines=2))


def _cell(b, layer, rect, item, strong, number=None):
    """一格：圖示、編號、標題、副標。寬的格子圖示放左邊，高的放上面。"""
    u = b.u
    x0, y0, x1, y1 = rect
    colour = tone_of(b, item)
    b.box(layer, rect, colour, strong)
    head = item.get('head') or item.get('text', '')
    sub = item.get('sub', '')
    head_colour = colour if item.get('tone') in TONES else WHITE
    wide = (x1 - x0) > (y1 - y0) * 1.8
    if number is not None:
        draw_text(layer, (x0 + 34 * u, y0 + 36 * u), str(number), 'pixel', 40 * u, (colour if strong else DIM) + (255,))
    if wide:
        left = x0 + (170 if item.get('icon') else 70) * u
        b.icon(layer, item.get('icon'), x0 + 96 * u, (y0 + y1) / 2, 100)
        centre = (left + x1) / 2
        b.text(layer, (centre, (y0 + y1) / 2 - (30 * u if sub else 0)), head, 60, head_colour, x1 - left - 40 * u)
        b.text(layer, (centre, (y0 + y1) / 2 + 48 * u), sub, 36, DIM, x1 - left - 40 * u)
    else:
        size = min(150 * u, (y1 - y0) * 0.36)
        cy = y0 + (y1 - y0) * 0.33
        b.icon(layer, item.get('icon'), (x0 + x1) / 2, cy, size / u)
        base = cy + size / 2 + 62 * u if item.get('icon') else (y0 + y1) / 2 - (30 * u if sub else 0)
        used = b.text(layer, ((x0 + x1) / 2, base), head, 62, head_colour, x1 - x0 - 40 * u, lines=2)
        b.text(layer, ((x0 + x1) / 2, base + used * 0.5 + 46 * u), sub, 36, DIM, x1 - x0 - 40 * u, lines=2)


def _tiles(b, card, shown):
    u, tall = b.u, b.l.tall
    top = b.title(card.get('title', ''), shown[0])
    tiles, chips = card['tiles'], card.get('chips', [])
    bottom = b.y1 - (130 if chips else 0) * u
    count, gap = len(tiles), 28 * u
    for i, tile in enumerate(tiles):
        if tall:
            h = min((bottom - top - gap * (count - 1)) / count, 300 * u)
            y = top + i * (h + gap)
            rect = (b.x0, y, b.x1, y + h)
        else:
            w = (b.x1 - b.x0 - gap * (count - 1)) / count
            x = b.x0 + i * (w + gap)
            rect = (x, top + 20 * u, x + w, bottom - 20 * u)
        b.part(shown[i], lambda layer, pen: _cell(b, layer, rect, tile, i == latest(shown)))
    for j, chip in enumerate(chips):
        step = (b.x1 - b.x0) / len(chips)
        b.part(shown[count + j], lambda layer, pen: b.chip(layer, b.x0 + step * (j + 0.5), b.y1 - 50 * u, label(chip), 40,
                                                            limit=step - 20 * u))


def _compare(b, card, shown):
    u, tall = b.u, b.l.tall
    top = b.title(card.get('title', ''), shown[0])
    index, newest = 0, latest(shown)
    for n, side in enumerate((card['left'], card['right'])):
        first, k = index, shown[index]
        index += 1
        last = first + sum(isinstance(line, dict) for line in side['lines'])
        colour = TONES.get(side.get('tone'), b.accent)
        if tall:
            h = (b.y1 - top - 30 * u) / 2
            rect = (b.x0, top + n * (h + 30 * u), b.x1, top + n * (h + 30 * u) + h)
        else:
            w = (b.x1 - b.x0 - 50 * u) / 2
            rect = (b.x0 + n * (w + 50 * u), top + 20 * u, b.x0 + n * (w + 50 * u) + w, b.y1 - 20 * u)
        mid = (rect[0] + rect[2]) / 2

        def head(layer, pen):
            b.box(layer, rect, colour, first <= newest <= last)
            b.icon(layer, side.get('icon'), rect[0] + 86 * u, rect[1] + 90 * u, 90)
            b.text(layer, (mid + (50 * u if side.get('icon') else 0), rect[1] + 90 * u), side['head'], 66,
                   colour if side.get('tone') in TONES else WHITE, rect[2] - rect[0] - 230 * u)
            pen.line([rect[0] + 40 * u, rect[1] + 172 * u, rect[2] - 40 * u, rect[1] + 172 * u], fill=EDGE, width=max(int(2 * u), 1))
        b.part(k, head)
        lines = side['lines']
        centre = (rect[1] + 172 * u + rect[3]) / 2
        for j, line in enumerate(lines):
            alpha = k
            if isinstance(line, dict):
                alpha = shown[index]
                index += 1
            y = centre + (j - (len(lines) - 1) / 2) * 88 * u
            b.part(alpha, lambda layer, pen: b.text(layer, (mid, y), label(line), 50, WHITE, rect[2] - rect[0] - 60 * u))


def _flow(b, card, shown):
    u, tall = b.u, b.l.tall
    top = b.title(card.get('title', ''), shown[0])
    steps = card['steps']
    count = len(steps)
    gap = (64 if tall else 80) * u
    for i, step in enumerate(steps):
        if tall:
            h = min((b.y1 - top - gap * (count - 1)) / count, 260 * u)
            start = top + (b.y1 - top - (h * count + gap * (count - 1))) / 2
            y = start + i * (h + gap)
            rect = (b.x0, y, b.x1, y + h)
        else:
            w = (b.x1 - b.x0 - gap * (count - 1)) / count
            x = b.x0 + i * (w + gap)
            rect = (x, top + 60 * u, x + w, b.y1 - 40 * u)

        def paint(layer, pen):
            _cell(b, layer, rect, step, i == latest(shown), i + 1)
            if i:
                if tall:
                    cx, cy = b.cx, rect[1] - gap / 2
                    pen.polygon([(cx - 24 * u, cy - 12 * u), (cx + 24 * u, cy - 12 * u), (cx, cy + 16 * u)], fill=b.accent + (255,))
                else:
                    cx, cy = rect[0] - gap / 2, (rect[1] + rect[3]) / 2
                    pen.polygon([(cx - 12 * u, cy - 24 * u), (cx + 16 * u, cy), (cx - 12 * u, cy + 24 * u)], fill=b.accent + (255,))
        b.part(shown[i], paint)


def _list(b, card, shown):
    u, tall = b.u, b.l.tall
    top = b.title(card.get('title', ''), shown[0])
    rows = card['rows']
    gap = 20 * u
    h = min((b.y1 - top - gap * (len(rows) - 1)) / len(rows), (190 if tall else 100) * u)
    x0, x1 = (b.x0, b.x1) if tall else (b.cx - 620 * u, b.cx + 620 * u)
    for i, row in enumerate(rows):
        y = top + i * (h + gap)
        strong = i == latest(shown)

        def paint(layer, pen):
            b.box(layer, (x0, y, x1, y + h), b.accent, strong, 14)
            draw_text(layer, (x0 + 90 * u, y + h / 2), f"NO.{row['rank']}", 'dela', 40 * u,
                      (b.accent if strong else DIM) + (255,))
            b.text(layer, ((x0 + 180 * u + x1) / 2, y + h / 2), row['name'], 54, WHITE, x1 - x0 - 240 * u)
        b.part(shown[i], paint)


def _window(b, title, rect, k):
    def paint(layer, pen):
        u = b.u
        x0, y0, x1, y1 = rect
        b.box(layer, rect, b.accent)
        b.corners(layer, rect)
        pen.line([x0 + 2, y0 + 58 * u, x1 - 2, y0 + 58 * u], fill=EDGE, width=max(int(2 * u), 1))
        for i, dot in enumerate(((255, 98, 92), (255, 190, 60), (60, 200, 90))):
            pen.ellipse([x0 + (22 + i * 28) * u, y0 + 22 * u, x0 + (38 + i * 28) * u, y0 + 38 * u], fill=dot + (255,))
        b.text(layer, ((x0 + x1) / 2, y0 + 30 * u), title, 28, DIM, x1 - x0 - 200 * u)
    b.part(k, paint)


def _screen(b, card, shown):
    """示意畫面：終端機、檔案樹、表格、文件、長條、介面長出來。"""
    u, tall = b.u, b.l.tall
    top = b.title(card.get('title', ''), shown[0])
    kind, lines = card.get('kind', 'doc'), card['lines']
    rect = (b.x0, top + 10 * u, b.x1, b.y1) if tall else (b.cx - 660 * u, top, b.cx + 660 * u, b.y1)
    _window(b, card.get('window', ''), rect, shown[0])
    x0, y0, x1, y1 = rect
    y0 += 58 * u
    count = len(lines) + (1 if kind == 'table' else 0)
    step = min((y1 - y0 - 40 * u) / max(count, 1), (190 if tall else 112) * u)
    start = y0 + (y1 - y0 - step * count) / 2 + step / 2
    newest = latest(shown)
    if kind == 'table':
        columns = card.get('columns', [])
        width = (x1 - x0 - 60 * u) / max(len(columns), 1)

        def header(layer, pen):
            for c, name in enumerate(columns):
                b.text(layer, (x0 + 30 * u + width * (c + 0.5), start), name, 38, DIM, width - 16 * u)
            pen.line([x0 + 30 * u, start + step / 2, x1 - 30 * u, start + step / 2], fill=b.accent + (140,), width=max(int(2 * u), 1))
        b.part(shown[0], header)
    if kind == 'build':                                   # 介面一塊一塊長出來
        inner = (x0 + 40 * u, y0 + 30 * u, x1 - 40 * u, y1 - 40 * u)
        ix0, iy0, ix1, iy1 = inner
        height = iy1 - iy0
        slots = [(ix0, iy0, ix1, iy0 + height * 0.14),
                 (ix0, iy0 + height * 0.18, ix0 + (ix1 - ix0) * 0.28, iy1),
                 (ix0 + (ix1 - ix0) * 0.31, iy0 + height * 0.18, ix1, iy0 + height * 0.52),
                 (ix0 + (ix1 - ix0) * 0.31, iy0 + height * 0.56, ix1, iy1)]
        for i, line in enumerate(lines):
            slot = slots[i % len(slots)]

            def block(layer, pen):
                pen.rounded_rectangle(slot, 14 * u, fill=b.accent + (30,), outline=b.accent + (255 if i == newest else 110,),
                                      width=max(int(3 * u), 1))
                b.text(layer, ((slot[0] + slot[2]) / 2, (slot[1] + slot[3]) / 2), label(line), 46, WHITE, slot[2] - slot[0] - 30 * u)
            b.part(shown[i], block)
        return
    for i, line in enumerate(lines):
        y = start + (i + (1 if kind == 'table' else 0)) * step
        item = line if isinstance(line, dict) else {'text': line}
        colour = tone_of(b, item)

        def row(layer, pen):
            if i == newest:
                pen.rounded_rectangle([x0 + 18 * u, y - step * 0.44, x1 - 18 * u, y + step * 0.44], 12 * u, fill=b.accent + (28,))
                pen.rectangle([x0 + 18 * u, y - step * 0.3, x0 + 24 * u, y + step * 0.3], fill=b.accent + (255,))
            if kind == 'table':
                cells = item.get('cells', [])
                width = (x1 - x0 - 60 * u) / max(len(cells), 1)
                for c, cell in enumerate(cells):
                    b.text(layer, (x0 + 30 * u + width * (c + 0.5), y), cell, 40, TONES['green'] if c == 1 else WHITE, width - 16 * u)
                return
            if kind == 'bars':
                b.icon(layer, item.get('icon'), x0 + 96 * u, y, 76)
                left = x0 + 180 * u
                b.text(layer, (left, y - 26 * u), item.get('text', ''), 40, WHITE, x1 - left - 60 * u, anchor='lm')
                bar = (left, y + 18 * u, x1 - 60 * u, y + 46 * u)
                pen.rounded_rectangle(bar, 14 * u, fill=(170, 195, 230, 46))
                end = bar[0] + (bar[2] - bar[0]) * min(max(float(item.get('fill', 0.5)), 0.03), 1.0)
                pen.rounded_rectangle((bar[0], bar[1], end, bar[3]), 14 * u, fill=tuple(colour) + (255,))
                return
            left = x0 + (60 + 56 * item.get('depth', 0)) * u
            if kind == 'terminal':
                command = item.get('command')
                draw_text(layer, (left, y), '$' if command else '>', 'pixel', 40 * u, b.accent + (255,), anchor='lm')
                left += 56 * u
            elif item.get('icon'):
                b.icon(layer, item['icon'], left + 32 * u, y, 62)
                left += 90 * u
            elif kind == 'files' and item.get('depth'):
                pen.line([left - 26 * u, y, left - 8 * u, y], fill=DIM + (160,), width=max(int(2 * u), 1))
            shade = colour if item.get('tone') in TONES else WHITE
            b.text(layer, (left, y), item.get('text', ''), 50, shade, x1 - left - 50 * u, lines=2 if tall else 1, anchor='lm')
        b.part(shown[i], row)


DRAW = {'name': _name, 'number': _number, 'word': _word, 'tiles': _tiles, 'compare': _compare, 'flow': _flow,
        'list': _list, 'screen': _screen}


_BOX = {}


def box_of(card, template, count, layout, accent):
    """「全部出現」時圖卡佔的框；位置和大小用它算，項目陸續出現時不會跳。"""
    key = (json.dumps(card, ensure_ascii=False, sort_keys=True), template, layout.w, layout.h)
    if key not in _BOX:
        board = Board(layout, accent)
        DRAW[template](board, card, [1.0] * count)
        _BOX[key] = board.image.getbbox()
    return _BOX[key]


def draw(card, template, shown, layout, accent, area=None):
    """card＝卡片資料；template＝版型（rank_cards.route(card)['template']）。
    area＝(x0, y0, x1, y1) 圖卡能用的範圍（人物佔掉的地方不放）；放不下就整塊等比縮小。
    """
    if template not in DRAW:
        raise ValueError(f'控制台風沒有這個版型：{template}')
    board = Board(layout, accent)
    DRAW[template](board, card, shown)
    full = box_of(card, template, len(shown), layout, accent)
    if not full:
        return board.image
    x0, y0, x1, y1 = area or (0, board.y0, layout.w, board.y1)
    width, height = full[2] - full[0], full[3] - full[1]
    scale = min((x1 - x0) / width, (y1 - y0) / height, 1.0)
    size = (max(int(width * scale), 1), max(int(height * scale), 1))
    part = board.image.crop(full)
    if scale < 1:
        part = part.resize(size, Image.LANCZOS)
    moved = Image.new('RGBA', board.image.size, (0, 0, 0, 0))
    moved.paste(part, (int((x0 + x1 - size[0]) / 2), int((y0 + y1 - size[1]) / 2)))
    return moved


def reveal(rank, name, k, layout, accent, tag=''):
    """名次卡：NO.x 加名字。"""
    board = Board(layout, accent)
    u, cy = board.u, layout.h * 0.43

    def paint(layer, pen):
        draw_text(layer, (board.cx, cy - 230 * u), tag, 'pixel', 36 * u, DIM + (255,)) if tag else None
        draw_text(layer, (board.cx, cy - 20 * u), f'NO.{rank}', 'dela', (240 if layout.tall else 260) * u, accent + (255,), shadow=True)
        pen.line([board.cx - 280 * u, cy + 140 * u, board.cx + 280 * u, cy + 140 * u], fill=accent + (255,), width=max(int(4 * u), 2))
        board.text(layer, (board.cx, cy + 240 * u), name, 92, WHITE, lines=2)
    board.part(k, paint)
    return board.image
