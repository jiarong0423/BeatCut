#!/usr/bin/env python3
"""畫圖工具：字型、筆、漸進。所有字、圖塊、線都記下來，版面才檢查得了。

質感：大色塊自動加柔影與淡漸層；Songti TC 當標題字（weight='Serif'）。
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS = 1920, 1080, 30
PAPER, INK, MUTED, FAINT = (241, 238, 232), (31, 30, 28), (112, 108, 102), (214, 209, 200)
ACCENT, DARK, MID, LIGHT = (178, 80, 46), (62, 60, 57), (134, 130, 123), (196, 190, 180)
WHITE, TINT = (251, 250, 247), (237, 219, 208)
SERIF = ('/System/Library/Fonts/Supplemental/Songti.ttc', 2)     # Songti TC Bold
SHADOW_AREA = 9000                  # 面積超過這個值的實心塊加影子
GRADIENT = {ACCENT, DARK, MID}

# 字型：Noto Sans TC（OFL 1.1，可商用），一個檔就有全部粗細。章節用的 Serif 在 Mac 上是 Songti，沒有就用 Noto 粗體。
NOTO_SANS = [Path(__file__).resolve().parents[1] / 'fonts' / 'NotoSansTC.ttf']
NOTO_WGHT = {'Regular': 400, 'Medium': 500, 'Semibold': 600, 'Bold': 700, 'Light': 300}

_fonts, _shadows = {}, {}


def _noto(size, weight):
    path = next(p for p in NOTO_SANS if p.is_file())
    f = ImageFont.truetype(str(path), size)
    f.set_variation_by_axes([NOTO_WGHT.get(weight, 400)])
    return f


def font(size, weight='Regular', scale=1):
    key = (size, weight, scale)
    if key not in _fonts:
        if weight == 'Serif':
            _fonts[key] = ImageFont.truetype(SERIF[0], size * scale, index=SERIF[1]) if Path(SERIF[0]).is_file() else _noto(size * scale, 'Bold')
        else:
            _fonts[key] = _noto(size * scale, weight)
    return _fonts[key]


def clamp(x, low=0.0, high=1.0):
    return min(max(x, low), high)


def ease(x):
    x = clamp(x)
    return x * x * (3 - 2 * x)


def out_back(x):
    """彈出：略微超過再回來。"""
    x = clamp(x)
    return 1 + 2.4 * (x - 1) ** 3 + 1.4 * (x - 1) ** 2


def span(u, start, end):
    """u 在 [start, end] 之間的緩動進度。"""
    return ease((u - start) / max(end - start, 1e-6))


def mix(a, b, k):
    k = clamp(k)
    return tuple(round(a[i] + (b[i] - a[i]) * k) for i in range(3))


def shadow_mask(width, height, radius, spread):
    """柔影遮罩（1/4 解析度模糊後放大），依尺寸快取。"""
    key = (width // 4, height // 4, radius // 4, spread)
    if key not in _shadows:
        if len(_shadows) > 600:
            _shadows.clear()
        w, h, r, m = max(width // 4, 1), max(height // 4, 1), radius // 4, max(spread // 4, 1)
        small = Image.new('L', (w + 2 * m, h + 2 * m), 0)
        ImageDraw.Draw(small).rounded_rectangle([m, m, m + w, m + h], radius=r, fill=62)
        small = small.filter(ImageFilter.GaussianBlur(m / 2.4))
        _shadows[key] = small.resize((width + 2 * spread, height + 2 * spread), Image.BILINEAR)
    return _shadows[key]


class Pen:
    """以 1920×1080 座標畫圖；scale=2 時超取樣。"""

    def __init__(self, scale=1, base=PAPER, size=(W, H)):
        self.s = scale
        self.image = Image.new('RGB', (size[0] * scale, size[1] * scale), base)
        self.draw = ImageDraw.Draw(self.image)
        self.boxes = []
        self.ops = []               # 依繪製順序：('text'|'fill'|'line'|'ring', …)

    def _p(self, values):
        return [v * self.s for v in values]

    def _shadow(self, box, radius):
        s = self.s
        width, height = round((box[2] - box[0]) * s), round((box[3] - box[1]) * s)
        spread = 22 * s
        mask = shadow_mask(width, height, round(radius * s), spread)
        self.image.paste((70, 52, 34), (round(box[0] * s) - spread, round(box[1] * s) - spread + 9 * s), mask)
        self.draw = ImageDraw.Draw(self.image)

    def rect(self, box, fill=None, radius=0, outline=None, width=1):
        x0, y0, x1, y1 = box
        if x1 - x0 < 0.5 or y1 - y0 < 0.5:
            return
        big = fill is not None and fill != PAPER and (x1 - x0) * (y1 - y0) >= SHADOW_AREA and fill != TINT
        if big:
            self._shadow(box, radius)
        if big and fill in GRADIENT:
            s = self.s
            size = (max(1, round((x1 - x0) * s)), max(1, round((y1 - y0) * s)))
            top, bottom = mix(fill, (255, 255, 255), 0.11), mix(fill, (0, 0, 0), 0.10)
            column = Image.new('RGB', (1, 2))
            column.putpixel((0, 0), top)
            column.putpixel((0, 1), bottom)
            paint = column.resize(size, Image.BILINEAR)
            mask = Image.new('L', size, 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius=radius * s, fill=255)
            self.image.paste(paint, (round(x0 * s), round(y0 * s)), mask)
            self.draw = ImageDraw.Draw(self.image)
            if outline is not None:
                self.draw.rounded_rectangle(self._p(box), radius=radius * s, outline=outline,
                                            width=max(1, round(width * s)))
        else:
            self.draw.rounded_rectangle(self._p(box), radius=radius * self.s, fill=fill, outline=outline,
                                        width=max(1, round(width * self.s)))
        if fill is not None:
            self.ops.append(('fill', (x0, y0, x1, y1)))
        elif outline is not None:
            for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
                self.ops.append(('line', a, b, width))

    def line(self, points, fill, width=2):
        if len(points) > 1:
            self.draw.line([(x * self.s, y * self.s) for x, y in points], fill=fill,
                           width=max(1, round(width * self.s)), joint='curve')
            for a, b in zip(points, points[1:]):
                self.ops.append(('line', a, b, width))

    def arc(self, x, y, radius, start, end, fill, width):
        if end - start < 0.5:
            return
        self.draw.arc(self._p((x - radius, y - radius, x + radius, y + radius)), start, end, fill=fill,
                      width=round(width * self.s))
        self.ops.append(('ring', (x, y), radius - width, radius))

    def arrow(self, a, b, k, fill, width=3, head=13):
        if k <= 0:
            return
        k = clamp(k)
        end = (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)
        self.line([a, end], fill, width)
        angle = math.atan2(b[1] - a[1], b[0] - a[0])
        wing = [(end[0] - head * math.cos(angle + d), end[1] - head * math.sin(angle + d)) for d in (0.5, -0.5)]
        self.draw.polygon([(x * self.s, y * self.s) for x, y in [end] + wing], fill=fill)

    def width_of(self, string, size, weight='Regular'):
        return self.draw.textlength(string, font=font(size, weight, self.s)) / self.s

    def measure(self, x, y, string, size, weight='Regular', anchor='la'):
        f = font(size, weight, self.s)
        return tuple(v / self.s for v in self.draw.textbbox((x * self.s, y * self.s), string, font=f, anchor=anchor))

    def text(self, x, y, string, size, weight='Regular', fill=INK, anchor='la', track=True):
        if not string:
            return (x, y, x, y)
        f = font(size, weight, self.s)
        self.draw.text((x * self.s, y * self.s), string, font=f, fill=fill, anchor=anchor)
        box = self.measure(x, y, string, size, weight, anchor)
        if track:
            self.boxes.append((string, box))
            self.ops.append(('text', box, string))
        return box

    def paste(self, picture, x, y):
        """貼點陣圖（座標與大小用 1920×1080）。"""
        if self.s != 1:
            picture = picture.resize((picture.width * self.s, picture.height * self.s), Image.BICUBIC)
        self.image.paste(picture, (round(x * self.s), round(y * self.s)),
                         picture if picture.mode == 'RGBA' else None)
        self.draw = ImageDraw.Draw(self.image)
