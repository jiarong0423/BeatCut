#!/usr/bin/env python3
"""字幕帶：把一行字幕畫成透明底的一條（字型、大小、位置、描邊用原版面的同一段程式），分段出片時疊上去。"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'canvas'))
import film_cards  # noqa: E402
import typeset  # noqa: E402
from film_kit import H, NOTO_SANS, W, Pen  # noqa: E402

BAND_TOP, BAND = 886, 140          # 字幕帶（原版面字幕中線 956）


def film_cards_font():
    """畫面上外掛字幕用的字型檔（跟燒錄同一套）。"""
    return NOTO_SANS


LOOK = None          # 字幕樣式 {style, font}；None＝原版面的字幕


def styled(text, words, look):
    """花字樣式的字幕帶（RGBA 陣列），金色詞照樣標。"""
    gold = set()
    for word in words:
        at = text.find(word)
        if at >= 0:
            gold.update(range(at, at + len(word)))
    size = film_cards.SUB_SIZE
    while True:
        line = typeset.render(text, look['style'], look.get('font', 'noto'), size, '', tuple(sorted(gold)))
        if size <= 36 or (line.shape[1] <= W - 80 and line.shape[0] <= BAND):
            break
        size -= 2
    band = np.zeros((BAND, W, 4), np.uint8)
    h, w = min(line.shape[0], BAND), min(line.shape[1], W)
    top = max(min(film_cards.SUB_Y - BAND_TOP - h // 2, BAND - h), 0)
    band[top:top + h, (W - w) // 2:(W - w) // 2 + w] = line[:h, :w]
    return band


def strip(text, words):
    """一條透明底的字幕帶（RGBA 位元組）。"""
    if LOOK and text:
        return styled(text, words, LOOK).tobytes()
    pen = Pen(1)
    pen.image = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    pen.draw = ImageDraw.Draw(pen.image)
    film_cards.draw_subtitle(pen, text, words)
    return pen.image.crop((0, BAND_TOP, W, BAND_TOP + BAND)).tobytes()
