#!/usr/bin/env python3
"""直橫版型引擎：把剪好的 16:9 成片（不含字幕）排成指定比例，套整套風格模板，字幕最後才燒。

用法：reframe.py plan.json
  plan = {"source", "out", "ratio": "寬:高", "height": 短邊像素, "fill": "auto|blur|black|crop|window",
          "overlays": [使用者疊的素材，秒], "substyle": 字幕樣式或 null,
          "segments": [[起格, 迄格, "video"|"card"]],   video＝實拍（直式時跟著人臉裁）；card＝圖卡（整張放得下，不裁）
          "events":   [[起格, 迄格, "字幕", ["重點詞"]]],
          "theme": {} 或 {"name": "console", "accent": "#48d6e8", "label": "左上字", "tag": "右上字",
                         "title": "開場大標", "chapters": [{"at": 秒, "mark": "NO.5", "name": "…"}],
                         "pages": [{"at": 秒, "seconds": 秒, "title": "…", "big": "…", "note": "…", "chips": ["…"]}]}}
畫面只用淡入，不彈跳、不抖動。
"""
import copy
import functools
import json
import logging
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import fonts
import inorder
import motion2d
import person
import tracking
import sound

log = logging.getLogger('studio.reframe')
FPS = 30
FADE = 6                      # 淡入格數
TITLE_SECONDS, CARD_SECONDS = 2.6, 1.3
ENCODE = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-threads', '4', '-pix_fmt', 'yuv420p']
WHITE, DIM = (238, 244, 252), (150, 166, 192)
DEFAULT_ACCENT = '#48d6e8'
THEMES = {'console': '科技控制台'}
FACE_STEP = 5                 # 每幾格找一次臉
FACE_MIN = 0.04               # 臉寬不到畫面 4% 不算人物（頭像、海報上的小臉）
ENOUGH = 0.3                  # 一段裡至少三成取樣看得到人，才走有人物那一路
HEAD_ROOM = 0.25              # 直式跟臉裁：頭頂上方至少留這麼多（畫面高的比例），不然有壓迫感
ZOOM_MIN = 0.84               # 為了留頭頂最多把人縮到這麼小


# ── 資料檢查 ──────────────────────────────────────────
def colour(value):
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', value or ''):
        raise ValueError(f'顏色要寫成 #RRGGBB：{value!r}')
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def clean_theme(value):
    """{}＝不套模板。其他欄位缺的補空字串，多的、型別錯的拒絕。"""
    if not value:
        return {}
    allowed = {'name', 'accent', 'label', 'tag', 'title', 'chapters', 'pages', 'person'}
    if set(value) - allowed or value.get('name') not in THEMES:
        raise ValueError(f'風格模板只有 {"、".join(THEMES)}，欄位只有 {"、".join(sorted(allowed))}')
    out = {'name': value['name'], 'accent': value.get('accent') or DEFAULT_ACCENT}
    colour(out['accent'])
    out['person'] = value.get('person') or 'ring'
    if out['person'] not in person.STYLES:
        raise ValueError(f'人物樣式只有 {"、".join(person.STYLES)}（{"、".join(person.STYLES.values())}）')
    for key, limit in (('label', 40), ('tag', 24), ('title', 60)):
        out[key] = str(value.get(key) or '')[:limit]
    out['chapters'] = sorted(({'at': max(float(c['at']), 0.0), 'mark': str(c.get('mark') or '')[:8], 'name': str(c.get('name') or '')[:40],
                               'seconds': max(float(c.get('seconds', CARD_SECONDS)), 0.0)}      # 0＝只上進度條，不出換段卡
                              for c in value.get('chapters') or []), key=lambda c: c['at'])[:24]
    out['pages'] = sorted(({'at': max(float(p['at']), 0.0), 'seconds': min(max(float(p.get('seconds') or 4), 1 / FPS), 600.0),
                            'title': str(p.get('title') or '')[:40], 'big': str(p.get('big') or '')[:12],
                            'note': str(p.get('note') or '')[:40], 'chips': [str(c)[:14] for c in p.get('chips') or []][:4],
                            'card': p['card'] if isinstance(p.get('card'), dict) else None,
                            'reveal': [int(p['reveal'][0]), str(p['reveal'][1])[:40]] if p.get('reveal') else None,
                            'times': [float(t) for t in p['times']] if p.get('times') else None,   # 每一項在卡內第幾秒出現
                            'offset': max(float(p.get('offset') or 0), 0.0), 'speed': max(float(p.get('speed', 1)), 0.0),
                            'line': str(p.get('line') or '')[:90]}                                    # 出處小字
                           for p in value.get('pages') or []), key=lambda p: p['at'])[:600]
    return out


