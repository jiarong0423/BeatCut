#!/usr/bin/env python3
"""人物層：OpenCV 先算出人物範圍；要出現人物時用「白邊去背」或「圓框」（控制台圈、白邊兩款）。

範圍：YuNet（臉）＋ PP-HumanSeg（人形），都由 OpenCV 跑，回傳原片座標的框。
呈現：位置在整段裡固定（用整段的人物範圍），不跟著每格晃。
"""
import copy
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import machine

STYLES = {'sticker': '白邊去背', 'ring': '圓框（控制台圈）', 'white': '圓框（白邊）'}
BODY_MIN = 0.06               # 人形不到畫面 6% 不算人物


def body_finder():
    """回傳 frame(RGB) → 主要人物的框 (x0, y0, x1, y1) 或 None。"""
    import cv2
    import fx
    model = next((p for p in (Path(c).expanduser() for c in fx.HUMANSEG if c) if p.is_file()), None)
    if model is None:
        raise RuntimeError('缺人形模型 human_segmentation_pphumanseg_2023mar.onnx')
    net = machine.net(model)

    def find(frame):
        net.setInput(cv2.dnn.blobFromImage(frame, 1 / 127.5, (192, 192), (127.5,) * 3))
        scores = net.forward()[0]
        return largest(cv2.resize((scores[1] > scores[0]).astype(np.uint8), (frame.shape[1], frame.shape[0]),
                                  interpolation=cv2.INTER_NEAREST))
    return find


def largest(mask):
    """遮罩裡最大那一塊的框；太小回傳 None。"""
    import cv2
    if mask.mean() < BODY_MIN:
        return None
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    if count < 2:
        return None
    x, y, w, h, _ = stats[1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))]
    return (int(x), int(y), int(x + w), int(y + h))


def from_face(face, size):
    """只有臉的時候，用臉推估上半身範圍。"""
    x0, y0, x1, y1 = face
    w, h = x1 - x0, y1 - y0
    cx = (x0 + x1) / 2
    return (max(int(cx - w * 1.6), 0), max(int(y0 - h * 0.6), 0), min(int(cx + w * 1.6), size[0]), size[1])


def span(boxes, size):
    """整段的人物範圍：框的中位外緣（單一格的誤判不會把範圍撐大）。"""
    if not boxes:
        return None
    a = np.array(boxes, dtype=float)
    out = [np.percentile(a[:, 0], 10), np.percentile(a[:, 1], 10), np.percentile(a[:, 2], 90), np.percentile(a[:, 3], 90)]
    return (int(max(out[0], 0)), int(max(out[1], 0)), int(min(out[2], size[0])), int(min(out[3], size[1])))


# ── 白邊去背 ──────────────────────────────────────────
def sticker(frame, matte, border):
    """frame＝原片 RGB、matte＝0..1。回傳同尺寸 RGBA：人物外面一圈白邊。"""
    import cv2
    solid = (matte > 0.5).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(solid, 8)
    if count > 1:                                            # 丟掉零碎小塊
        areas = stats[1:, cv2.CC_STAT_AREA]
        keep = 1 + np.flatnonzero(areas >= areas.max() * 0.08)
        solid = np.isin(labels, keep).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (border * 2 + 1, border * 2 + 1))
    # 先在四周補一圈再膨脹，貼齊畫面邊的地方才不會多一條白線
    padded = cv2.copyMakeBorder(solid, border, border, border, border, cv2.BORDER_REPLICATE)
    wide = cv2.dilate(padded, kernel)[border:-border, border:-border]
    edge = cv2.GaussianBlur(wide.astype(np.float32), (0, 0), max(border / 6, 0.8))
    edge = np.clip((edge - 0.5) * 3 + 0.5, 0, 1)
    inside = cv2.GaussianBlur(np.where(solid > 0, matte, 0).astype(np.float32), (0, 0), 0.8)[..., None]
    rgb = frame.astype(np.float32) * inside + 255.0 * (1 - inside)
    return np.dstack([np.clip(rgb, 0, 255), edge * 255]).astype(np.uint8)


