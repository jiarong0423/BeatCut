"""花字：用開源字型＋程式畫出描邊、漸層、光暈、立體、底框。文字特效與字幕樣式共用這一套。"""
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw

import fonts

WHITE, BLACK = (255, 255, 255), (16, 18, 24)
GOLD, RED, BLUE, GREEN, PINK = (255, 214, 82), (235, 64, 64), (70, 156, 255), (72, 208, 132), (255, 110, 170)
COLOURS = (('', '照樣式'), ('white', '白'), ('gold', '黃'), ('red', '紅'), ('blue', '藍'), ('green', '綠'), ('pink', '粉'), ('black', '黑'))
NAMED = {'white': WHITE, 'gold': GOLD, 'red': RED, 'blue': BLUE, 'green': GREEN, 'pink': PINK, 'black': BLACK}

# fill：單色或由上到下的漸層；strokes：[(寬度÷字級, 顏色)] 由外到內；glow：(顏色, 半徑÷字級)；
# shadow：(位移÷字級, 模糊÷字級, 透明度)；extrude：(顏色, 厚度÷字級)；box：(顏色, 透明度, 圓角÷字級)
STYLES = {
    'white_edge': ('白字黑邊', {'fill': WHITE, 'strokes': [(0.09, BLACK)], 'shadow': (0.05, 0.04, 0.5)}),
    'gold_edge': ('黃字黑邊', {'fill': GOLD, 'strokes': [(0.10, BLACK)], 'shadow': (0.05, 0.04, 0.5)}),
    'gold_grad': ('漸層金', {'fill': ((255, 246, 190), (240, 164, 30)), 'strokes': [(0.10, (96, 52, 8))], 'shadow': (0.07, 0.05, 0.6)}),
    'candy': ('漸層粉藍', {'fill': ((255, 140, 196), (110, 170, 255)), 'strokes': [(0.12, WHITE)], 'shadow': (0.06, 0.06, 0.45)}),
    'sunset': ('漸層橘紅', {'fill': ((255, 214, 80), (240, 60, 70)), 'strokes': [(0.10, WHITE), (0.035, (120, 20, 30))]}),
    'mint': ('薄荷', {'fill': ((230, 255, 240), (60, 214, 170)), 'strokes': [(0.10, (10, 80, 70))]}),
    'neon_blue': ('霓虹藍', {'fill': (232, 248, 255), 'strokes': [(0.035, BLUE)], 'glow': (BLUE, 0.20)}),
    'neon_pink': ('霓虹粉', {'fill': (255, 236, 246), 'strokes': [(0.035, PINK)], 'glow': (PINK, 0.20)}),
    'block_red': ('立體紅', {'fill': WHITE, 'strokes': [(0.05, RED)], 'extrude': ((140, 24, 30), 0.10), 'shadow': (0.13, 0.06, 0.45)}),
    'block_gold': ('立體黃', {'fill': ((255, 250, 200), (255, 190, 40)), 'strokes': [(0.05, (70, 40, 6))], 'extrude': ((70, 40, 6), 0.11)}),
    'black_box': ('黑底白字', {'fill': WHITE, 'box': (BLACK, 0.82, 0.14)}),
    'gold_box': ('黃底黑字', {'fill': BLACK, 'box': (GOLD, 1.0, 0.14)}),
    'white_pill': ('白膠囊', {'fill': (30, 34, 44), 'box': (WHITE, 0.96, 0.65)}),
    'red_tag': ('紅標籤', {'fill': WHITE, 'box': ((216, 48, 56), 1.0, 0.08), 'shadow': (0.06, 0.04, 0.4)}),
    'double': ('雙層描邊', {'fill': WHITE, 'strokes': [(0.17, BLACK), (0.09, (255, 90, 90))]}),
    'sticker_edge': ('貼紙字', {'fill': (40, 44, 58), 'strokes': [(0.16, WHITE)], 'shadow': (0.08, 0.07, 0.5)}),
    'hollow': ('空心', {'fill': None, 'strokes': [(0.04, WHITE)], 'shadow': (0.05, 0.05, 0.6)}),
    'glow_teal': ('青光字幕', {'fill': WHITE, 'strokes': [(0.03, (12, 96, 88))], 'glow': ((24, 190, 170), 0.34)}),
    'glow_red': ('紅光字幕', {'fill': WHITE, 'strokes': [(0.03, (110, 16, 24))], 'glow': ((214, 34, 48), 0.34)}),
    'glow_blue': ('藍光字幕', {'fill': WHITE, 'strokes': [(0.03, (24, 34, 120))], 'glow': ((62, 84, 230), 0.34)}),
    'soft': ('柔影', {'fill': WHITE, 'shadow': (0.04, 0.12, 0.85)}),
}


def paint(canvas, mask, colour, alpha=1.0):
    """把顏色照遮罩蓋到 RGBA float 畫布上（colour 可以是一整張 RGB）。"""
    a = (mask.astype(np.float32) / 255 * alpha)[..., None]
    under = canvas[..., 3:4]
    out_a = a + under * (1 - a)
    colour = np.broadcast_to(np.asarray(colour, np.float32), canvas[..., :3].shape)
    canvas[..., :3] = (colour * a + canvas[..., :3] * under * (1 - a)) / np.maximum(out_a, 1e-6)
    canvas[..., 3:4] = out_a


def shift(mask, dx, dy):
    return cv2.warpAffine(mask, np.float32([[1, 0, dx], [0, 1, dy]]), (mask.shape[1], mask.shape[0]))


