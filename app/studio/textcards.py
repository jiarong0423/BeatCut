#!/usr/bin/env python3
"""特效字卡：一句話變成一張會動的漫畫字卡（全部自己畫，不用任何外部素材）。

一張卡＝小字說明框（lead）＋超大重點字（big），畫面上最多兩行。八種動法見 LOOKS。
用法：python3 -B textcards.py 卡片.json 輸出.mp4 [--sheet 總覽.png]
卡片.json＝[{"look": "slam", "lead": "這支片還沒拍，我就", "big": "先剪完了", "seconds": 3, "top": false}, …]
要放一段錄好的畫面，再加：screen＝一夾照順序編號的 .jpg（一秒 30 張，方形），會放在字下面的框裡；tag＝框上的小標。
要跟配音對上，再加：at＝重點字第幾秒說出來、lead_at＝說明框第幾秒出來、half＝後半句第幾秒開始（都從這張卡開頭算）。
"""
import json
import math
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import fonts
import machine
import sfxkit
import sound

W, H, FPS = 1080, 1920, 30
INK, PAPER, YELLOW, RED, BLUE, WHITE = (18, 18, 24), (255, 244, 218), (255, 208, 30), (238, 54, 44), (38, 84, 250), (255, 255, 255)
SIDE = 70                                          # 字離左右邊至少這麼多
LEAD_Y, BIG_Y = 550, 805                           # 說明框、重點字的中心高度
DROP = {'slam': 130, 'burst': 150, 'lock': 130}     # 下面沒有東西的卡，整組往下放到畫面中間
SCREEN = (54, 706, 972)                            # 放錄好的畫面的框：左、上、邊長
LOOK = 'c2'                                        # 改了畫法就換號，分鏡板上做過的會重畫
WIPE = 7                                           # 換卡的斜切幾格
# 動法: (底色, 紋路色, 重點字色)
LOOKS = {'slam': (YELLOW, (255, 226, 100), RED), 'frames': (PAPER, (240, 224, 190), INK), 'bounce': (BLUE, (74, 116, 255), YELLOW),
         'swap': (PAPER, (240, 224, 190), RED), 'lock': (INK, (44, 44, 58), WHITE), 'behind': (RED, (255, 92, 74), WHITE),
         'recap': (YELLOW, (255, 226, 100), INK), 'burst': (BLUE, (74, 116, 255), YELLOW)}


# 分鏡板上可以選的（其他三種是為了特定內容畫的）：代號 → (名稱, 這種動法的時間)
MENU = {'slam': ('砸下來', {}), 'bounce': ('跟拍子跳', {}), 'lock': ('一格一格亮', {'bar': 2}), 'behind': ('躲到人後面', {'at': 1.15, 'half': 0.35}),
        'burst': ('爆炸框', {'at': 0.3, 'lead_at': 0.8, 'top': True})}
# 每種比例的舞台：size＝畫面大小；room＝重點字最寬；lead／big＝說明框、重點字的中心高度；star＝爆炸星左右、上下拉多寬；bars＝節拍條（條數、底、多高）；body＝人物（多大、最高到哪）、low＝字還在人前面時的高度；rays＝放射線中心
STAGES = {
    '9:16': {'size': (W, H)},
    '4:5': {'size': (W, 1350), 'crop': {'slam': 260, 'bounce': 350, 'lock': 285, 'behind': 385, 'burst': 200}, 'low': 1545},      # 直式畫面切掉上面一段，讓內容在正中間
    '1:1': {'size': (1080, 1080), 'lead': {'slam': 190, 'bounce': 150, 'lock': 215, 'behind': 150, 'burst': 885}, 'big': {'slam': 580, 'bounce': 420, 'lock': 540, 'behind': 410, 'burst': 430},
            'star': (1, .8), 'bars': (9, 1010, .5), 'body': (.75, 470), 'low': 910},
    '16:9': {'size': (1920, 1080), 'lead': {'slam': 180, 'bounce': 150, 'lock': 215, 'behind': 150, 'burst': 895}, 'big': {'slam': 580, 'bounce': 420, 'lock': 540, 'behind': 410, 'burst': 430},
             'room': 1440, 'star': (1.5, .8), 'bars': (17, 1010, .5), 'body': (.75, 470), 'low': 910},
}


