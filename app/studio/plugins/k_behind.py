"""Effects that only make sense when the person is known: big words behind the person, two-tone and character-art backgrounds.
Written from scratch; ideas are common editing looks (see THIRD_PARTY.md)."""
import cv2
import numpy as np

import registry, typeset
from _element import position_fields

TONES = {'violet': ((38, 16, 92), (255, 170, 120)), 'mint': ((8, 52, 72), (190, 255, 214)), 'red': ((46, 6, 20), (255, 214, 190))}
RAMP = ' .:-=+*#%@'


def text_behind(frame, c):
    """The engine puts the person back on top, so the words end up behind them."""
    h, w = frame.shape[:2]
    v = lambda key: registry.value(registry.ENTRIES['text_behind'], c.item, key)
    layer = typeset.render(v('text'), 'white_edge', 'noto', 200, '')
    k = w * 0.96 / layer.shape[1]
    k = min(k, h * 0.3 / layer.shape[0]) * (1 + 0.25 * max(0.0, 1 - c.sec / 0.25) ** 2)       # lands with a small overshoot
    layer = cv2.resize(layer, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
    x0, y0 = int(v('x') * w - layer.shape[1] / 2), int(v('y') * h - layer.shape[0] / 2)
    left, top, right, bottom = max(x0, 0), max(y0, 0), min(x0 + layer.shape[1], w), min(y0 + layer.shape[0], h)
    if right <= left or bottom <= top:
        return frame
    piece = layer[top - y0:bottom - y0, left - x0:right - x0].astype(np.float32)
    a, out = piece[..., 3:] / 255, frame.copy()
    out[top:bottom, left:right] = (out[top:bottom, left:right] * (1 - a) + piece[..., :3] * a).astype(np.uint8)
    return out


def duotone(frame, c):
    dark, light = TONES[registry.value(registry.ENTRIES['duotone'], c.item, 'tone')]
    ramp = np.linspace(0, 1, 256)[:, None]
    ramp = ramp * ramp * (3 - 2 * ramp)
    table = (np.array(dark) * (1 - ramp) + np.array(light) * ramp).astype(np.uint8)
    return table[cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)]


_tiles = {}


def tiles(cell):
    if cell not in _tiles:
        out = np.zeros((len(RAMP), cell, cell), np.uint8)
        for k, ch in enumerate(RAMP):
            (tw, th), _ = cv2.getTextSize(ch, cv2.FONT_HERSHEY_SIMPLEX, cell / 26, 1)
            cv2.putText(out[k], ch, ((cell - tw) // 2, (cell + th) // 2), cv2.FONT_HERSHEY_SIMPLEX, cell / 26, 255, 1, cv2.LINE_AA)
        _tiles[cell] = out
    return _tiles[cell]


def ascii_art(frame, c):
    """Every cell becomes the character whose ink matches its brightness, kept in the cell's own colour."""
    h, w = frame.shape[:2]
    cell = max(min(h, w) // 60, 8)
    rows, cols = -(-h // cell), -(-w // cell)
    small = cv2.resize(frame, (cols, rows), interpolation=cv2.INTER_AREA)
    level = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.int32) * (len(RAMP) - 1) // 255
    ink = tiles(cell)[level].transpose(0, 2, 1, 3).reshape(rows * cell, cols * cell)[:h, :w]
    colour = np.clip(cv2.resize(small, (cols * cell, rows * cell), interpolation=cv2.INTER_NEAREST)[:h, :w] * 1.4 + 40, 0, 255)
    return (colour * (ink[..., None] / 255.0) + 10).clip(0, 255).astype(np.uint8)


registry.add('overlay', 'text_behind', '字在人後面', 'fx', '人物背景', text_behind, use='大字放在人後面', dur=3.0, cover='background', hold=True,
             fields=[registry.field('text', '文字', 'text', 'WOW')] + position_fields(0.2), thumb_fields={'text': 'WOW'})
registry.add('overlay', 'duotone', '雙色背景', 'fx', '人物背景', duotone, use='背景變兩色，人保持原色', dur=3.0, hold=True,
             fields=[registry.field('tone', '配色', 'select', 'violet', options=[('violet', '紫橘'), ('mint', '薄荷'), ('red', '酒紅')])])
registry.add('overlay', 'ascii_art', '字元背景', 'fx', '人物背景', ascii_art, use='背景變成文字拼的畫面', dur=3.0, hold=True)