# ── 人臉跟隨：每一格要裁哪裡 ──────────────────────────
def side_bars(bright):
    """bright＝每一直行在整段裡最亮到多少。4:3 的直播放進 16:9 會在左右補黑邊：回傳一邊補了幾格寬，沒補回 0。
    補的黑邊一定左右一樣寬；只有一邊暗是畫面本來就暗，不算。"""
    lit = np.flatnonzero(np.asarray(bright) > 24)
    if not len(lit):
        return 0
    left, right = int(lit[0]), len(bright) - 1 - int(lit[-1])
    return max(left, right) if min(left, right) > 0 and abs(left - right) <= max(6, len(bright) // 200) else 0


def crop_path(samples, frames, source_width, crop_width, fps=FPS, bars=0):
    """samples＝[(格, 臉中心 x 或 None)]。回傳長度 frames 的裁切中心 x；完全沒臉回 None。

    臉的位置變動小於死區就整段固定不動；超出才慢慢移過去（限速、限加速），不抖。
    中心永遠落在 [半個裁框, 原寬-半個裁框]，裁框不會超出原畫面；bars＝左右各補了多寬的黑邊，也不會切進黑邊。
    """
    found = [(f, x) for f, x in samples if x is not None]
    if not found or frames <= 0:
        return None
    low, high = bars + crop_width / 2, source_width - bars - crop_width / 2
    if low > high:                                            # 裁框比有畫面的地方還寬：放正中間
        low = high = source_width / 2
    target = np.interp(np.arange(frames), [f for f, _ in found], [x for _, x in found])
    window = max(int(fps * 0.6) | 1, 3)                       # 中位數濾掉單格誤判
    padded = np.pad(target, window // 2, mode='edge')
    target = np.median(np.lib.stride_tricks.sliding_window_view(padded, window), axis=1)[:frames]
    dead = crop_width * 0.16
    spread = np.percentile(target, 92) - np.percentile(target, 8)
    if spread <= dead:
        return np.full(frames, float(np.clip(np.median(target), low, high)))
    vmax, amax = crop_width * 0.5 / fps, crop_width * 0.8 / fps / fps
    out = np.empty(frames)
    at, speed = float(np.clip(np.median(target[:fps]), low, high)), 0.0
    goal = at
    for i in range(frames):
        ahead = float(np.clip(target[min(i + fps // 3, frames - 1)], low, high))
        if abs(ahead - goal) > dead:
            goal = ahead
        gap = goal - at
        want = np.sign(gap) * min(vmax, np.sqrt(2 * amax * abs(gap)))
        speed += float(np.clip(want - speed, -amax, amax))
        at = float(np.clip(at + speed, low, high))
        out[i] = at
    return out


def main_face(boxes, previous):
    """多張臉時挑一張：大的、而且離上一次近的。"""
    if not boxes:
        return None
    def score(box):
        x, area = (box[0] + box[2]) / 2, (box[2] - box[0]) * (box[3] - box[1])
        near = 1.0 if previous is None else 1.0 / (1.0 + abs(x - previous[0]) / 200)
        return area * near
    box = max(boxes, key=score)
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, box[2] - box[0])


# ── 排版小工具 ────────────────────────────────────────
def font(key, size):
    return fonts.load(key, int(size))


def text_width(text, key, size):
    return sum(font(k, size).getlength(part) for k, part in fonts.runs(key, text))


NO_HEAD = '的了嗎呢吧啊呀喔啦嘛，。、？！：；…」』）)'       # 不放在一行的開頭


@lru_cache(maxsize=512)
def good_cuts(text):
    """這句話從哪幾個字前面斷開不會把詞切開：詞的開頭，而且不拆「會不會」「有沒有」「長一點」、不拆數字和單位、助詞不放行首。"""
    import captions
    glued = {i + k for i in range(len(text) - 2) if text[i] == text[i + 2] and text[i + 1] in '不沒' for k in (1, 2)}
    glued |= {m.start() for m in re.finditer(r'一[點下些](?![都也])', text)}      # 「長一點」「等一下」跟著前面的字；「一點都不」是新的一段
    return tuple(c for c in sorted(captions.boundaries(text)) if 0 < c < len(text) and c not in glued
                 and text[c] not in NO_HEAD and not text[c - 1].isdigit())


def wrap(text, key, size, limit, lines=2):
    """斷行：英文與數字不拆開，兩行時從詞的開頭斷、兩行差不多長。放不進 lines 行回 None。"""
    pieces = re.findall(r'[A-Za-z0-9][A-Za-z0-9,.+%\-_/]*|\s+|.', text.strip())
    out, line = [], ''
    for piece in pieces:
        if not line or text_width(line + piece, key, size) <= limit:
            line += piece
        else:
            out.append(line.rstrip())
            line = piece.lstrip()
    out.append(line.rstrip())
    if len(out) > lines or any(text_width(row, key, size) > limit for row in out):
        return None
    if len(out) == 2 and ' ' in text.strip():                          # 有空格就從空格斷，一句話不會斷在詞中間
        whole = text.strip()
        rows = [(whole[:m.start()], whole[m.end():]) for m in re.finditer(r' +', whole)
                if not (whole[m.start() - 1].isdigit() or whole[m.end()].isdigit())]     # 「100 億」這種空格不算
        rows = [r for r in rows if all(text_width(row, key, size) <= limit for row in r)]
        if rows:
            return list(min(rows, key=lambda r: abs(len(r[0]) - len(r[1]))))
    if len(out) == 2:
        whole, at, edges = text.strip(), 0, set()
        for piece in pieces:
            edges.add(at)
            at += len(piece)
        rows = [(whole[:c].rstrip(), whole[c:].lstrip()) for c in good_cuts(whole) if c in edges]
        rows = [r for r in rows if all(text_width(row, key, size) <= limit for row in r)]
        if rows:
            return list(min(rows, key=lambda r: abs(text_width(r[0], key, size) - text_width(r[1], key, size))))
    if len(out) == 2 and text_width(out[1], key, size) < limit * 0.25 and len(pieces) > 6:   # 第二行只剩一兩個字就對半分
        half = len(text.strip()) / 2
        cuts, at = [], 0
        for piece in pieces[:-1]:
            at += len(piece)
            cuts.append(at)
        cut = min(cuts, key=lambda c: abs(c - half))
        rows = [text.strip()[:cut].rstrip(), text.strip()[cut:].lstrip()]
        if all(text_width(row, key, size) <= limit for row in rows):
            return rows
    return out


def fit_lines(text, key, size, limit, lines=2, floor=24):
    """縮字直到放得下；回傳（行、字級）。縮到底還放不下就截掉尾巴，絕不出界。"""
    while size > floor:
        rows = wrap(text, key, size, limit, lines)
        if rows:
            return rows, size
        size -= 2
    cut = text
    while cut and not wrap(cut + '…', key, floor, limit, lines):
        cut = cut[:-1]
    return wrap(cut + '…', key, floor, limit, lines), floor


def gold_of(text, words):
    """要標重點色的字元位置；沒指定就標第一個數字串或較長的英文詞。"""
    marked = set()
    for word in words or []:
        at = text.find(word)
        if at >= 0:
            marked.update(range(at, at + len(word)))
    if not marked:
        found = re.search(r'[+]?\d[\d,.]*%?|[A-Za-z]{3,}', text)
        if found:
            marked.update(range(*found.span()))
    return marked


def draw_text(layer, xy, text, key, size, fill, marked=(), accent=None, anchor='mm', shadow=False):
    """一行字（缺字自動換黑體）；marked 的字元用 accent。"""
    total = text_width(text, key, size)
    x, y = xy
    x -= total / 2 if anchor[0] == 'm' else total if anchor[0] == 'r' else 0
    parts, index = [], 0
    for k, run in fonts.runs(key, text):
        for ch in run:
            use = accent if index in marked else fill
            if parts and parts[-1][0] == k and parts[-1][2] == use:
                parts[-1][1] += ch
            else:
                parts.append([k, ch, use])
            index += 1
    if shadow:
        shade = Image.new('RGBA', layer.size, (0, 0, 0, 0))
        pen, at = ImageDraw.Draw(shade), x
        for k, part, _ in parts:
            pen.text((at, y + size * 0.05), part, font=font(k, size), fill=(3, 8, 16, 235), anchor='lm',
                     stroke_width=max(int(size * 0.07), 2), stroke_fill=(3, 8, 16, 235))
            at += font(k, size).getlength(part)
        box = shade.getbbox()
        if box:
            pad = int(size * 0.2)
            box = (max(box[0] - pad, 0), max(box[1] - pad, 0), min(box[2] + pad, layer.width), min(box[3] + pad, layer.height))
            layer.alpha_composite(shade.crop(box).filter(ImageFilter.GaussianBlur(size * 0.05)), box[:2])
    pen = ImageDraw.Draw(layer)
    for k, part, use in parts:
        pen.text((x, y), part, font=font(k, size), fill=use, anchor='lm')
        x += font(k, size).getlength(part)


class Sprite:
    """一塊疊在畫面上的圖：先算好預乘色，之後每格只混自己的範圍。"""

    def __init__(self, layer):
        box = layer.getbbox()
        self.box = box
        if box:
            data = np.asarray(layer.crop(box), dtype=np.uint16)
            self.alpha = data[..., 3:4].copy()
            self.colour = data[..., :3] * self.alpha

    def on(self, frame, strength=1.0):
        if not self.box or strength <= 0:
            return
        x0, y0, x1, y1 = self.box
        area = frame[y0:y1, x0:x1].astype(np.uint16)
        k = int(round(min(strength, 1.0) * 256))
        alpha = (self.alpha * k) >> 8
        colour = self.colour if k >= 256 else ((self.colour.astype(np.uint32) * k) >> 8).astype(np.uint16)
        frame[y0:y1, x0:x1] = ((area * (255 - alpha) + colour + 127) // 255).astype(np.uint8)


# ── 版面 ──────────────────────────────────────────────
class Layout:
    """某個比例的位置表。所有框都在畫面內；直式字幕中心落在高度 72%～80%。"""

    def __init__(self, width, height):
        self.w, self.h = width, height
        self.u = min(width, height) / 1080                      # 尺寸單位
        self.tall = height > width
        u = self.u
        if self.tall:
            self.caption_y, self.caption_size = height * 0.758, 80 * u
        else:
            self.caption_y, self.caption_size = height * (0.86 if width / height > 1.5 else 0.82), 62 * u
        self.margin = 26 * u
        self.steps_y = (118 if self.tall else 84) * u
        self.pip = (width - 190 * u, (330 if self.tall else 290) * u, (118 if self.tall else 128) * u)
        if self.tall:
            self.panel = (70 * u, max(500 * u, height * 0.26), width - 70 * u, height * 0.67)
        else:
            self.panel = (width * 0.20, 220 * u, width * 0.76, height * 0.77)
        card_w = width - 60 * u if self.tall or width / height < 1.5 else width
        card_h = card_w * 9 / 16
        card_w, card_h = int(card_w) // 2 * 2, int(min(card_h, height)) // 2 * 2
        top = min(max(int(height * 0.44 - card_h / 2), 0), height - card_h)
        self.card = (int((width - card_w) / 2), top, card_w, card_h)


class Window:
    """直播小窗：深色透視格線當底，人放在圓角白框裡；標題放框上面、字幕放框下面，都不壓到人。"""

    @staticmethod
    def place(layout):
        """小窗在畫面上的框 (左, 上, 寬, 高)。"""
        w, h, u = layout.w, layout.h, layout.u
        top, tall = (0.27, 0.42) if h > w * 1.5 else (0.18, 0.5) if layout.tall else (0.2, 0.54)
        side = int((60 if layout.tall else 90) * u)
        return side, int(h * top), (w - side * 2) // 2 * 2, int(h * tall) // 2 * 2

    def __init__(self, layout):
        import cv2
        w, h, u = layout.w, layout.h, layout.u
        self.box = self.place(layout)
        top, tall = self.box[1] / h, self.box[3] / h
        k = np.linspace(-1, 1, h, dtype=np.float32)[:, None] ** 2 * 0.6 + np.linspace(-1, 1, w, dtype=np.float32)[None] ** 2 * 0.4
        base = (np.float32((34, 36, 44)) * (1 - 0.7 * k[..., None])).astype(np.uint8)
        lines = np.zeros((h, w), np.uint8)
        cx, cy = w / 2, h * (top + tall / 2)
        for n in range(-14, 15):                                      # 往框後面收的格線
            cv2.line(lines, (int(cx + n * 60 * u), int(cy)), (int(cx + n * 330 * u), h), 255, max(round(2 * u), 1), cv2.LINE_AA)
            cv2.line(lines, (int(cx + n * 60 * u), int(cy)), (int(cx + n * 330 * u), 0), 255, max(round(2 * u), 1), cv2.LINE_AA)
        for n in range(1, 14):
            step = (n / 13) ** 1.6
            for y in (cy + (h - cy) * step, cy - cy * step):
                cv2.line(lines, (0, int(y)), (w, int(y)), 255, max(round(2 * u), 1), cv2.LINE_AA)
        base = base.astype(np.float32) + (lines.astype(np.float32) / 255 * (0.1 + 0.16 * (1 - np.clip(k, 0, 1))))[..., None] * 150
        x, y, bw, bh = self.box
        radius, rim = int(26 * u), max(round(7 * u), 2)
        frame = Image.new('L', (w, h))
        ImageDraw.Draw(frame).rounded_rectangle((x - rim, y - rim, x + bw + rim, y + bh + rim), radius + rim, fill=255)
        frame = np.asarray(frame, np.float32)
        glow = cv2.GaussianBlur(frame, (0, 0), 16 * u)[..., None] / 255
        base = base + (np.float32((226, 232, 240)) - base) * glow * 0.4
        self.back = np.clip(base + (np.float32((250, 250, 250)) - base) * frame[..., None] / 255, 0, 255).astype(np.uint8)
        hole = Image.new('L', (bw * 2, bh * 2))
        ImageDraw.Draw(hole).rounded_rectangle((0, 0, bw * 2 - 1, bh * 2 - 1), radius * 2, fill=255)
        self.hole = (np.asarray(hole.resize((bw, bh), Image.LANCZOS), np.float32) / 255)[..., None]

    def put(self, frame, cx):
        x, y, w, h = self.box
        out = self.back.copy()
        part = cover(frame, w, h, cx=cx)
        under = out[y:y + h, x:x + w].astype(np.float32)
        out[y:y + h, x:x + w] = (under + (part - under) * self.hole).astype(np.uint8)
        return out


class Console:
    """科技控制台：背景、四角、進度條、大標、章節卡、資料頁、圓框人像。"""

    def __init__(self, theme, layout):
        self.theme, self.l = theme, layout
        self.accent = colour(theme['accent'])

    def background(self):
        l = self.l
        top, bottom = np.array((30, 44, 66)), np.array((19, 29, 47))
        k = np.linspace(0, 1, l.h)[:, None]
        rows = (top + (bottom - top) * k).astype(np.uint8)
        image = Image.fromarray(np.repeat(rows[:, None, :], l.w, axis=1)).convert('RGBA')
        glow = Image.new('RGBA', (l.w // 4, l.h // 4), (0, 0, 0, 0))
        r = min(glow.size) * 0.55
        cx, cy = glow.width * 0.5, glow.height * 0.42
        ImageDraw.Draw(glow).ellipse([cx - r, cy - r, cx + r, cy + r], fill=self.accent + (30,))
        image.alpha_composite(glow.filter(ImageFilter.GaussianBlur(r * 0.55)).resize((l.w, l.h), Image.BILINEAR))
        dots = Image.new('RGBA', (l.w, l.h), (0, 0, 0, 0))
        pen, step, d = ImageDraw.Draw(dots), max(int(48 * l.u), 16), max(1.3 * l.u, 1)
        for x in range(step * 3 // 4, l.w, step):
            for y in range(step * 3 // 4, l.h, step):
                pen.ellipse([x - d, y - d, x + d, y + d], fill=(170, 195, 230, 46))
        image.alpha_composite(dots)
        return np.asarray(image.convert('RGB')).copy()

    def hud(self):
        l, a = self.l, self.accent
        layer = Image.new('RGBA', (l.w, l.h), (0, 0, 0, 0))
        pen, m, n, u = ImageDraw.Draw(layer), l.margin, 46 * l.u, l.u
        for x, y, dx, dy in ((m, m, 1, 1), (l.w - m, m, -1, 1), (m, l.h - m, 1, -1), (l.w - m, l.h - m, -1, -1)):
            pen.line([x, y, x + dx * n, y], fill=a + (220,), width=max(int(3 * u), 2))
            pen.line([x, y, x, y + dy * n], fill=a + (220,), width=max(int(3 * u), 2))
        for text, xy, anchor in ((self.theme['label'], (m + 16 * u, m + 24 * u), 'lm'),
                                 (self.theme['tag'], (l.w - m - 16 * u, m + 24 * u), 'rm')):
            if text:
                draw_text(layer, xy, text, 'pixel', 22 * u, DIM + (255,), anchor=anchor, shadow=True)
        for i in range(21):
            x = l.w / 2 - 200 * u + i * 20 * u
            pen.line([x, l.h - m - 8 * u, x, l.h - m - (20 if i % 5 == 0 else 14) * u], fill=a + (110,), width=max(int(2 * u), 1))
        return layer

    def steps(self, current):
        """章節進度條；current＝目前第幾章（-1＝還沒進第一章）。"""
        l, chapters = self.l, self.theme['chapters']
        layer = Image.new('RGBA', (l.w, l.h), (0, 0, 0, 0))
        if not chapters:
            return layer
        pen, u, count = ImageDraw.Draw(layer), l.u, len(chapters)
        gap = 14 * u
        seg = min(170 * u, (l.w - 2 * (l.margin + 40 * u) - gap * (count - 1)) / count)
        x, y = l.w / 2 - (count * seg + (count - 1) * gap) / 2, l.steps_y
        for i, chapter in enumerate(chapters):
            on, past = i == current, i < current
            pen.rounded_rectangle([x, y, x + seg, y + 8 * u], 4 * u, fill=self.accent + (255 if on else 130 if past else 46,))
            if chapter['mark']:
                draw_text(layer, (x + seg / 2, y + 30 * u), chapter['mark'], 'pixel', (22 if on else 19) * u,
                          (self.accent if on else DIM) + (255,), shadow=True)
            x += seg + gap
        return layer

    def title(self):
        l = self.l
        layer = Image.new('RGBA', (l.w, l.h), (0, 0, 0, 0))
        text = self.theme['title']
        if not text:
            return layer
        rows, size = fit_lines(text, 'noto', (104 if not l.tall else 108) * l.u, l.w * 0.86, 2, int(40 * l.u))
        marked = gold_of(text, [])
        y = l.h * (0.67 if l.tall else 0.70) - (len(rows) - 1) * size * 0.62
        at = 0
        for row in rows:
            at = text.find(row, at)
            draw_text(layer, (l.w / 2, y), row, 'noto', size, WHITE + (255,), {i - at for i in marked}, self.accent + (255,), shadow=True)
            y += size * 1.24
            at += len(row)
        return layer

    def chapter_card(self, chapter):
        """整頁換段卡：蓋住畫面，聲音照走。"""
        l, u = self.l, self.l.u
        layer = Image.fromarray(self.background()).convert('RGBA')
        layer.alpha_composite(self.hud())
        cy = l.h * 0.45
        draw_text(layer, (l.w / 2, cy - (200 if l.tall else 180) * u), 'NEXT  >>', 'pixel', 36 * u, DIM + (255,))
        if chapter['mark']:
            rows, size = fit_lines(chapter['mark'], 'dela', 230 * u, l.w * 0.8, 1, int(80 * u))
            draw_text(layer, (l.w / 2, cy - 30 * u), rows[0], 'dela', size, self.accent + (255,), shadow=True)
        ImageDraw.Draw(layer).line([l.w / 2 - 260 * u, cy + 120 * u, l.w / 2 + 260 * u, cy + 120 * u],
                                   fill=self.accent + (255,), width=max(int(4 * u), 2))
        rows, size = fit_lines(chapter['name'], 'noto', 90 * u, l.w * 0.86, 2, int(36 * u))
        for i, row in enumerate(rows):
            draw_text(layer, (l.w / 2, cy + 200 * u + i * size * 1.2), row, 'noto', size, WHITE + (255,))
        return layer

    def page(self, page):
        """資料頁（背景另外鋪）：面板、大數字、說明、標籤。"""
        l, u = self.l, self.l.u
        layer = Image.new('RGBA', (l.w, l.h), (0, 0, 0, 0))
        x0, y0, x1, y1 = l.panel
        shade = Image.new('RGBA', (l.w, l.h), (0, 0, 0, 0))
        ImageDraw.Draw(shade).rounded_rectangle([x0 + 8 * u, y0 + 18 * u, x1 + 8 * u, y1 + 18 * u], 18 * u, fill=(3, 8, 16, 130))
        layer.alpha_composite(shade.filter(ImageFilter.GaussianBlur(18 * u)))
        pen = ImageDraw.Draw(layer)
        pen.rounded_rectangle([x0, y0, x1, y1], 18 * u, fill=(14, 23, 40, 238), outline=self.accent + (130,), width=max(int(2 * u), 1))
        pen.line([x0 + 2, y0 + 56 * u, x1 - 2, y0 + 56 * u], fill=(170, 195, 230, 60), width=max(int(2 * u), 1))
        for i, dot in enumerate(((255, 98, 92), (255, 190, 60), (60, 200, 90))):
            pen.ellipse([x0 + (22 + i * 26) * u, y0 + 20 * u, x0 + (36 + i * 26) * u, y0 + 34 * u], fill=dot + (255,))
        for x, y, dx, dy in ((x0 - 10 * u, y0 - 10 * u, 1, 1), (x1 + 10 * u, y1 + 10 * u, -1, -1)):
            pen.line([x, y, x + dx * 34 * u, y], fill=self.accent + (255,), width=max(int(3 * u), 2))
            pen.line([x, y, x, y + dy * 34 * u], fill=self.accent + (255,), width=max(int(3 * u), 2))
        width = x1 - x0 - 90 * u
        blocks = []                                             # (字, 字型, 字級, 顏色, 行數)
        if page['title']:
            blocks.append((page['title'], 'noto', 62 * u, WHITE, 2))
        if page['big']:
            blocks.append((page['big'], 'dela', 150 * u, self.accent, 1))
        if page['note']:
            blocks.append((page['note'], 'noto', 42 * u, DIM, 2))
        laid = [(fit_lines(text, key, size, width, lines, int(26 * u)), key, fill) for text, key, size, fill, lines in blocks]
        total = sum(len(rows) * size * 1.3 for (rows, size), _, _ in laid) + (100 * u if page['chips'] else 0)
        y = (y0 + 56 * u + y1) / 2 - total / 2
        for (rows, size), key, fill in laid:
            for row in rows:
                draw_text(layer, ((x0 + x1) / 2, y + size * 0.65), row, key, size, fill + (255,))
                y += size * 1.3
        if page['chips']:
            size = 34 * u
            widths = [text_width(c, 'noto', size) + 40 * u for c in page['chips']]
            while sum(widths) + 18 * u * (len(widths) - 1) > width and size > 18 * u:
                size -= 2
                widths = [text_width(c, 'noto', size) + 40 * u for c in page['chips']]
            x, y = (x0 + x1) / 2 - (sum(widths) + 18 * u * (len(widths) - 1)) / 2, y + 26 * u
            for chip, w in zip(page['chips'], widths):
                pen.rounded_rectangle([x, y, x + w, y + size + 26 * u], 10 * u, fill=self.accent + (36,),
                                      outline=self.accent + (210,), width=max(int(2 * u), 1))
                draw_text(layer, (x + w / 2, y + (size + 26 * u) / 2), chip, 'noto', size, WHITE + (255,))
                x += w + 18 * u
        return layer

    def ring(self):
        l, u = self.l, self.l.u
        layer = Image.new('RGBA', (l.w, l.h), (0, 0, 0, 0))
        cx, cy, r = l.pip
        pen = ImageDraw.Draw(layer)
        pen.ellipse([cx - r, cy - r, cx + r, cy + r], outline=self.accent + (255,), width=max(int(4 * u), 2))
        for start, end in ((200, 340), (20, 160)):
            pen.arc([cx - r - 14 * u, cy - r - 14 * u, cx + r + 14 * u, cy + r + 14 * u], start, end,
                    fill=self.accent + (170,), width=max(int(3 * u), 2))
        return layer


def caption_layer(layout, text, words, accent, look=None):
    """一句字幕；look＝使用者選的字幕樣式 {style, font}，沒選用版型自己的字。"""
    layer = Image.new('RGBA', (layout.w, layout.h), (0, 0, 0, 0))
    rows, size = fit_lines(text, 'noto', layout.caption_size, layout.w * 0.86, 2, int(28 * layout.u))
    marked, at = gold_of(text, words), 0
    y = layout.caption_y - (len(rows) - 1) * size * 0.62
    for row in rows:
        at = text.find(row, at)
        gold = {i - at for i in marked if 0 <= i - at < len(row)}
        if look:
            styled_row(layer, (layout.w / 2, y), row, look, int(size), gold, layout.w * 0.94)
        else:
            draw_text(layer, (layout.w / 2, y), row, 'noto', size, WHITE + (255,), gold, accent + (255,), shadow=True)
        y += size * 1.24
        at += len(row)
    return layer


def styled_row(layer, centre, text, look, size, gold, limit):
    import typeset
    line = typeset.render(text, look['style'], look.get('font', 'noto'), size, '', tuple(sorted(gold)))
    while line.shape[1] > limit and size > 24:
        size -= 2
        line = typeset.render(text, look['style'], look.get('font', 'noto'), size, '', tuple(sorted(gold)))
    image = Image.fromarray(line, 'RGBA')
    x, y = int(centre[0] - image.width / 2), int(centre[1] - image.height / 2)
    layer.alpha_composite(image, (max(x, 0), max(y, 0)), (max(-x, 0), max(-y, 0)))


# ── 使用者疊上去的素材（直橫版要重新擺位置，不能跟著原片裁掉）──
SPLIT_TOP = 0.12              # 上下分版：上半留原畫面，從畫面高 12% 處往下取一半高（頭頂在這之上的人不會被切）


def split_top(canvas):
    """上下分版的上半：原畫面不縮放，取一條 w×(h/2) 的橫帶放在上半，下半留給素材。回傳新的畫面。"""
    h = canvas.shape[0]
    half = h // 2
    y0 = min(int(h * SPLIT_TOP), h - half)
    out = np.zeros_like(canvas)
    out[:half] = canvas[y0:y0 + half]
    return out


def cutout(canvas, bg, matte, border):
    """人物摳圖疊在素材上：人物留原樣、外面一圈白邊、其餘換成素材。canvas／bg 同大小 RGB，matte 0..1。"""
    import cutout as edges
    canvas = edges.clean_colour(canvas, matte)                  # 邊緣帶到的舊背景色（綠幕最明顯）先洗掉
    cut = person.sticker(canvas, matte, border)
    alpha = cut[..., 3:4].astype(np.uint16)
    return ((bg.astype(np.uint16) * (255 - alpha) + cut[..., :3].astype(np.uint16) * alpha + 127) // 255).astype(np.uint8)


SHAPES = ('rect', 'round', 'circle')
_STYLE = {}


def shape_mask(w, h, shape):
    """畫中畫的外形遮罩 0..1：rect 整張、round 圓角、circle 取短邊的圓（邊緣抗鋸齒）。"""
    if shape not in SHAPES:
        raise ValueError(f'沒有這種外形：{shape}')
    import cv2
    mask = np.zeros((h, w), np.uint8)
    if shape == 'rect':
        mask[:] = 255
        return mask.astype(np.float32) / 255
    big = 4
    canvas = np.zeros((h * big, w * big), np.uint8)
    if shape == 'circle':
        cv2.circle(canvas, (w * big // 2, h * big // 2), min(w, h) * big // 2, 255, -1, cv2.LINE_AA)
    else:
        r = int(min(w, h) * 0.12) * big
        cv2.rectangle(canvas, (r, 0), (w * big - r - 1, h * big - 1), 255, -1)
        cv2.rectangle(canvas, (0, r), (w * big - 1, h * big - r - 1), 255, -1)
        for cx in (r, w * big - r - 1):
            for cy in (r, h * big - r - 1):
                cv2.circle(canvas, (cx, cy), r, 255, -1, cv2.LINE_AA)
    return cv2.resize(canvas, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255


def style_parts(w, h, shape, border):
    """(遮罩, 白邊) 兩張 HxW 的 0..1 圖；白邊在外形裡面，寬度＝border 像素（0＝沒有）。同尺寸同參數只算一次。"""
    key = (w, h, shape, border)
    if key not in _STYLE:
        import cv2
        mask = shape_mask(w, h, shape)
        ring = np.zeros_like(mask)
        if border > 0:
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (border * 2 + 1, border * 2 + 1))
            inner = cv2.erode((mask > 0.5).astype(np.uint8), kernel, borderType=cv2.BORDER_CONSTANT, borderValue=0).astype(np.float32)
            inner = cv2.GaussianBlur(inner, (0, 0), 0.8)
            ring = np.clip(mask - inner, 0, 1)
        if len(_STYLE) > 24:
            _STYLE.clear()
        _STYLE[key] = (mask, ring)
    return _STYLE[key]


def style_picture(picture, shape='rect', border=0, opacity=1.0):
    """畫中畫套外形、白邊、透明度。回傳新的 RGBA；shape=rect、border=0、opacity=1 時逐字不變。"""
    if shape == 'rect' and not border and opacity >= 1:
        return picture
    h, w = picture.shape[:2]
    mask, ring = style_parts(w, h, shape, border)
    rgb = picture[..., :3].astype(np.float32) * (1 - ring[..., None]) + 255.0 * ring[..., None]
    alpha = np.maximum(picture[..., 3].astype(np.float32) / 255 * mask, ring) * opacity
    return np.dstack([np.clip(rgb, 0, 255), np.clip(alpha * 255, 0, 255)]).astype(np.uint8)


@lru_cache(maxsize=200)
def picture_shape(path, mtime):
    raw = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of',
                          'json', path], capture_output=True, check=True, timeout=60).stdout
    stream = json.loads(raw)['streams'][0]
    return stream['width'], stream['height']


class Overlay:
    """item＝{path, kind: image|video, at, dur, mode: broll|full|corner|split|cutout, x?, y?, chroma?, seconds?}。
    split＝上半原畫面、下半素材；cutout＝素材當背景、人物摳出來疊在上面（白邊）。"""

    def __init__(self, item, layout, matte=None):
        self.item, self.l, self.process, self.picture, self.next = item, layout, None, None, 0
        self.matte = matte
        self.first, self.last = int(round(item['at'] * FPS)), int(round((item['at'] + item['dur']) * FPS))
        self.size = self.at = None
        self.follower, self.followed = None, -9

    def place(self):
        l, u, item = self.l, self.l.u, self.item
        sw, sh = picture_shape(str(item['path']), Path(item['path']).stat().st_mtime_ns)
        if item['mode'] in ('broll', 'cutout'):              # 裁滿整個版面
            self.size, self.at = (l.w, l.h), (0, 0)
            return
        if item['mode'] == 'split':                          # 下半
            self.size, self.at = (l.w, l.h - l.h // 2), (0, l.h // 2)
            return
        if item['mode'] == 'full':
            scale = min(l.w / sw, l.h / sh)
            w, h = max(int(sw * scale), 1), max(int(sh * scale), 1)
            self.size, self.at = (w, h), ((l.w - w) // 2, (l.h - h) // 2)
            return
        w = l.w * item['scale'] if item.get('scale') else min(520 * u, l.w * 0.45)
        h = w * sh / sw
        if h > l.h * 0.5 and not item.get('scale'):
            w, h = w * l.h * 0.5 / h, l.h * 0.5
        w, h = max(int(w), 1), max(int(h), 1)
        x = item['x'] * l.w if 'x' in item else l.w - w - 48 * u
        y = item['y'] * l.h if 'x' in item else (l.steps_y + 70 * u if l.tall else 64 * u)
        self.size, self.at = (w, h), (int(min(max(x, 0), l.w - w)), int(min(max(y, 0), l.h - h)))

    def command(self, offset, count):
        keyed = ''
        if self.item.get('chroma'):
            keyed = f"chromakey={'0x00D000' if self.item['chroma'] == 'green' else '0x0047BB'}:0.16:0.08,"
        if self.item.get('seconds'):                         # 短影片停在最後一格
            offset = min(offset + self.item.get('from', 0.0), max(self.item['seconds'] - 2 / FPS, 0))
        loop = ['-loop', '1'] if self.item['kind'] == 'image' else ['-ss', f'{offset:.3f}']
        fit = f'scale={self.size[0]}:{self.size[1]}'
        if self.item['mode'] in ('broll', 'cutout', 'split'):
            fit += f':force_original_aspect_ratio=increase,crop={self.size[0]}:{self.size[1]}'
        return ['ffmpeg', '-v', 'error', *loop, '-i', str(self.item['path']), '-vf',
                f'{keyed}{fit},fps={FPS},format=rgba', '-frames:v', str(count), '-f', 'rawvideo', '-']

    def read(self):
        w, h = self.size
        data = self.process.stdout.read(w * h * 4)
        return np.frombuffer(data, dtype=np.uint8).reshape(h, w, 4) if len(data) == w * h * 4 else None

    def fetch(self, n):
        """讀到第 n 格要貼的圖（影片一格接一格讀，要照順序叫）。"""
        if self.size is None:
            self.place()
        if self.process is None:
            still = self.item['kind'] == 'image'
            self.process = subprocess.Popen(self.command((n - self.first) / FPS, 1 if still else self.last - n),
                                            stdout=subprocess.PIPE)
            self.picture, self.next = self.read(), n + 1
        elif self.item['kind'] != 'image':
            while self.next <= n:
                got = self.read()
                if got is not None:
                    self.picture = got
                self.next += 1
        return self.picture

    def put(self, canvas, n, person_mask=None, picture=None):
        """貼到 canvas 上。person_mask＝這張畫面的人物遮罩、picture＝這一格的圖（先準備好的話）。"""
        if not self.first <= n < self.last:
            return
        picture = raw = self.fetch(n) if picture is None else picture
        if picture is None:
            return
        w, h = self.size
        x, y = self.at
        if self.item['mode'] in ('corner', 'broll', 'full'):                # 畫中畫的外形、白邊、透明度
            small = self.item['mode'] == 'corner'
            picture = style_picture(picture, self.item.get('shape', 'rect') if small else 'rect',
                                    int(self.item.get('border', 0) * max(w / 100, 1)) if small else 0, self.item.get('opacity', 1.0))
        if self.item['mode'] in ('corner', 'broll') and motion2d.uses(self.item):     # 關鍵格、進出場、旋轉、陰影、混合
            self.put_moving(canvas, picture, n)
            return
        if self.item['mode'] == 'full':
            canvas[:] = 0
        elif self.item['mode'] == 'cutout':
            if self.matte is None:
                raise RuntimeError('人物摳圖要有去背模型')
            canvas[:] = cutout(canvas, np.ascontiguousarray(raw[..., :3]), self.matte(canvas) if person_mask is None else person_mask,
                                max(int(canvas.shape[0] * 0.006), 3))
            return
        elif self.item['mode'] == 'split':
            canvas[:] = split_top(canvas)
        area = canvas[y:y + h, x:x + w].astype(np.uint16)
        alpha = picture[..., 3:4].astype(np.uint16)
        canvas[y:y + h, x:x + w] = ((area * (255 - alpha) + picture[..., :3].astype(np.uint16) * alpha + 127) // 255).astype(np.uint8)

    def seek(self, n):
        """接下來從第 n 格看起（即時預覽會前後跳）：影片素材不在附近就重新讀。"""
        if self.process and self.item['kind'] != 'image' and not self.next - 1 <= n <= self.next + 30:
            self.close()
            self.process = None

    def loose(self):
        """不用跟著東西走：圖先照順序讀好，貼上去可以好幾格同時做。"""
        return not self.item.get('follow')

    def put_moving(self, canvas, picture, n):
        """這一格照 motion2d 算出來的位置、大小、角度、透明度貼上去（可以滑出畫面）。"""
        import cv2
        l, item = self.l, self.item
        s = motion2d.state(item, (n - self.first) / FPS, (self.last - self.first) / FPS)
        centre = None
        if item.get('follow'):                                          # 跟著東西走：在還沒貼上這個素材的畫面上找
            f = item['follow']
            side = f['size'] * l.w
            if self.follower is None or n != self.followed + 1:         # 第一格，或跳著看（版面試看）：從設定的位置重新認
                cx, cy = f['x'] * l.w, f['y'] * l.h
                self.follower = tracking.Follower(canvas, (cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2))
                centre = (cx, cy) if n == self.first else self.follower.update(canvas)[:2]
            else:
                centre = self.follower.update(canvas)[:2]
            self.followed = n
        nw, nh, x, y, _, _ = motion2d.geometry(item, s, self.size, self.at, (l.w, l.h), centre)
        if (nw, nh) != tuple(self.size):
            picture = cv2.resize(picture, (nw, nh), interpolation=cv2.INTER_AREA if nw < self.size[0] else cv2.INTER_LINEAR)
        picture = motion2d.turned(picture, s['rotate'], item.get('flip'))
        picture, pad = motion2d.shadowed(picture, item.get('shadow', 0), max(nw / 40, 2))
        motion2d.paste(canvas, picture, x - pad, y - pad, item.get('blend', 'normal'), s['opacity'])

    def close(self):
        if self.process:
            self.process.stdout.close()
            self.process.kill()
            self.process.wait(timeout=60)


# ── 合成 ──────────────────────────────────────────────
def probe(path):
    raw = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_packets', '-show_entries',
                          'stream=width,height,nb_read_packets', '-of', 'json', str(path)],
                         capture_output=True, check=True, timeout=600).stdout
    stream = json.loads(raw)['streams'][0]
    return stream['width'], stream['height'], int(stream['nb_read_packets'])


def reader(path, width, height):
    return subprocess.Popen(['ffmpeg', '-v', 'error', '-i', str(path), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-vf',
                             f'scale={width}:{height}', '-'], stdout=subprocess.PIPE)


def frames_of(process, width, height):
    size = width * height * 3
    while True:
        data = process.stdout.read(size)
        if len(data) < size:
            return
        yield np.frombuffer(data, dtype=np.uint8).reshape(height, width, 3)


def segment_of(segments, frame):
    for index, segment in enumerate(segments):
        if segment[0] <= frame < segment[1]:
            return index
    return len(segments) - 1


def columns(frame):
    """這一格每一直行最亮到多少。"""
    return frame[::8].max(axis=(0, 2))


def route_segments(source, size, segments, find_faces, find_body, frames=None, find_columns=columns):
    """分流：每一段先看裡面有沒有人物。
    回傳 [{'who': 'card'|'face'|'body'|'none', 'samples': [(段內格, (cx, cy, 寬) 或 None)], 'faces': 比例, 'bodies': 比例}]。
    圖卡段不用看；segments 第 4 欄可以寫 {'who': …} 強制指定，{'bars': 比例}＝直式影片擺在橫的中間畫面裡，左右各補了多寬。
    """
    faces = [[] for _ in segments]
    bodies = [[] for _ in segments]
    bright = [np.zeros(size[0], np.uint8) for _ in segments]
    look = [i for i, s in enumerate(segments) if s[2] == 'video']
    if look:
        process = None if frames is not None else reader(source, *size)
        previous = None
        try:
            for n, frame in frames if frames is not None else enumerate(frames_of(process, *size)):
                i = segment_of(segments, n)
                if i in look and (n - segments[i][0]) % FACE_STEP == 0:
                    boxes = [b for b in find_faces(frame) if b[2] - b[0] >= size[0] * FACE_MIN]
                    face = main_face(boxes, previous)
                    previous = face or previous
                    at = n - segments[i][0]
                    bright[i] = np.maximum(bright[i], find_columns(frame))
                    raw = next((b for b in boxes if face and abs((b[0] + b[2]) / 2 - face[0]) < 1), None)
                    faces[i].append((at, face))
                    bodies[i].append((at, find_body(frame) or (person.from_face(raw, size) if raw else None)))
        finally:
            if process:
                process.stdout.close()
                process.wait(timeout=600)
    out = []
    for i, segment in enumerate(segments):
        if segment[2] != 'video':
            out.append({'who': 'card', 'samples': [], 'range': None, 'faces': 0.0, 'bodies': 0.0})
            continue
        total = max(len(faces[i]), 1)
        with_face = sum(1 for _, f in faces[i] if f) / total
        with_body = sum(1 for (_, f), (_, b) in zip(faces[i], bodies[i]) if f or b) / total
        who = 'face' if with_face >= ENOUGH else 'body' if with_body >= ENOUGH else 'none'
        extra = segment[3] if len(segment) > 3 and segment[3] else {}
        who = extra.get('who', who)
        if who == 'face':
            samples = faces[i]
        elif who == 'body':                                   # 看不到臉：用人形框的上段當頭肩位置
            samples = [(at, face or (body and ((body[0] + body[2]) / 2, body[1] + (body[2] - body[0]) * 0.5,
                                               (body[2] - body[0]) * 0.45)))
                       for (at, face), (_, body) in zip(faces[i], bodies[i])]
        else:
            samples = []
        found = [b for _, b in bodies[i] if b] if who in ('face', 'body') else []
        out.append({'who': who, 'samples': samples, 'range': person.span(found, size), 'bars': round(extra['bars'] * size[0]) if extra.get('bars') else side_bars(bright[i]),
                    'faces': round(with_face, 2), 'bodies': round(with_body, 2)})
    return out


def person_scale(samples, source_height):
    """samples＝[(格, (臉中心 x, y, 寬) 或 None)]。回傳人物畫面要佔滿高的幾成（1＝不縮）。

    原片本來就近拍時，直式用滿高度裁，頭幾乎頂到上緣：把畫面縮小貼底，上方補背景。
    頭已經被原片上緣切掉的不縮（縮了只會露出一條平的切口）。
    """
    tops = [face[1] - 0.9 * face[2] for _, face in samples if face]          # 頭髮頂端≈臉中心往上 0.9 個臉寬
    if not tops:
        return 1.0
    top = float(np.percentile(tops, 20)) / source_height                     # 抬頭的時候也要顧到
    if not 0.04 <= top < HEAD_ROOM:
        return 1.0
    return max((1 - HEAD_ROOM) / (1 - top), ZOOM_MIN)


CUT_TOP, CUT_SHARE = 0.04, 0.05   # 頭頂高過畫面 4% 當作被原片切到；一段裡超過 5% 的時間這樣，就不補頭頂


def head_tops(samples, source_height):
    """每次取樣頭頂在畫面高的幾成（頭髮頂端≈臉中心往上 0.9 個臉寬）。"""
    return [(face[1] - 0.9 * face[2]) / source_height for _, face in samples if face]


def head_cut(tops):
    """頭頂是不是有一段時間貼到、超出原片上緣：補了只會看到一截頭髮被往上拉。"""
    return bool(tops) and sum(t < CUT_TOP for t in tops) > len(tops) * CUT_SHARE


def grown_top(part, top, clear):
    """人縮小貼底之後上面空出來的 top 高：拿頭頂上方那一塊（clear 高）真的背景倒過來接上去，越往上越模糊，看不出接縫也不會有頭髮。"""
    import cv2
    width = part.shape[1]
    tile = cv2.resize(part[:max(clear, 8)][::-1], (width, top), interpolation=cv2.INTER_LINEAR)
    small = cv2.resize(tile, (max(width // 8, 2), max(top // 8, 2)), interpolation=cv2.INTER_AREA)
    soft = cv2.resize(cv2.GaussianBlur(small, (0, 0), max(width / 8 / 30, 0.8)), (width, top), interpolation=cv2.INTER_LINEAR)
    far = np.clip(np.linspace(1.6, 0, top, dtype=np.float32), 0, 1)[:, None, None]          # 最下面一行＝和畫面上緣一樣
    return (tile * (1 - far) + soft * far + 0.5).astype(np.uint8)


def framed(frame, width, height, cx, scale, clear=0.0):
    """跟臉裁成 width×height；scale<1＝人物畫面縮小貼底，上方用頭頂上面的背景往上長。clear＝頭頂上面有多高是沒有人的（原片高的比例）。"""
    import cv2
    if scale > 0.999:
        return cover(frame, width, height, cx=cx)
    src_h, src_w = frame.shape[:2]
    shown = int(round(height * scale))
    take = width * src_h / shown                                             # 畫面上這麼寬＝原片多寬
    x0 = int(round(np.clip(cx - take / 2, 0, src_w - take)))
    piece = frame[:, x0:x0 + int(round(take))]
    part = cv2.resize(piece, (width, shown), interpolation=cv2.INTER_LINEAR if shown > src_h else cv2.INTER_AREA)
    top = height - shown
    return np.concatenate([grown_top(part, top, int(clear * 0.85 * shown)), part])


def cover(frame, width, height, cx=None, cy=None):
    """等比放大到蓋滿 width×height 後裁切，中心盡量對到 (cx, cy)（原畫面座標）。"""
    import cv2
    h, w = frame.shape[:2]
    scale = max(width / w, height / h)
    crop_w, crop_h = width / scale, height / scale
    x0 = int(round(np.clip((w / 2 if cx is None else cx) - crop_w / 2, 0, w - crop_w)))
    y0 = int(round(np.clip((h / 2 if cy is None else cy) - crop_h / 2, 0, h - crop_h)))
    piece = frame[y0:y0 + max(int(round(crop_h)), 1), x0:x0 + max(int(round(crop_w)), 1)]
    return cv2.resize(piece, (width, height), interpolation=cv2.INTER_LINEAR if scale > 1 else cv2.INTER_AREA)


def blurred(frame, width, height):
    import cv2
    small = cover(frame, max(width // 8, 2), max(height // 8, 2))
    return (cv2.resize(cv2.GaussianBlur(small, (0, 0), 3), (width, height)) * 0.62).astype(np.uint8)


def paste_card(canvas, frame, box):
    import cv2
    x, y, w, h = box
    canvas[y:y + h, x:x + w] = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)


class Composer:
    """一格原片畫面 → 一格成品。出片和「版面試看」共用，看到的和出來的一樣。"""

    def __init__(self, plan, source_size, total, segments, routes, matte=None):
        self.plan, self.segments, self.routes, self.total = plan, segments, routes, total
        self.theme = clean_theme(plan.get('theme'))
        self.width, self.height = sound.frame_size({'ratio': plan['ratio'], 'height': plan['height']})
        self.layout = layout = Layout(self.width, self.height)
        self.accent = colour(self.theme['accent']) if self.theme else (255, 206, 72)
        self.src_w, self.src_h = source_size
        self.fill = plan.get('fill') or 'auto'
        self.reframing = self.width / self.height < self.src_w / self.src_h - 0.01      # 目標比原片窄：要裁或要放得下
        self.wider = self.fill != 'crop' and self.width / self.height > self.src_w / self.src_h * 1.08      # 目標比原片還寬：整張放進去、左右鋪底，不切上下
        self.paths = {}
        self.window = Window(layout) if self.reframing and self.fill == 'window' and not self.theme else None
        if self.reframing and (self.fill == 'auto' or self.window):
            crop_w = min(self.src_h * (self.window.box[2] / self.window.box[3] if self.window else self.width / self.height), self.src_w)
            for i, r in enumerate(routes):
                path = crop_path([(f, p[0] if p else None) for f, p in r['samples']], segments[i][1] - segments[i][0],
                                 self.src_w, crop_w, bars=r.get('bars', 0))
                if path is not None:
                    self.paths[i] = path
        slim = set()
        if self.reframing and not self.window:
            for i, s in enumerate(segments):                                     # 直式影片擺在橫的中間畫面裡：永遠對正中間，不要裁到旁邊補的底
                if s[2] == 'video' and len(s) > 3 and (s[3] or {}).get('bars'):
                    self.paths[i] = np.full(s[1] - s[0], self.src_w / 2)
                    slim.add(i)
        self.scales, self.tops = {}, {}
        if self.height > self.width and not self.window:                         # 直式才需要讓出頭頂
            chain = []
            for i in sorted(set(self.paths) - slim):                             # 直式影片不縮：一縮兩邊的底就露出來
                chain = chain + [i] if chain and chain[-1] == i - 1 else [i]     # 接著的實拍段同一個大小，不在切點忽大忽小
                tops = [head_tops(routes[k]['samples'], self.src_h) for k in chain]
                low = 1.0 if head_cut(sum(tops, [])) else min(person_scale(routes[k]['samples'], self.src_h) for k in chain)
                for k, t in zip(chain, tops):
                    self.scales[k], self.tops[k] = low, max(float(np.percentile(t, 5)), 0.0) if t else 0.0
        theme = self.theme
        self.console = Console(theme, layout) if theme else None
        self.style = theme['person'] if theme else None
        self.fixed = {}
        if self.console:
            self.fixed = {'bg': self.console.background(), 'hud': Sprite(self.console.hud()),
                          'title': Sprite(self.console.title()), 'ring': Sprite(self.console.ring())}
        kept = [(k, e) for k, e in enumerate(plan.get('events') or []) if e[1] > e[0] and str(e[2]).strip()]
        self.events = [[int(a), int(b), t, w] for _, (a, b, t, w) in kept]
        slots = plan.get('caption_y') or {}                        # 遮擋閘門挪過的字幕：{計畫裡第幾句: 中心高度 0～1}
        self.caption_at = {i: float(slots[str(k)]) for i, (k, _) in enumerate(kept) if str(k) in slots}
        self.stickered = []                                       # 有白邊人物的圖卡頁（秒）
        if self.style == 'sticker':
            for p in theme['pages']:
                r = routes[segment_of(segments, min(int(p['at'] * FPS), total - 1))]
                if r['who'] in ('face', 'body') and r['range']:
                    self.stickered.append((p['at'], p['at'] + p['seconds']))
        self.circle = person.Circle(layout, self.style, self.accent, self.console.ring()) if self.style in ('ring', 'white') else None
        self.around = Sprite(self.circle.ring) if self.circle else None
        self.matte = matte
        if self.style == 'sticker' and matte is None and self.stickered:
            import fx
            self.matte = fx.People().matte
        if self.matte is None and any(o.get('mode') == 'cutout' for o in plan.get('overlays') or []):
            import fx
            self.matte = fx.People().matte
        self.overlays = [Overlay(o, layout, self.matte) for o in plan.get('overlays') or []]
        self.caption = lru_cache(maxsize=24)(self._caption)
        self.steps = lru_cache(maxsize=14)(lambda current: Sprite(self.console.steps(current)))
        self.chapter_card = lru_cache(maxsize=4)(lambda i: Sprite(self.console.chapter_card(theme['chapters'][i])))
        self.page = lru_cache(maxsize=16)(self._page)

    def _caption(self, index):
        a, b = self.events[index][0] / FPS, self.events[index][1] / FPS
        lift = any(a < end and b > start for start, end in self.stickered)    # 整句同一個位置，不中途跳
        where = person.caption_layout(self.layout, self.style) if lift else self.layout
        if not lift and index in self.caption_at:                  # 整句換到備位高度，不中途跳
            where = copy.copy(where)
            where.caption_y = self.caption_at[index] * where.h
        return Sprite(caption_layer(where, self.events[index][2], self.events[index][3], self.accent, self.plan.get('substyle')))

    def _page(self, index, shown, has_person):
        """圖卡頁的圖層。shown＝每一項目前的不透明度（量化成淡入格數，畫過就沿用）。"""
        import console_cards
        layout, accent, entry = self.layout, self.accent, self.theme['pages'][index]
        if entry['reveal']:
            layer = console_cards.reveal(*entry['reveal'], shown[0], layout, accent)
        elif entry['card']:
            import rank_cards
            layer = console_cards.draw(entry['card'], rank_cards.route(entry['card'])['template'], list(shown), layout, accent,
                                       person.card_area(layout, has_person))
        else:
            layer = self.console.page(entry)
        if entry['line']:
            rows, size = fit_lines(entry['line'], 'noto', 24 * layout.u, layout.w * 0.9, 2 if layout.tall else 1, int(16 * layout.u))
            for k, row in enumerate(rows):
                draw_text(layer, (layout.w / 2, layout.h * (0.885 if layout.tall else 0.925) + k * size * 1.3), row,
                          'noto', size, DIM + (255,), shadow=True)
        return Sprite(layer)

    def shown_of(self, entry, into):
        """into＝進到這一頁幾秒。回傳每一項的不透明度。"""
        fade = lambda t: round(float(np.clip(t * FPS / FADE, 0, 1)) * FADE) / FADE
        if entry['reveal']:
            return (fade(into + 1 / FPS),)
        import rank_cards
        count = len(rank_cards.items_of(entry['card']))
        if entry['times'] and len(entry['times']) == count:         # 和原片一樣：唸到才出現
            at = entry['offset'] + into * entry['speed']
            return tuple(fade(at - t) for t in entry['times'])
        step = entry['seconds'] * 0.6 / max(count, 1)
        return tuple(fade(into - k * step) for k in range(count))

    def frame(self, n, frame):
        return self.finish(n, self.picture(n, frame))

    def under(self, n, frame):
        """底下那層：裁切或圖卡頁。"""
        theme, layout, segments, routes = self.theme, self.layout, self.segments, self.routes
        width, height, src_w, src_h = self.width, self.height, self.src_w, self.src_h
        i = segment_of(segments, n)
        start, kind = segments[i][0], segments[i][2]
        seconds = n / FPS
        face_x = self.paths[i][min(n - start, len(self.paths[i]) - 1)] if i in self.paths else None
        on_page = next((k for k, p in enumerate(theme['pages'])
                        if p['at'] - 0.5 / FPS <= seconds < p['at'] + p['seconds'] - 0.5 / FPS), None) if theme else None
        on_chapter = next((k for k, c in enumerate(theme['chapters']) if c['at'] <= seconds < c['at'] + c['seconds']),
                          None) if theme else None
        if on_page is not None:
            canvas = self.fixed['bg'].copy()
            entry = theme['pages'][on_page]
            into = max(seconds - entry['at'], 0.0)
            has_person = self.style if routes[i]['who'] in ('face', 'body') and routes[i]['range'] else None
            if entry['card'] or entry['reveal']:                    # 內建圖卡：項目依序淡入
                self.page(on_page, self.shown_of(entry, into), has_person).on(canvas)
            else:
                self.page(on_page, (), has_person).on(canvas, into * FPS / FADE)
            if has_person == 'sticker':                             # 白邊去背，站在下緣
                person.place_sticker(canvas, person.sticker(frame, self.matte(frame), max(int(src_h * 0.012), 4)),
                                     routes[i]['range'], layout)
            elif has_person:                                        # 圓框
                known = [p for f, p in routes[i]['samples'] if p and f <= n - start] or \
                    [p for _, p in routes[i]['samples'] if p]
                self.circle.put(canvas, frame, known[-1] if known else None, (src_w, src_h))
                self.around.on(canvas)
        elif self.window:
            canvas = self.window.put(frame, face_x)
        elif self.fill == 'crop' and self.reframing:
            canvas = cover(frame, width, height)                    # 正中間
        elif not self.reframing and not self.wider:
            near = kind == 'video' and width / height <= src_w / src_h * 1.08
            canvas = frame.copy() if (src_w, src_h) == (width, height) else cover(frame, width, height, cy=0 if near else None)      # 只差一點點的比例：多的從下面切，不切頭
        elif kind == 'video' and i in self.paths:                    # 跟著人裁；直式影片對正中間
            canvas = framed(frame, width, height, face_x, self.scales.get(i, 1.0), self.tops.get(i, 0.0))
        else:                                                       # 圖卡或找不到臉：整張放得下，周圍鋪底
            if self.console:
                canvas = self.fixed['bg'].copy()
            else:
                canvas = np.zeros((height, width, 3), np.uint8) if self.fill == 'black' else blurred(frame, width, height)
            wide = round(height * src_w / src_h / 2) * 2
            paste_card(canvas, frame, ((width - wide) // 2, 0, wide, height) if self.wider else layout.card)
        return canvas

    def picture(self, n, frame):
        """底下那層，加上疊加素材。畫面特效和文字貼紙接在它上面。"""
        return self.cover_up(n, self.under(n, frame))

    def cover_up(self, n, canvas, person_mask=None, ready=None):
        for overlay in self.overlays:
            overlay.put(canvas, n, person_mask, (ready or {}).get(id(overlay)))
            if overlay.first <= n < overlay.last:
                person_mask = None                                  # 遮罩是照沒蓋東西的畫面算的，只給第一個用
        return canvas

    def pictures(self, frames, start=0):
        """整支逐格。人物摳圖那幾格：認人照順序一格接一格，貼上去的部分幾格同時算。"""
        def jobs():
            for n, frame in enumerate(frames, start):
                canvas = self.under(n, frame)
                now = [o for o in self.overlays if o.first <= n < o.last]
                if not (now and now[0].item['mode'] == 'cutout' and self.matte and all(o.loose() for o in now)):
                    yield self.cover_up(n, canvas)
                    continue
                yield functools.partial(self.cover_up, n, canvas, self.matte(canvas), {id(o): o.fetch(n) for o in now})
        return inorder.run(jobs())

    def finish(self, n, canvas):
        """最上層：控制台外框、標題、字幕。"""
        theme, layout, seconds = self.theme, self.layout, n / FPS
        canvas = np.require(canvas, requirements=['C', 'W'])   # 裁切剛好同大小時是唯讀的視圖
        on_page = next((k for k, p in enumerate(theme['pages'])
                        if p['at'] - 0.5 / FPS <= seconds < p['at'] + p['seconds'] - 0.5 / FPS), None) if theme else None
        on_chapter = next((k for k, c in enumerate(theme['chapters']) if c['at'] <= seconds < c['at'] + c['seconds']),
                          None) if theme else None
        if self.console:
            self.fixed['hud'].on(canvas)
            current = sum(1 for c in theme['chapters'] if c['at'] <= seconds) - 1
            self.steps(current).on(canvas)
            if theme['title'] and seconds < TITLE_SECONDS and on_page is None:
                self.fixed['title'].on(canvas, n / FADE)
        showing_title = bool(theme) and bool(theme['title']) and seconds < TITLE_SECONDS
        for k, (a, b, _, _) in enumerate(self.events):
            if a <= n < b and not showing_title:
                self.caption(k).on(canvas, (n - a + 1) / 3)
                break
        if on_chapter is not None:
            self.chapter_card(on_chapter).on(canvas, (seconds - theme['chapters'][on_chapter]['at']) * FPS / FADE)
            for k, (a, b, _, _) in enumerate(self.events):
                if a <= n < b:
                    self.caption(k).on(canvas)
                    break
        return canvas

    def seek(self, n):
        for overlay in self.overlays:
            overlay.seek(n)

    def close(self):
        for overlay in self.overlays:
            overlay.close()


def use_canvas():
    canvas_dir = str(Path(__file__).resolve().parent.parent / 'canvas')
    if canvas_dir not in sys.path:
        sys.path.append(canvas_dir)                                 # 放最後，免得蓋掉剪輯台同名模組


def finders(find, find_body, segments):
    """只有實拍段才需要找人；沒有就不載模型。"""
    if any(s[2] == 'video' for s in segments):
        if find is None:
            import fx
            find = fx.People().faces
        find_body = find_body or person.body_finder()
    return find, find_body


def routes_once(source, size, segments, find, find_body, keep=False):
    """整支看一次人在哪。遮擋閘門先看過（keep），正式出片時影片和分段都沒變就直接拿來用，不再整支重看。"""
    note = Path(source).with_name(Path(source).stem + '.routes.json')
    stat = Path(source).stat()
    key = json.loads(json.dumps([stat.st_size, stat.st_mtime_ns, size, segments]))
    if find is None and find_body is None and not keep and note.is_file():
        saved = json.loads(note.read_text(encoding='utf-8'))
        note.unlink()
        if saved['key'] == key:
            return [dict(r, samples=[(at, tuple(spot) if spot else None) for at, spot in r['samples']]) for r in saved['routes']]
    routes = route_segments(source, size, segments, *finders(find, find_body, segments))
    if keep and find is None and find_body is None:
        note.write_text(json.dumps({'key': key, 'routes': routes}), encoding='utf-8')
    return routes


def grab(path, index, size):
    """影片第 index 格（跳過去取，長片也快）。"""
    width, height = size
    for back in (0.004, 0.04, 0.1):                                 # 很多段接起來會差幾毫秒，最後一格可能比算的早一點
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{max(index / FPS - back, 0):.3f}', '-i', str(path), '-frames:v', '1',
                              '-vf', f'scale={width}:{height}', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                             capture_output=True, check=True, timeout=120).stdout
        if raw:
            break
    if len(raw) != width * height * 3:
        raise RuntimeError(f'{Path(path).name} 沒有第 {index} 格')
    return np.frombuffer(raw, np.uint8).reshape(height, width, 3).copy()


def place_items(picture, size, items, people, total, title_y=None):
    """文字／貼紙先定位一次：看整段期間「裁好的畫面」上的臉，整段不動。
    picture(成片第幾格, 來源第幾格) → 那一格裁好的畫面。"""
    import fx
    placed = []
    for item in items:
        if fx.kind(item['name']) != 'element':
            placed.append(item)
            continue
        looks = item.get('look') or [[f, f] for f in fx.sample_frames(item['f0'], min(item['f1'], total))]
        faces = [face for f, index in looks for face in people.faces(picture(f, index))]
        placed.append(dict(item, spot=fx.spot_for(item['name'], item, faces, size, title_y)))
    return placed


def effected(composer, frames, items, people, start=0):
    """在裁好的畫面上套鏡頭動作、畫面特效、文字貼紙。"""
    import fx
    video = lambda n: composer.segments[segment_of(composer.segments, n)][2] == 'video'
    return fx.process(frames, items, {}, video, people, start)


def compose(plan, find=None, find_body=None, matte=None, people=None):
    source, out = Path(plan['source']), Path(plan['out'])
    use_canvas()
    src_w, src_h, total = probe(source)
    segments = [list(s) for s in plan.get('segments') or [[0, total, 'video']]]
    clear = Path(plan['detect']) if plan.get('detect') else None    # 取景看沒打碼的版本，打了碼才認不出臉
    routes = routes_once(clear or source, (src_w, src_h), segments, find, find_body)                    # 第一步：先算出每一段的人物範圍
    report = []
    for i, r in enumerate(routes):
        span = segments[i][0] / FPS, segments[i][1] / FPS
        print(f"ROUTE {i} {span[0]:.1f}-{span[1]:.1f}s who={r['who']} faces={r['faces']:.0%} "
              f"people={r['bodies']:.0%} range={r['range']}", flush=True)
        report.append({'start': round(span[0], 2), 'end': round(span[1], 2), 'who': r['who'], 'range': r['range'],
                       'faces': r['faces'], 'people': r['bodies']})
    items = plan.get('fx') or []
    if items:
        import fx
        people = people or fx.People()
        matte = matte or (people.matte if plan.get('theme') else None)
    composer = Composer(plan, (src_w, src_h), total, segments, routes, matte)
    width, height = composer.width, composer.height
    for i, scale in composer.scales.items():
        report[i]['scale'] = round(scale, 3)
    out.with_name(out.stem + '.person.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    if items:
        items = place_items(lambda f, index: composer.picture(f, grab(source, index, (src_w, src_h))), (width, height), items, people,
                            total, plan.get('title_y'))
    temp = out.with_name(out.stem + '.tmp.mp4')
    encoder = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{width}x{height}',
                                '-r', str(FPS), '-i', '-', '-i', str(source), '-map', '0:v', '-map', '1:a?', *ENCODE,
                                '-c:a', 'copy', '-movflags', '+faststart', str(temp)], stdin=subprocess.PIPE)
    process = reader(source, src_w, src_h)
    written = 0
    try:
        pictures = composer.pictures(frames_of(process, src_w, src_h))
        if items:
            pictures = effected(composer, pictures, items, people)
        for n, canvas in enumerate(pictures):
            encoder.stdin.write(np.ascontiguousarray(composer.finish(n, canvas)).tobytes())
            written += 1
            if written % 300 == 0:
                print(f'REFRAME {written}/{total}', flush=True)
        encoder.stdin.close()
        if encoder.wait(timeout=1800):
            raise RuntimeError('直橫版編碼失敗')
    finally:
        composer.close()
        process.stdout.close()
        process.kill()
        process.wait(timeout=60)
        if encoder.poll() is None:
            encoder.kill()
    if written != total:
        temp.unlink(missing_ok=True)
        raise RuntimeError(f'直橫版格數不對：要 {total}，寫了 {written}')
    temp.replace(out)
    if clear:
        clear.unlink(missing_ok=True)                              # 只給取景用，下次出片會重做
    print(f'REFRAME_OK {width}x{height} frames={written} follow={len(composer.paths)}', flush=True)


CLEAN_STEP, CLEAN_HEIGHT = 6, 360                                 # 遮擋閘門取樣：每 6 格一格（每 0.2 秒，任何 ≥0.2 秒的遮擋一定被量到）、縮到 360 高


def clean(plan, out, find=None, find_body=None):
    """遮擋閘門用的乾淨小片：成片每 CLEAN_STEP 格取一格「裁好比例、還沒放字幕與疊加素材」的畫面。
    第 k 格＝成片第 k×CLEAN_STEP 格，所以小片的時間和成片對得上。
    縮法和畫質讓量到的人跟即時預覽（places.shrink，沒有壓縮）幾乎一樣，兩邊的字才會放在同一個位置。"""
    source, out = Path(plan['source']), Path(out)
    use_canvas()
    src_w, src_h, total = probe(source)
    segments = [list(s) for s in plan.get('segments') or [[0, total, 'video']]]
    clear = Path(plan['detect']) if plan.get('detect') else None
    routes = routes_once(clear or source, (src_w, src_h), segments, find, find_body, keep=True)
    composer = Composer(dict(plan, overlays=[], events=[]), (src_w, src_h), total, segments, routes)
    width, height = composer.width, composer.height
    temp = out.with_name(out.stem + '.tmp.mp4')
    encoder = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{width}x{height}',
                                '-r', f'{FPS}/{CLEAN_STEP}', '-i', '-', '-vf', f'scale=-2:{CLEAN_HEIGHT}:flags=area', '-c:v', 'libx264',
                                '-preset', 'veryfast', '-crf', '8', '-pix_fmt', 'yuv420p', str(temp)], stdin=subprocess.PIPE)
    process = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', str(source), '-vf',
                                f"select='not(mod(n\\,{CLEAN_STEP}))',scale={src_w}:{src_h}", '-fps_mode', 'passthrough',
                                '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
    written = 0
    try:
        for k, frame in enumerate(frames_of(process, src_w, src_h)):
            n = min(k * CLEAN_STEP, total - 1)
            encoder.stdin.write(np.ascontiguousarray(composer.picture(n, frame)).tobytes())
            written += 1
        encoder.stdin.close()
        if encoder.wait(timeout=1800):
            raise RuntimeError('乾淨小片編碼失敗')
    finally:
        composer.close()
        process.stdout.close()
        process.kill()
        process.wait(timeout=60)
        if encoder.poll() is None:
            encoder.kill()
    want = (total + CLEAN_STEP - 1) // CLEAN_STEP
    if written != want:
        temp.unlink(missing_ok=True)
        raise RuntimeError(f'乾淨小片格數不對：要 {want}，寫了 {written}')
    temp.replace(out)
    print(f'CLEAN_OK {width}x{height} frames={written} step={CLEAN_STEP}', flush=True)


def pictures(plan, source, frames, total, size=None):
    """一格一格取「裁好的畫面」給自動擺位看。frames＝[[成片第幾格, 來源第幾格]]；plan 是 None＝原本就是橫式，不用裁。"""
    width, height = size or probe(Path(source))[:2]                 # 長片的預覽片小一號：照正常的畫布大小取
    if plan is None:
        yield from (grab(source, index, (width, height)) for _, index in frames)
        return
    use_canvas()
    segments = [list(s) for s in plan.get('segments') or [[0, total, 'video']]]
    find, find_body = finders(None, None, [s for s in segments if s[2] == 'video'])
    for f, index in frames:
        raw, at = grab(source, index, (width, height)), segment_of(segments, f)
        found = route_segments(None, (width, height), [[f, f + 1, *segments[at][2:]]], find, find_body, frames=[(f, raw)])[0]
        blank = {'who': 'none', 'samples': [], 'range': None, 'faces': 0.0, 'bodies': 0.0}
        parts = [list(s) for s in segments]
        parts[at] = [f, *segments[at][1:]]
        composer = Composer(plan, (width, height), total, parts, [found if i == at else blank for i in range(len(segments))], None)
        try:
            yield np.ascontiguousarray(composer.picture(f, raw))
        finally:
            composer.close()


def still_places(plan, n, total, single, size):
    """版面試看：和第 n 格同時出現的字、小圖，照出片的遮擋閘門放好。回傳換過位置的計畫；算不出來就照原本的。"""
    import places
    try:
        found = places.Places(plan)
        part = next((p for p in found.parts if p.span()[0] <= n < p.span()[1]), None)
        if part is None:
            return plan
        look, rows = places.cover_gate.watcher(), []
        width, height = sound.frame_size({'ratio': plan['ratio'], 'height': plan['height']})
        for f in part.frames(total, few=True):
            raw = grab(plan['source'], plan['gate']['shown'][f // CLEAN_STEP], size)
            composer = single(f, raw)
            try:
                small = places.shrink(composer.under(f, raw))
            finally:
                composer.close()
            rows.append({'t': round(f / FPS, 3), **look(small)})
        return found.put(plan, part, found.judge(part, rows, places.clean_size(width, height)))
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        logging.getLogger('studio.reframe').warning('版面試看沒辦法先避開人物：%s', error)
        return plan


def still(plan, find=None, find_body=None, matte=None, people=None):
    """版面試看：plan 多一個 'still': {'image': 這一格的原畫面, 'frame': 成片第幾格, 'total': 成片總格數}。"""
    ask = plan['still']
    use_canvas()
    frame = np.asarray(Image.open(ask['image']).convert('RGB'))
    size, n, total = (frame.shape[1], frame.shape[0]), int(ask['frame']), int(ask['total'])
    segments = [list(s) for s in plan.get('segments') or [[0, total, 'video']]]
    content, items = plan.get('content') or [], [e for e in plan.get('fx') or [] if e['f0'] <= n < e['f1']]
    if content or items:
        import fx
        people = people or fx.People()
        matte = matte or (people.matte if plan.get('theme') else None)
    find, find_body = finders(find, find_body, [s for s in segments if s[2] == 'video'])   # 模型只載一次

    def single(f, raw):
        """只看這一格有沒有人，做出這一格用的排版器（裁切路徑從這一格起算）。"""
        at = segment_of(segments, f)
        one = [[f, f + 1, *segments[at][2:]]]
        found = route_segments(None, size, one, find, find_body, frames=[(f, raw)])[0]
        blank = {'who': 'none', 'samples': [], 'range': None, 'faces': 0.0, 'bodies': 0.0}
        routes = [found if i == at else blank for i in range(len(segments))]
        parts = [list(s) for s in segments]
        parts[at] = [f, *segments[at][1:]]
        return Composer(plan, size, total, parts, routes, matte)

    def picture(f, index):
        raw = grab(plan['source'], index, size)
        composer = single(f, raw)
        try:
            return composer.picture(f, raw)
        finally:
            composer.close()

    if plan.get('gate'):                                            # 出片前會挪的字先挪好
        plan = still_places(plan, n, total, single, size)
        items = [e for e in plan.get('fx') or [] if e['f0'] <= n < e['f1']]
    composer = single(n, frame)                                     # 取景用沒打碼的原畫面算
    try:
        if items:
            items = place_items(picture, (composer.width, composer.height), items, people, total, plan.get('title_y'))
        if content:                                                 # 打碼這類畫在原片上
            kind = segments[segment_of(segments, n)][2]
            frame = next(fx.process(iter([frame]), content, {}, kind == 'video', people, n))
        canvas = composer.picture(n, frame)
        if items:
            canvas = next(effected(composer, iter([canvas]), items, people, n))
        Image.fromarray(np.ascontiguousarray(composer.finish(n, canvas))).save(plan['out'], 'JPEG', quality=88)
    finally:
        composer.close()
    print(f'STILL_OK {plan["out"]}', flush=True)


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s %(message)s')
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 and not (len(args) == 3 and args[1] == '--clean'):
        print('用法：reframe.py plan.json [--clean 乾淨小片.mp4]', file=sys.stderr)
        return 2
    try:
        plan = json.loads(Path(args[0]).read_text(encoding='utf-8'))
        if len(args) == 3:
            clean(plan, args[2])
        else:
            still(plan) if plan.get('still') else compose(plan)
    except Exception:
        log.exception('REFRAME_ERROR')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