@lru_cache(maxsize=32)
def stage(ratio):
    """這個比例的舞台；STAGES 沒寫的用兩邊的數字內插。介於 4:5 和方形之間、比 9:16 還長的畫不好，回 None。"""
    if ratio in STAGES:
        return STAGES[ratio]
    size = sound.frame_size({'ratio': ratio, 'height': 1080})
    if size[0] >= size[1]:
        square, wide = STAGES['1:1'], STAGES['16:9']
        u = min((size[0] - 1080) / 840, 1)
        mix = lambda a, b: round(a + (b - a) * u)
        return {**square, 'size': size, **{part: {k: mix(square[part][k], wide[part][k]) for k in square[part]} for part in ('lead', 'big')},
                'room': mix(1080 - SIDE * 2 - 70, wide['room']), 'star': (1 + u / 2, .8), 'bars': (mix(9, 17), 1010, .5)}
    if 1350 <= size[1] <= 1920:
        short = STAGES['4:5']
        u = (1920 - size[1]) / 570
        return {'size': size, 'crop': {k: round(v * u) for k, v in short['crop'].items()}, 'low': round(1650 + (short['low'] - 1650) * u)}
    return None


TILE = 270                                         # 「一格一格亮」的格子最寬
MOVE = 4                                           # 動 4 秒，之後停在最後一格
BIG_MOST, LEAD_MOST = 8, 18
STOPS = '，。、！？；：,!?;: 　'


def split(note):
    """一句話拆成（說明, 重點字）。用｜或換行可以自己指定；沒指定就拿最後一小句，太長再從「是、到、在、看…」後面切。"""
    note = note.strip().rstrip('。，、,. ')
    parts = [p.strip() for p in re.split(r'[｜|\n]', note) if p.strip()]
    if len(parts) > 1:
        lead, big = ''.join(parts[:-1]), parts[-1]
    else:
        at = max((note.rfind(c) for c in STOPS), default=-1) + 1
        lead, big = note[:at], note[at:]
        if len(big) > 6:
            cut = next((n for n in range(len(big) - 6, len(big) - 1) if n > 0 and big[n - 1] in '是到在把給讓就會要跟和有看了的'), len(big) - 4)
            lead, big = lead + big[:cut], big[cut:]
    lead, big = lead.strip(STOPS), big.strip('，。、；： 　')
    if not big:
        raise ValueError('先寫字才有字卡')
    if len(big) > BIG_MOST or len(lead) > LEAD_MOST:
        raise ValueError(f'字太多，放不進特效字卡（說明最多 {LEAD_MOST} 個字、重點最多 {BIG_MOST} 個字，用｜分開）')
    return lead, big


def out(u):                                        # 快進慢停
    return 1 - (1 - min(max(u, 0), 1)) ** 3


def back(u):                                       # 衝過頭再彈回來
    u = min(max(u, 0), 1) - 1
    return 1 + 2.9 * u ** 3 + 1.9 * u ** 2


@lru_cache(maxsize=256)
def glyphs(text, size, fill, stroke, shadow):
    """一段粗體字的圖：外框＋硬陰影，回傳裁好的 RGBA。"""
    font = fonts.load('noto', size)
    pad = stroke + shadow + 6
    art = Image.new('RGBA', (int(font.getlength(text)) + pad * 2, int(size * 1.3) + pad * 2), (0, 0, 0, 0))
    draw, at = ImageDraw.Draw(art), (art.width / 2, art.height / 2)
    if shadow:
        draw.text((at[0] + shadow, at[1] + shadow), text, font=font, fill=INK, anchor='mm', stroke_width=stroke, stroke_fill=INK)
    draw.text(at, text, font=font, fill=fill, anchor='mm', stroke_width=stroke, stroke_fill=INK if fill != INK else WHITE)
    return art


def biggest(text, limit, most):
    """放得進版心的最大字級。"""
    size = most
    while size > 40 and fonts.load('noto', size).getlength(text) > limit:
        size -= 4
    return size


