#!/usr/bin/env python3
"""金色細框裡的示意畫面。全部自繪、不仿任何品牌介面，畫面上一律標「示意」。

卡片寫 template=screen 與 kind；lines 是會照拍點逐一出現的項目。c 是 rank_cards.Card，
shown 是各項淡入量（0–1），ages 是各項出現後經過的秒數（打字、長條生長用）。
"""
from film_kit import ease, mix

BOX = (260, 270, 1660, 862)          # 視窗外框（舞台內、字幕帶以上）
BAR = 58                             # 標題列高
INSIDE = (300, 356, 1620, 830)       # 內容可畫範圍
TYPE_SECONDS = 0.6                   # 一行指令打完
GROW_SECONDS = 0.7                   # 長條長到定位

WINDOW, TOPBAR, DIM = (8, 14, 30), (24, 40, 76), (96, 116, 156)
GOLD, WHITE, GREY = (255, 204, 74), (246, 248, 252), (172, 186, 214)
BLUE, RED, GREEN = (92, 146, 204), (236, 100, 76), (84, 200, 138)
TONES = {'blue': BLUE, 'red': RED, 'green': GREEN, 'gold': GOLD}


def _window(c, name, k):
    x0, y0, x1, y1 = BOX
    c.pen.rect((x0, y0, x1, y1), WINDOW, 20, mix(WINDOW, GOLD, k), 4)
    c.pen.rect((x0 + 4, y0 + 4, x1 - 4, y0 + BAR), TOPBAR, 16)
    for i, color in enumerate((RED, GOLD, GREEN)):
        c.pen.rect((x0 + 28 + i * 30, y0 + 23, x0 + 44 + i * 30, y0 + 39), color, 8)
    c.text((x0 + x1) / 2, y0 + 31, name, 28, GREY, k, 900, under=TOPBAR)
    c.text(x1 - 20, y1 - 18, '示意，非實際介面', 20, DIM, k, anchor='rm', under=WINDOW, weight='Regular')


def _typed(text, age):
    return text[:max(1, round(len(text) * min(age / TYPE_SECONDS, 1.0)))] if age > 0 else ''


def terminal(c, card, shown, ages):
    first = 593 - 46 * (len(card['lines']) - 1)
    for i, line in enumerate(card['lines']):
        y = first + i * 92
        command = line.get('command', False)
        text = _typed(line['text'], ages[i]) if command else line['text']
        color = WHITE if command else TONES.get(line.get('tone'), GREY)
        if command and shown[i] > 0.02:
            c.text(330, y, '$', 46, GREEN, shown[i], anchor='lm', under=WINDOW)
        c.text(384 if command else 330, y, text, 46, color, shown[i], 1200, anchor='lm', under=WINDOW)
    if card['lines']:
        last = max((i for i, k in enumerate(shown) if k > 0.02), default=-1)
        if last >= 0:
            line = card['lines'][last]
            text = _typed(line['text'], ages[last]) if line.get('command') else line['text']
            x = (384 if line.get('command') else 330) + c.pen.width_of(text, 46, 'Bold') + 12
            if x < 1590:
                c.pen.rect((x, first + last * 92 - 24, x + 18, first + last * 92 + 24), GOLD)


def table(c, card, shown, ages):
    columns = card['columns']
    xs = [330, 620, 1270][:len(columns)]
    for x, head in zip(xs, columns):
        c.text(x, 392, head, 32, DIM, 1.0 if shown[0] > 0.02 else 0.0, anchor='lm', under=WINDOW)
    c.pen.line([(320, 424), (1600, 424)], TOPBAR, 3)
    for i, line in enumerate(card['lines']):
        y = 486 + i * 104
        k = shown[i]
        if k <= 0.02:
            continue
        c.pen.rect((316, y - 42, 1604, y + 42), mix(WINDOW, TOPBAR, k), 12)
        for j, (x, cell) in enumerate(zip(xs, line['cells'])):
            c.text(x, y, cell, 40, GOLD if j == len(columns) - 1 else WHITE, k, 560, anchor='lm',
                   under=TOPBAR)


def dialog(c, card, shown, ages):
    for i, line in enumerate(card['lines']):
        k = shown[i]
        if k <= 0.02:
            continue
        danger = line.get('tone') == 'red'
        top = 376 + i * 232
        edge = RED if danger else BLUE
        c.pen.rect((420, top, 1500, top + 206), mix(WINDOW, TOPBAR, k), 18, mix(WINDOW, edge, k), 4)
        if line.get('icon'):
            c.icon(line['icon'], 508, top + 70, 100, k)
        c.text(600, top + 62, line['text'], 46, RED if danger else WHITE, k, 860, anchor='lm', under=TOPBAR)
        for j, name in enumerate(line.get('buttons', [])):
            x = 600 + j * 240
            main = j == 0 and not danger
            c.pen.rect((x, top + 120, x + 200, top + 180), mix(TOPBAR, GREEN if main else WINDOW, k), 30,
                       mix(TOPBAR, GREEN if main else GREY, k), 3)
            c.text(x + 100, top + 150, name, 32, WINDOW if main else GREY, k, 180,
                   under=GREEN if main else WINDOW)