@lru_cache(maxsize=48)
def rows(text, style, font='noto', size=110, colour=''):
    """一行就是 render；有換行就一行一行畫好、置中疊起來，底框剛好接著不重疊。"""
    layers = [render(line.strip(), style, font, size, colour) for line in text.split('\n') if line.strip()]
    if len(layers) < 2:
        return layers[0] if layers else render(text, style, font, size, colour)
    step = int(size * (1.52 if 'box' in STYLES[style][1] else 1.24))
    height, width = step * (len(layers) - 1) + layers[0].shape[0], max(layer.shape[1] for layer in layers)
    canvas = np.zeros((height, width, 4), np.float32)
    for i, layer in enumerate(layers):
        left = (width - layer.shape[1]) // 2
        spot = canvas[i * step:i * step + layer.shape[0], left:left + layer.shape[1]]
        over = layer[..., 3:4].astype(np.float32) / 255
        alpha = over + spot[..., 3:4] * (1 - over)
        spot[..., :3] = (layer[..., :3] * over + spot[..., :3] * spot[..., 3:4] * (1 - over)) / np.maximum(alpha, 1e-6)
        spot[..., 3:4] = alpha
    out = np.dstack([np.clip(canvas[..., :3], 0, 255), canvas[..., 3] * 255]).round().astype(np.uint8)
    out.setflags(write=False)
    return out


@lru_cache(maxsize=96)
def render(text, style, font='noto', size=110, colour='', gold=()):
    """回傳 RGBA uint8。gold＝要標成金色的字（索引）。"""
    if style not in STYLES:
        raise ValueError(f'沒有這個文字樣式：{style}')
    look = STYLES[style][1]
    size = max(int(size), 8)
    pieces = [(fonts.load(key, size), part) for key, part in fonts.runs(font, text or ' ')]
    widest = max([w for w, _ in look.get('strokes', [])], default=0)
    glow = look.get('glow')
    extrude = look.get('extrude')
    shadow = look.get('shadow')
    reach = widest + (glow[1] * 2.2 if glow else 0) + (extrude[1] if extrude else 0) + (shadow[0] + shadow[1] * 2 if shadow else 0)
    pad_x = int(size * (reach + (0.34 if 'box' in look else 0.08))) + 2
    pad_y = int(size * (reach + (0.16 if 'box' in look else 0.08))) + 2
    text_w = int(sum(f.getlength(part) for f, part in pieces)) + 1
    ascent, descent = int(size * 0.98), int(size * 0.28)
    width, height = text_w + pad_x * 2, ascent + descent + pad_y * 2

    def mask_of(stroke, only=None):
        image = Image.new('L', (width, height), 0)
        draw = ImageDraw.Draw(image)
        x, at = float(pad_x), 0
        for f, part in pieces:
            if only is None:
                draw.text((x, pad_y + ascent), part, font=f, fill=255, anchor='ls', stroke_width=stroke, stroke_fill=255)
                x += f.getlength(part)
                continue
            for ch in part:
                if at in only:
                    draw.text((x, pad_y + ascent), ch, font=f, fill=255, anchor='ls')
                x += f.getlength(ch)
                at += 1
        return np.asarray(image)

    canvas = np.zeros((height, width, 4), np.float32)
    body = mask_of(0)
    outer = mask_of(max(int(round(widest * size)), 1)) if widest else body
    if 'box' in look:
        box_colour, alpha, radius = look['box']
        image = Image.new('L', (width, height), 0)
        inset_x, inset_y = pad_x - int(size * 0.34), pad_y - int(size * 0.10)
        ImageDraw.Draw(image).rounded_rectangle((inset_x, inset_y, width - inset_x, height - inset_y), int(size * radius), fill=255)
        box = np.asarray(image)
        if shadow:
            paint(canvas, cv2.GaussianBlur(shift(box, shadow[0] * size, shadow[0] * size), (0, 0), max(shadow[1] * size, 0.5)), BLACK, shadow[2])
        paint(canvas, box, box_colour, alpha)
    if glow:
        halo = cv2.dilate(outer, np.ones((3, 3), np.uint8), iterations=max(int(size * glow[1] * 0.25), 1))
        halo = cv2.GaussianBlur(halo, (0, 0), size * glow[1] * 0.6)
        paint(canvas, np.clip(halo.astype(np.float32) * 1.5, 0, 255), glow[0])
    if shadow and 'box' not in look:
        paint(canvas, cv2.GaussianBlur(shift(outer, shadow[0] * size, shadow[0] * size), (0, 0), max(shadow[1] * size, 0.5)), BLACK, shadow[2])
    if extrude:
        depth = max(int(extrude[1] * size), 1)
        for k in range(depth, 0, -1):
            paint(canvas, shift(outer, k * 0.7, k), extrude[0])
    for ratio, stroke_colour in look.get('strokes', []):
        stroke = mask_of(max(int(round(ratio * size)), 1))
        if look['fill'] is None:
            stroke = cv2.subtract(stroke, body)
        paint(canvas, stroke, stroke_colour)
    fill = NAMED.get(colour, look['fill'])
    if fill is not None:
        if isinstance(fill[0], (tuple, list)):
            ramp = np.clip((np.arange(height) - pad_y) / max(ascent + descent * 0.5, 1), 0, 1)[:, None, None]
            fill = np.broadcast_to(np.array(fill[0]) * (1 - ramp) + np.array(fill[1]) * ramp, (height, width, 3))
        paint(canvas, body, fill)
    if gold:
        paint(canvas, mask_of(0, frozenset(gold)), GOLD)
    out = np.dstack([np.clip(canvas[..., :3], 0, 255), canvas[..., 3] * 255]).round().astype(np.uint8)
    out.setflags(write=False)
    return out