def put(canvas, art, x, y, scale=1.0, turn=0.0, alpha=1.0):
    if scale <= 0.02 or alpha <= 0:
        return
    if abs(scale - 1) > 0.004:
        art = art.resize((max(1, round(art.width * scale)), max(1, round(art.height * scale))), Image.BILINEAR)
    if abs(turn) > 0.05:
        art = art.rotate(turn, Image.BICUBIC, expand=True)
    if alpha < 1:
        art = art.copy()
        art.putalpha(art.getchannel('A').point(lambda v: int(v * alpha)))
    canvas.paste(art, (round(x - art.width / 2), round(y - art.height / 2)), art)


@lru_cache(maxsize=16)
def ground(look, beat, size=(W, H), middle=None):
    """底：放射線（每 4 格換一次，像手繪）＋角落網點。"""
    base, tone, _ = LOOKS[look]
    W, H = size
    art = Image.new('RGB', size, base)
    draw, rng = ImageDraw.Draw(art), np.random.default_rng(beat * 7 + len(look))
    cx, cy = W / 2, middle or BIG_Y + DROP.get(look, 0)
    if look in ('slam', 'behind', 'burst', 'recap'):
        for n in range(30):
            a = (n + rng.uniform(-.2, .2)) * math.tau / 30
            wide, near = rng.uniform(.035, .075), rng.uniform(430, 560)
            draw.polygon([(cx + math.cos(a) * near, cy + math.sin(a) * near), (cx + math.cos(a - wide) * 2200, cy + math.sin(a - wide) * 2200),
                          (cx + math.cos(a + wide) * 2200, cy + math.sin(a + wide) * 2200)], fill=tone)
    step = 46
    for row in range(26):                          # 右下、左上網點由大到小
        for col in range(26 - row):
            r = 15 * (1 - (row + col) / 26)
            for x, y in ((W - col * step - (row % 2) * step / 2, H - row * step), (col * step + (row % 2) * step / 2, row * step)):
                draw.ellipse((x - r, y - r, x + r, y + r), fill=tone)
    return art


@lru_cache(maxsize=16)
def box(text, W=W):
    """說明框：白底黑框硬陰影，像漫畫的旁白框。"""
    size = biggest(text, W - SIDE * 2 - 84, 82)
    wide, tall = int(fonts.load('noto', size).getlength(text)) + 72, int(size * 1.62)
    art = Image.new('RGBA', (wide + 14, tall + 14), (0, 0, 0, 0))
    draw = ImageDraw.Draw(art)
    draw.rectangle((14, 14, wide + 13, tall + 13), fill=INK)
    draw.rectangle((0, 0, wide, tall), fill=WHITE, outline=INK, width=7)
    draw.text((wide / 2, tall / 2), text, font=fonts.load('noto', size), fill=INK, anchor='mm')
    return art


def places(text, size, W=W):
    """每個字的中心 x。"""
    font = fonts.load('noto', size)
    left = (W - font.getlength(text)) / 2
    return [left + font.getlength(text[:n]) + font.getlength(c) / 2 for n, c in enumerate(text)]


def star(cx, cy, r1, r2, points, turn=0, pull=(1, 1)):
    return [(cx + math.cos(turn + n * math.pi / points) * (r1 if n % 2 else r2) * pull[0], cy + math.sin(turn + n * math.pi / points) * (r1 if n % 2 else r2) * pull[1]) for n in range(points * 2)]