def doc(c, card, shown, ages):
    paper = (236, 240, 248)
    c.pen.rect((520, 362, 1400, 838), paper, 14)
    for i, line in enumerate(card['lines']):
        k = shown[i]
        if k <= 0.02:
            continue
        y = 420 + i * 146
        c.text(570, y, line['text'], 46, (20, 32, 64), k, 780, anchor='lm', under=paper)
        for j, width in enumerate((760, 640)):
            grown = width * ease((ages[i] - 0.1 * j) / GROW_SECONDS)
            if grown > 12:
                c.pen.rect((570, y + 42 + j * 30, 570 + grown, y + 56 + j * 30), (190, 200, 220), 7)


def files(c, card, shown, ages):
    """左邊專案資料夾、右邊對話框。lines：前幾項是檔名，最後一項是對話。"""
    c.pen.rect((300, 366, 860, 838), mix(WINDOW, TOPBAR, 0.6), 16)
    names, say = card['lines'][:-1], card['lines'][-1]
    for i, line in enumerate(names):
        k = shown[i]
        if k <= 0.02:
            continue
        y = 424 + i * 92
        mark = line.get('tone') == 'gold'
        if mark:
            c.pen.rect((316, y - 36, 844, y + 36), mix(TOPBAR, WINDOW, k), 10, mix(TOPBAR, GOLD, k), 3)
        c.icon(line.get('icon', 'file'), 360 + 30 * line.get('depth', 0), y, 52, k)
        c.text(404 + 30 * line.get('depth', 0), y, line['text'], 40, GOLD if mark else WHITE, k, 400, anchor='lm',
               under=TOPBAR)
    k = shown[-1]
    if k > 0.02:
        c.pen.rect((920, 470, 1580, 610), mix(WINDOW, BLUE, k), 26)
        c.text(1250, 540, say['text'], 46, WINDOW, k, 600, under=BLUE)
        c.icon('laptop', 1250, 720, 180, k)


def bars(c, card, shown, ages):
    top = 420 if len(card['lines']) > 2 else 470
    step = 130 if len(card['lines']) > 2 else 170
    for i, line in enumerate(card['lines']):
        k = shown[i]
        if k <= 0.02:
            continue
        y = top + i * step
        color = TONES[line.get('tone', 'blue')]
        grow = ease(ages[i] / GROW_SECONDS)
        if line.get('icon'):
            c.icon(line['icon'], 370, y, 96, k)
        c.text(440, y - 28, line['text'], 38, WHITE, k, 700, anchor='lm', under=WINDOW)
        c.pen.rect((440, y + 6, 1560, y + 46), TOPBAR, 20)
        right = 440 + 1120 * line['fill'] * grow
        if right > 484:
            c.pen.rect((440, y + 6, right, y + 46), color, 20)
        if line.get('value'):
            c.text(1560, y - 28, line['value'], 40, color, k, 360, anchor='rm', under=WINDOW)


def build(c, card, shown, ages):
    """模型邊輸出、介面邊長出來：每一項多一塊元件。"""
    parts = [(320, 376, 1600, 446), (320, 466, 600, 830), (620, 466, 940, 640), (960, 466, 1280, 640),
             (1300, 466, 1600, 640), (620, 660, 1600, 830)]
    total = len(card['lines'])
    for i, line in enumerate(card['lines']):
        k = shown[i]
        if k <= 0.02:
            continue
        first, last = i * len(parts) // total, (i + 1) * len(parts) // total
        for n, (x0, y0, x1, y1) in enumerate(parts[first:last]):
            grow = ease((ages[i] - 0.12 * n) / 0.3)
            if grow <= 0.05:
                continue
            bottom = y0 + (y1 - y0) * grow
            c.pen.rect((x0, y0, x1, max(bottom, y0 + 34)), mix(WINDOW, TOPBAR, k), 14, mix(WINDOW, BLUE, k), 3)
            if n == 0 and grow > 0.6:
                c.text((x0 + x1) / 2, (y0 + y1) / 2, line['text'], 34, WHITE, k, x1 - x0 - 30, under=TOPBAR)


def browser(c, card, shown, ages):
    c.pen.rect((320, 376, 1600, 440), TOPBAR, 30)
    c.icon('globe', 362, 408, 46, 1.0 if shown[0] > 0.02 else 0.0)
    c.text(408, 408, card['lines'][0]['text'], 32, GREY, shown[0], 1100, anchor='lm', under=TOPBAR)
    for i, line in enumerate(card['lines'][1:], start=1):
        k = shown[i]
        if k <= 0.02:
            continue
        x0 = 320 + (i - 1) * 660
        c.pen.rect((x0, 470, x0 + 620, 830), mix(WINDOW, TOPBAR, k), 18, mix(WINDOW, BLUE, k), 3)
        c.text(x0 + 40, 522, line['text'], 40, GOLD, k, 540, anchor='lm', under=TOPBAR)
        for j, width in enumerate((520, 440, 480, 300)):
            grown = width * ease((ages[i] - 0.12 * j) / GROW_SECONDS)
            if grown > 16:
                c.pen.rect((x0 + 40, 580 + j * 52, x0 + 40 + grown, 604 + j * 52), DIM, 12)


KINDS = {'terminal': terminal, 'table': table, 'dialog': dialog, 'doc': doc, 'files': files, 'bars': bars,
         'build': build, 'browser': browser}


def draw(c, card, shown, ages):
    k = max(shown[:1] + [0.0])
    c.title(card['title'], max(k, 0.0))
    _window(c, card.get('window', ''), min(1.0, 0.35 + k))
    KINDS[card['kind']](c, card, shown, ages)