def place_sticker(canvas, cut, box, layout):
    """把去背人物放到畫面下緣。box＝人物在原片的範圍（整段固定）。canvas 是 RGB ndarray，直接改。"""
    x0, y0, x1, y1 = box
    height, width = cut.shape[:2]
    pad = int((y1 - y0) * 0.05)
    x0, y0, x1 = max(x0 - pad, 0), max(y0 - pad, 0), min(x1 + pad, width)
    y1 = min(y1 + (0 if y1 >= height - 2 else pad), height)
    part = Image.fromarray(cut[y0:y1, x0:x1], 'RGBA')
    want_h = layout.h * (0.38 if layout.tall else 0.62)
    want_w = layout.w * (0.62 if layout.tall else 0.32)
    scale = min(want_h / part.height, want_w / part.width)
    part = part.resize((max(int(part.width * scale), 1), max(int(part.height * scale), 1)), Image.LANCZOS)
    centre = layout.w * (0.68 if layout.tall else 0.83)
    left = int(min(max(centre - part.width / 2, 0), layout.w - part.width))
    top = layout.h - part.height
    base = Image.fromarray(canvas).convert('RGBA')
    shade = Image.new('RGBA', base.size, (0, 0, 0, 0))
    shade.paste((0, 6, 16, 150), (left + int(10 * layout.u), top + int(12 * layout.u)), part.getchannel('A'))
    base.alpha_composite(shade.filter(ImageFilter.GaussianBlur(16 * layout.u)))
    base.alpha_composite(part, (left, top))
    canvas[...] = np.asarray(base.convert('RGB'))
    return (left, top, left + part.width, layout.h)


# ── 圓框 ──────────────────────────────────────────────
class Circle:
    """右上角圓框。style：ring＝控制台圈（線和弧），white＝白色粗邊。"""

    def __init__(self, layout, style, accent, ring=None):
        cx, cy, r = layout.pip
        self.d = int(r * 2)
        self.x, self.y = int(cx - r), int(cy - r)
        big = Image.new('L', (self.d * 4, self.d * 4), 0)
        ImageDraw.Draw(big).ellipse([0, 0, self.d * 4 - 1, self.d * 4 - 1], fill=255)
        self.mask = np.asarray(big.resize((self.d, self.d), Image.LANCZOS), dtype=np.uint16)[..., None]
        if style == 'white':
            u = layout.u
            frame = Image.new('RGBA', (layout.w, layout.h), (0, 0, 0, 0))
            shade = Image.new('RGBA', frame.size, (0, 0, 0, 0))
            ImageDraw.Draw(shade).ellipse([cx - r, cy - r + 12 * u, cx + r, cy + r + 12 * u], outline=(0, 6, 16, 160), width=int(18 * u))
            frame.alpha_composite(shade.filter(ImageFilter.GaussianBlur(12 * u)))
            ImageDraw.Draw(frame).ellipse([cx - r - 5 * u, cy - r - 5 * u, cx + r + 5 * u, cy + r + 5 * u],
                                          outline=(255, 255, 255, 255), width=max(int(12 * u), 3))
            ring = frame
        self.ring = ring

    def put(self, canvas, frame, head, src):
        """head＝(cx, cy, 寬) 原片座標或 None；把頭肩裁成圓放上去。"""
        import cv2
        src_w, src_h = src
        half = max(head[2] * 1.3, src_h * 0.2) if head else src_h / 2
        cx, cy = (head[0], head[1]) if head else (src_w / 2, src_h / 2)
        half = min(half, src_h / 2, src_w / 2)
        x0, y0 = int(np.clip(cx - half, 0, src_w - 2 * half)), int(np.clip(cy - half, 0, src_h - 2 * half))
        small = cv2.resize(frame[y0:y0 + int(2 * half), x0:x0 + int(2 * half)], (self.d, self.d), interpolation=cv2.INTER_AREA)
        area = canvas[self.y:self.y + self.d, self.x:self.x + self.d].astype(np.uint16)
        canvas[self.y:self.y + self.d, self.x:self.x + self.d] = \
            ((area * (255 - self.mask) + small.astype(np.uint16) * self.mask + 127) // 255).astype(np.uint8)


def caption_layout(layout, style):
    """直式的白邊去背會佔住下緣：那幾句字幕整行上移到人物頭頂上方，不壓臉。"""
    if not (layout.tall and style == 'sticker'):
        return layout
    lifted = copy.copy(layout)
    lifted.caption_y = layout.h * 0.556
    return lifted


def card_area(layout, style):
    """人物佔掉之後，圖卡能用的範圍 (x0, y0, x1, y1)。style=None 表示沒有人物。"""
    u = layout.u
    if layout.tall:
        top, bottom = layout.steps_y + 90 * u, layout.h * 0.71
        if style in ('ring', 'white'):
            top = layout.pip[1] + layout.pip[2] + 30 * u
        if style == 'sticker':
            bottom = layout.h * 0.495
        return (50 * u, top, layout.w - 50 * u, bottom)
    top, bottom, right = layout.steps_y + 70 * u, layout.h * 0.80, layout.w - 90 * u
    if style in ('ring', 'white'):
        right = layout.pip[0] - layout.pip[2] - 36 * u
    if style == 'sticker':
        right = layout.w * 0.66
    return (90 * u, top, right, bottom)