@lru_cache(maxsize=4)
def person(scale=1.0):
    """黑框漫畫人物（半身），兩倍大畫完再縮，邊緣才順。"""
    art = Image.new('RGBA', (1640, 2300), (0, 0, 0, 0))
    d, k = ImageDraw.Draw(art), 18
    skin, hair, cloth = (255, 220, 190), (34, 30, 44), YELLOW
    d.ellipse((370, 60, 1270, 1120), fill=hair, outline=INK, width=k)                                   # 後面的頭髮
    d.rounded_rectangle((370, 560, 1270, 1240), 150, fill=hair)
    d.rounded_rectangle((90, 1330, 1550, 2700), 330, fill=cloth, outline=INK, width=k)                  # 身體
    d.rounded_rectangle((680, 1010, 960, 1480), 110, fill=skin, outline=INK, width=k)                   # 脖子
    d.polygon([(560, 1335), (820, 1640), (1080, 1335), (960, 1300), (820, 1470), (680, 1300)], fill=WHITE, outline=INK, width=k)
    d.ellipse((480, 250, 1160, 1150), fill=skin, outline=INK, width=k)                                  # 臉
    d.polygon([(470, 700), (500, 330), (820, 170), (1140, 330), (1170, 700), (1060, 480), (900, 560), (860, 430), (640, 570), (590, 470)], fill=hair)
    for x in (650, 990):
        d.ellipse((x - 105, 640, x + 105, 850), fill=WHITE, outline=INK, width=k)                       # 眼鏡
        d.ellipse((x - 34, 700, x + 34, 800), fill=INK)
        d.ellipse((x - 14, 712, x + 10, 738), fill=WHITE)
    d.line((755, 740, 885, 740), fill=INK, width=k)
    d.chord((720, 890, 920, 1050), 0, 180, fill=(170, 40, 50), outline=INK, width=12)                   # 笑
    for x in (545, 1000):
        d.ellipse((x, 870, x + 95, 920), fill=(255, 176, 160))
    return art.resize((round(820 * scale), round(1150 * scale)), Image.LANCZOS)


def film_frame(draw, x, y, w, h, fill, line=8):
    draw.rectangle((x + 10, y + 10, x + w + 10, y + h + 10), fill=INK)
    draw.rectangle((x, y, x + w, y + h), fill=fill, outline=INK, width=line)


def grid(count=8, top=1010, w=205, h=300, gap=28):
    left = (W - w * 4 - gap * 3) / 2
    return [(round(left + (n % 4) * (w + gap)), round(top + (n // 4) * (h + gap)), w, h) for n in range(count)]


@lru_cache(maxsize=8)
def shots(folder):
    return sorted(Path(folder).glob('*.jpg'))


def screen(canvas, card, n):
    """錄好的畫面：黑框硬陰影，左上角貼小標；放完停在最後一張。"""
    x, y, side = SCREEN
    draw, pages = ImageDraw.Draw(canvas), shots(card['screen'])
    draw.rectangle((x + 14, y + 14, x + side + 14, y + side + 14), fill=INK)
    draw.rectangle((x, y, x + side, y + side), fill=WHITE if card['look'] == 'lock' else INK)      # 黑底的卡用白框才看得出來
    with Image.open(pages[min(n, len(pages) - 1)]) as page:
        canvas.paste(page.convert('RGB').resize((side - 16, side - 16), Image.LANCZOS), (x + 8, y + 8))
    if card.get('tag'):
        font = fonts.load('noto', 36)
        wide = font.getlength(card['tag']) + 36
        draw.rectangle((x + side - wide, y + side - 58, x + side, y + side), fill=YELLOW, outline=INK, width=6)
        draw.text((x + side - wide / 2, y + side - 29), card['tag'], font=font, fill=INK, anchor='mm')


def draw_card(card, n, total, minis=(), ratio='9:16'):
    look, room = card['look'], stage(ratio)
    tall = 'big' not in room                      # 直式（4:5 也用直式畫，最後再切）
    W, H = (1080, 1920) if tall else room['size']
    pull = room.get('star', (1, 1))
    t = n / FPS
    base, _, colour = LOOKS[look]
    canvas = ground(look, n // 4 % 3, (W, H), None if tall else room['big'].get(look)).copy()
    draw = ImageDraw.Draw(canvas)
    big, lead = card['big'], card['lead']
    big_y, lead_y = (LEAD_Y + 60, LEAD_Y + 290) if card.get('top') else (BIG_Y, LEAD_Y)
    big_y, lead_y = big_y + DROP.get(look, 0), lead_y + DROP.get(look, 0)
    if not tall:
        big_y, lead_y = room['big'][look], room['lead'][look]
    if card.get('screen'):                         # 下面要放錄好的畫面，字往上讓
        big_y, lead_y = 520, 275
        screen(canvas, card, n)
    size = biggest(big, room.get('room', W - SIDE * 2 - 70), 290)
    start = card.get('at', 0.45)                   # 重點字進場的時間
    half = card.get('half', 1.1)
    lead_in = back((t - card.get('lead_at', 0.12)) / 0.3)

    def whole(x=W / 2, y=big_y, scale=1.0, turn=0.0, fill=colour):
        put(canvas, glyphs(big, size, fill, 14, 12), x, y, scale, turn)

    def letters(move, fill=None):
        for i, (char, x) in enumerate(zip(big, places(big, size, W))):
            dx, dy, scale, turn = move(i)
            put(canvas, glyphs(char, size, fill(i) if fill else colour, 14, 12), x + dx, big_y + dy, scale, turn)

    if look == 'slam':                             # 砸下來＋震一下＋爆炸星
        u = (t - start) / 0.16
        if u < 1 and start > 1:                                  # 還沒砸下來之前：一格空白的畫面等在那裡
            p, sway = back((t - .02) / .25), 10 * math.sin(t * 9)
            film_frame(draw, W / 2 - 230 * p, big_y + 60 - 170 * p, 460 * p, 560 * p, WHITE, 10)
            put(canvas, glyphs('？', 300, YELLOW, 12, 10), W / 2, big_y + 170, p, sway)
        if u >= 1:
            grow = back((t - start - .16) / .25)
            draw.polygon(star(W / 2, big_y, 640 * grow, 430 * grow, 15, .1, pull), fill=WHITE, outline=INK, width=9)
            shake = 22 * math.exp(-(t - start - .16) * 9)
            whole(W / 2 + math.sin(n * 2.6) * shake, big_y + math.cos(n * 3.1) * shake, 1, -4)
        elif u > 0:
            whole(scale=2.6 - 1.6 * u, turn=-4 - 10 * (1 - u))
    elif look == 'frames':                         # 八格分鏡一格一格蓋上來，字一個一個蹦
        for i, (x, y, w, h) in enumerate(() if card.get('screen') else grid()):
            p = back((t - .35 - i * .13) / .22)
            if p > 0:
                mw, mh = w * p, h * p
                film_frame(draw, x + (w - mw) / 2, y + (h - mh) / 2, mw, mh, (YELLOW, RED, BLUE, WHITE)[(i + i // 4) % 4])
                if p > .9:
                    put(canvas, glyphs(str(i + 1), 110, WHITE, 8, 0), x + w / 2, y + h / 2)
        letters(lambda i: (0, 0, back((t - start - i * .08) / .24), 0))
    elif look == 'bounce':                         # 節拍條＋字跟著拍子跳
        beat = .5
        count, floor, high = room.get('bars', (9, 1560, 1))
        for i in range(0 if card.get('screen') else count):
            up = high * (110 + 330 * abs(math.sin(t * math.pi / beat + i * .7)) * (.55 + .45 * math.sin(i * 2.1) ** 2))
            x = round((W - count * 98) / 2) + 6 + i * 98
            draw.rectangle((x + 9, floor - up + 9, x + 79, floor + 9), fill=INK)
            draw.rectangle((x, floor - up, x + 70, floor), fill=YELLOW if i == int(t / beat * 2) % count else WHITE, outline=INK, width=7)
        letters(lambda i: (0, -70 * abs(math.sin((t - start) * math.pi / beat - i * .45)) * min(1, max(0, (total / FPS - .5 - t) * 2)), back((t - start - i * .07) / .22), 0))
    elif look == 'swap':                           # 同一格：字 → 圖 → 影片
        if not card.get('screen'):
            x, y, w, h = 300, 1010, 480, 640
            film_frame(draw, x, y, w, h, WHITE, 10)
            inside = Image.new('RGB', (w - 20, h - 20), WHITE)
            d = ImageDraw.Draw(inside)
            d.text((w / 2 - 10, h / 2 - 10), '字', font=fonts.load('noto', 200), fill=INK, anchor='mm')
            for k, at in enumerate((min(.8, half * .7), half + .25)):
                p = out((t - at) / .22)
                if p <= 0:
                    continue
                still = Image.new('RGB', inside.size, (150, 214, 255) if k == 0 else (255, 170, 120))
                s = ImageDraw.Draw(still)
                s.ellipse((290, 70, 400, 180), fill=YELLOW if k == 0 else WHITE, outline=INK, width=7)
                roll = 0 if k == 0 else (t - at) * 190                                       # 影片那層才會動
                for j, tone in enumerate(((70, 180, 110), (40, 130, 86))):
                    for m in range(-1, 4):
                        c = m * 330 + j * 150 - (roll * (1 + j * .8)) % 330
                        s.polygon([(c - 240, 640), (c, 330 + j * 110), (c + 240, 640)], fill=tone, outline=INK, width=7)
                if k:
                    s.polygon([(190, 250), (190, 370), (292, 310)], fill=WHITE, outline=INK, width=9) if t - at < .75 else None
                inside.paste(still.crop((0, 0, int(still.width * p), still.height)), (0, 0))
            canvas.paste(inside, (x + 10, y + 10))
        letters(lambda i: (0, (1 - back((t - start - i * .09) / .28)) * -900, 1, 0) if t > start + i * .09 else (0, 0, 0, 0))
    elif look == 'lock':                           # 格子釘死不動，只有顏色一格一格換
        tile = min(int((W - SIDE * 2) / len(big)), TILE)          # 字少時格子不撐滿，才不會蓋到下面的進度條
        left, wide = (W - tile * len(big)) / 2, max(tile * len(big), W - SIDE * 2 if tall else 760)
        shown = math.floor((t - start) / .17)
        for i, char in enumerate(big):
            p = back((t - .15 - i * .05) / .2)
            fill = (YELLOW, RED, BLUE, (40, 190, 120), (255, 120, 190))[i % 5] if shown >= i else (74, 76, 92)
            c, half = left + tile * (i + .5), (tile / 2 - 8) * p
            if p > 0:
                draw.rectangle((c - half, big_y - half * 1.6, c + half, big_y + half * 1.6), fill=fill, outline=WHITE, width=7)
                put(canvas, glyphs(char, int(tile * .78), WHITE, 9, 0), c, big_y, p)
        if not card.get('screen'):
            bar = min(1, t / card.get('bar', total / FPS))
            edge = (W - wide) / 2
            x = edge + wide * bar
            draw.rectangle((edge, big_y + 270, edge + wide, big_y + 306), fill=(74, 76, 92))
            draw.rectangle((edge, big_y + 270, x, big_y + 306), fill=YELLOW)
            draw.polygon([(x - 34, big_y + 212), (x + 34, big_y + 212), (x, big_y + 268)], fill=WHITE)
    elif look == 'behind':                         # 字先在人前面，一跳就躲到人後面
        go = start
        zoom, top = room.get('body', (1.0, 880))
        low, figure = room.get('low', 1650), person(zoom)
        fy = top + figure.height / 2 + 10 * math.sin(t * 3)
        if t < go:
            put(canvas, figure, W / 2, fy)
            whole(y=low, scale=back((t - half + .1) / .25), turn=3)
        else:
            u = min(1, (t - go) / .42)
            y = low + (big_y - low) * out(u) - (260 if tall else 120) * math.sin(math.pi * u)
            under = u > .5                         # 到最高點才換到後面
            if not under:
                put(canvas, figure, W / 2, fy)
            whole(y=y, turn=3 * (1 - u))
            if under:
                put(canvas, figure, W / 2, fy)
    elif look == 'recap':                          # 前面看過的卡一張一張回來
        for i, (x, y, w, h) in enumerate(grid(min(8, len(minis)))):
            p = back((t - .3 - i * .11) / .24)
            if p > 0:
                small = minis[i]
                film_frame(draw, x + (w - w * p) / 2, y + (h - h * p) / 2, w * p, h * p, WHITE)
                put(canvas, small, x + w / 2, y + h / 2, p)
        whole(scale=back((t - start) / .28), turn=-3)
    elif look == 'burst':                          # 爆炸框慢慢轉，字彈出來
        p = back((t - start + .2) / .35)
        if p > 0:
            draw.polygon(star(W / 2 + 14, big_y + 14, 690 * p, 500 * p, 18, t * .12, pull), fill=INK)
            draw.polygon(star(W / 2, big_y, 690 * p, 500 * p, 18, t * .12, pull), fill=RED, outline=INK, width=10)
        letters(lambda i: (0, 0, back((t - start - i * .06) / .26), -6 + 3 * (i % 2) * 2 if t < start + .5 else 0))
    if card.get('foot'):                           # 最下面的小字標示（例如 AI 合成語音）
        draw.text((W / 2, 1700), card['foot'], font=fonts.load('noto', 38), fill=WHITE, anchor='mm', stroke_width=5, stroke_fill=INK)
    if lead and lead_in > 0:
        put(canvas, box(lead, W), W / 2 - (1 - lead_in) * 900, lead_y, 1, 1.5 if look not in ('lock', 'frames') else 0)
    return canvas


def slash(before, after, n):
    """換卡：一道斜切掃過去，黑白兩條邊。"""
    u = out((n + 1) / WIPE)
    x = -500 + (W + 1000) * u
    mask = Image.new('L', (W, H), 0)
    ImageDraw.Draw(mask).polygon([(-600, 0), (x + 220, 0), (x - 220, H), (-600, H)], fill=255)
    page = Image.composite(after, before, mask)
    draw = ImageDraw.Draw(page)
    for shift, wide, tone in ((30, 74, INK), (30, 40, WHITE)):
        draw.line((x + 220 + shift, -10, x - 220 + shift, H + 10), fill=tone, width=wide)
    return page


def lengths(cards):
    edges = [0]
    for card in cards:
        edges.append(edges[-1] + card['seconds'])
    return [round(b * FPS) - round(a * FPS) for a, b in zip(edges, edges[1:])]


def small(card, frames):
    x, y, w, h = grid(1)[0]
    art = draw_card(card, frames - 1, frames)
    return art.crop((0, 260, W, 260 + round(W * h / w))).resize((w - 14, h - 14), Image.LANCZOS).convert('RGBA')


def make(cards, index, target):
    counts = lengths(cards)
    card, total = cards[index], counts[index]
    minis = [small(c, k) for c, k in zip(cards, counts)] if card['look'] == 'recap' else ()
    before = draw_card(cards[index - 1], counts[index - 1] - 1, counts[index - 1],
                       [small(c, k) for c, k in zip(cards, counts)] if cards[index - 1]['look'] == 'recap' else ()) if index else None
    pipe = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
                             '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '16', '-pix_fmt', 'yuv420p', '-threads', '2', str(target)], stdin=subprocess.PIPE)
    for n in range(total):
        page = draw_card(card, n, total, minis)
        if before is not None and n < WIPE:
            page = slash(before, page, n)
        pipe.stdin.write(page.tobytes())
    pipe.stdin.close()
    if pipe.wait():
        raise RuntimeError('字卡轉檔失敗')
    return str(target)


def check(cards):
    for n, card in enumerate(cards, 1):
        if card.get('look') not in LOOKS or not card.get('big') or not 1 <= card.get('seconds', 0) <= 15:
            raise ValueError(f'第 {n} 張卡不對：要有 look（{"、".join(LOOKS)}）、lead、big、seconds（1～15）')
        if card.get('screen') and not shots(card['screen']):
            raise ValueError(f'第 {n} 張的 screen 夾裡沒有 .jpg')
        if len(card['big']) > BIG_MOST or len(card.get('lead', '')) > LEAD_MOST:
            raise ValueError(f'第 {n} 張字太多：重點字最多 {BIG_MOST} 個、說明最多 {LEAD_MOST} 個')


def hits(card):
    """這張卡什麼時候該有聲音：[(撞上畫面的秒數, 音效包代號, 比建議音量再加減幾 dB)]。時間跟 draw_card 用同一組數字。"""
    start, half, look = card.get('at', 0.45), card.get('half', 1.1), card['look']
    out = [(card.get('lead_at', 0.12) + 0.1, 'whoosh-fast-soft', -6)] if card.get('lead') else []
    if look == 'slam':
        out += [(start + 0.16, 'cinematic-slam-big', 6)]
    elif look == 'bounce':                         # 每拍落地一次，第一下最清楚
        out += [(start + 0.1, 'pop-medium-in', 0)] + [(start + 0.5 * k, 'pop-medium-bubble', -3 - k) for k in range(1, 6)]
    elif look == 'lock':
        last = len(card['big']) - 1
        out += [(start + 0.17 * k, 'click-button-medium', 2) for k in range(last)] + [(start + 0.17 * last, 'impact-light-firm', 0)]
    elif look == 'behind':
        out += [(half + 0.1, 'pop-medium-in', 0), (start + 0.1, 'whoosh-fast-soft', 0), (start + 0.42, 'move-bounce', 0)]
    elif look == 'burst':
        out += [(start, 'impact-medium-soft', 0)] + [(start + 0.06 * k + 0.12, 'pop-small-in', -3) for k in range(1, len(card['big']))]
    return out if sfxkit.sounds() else []


def sounds(card, seconds):
    """把 hits 變成 ffmpeg 的輸入和混音濾鏡（第 0 個輸入是畫面）；沒有聲音回兩個空的。"""
    inputs, chain, rows = [], [], hits(card)
    for n, (at, name, extra) in enumerate(rows, 1):
        inputs += ['-i', str(sfxkit.path(name))]
        delay = round(max(at - sfxkit.lead(name), 0) * 1000)
        chain.append(f'[{n}:a]aresample=48000,aformat=channel_layouts=stereo,volume={sfxkit.default_volume(name) + extra}dB,adelay={delay}|{delay}[s{n}]')
    if rows:
        chain.append(''.join(f'[s{n}]' for n in range(1, len(rows) + 1)) + f'amix=inputs={len(rows)}:normalize=0,alimiter=limit=0.7:level=false,apad,atrim=0:{seconds}[a]')
    return inputs, ';'.join(chain)


def one(look, note, ratio, seconds, target, loud=True):
    """分鏡板用：一張字卡，動完停在最後一格，總長 seconds 秒；loud＝自帶音效。"""
    lead, big = split(note)
    card, top = {'look': look, 'lead': lead, 'big': big, **MENU[look][1]}, stage(ratio).get('crop', {}).get(look, 0)
    wide, tall = stage(ratio)['size']
    inputs, mix = sounds(card, seconds) if loud else ([], '')
    pipe = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{wide}x{tall}', '-r', str(FPS), '-i', '-',
                             *inputs, *(['-filter_complex', mix, '-map', '0:v', '-map', '[a]', '-c:a', 'aac', '-b:a', '192k'] if mix else []),
                             '-vf', f'tpad=stop_mode=clone:stop_duration={seconds}', '-frames:v', str(round(seconds * FPS)), '-c:v', 'libx264', '-preset', 'veryfast',
                             '-crf', '16', '-g', '15', '-pix_fmt', 'yuv420p', '-threads', '2', str(target)], stdin=subprocess.PIPE)
    for n in range(MOVE * FPS):
        page = draw_card(card, n, MOVE * FPS, ratio=ratio)
        pipe.stdin.write((page.crop((0, top, wide, top + tall)) if top else page).tobytes())
    pipe.stdin.close()
    if pipe.wait():
        raise RuntimeError('字卡轉檔失敗')


def film(cards, target):
    import tempfile
    check(cards)
    with tempfile.TemporaryDirectory() as folder:
        names = [Path(folder) / f'{n:02d}.mp4' for n in range(len(cards))]
        with ProcessPoolExecutor(3) as pool:
            list(pool.map(make, [cards] * len(cards), range(len(cards)), names))
        (Path(folder) / 'list.txt').write_text(''.join(map(machine.concat_line, names)), encoding='utf-8')
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(Path(folder) / 'list.txt'), '-c', 'copy', str(target)], check=True)


def main():
    if sys.argv[1] == '--one':                     # --one 動法 比例 秒數 輸出.mp4 文字 [--quiet]
        one(sys.argv[2], sys.argv[6], sys.argv[3], float(sys.argv[4]), sys.argv[5], '--quiet' not in sys.argv[7:])
        return
    cards = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    check(cards)
    if '--sheet' in sys.argv:
        counts = lengths(cards)
        minis = [small(c, k) for c, k in zip(cards, counts)]
        page = Image.new('RGB', (270 * len(cards), 480 * 3))
        for i, (card, total) in enumerate(zip(cards, counts)):
            for row, at in enumerate((.25, .5, .97)):
                page.paste(draw_card(card, int(total * at), total, minis).resize((270, 480)), (270 * i, 480 * row))
        page.save(sys.argv[sys.argv.index('--sheet') + 1])
        return
    film(cards, sys.argv[2])
    print('TEXTCARDS_OK', sys.argv[2])


if __name__ == '__main__':
    main()
