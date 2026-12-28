#!/usr/bin/env python3
"""字卡的版型：一句話一張卡，畫面全部用程式畫。

深藍格線底、金色大字與底線標題、淺藍／紅／綠框卡片、目前那一項金框、項目逐個長出。全部自繪。
卡片內容是資料（每鏡一筆 JSON：tag＋內容），版型、運鏡、轉場、音效由路由表 rank_data/routes.json 依 tag 決定。
t 是鏡內秒數；times 是每一項出現的秒數（有 cue 就跟著口白唸到的位置，再吸到配樂拍點）。
"""
import json
import math
import re
import sys
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

import card_screens
import motion_lib
from film_kit import H, W, Pen, ease, font, mix

BG, BG_EDGE, GRID = (18, 32, 64), (7, 13, 30), (34, 52, 92)
CARD, INK = (14, 27, 56), (6, 10, 22)
GOLD, WHITE, GREY = (255, 204, 74), (246, 248, 252), (172, 186, 214)
BLUE, RED, GREEN = (92, 146, 204), (236, 100, 76), (84, 200, 138)
TONES = {'blue': BLUE, 'red': RED, 'green': GREEN, 'gold': GOLD}
FIRST, SPREAD, ENTER = 0.06, 0.66, 0.17        # 第一項出現、各項分佈的鏡長比例、單項淡入秒數
TYPES = ('name', 'number', 'tiles', 'compare', 'flow', 'word', 'list', 'screen')
DATA = Path(__file__).resolve().parent / 'rank_data'
ROUTES, ICONS = DATA / 'routes.json', DATA / 'icons'
RANK_TITLE = re.compile(r'#([1-5])\s+(\S.*)')
LEAD = 0.10          # 口白比鏡頭晚開始的秒數（同 film_cards.LEAD）
FOLLOW = 0.5         # 沒有自己那個詞的項目，接在前一項後面幾秒
APART = 0.25         # 兩項最少相隔秒數


@lru_cache(maxsize=256)
def sprite(name, width, height):
    """icon 依框縮好的圖與它的柔影遮罩。"""
    picture = Image.open(ICONS / f'{name}.png').convert('RGBA')
    picture = picture.crop(picture.getchannel('A').point(lambda v: 255 if v > 8 else 0).getbbox())
    ratio = min(width / picture.width, height / picture.height)
    picture = picture.resize((max(1, round(picture.width * ratio)), max(1, round(picture.height * ratio))), Image.LANCZOS)
    pad = 20 * max(1, round(max(width, height) / 400))
    pad = max(pad, 40)
    mask = Image.new('L', (picture.width + pad * 2, picture.height + pad * 2), 0)
    mask.paste(picture.getchannel('A').point(lambda v: v * 2 // 5), (pad, pad))
    return picture, mask.filter(ImageFilter.GaussianBlur(pad / 3))


@lru_cache(maxsize=1)
def table():
    return json.loads(ROUTES.read_text(encoding='utf-8'))


def tag_of(sentence):
    """依路由表的偵測規則替一句話貼標籤（寫卡片資料時的建議，資料裡寫明的 tag 為準）。"""
    return next(tag for tag, pattern in table()['detect'] if re.search(pattern, sentence))


def route(card):
    routes = table()['routes']
    if card.get('tag') not in routes:
        raise ValueError(f"沒有這個標籤：{card.get('tag')}")
    out = dict(routes[card['tag']], **({'template': card['template']} if card.get('template') else {}))
    motion = out.get('motion', '')
    if motion and motion_lib.MOTIONS.get(motion, {}).get('template') != out['template']:
        motion = ''                                      # 標籤的動法不適用這張卡的版型（例如改用示意畫面）
    if 'motion' in card:                                 # 單張指定的動法照寫的算，不合由 validate 擋下
        motion = card['motion']
    out['motion'] = motion
    return out


def label(item):
    return item['text'] if isinstance(item, dict) else item


def items_of(card):
    """會逐個長出的項目。"""
    kind = route(card)['template']
    if kind == 'tiles':
        return card['tiles'] + card.get('chips', [])
    if kind == 'compare':                                   # 有 cue 的行是獨立項目，排在自己那一側後面
        return [item for side in (card['left'], card['right'])
                for item in [side] + [line for line in side['lines'] if isinstance(line, dict)]]
    if kind == 'flow':
        return card['steps']
    if kind == 'list':
        return card['rows']
    if kind == 'screen':
        return card['lines']
    if kind == 'number':
        return [card['big']] + card.get('lines', [])
    if kind == 'word':
        return [card['big']] + card.get('lines', [])
    return [card['name']] + card.get('chips', [])


def weight(text):
    """唸完這段字大約幾個音節：中文一字一個，英文字看母音群（全大寫縮寫一字母一個），數字含位值約 1.6 個，標點不算（停頓另由聲音扣掉）。"""
    total = 0.0
    for piece in re.findall(r'[A-Za-z]+|[0-9]|[\u3400-\u9fff]', text):
        if piece.isdigit():
            total += 1.6
        elif not piece.isascii():
            total += 1.0
        elif piece.isupper():
            total += len(piece)
        else:
            total += max(1, len(re.findall(r'[aeiouy]+', piece.lower())))
    return total


def spoken_at(sub, position, speech, voiced=None):
    """字幕第 position 個字大約在口白第幾秒唸到。voiced＝口白裡有聲音的區段（沒有就當整段都在講）。"""
    spans = voiced or [(0.0, speech)]
    want = weight(sub[:position]) / max(weight(sub), 1e-9) * sum(b - a for a, b in spans)
    for a, b in spans:
        if want < b - a:
            return a + want
        want -= b - a
    return spans[-1][1]


def beats(card, seconds, sub='', speech=None, grid=None, origin=0.0, voiced=None):
    """每一項出現的鏡內秒數（節奏、畫面、音效都用這份）。

    項目有 cue（字幕裡的詞）就在口白唸到那個位置時出現，沒有就平均分佈；一定照順序。
    給 grid（拍長）與 origin（這一鏡在整片的起始秒）就吸到拍點：兩項擠在同一拍時後面那項排下一拍。
    """
    items = items_of(card)
    out = []
    for i, item in enumerate(items):
        at = seconds * (FIRST + SPREAD * i / max(len(items), 1))
        cue = item.get('cue') if isinstance(item, dict) else (card.get('cue') if i == 0 else None)
        if cue and speech:
            found = sub.find(cue)
            if found < 0:
                raise ValueError(f'字幕裡沒有 cue：{cue}')
            at = LEAD + spoken_at(sub, found, speech, voiced)
        elif speech:
            at = out[-1] + FOLLOW if out else LEAD
        if not grid:
            latest = seconds - ENTER - APART * (len(items) - i)
            out.append(max(min(at, latest), out[-1] + APART if out else 0.05))
            continue
        snapped = round((origin + at) / grid) * grid - origin
        if out and snapped < out[-1] + grid - 1e-6:
            snapped = out[-1] + grid
        room = seconds - ENTER - grid * (len(items) - 1 - i)          # 後面每一項至少留一拍
        latest = math.floor((origin + room) / grid + 1e-6) * grid - origin
        out.append(max(min(snapped, latest), 0.0))
    return out


def validate(cards):
    for shot, card in cards.items():
        if route(card)['template'] not in TYPES:
            raise ValueError(f'{shot}：沒有這個版型 {route(card)["template"]}')
        if not items_of(card):
            raise ValueError(f'{shot}：沒有項目')
        if route(card)['motion']:
            motion_lib.check(card, route(card)['motion'], route(card)['template'])


@lru_cache(maxsize=4)
def backdrop(scale=1):
    small = Image.new('RGB', (192, 108))
    for y in range(108):
        for x in range(192):
            d = min(((x - 96) / 140) ** 2 * 1.4 + ((y - 45) / 100) ** 2, 1.0)
            small.putpixel((x, y), mix(BG, BG_EDGE, d ** 0.8))
    image = small.resize((W * scale, H * scale), Image.BICUBIC)
    draw = ImageDraw.Draw(image)
    for x in range(0, W, 64):
        draw.line([(x * scale, 0), (x * scale, H * scale)], fill=GRID, width=1)
    for y in range(0, H, 64):
        draw.line([(0, y * scale), (W * scale, y * scale)], fill=GRID, width=1)
    return Image.blend(small.resize(image.size, Image.BICUBIC), image, 0.45)


@lru_cache(maxsize=64)
def _glow(string, size):
    """大字後面的金色光暈（縮小做模糊，省時間）。"""
    face = font(size, 'Bold')
    left, top, right, bottom = face.getbbox(string)
    pad = 60
    mask = Image.new('L', (right - left + pad * 2, bottom - top + pad * 2), 0)
    ImageDraw.Draw(mask).text((pad - left, pad - top), string, font=face, fill=150)
    small = mask.resize((mask.width // 6, mask.height // 6)).filter(ImageFilter.GaussianBlur(5))
    return small.resize(mask.size, Image.BILINEAR)


class Card:
    def __init__(self):
        self.pen = Pen(1)
        self.pen.image = backdrop(1).copy()
        self.pen.draw = ImageDraw.Draw(self.pen.image)
        self.pen._shadow = lambda box, radius: None
        self.ages = []

    def text(self, x, y, string, size, color=WHITE, k=1.0, limit=None, anchor='mm', under=BG, weight='Bold'):
        if k <= 0.02 or not string:
            return None
        while limit and size > 22 and self.pen.width_of(string, size, weight) > limit:
            size -= 2
        self.pen.draw.text((x, y), string, font=font(size, weight), fill=mix(under, color, k), anchor=anchor)
        box = self.pen.measure(x, y, string, size, weight, anchor)
        self.pen.boxes.append((string, box))
        self.pen.ops.append(('text', box, string))
        return box

    def huge(self, x, y, string, size, k=1.0, limit=1600):
        """金色超大字加光暈。"""
        if k <= 0.02:
            return
        while size > 40 and self.pen.width_of(string, size, 'Bold') > limit:
            size -= 4
        glow = _glow(string, size)
        if k < 1.0:
            glow = glow.point(lambda v: int(v * k))
        self.pen.image.paste(GOLD, (round(x - glow.width / 2), round(y - glow.height / 2)), glow)
        self.pen.draw = ImageDraw.Draw(self.pen.image)
        self.text(x, y, string, size, GOLD, k)

    def panel(self, box, edge, k=1.0, active=False):
        if k <= 0.02:
            return
        color = GOLD if active else edge
        self.pen.rect(box, mix(BG, CARD, k), 18, mix(BG, color, k), 6 if active else 3)

    def icon(self, name, cx, cy, size, k=1.0):
        """Blender 圖示：原位淡入，不彈、不浮（太多奇怪抖動）。"""
        if not name or k <= 0.02:
            return
        picture, mask = sprite(name, size, size)
        x0, y0 = round(cx - picture.width / 2), round(cy - picture.height / 2)
        alpha = picture.getchannel('A')
        if k < 1.0:
            alpha = alpha.point(lambda v: int(v * k))
        pad = (mask.width - picture.width) // 2
        if k > 0.5:
            self.pen.image.paste(INK, (x0 - pad, y0 - pad + 10), mask)
        self.pen.image.paste(picture, (x0, y0), alpha)
        self.pen.draw = ImageDraw.Draw(self.pen.image)
        self.pen.ops.append(('fill', (x0, y0, x0 + picture.width, y0 + picture.height)))

    def title(self, string, k):
        box = self.text(960, 180, string, 66, GOLD, k, 1500)
        if box:
            half = (box[2] - box[0]) / 2 * k
            self.pen.line([(960 - half, 232), (960 + half, 232)], GOLD, 4)


def _name(c, card, shown):
    c.icon(card.get('icon'), 960, 192, 140, shown[0])
    c.text(960, 300, card['owner'], 52, GREY, shown[0], 1400)
    c.huge(960, 470, card['name'], 190, shown[0])
    chips = [label(chip) for chip in card.get('chips', [])]
    width = 360
    start = 960 - (width * len(chips) + 40 * (len(chips) - 1)) / 2
    for i, text in enumerate(chips):
        x = start + i * (width + 40)
        k = shown[i + 1]
        c.panel((x, 660, x + width, 770), BLUE, k, i + 1 == _latest(shown))
        c.text(x + width / 2, 715, text, 46, WHITE, k, width - 40, under=CARD)


def _number(c, card, shown):
    c.title(card['title'], shown[0])
    c.text(960, 330, card['label'], 50, WHITE, shown[0], 1400)
    c.icon(card.get('icon'), 370, 500, 220, shown[0])
    c.huge(960, 500, card['big'], 250, shown[0])
    for i, line in enumerate(card.get('lines', [])):
        c.text(960, 700 + i * 90, label(line), 60 if i == 0 else 40, WHITE if i == 0 else GREY, shown[i + 1], 1600)


def _word(c, card, shown):
    c.title(card['title'], shown[0])
    color = TONES[card.get('tone', 'red')]
    c.panel((360, 320, 1560, 620), color, shown[0], True)
    centre, limit = (1050, 860) if card.get('icon') else (960, 1100)
    c.icon(card.get('icon'), 490, 470, 170, shown[0])
    c.text(centre, 470, card['big'], 150, color, shown[0], limit, under=CARD)
    for i, line in enumerate(card.get('lines', [])):
        c.text(960, 710 + i * 90, label(line), 56 if i == 0 else 40, WHITE if i == 0 else GREY, shown[i + 1], 1600)


def _tiles(c, card, shown):
    c.title(card['title'], shown[0])
    tiles = card['tiles']
    gap = 44
    width = (1720 - gap * (len(tiles) - 1)) / len(tiles)
    chips = card.get('chips', [])
    bottom = 630 if chips else 760
    for i, tile in enumerate(tiles):
        x = 100 + i * (width + gap)
        k = shown[i]
        c.panel((x, 310, x + width, bottom), TONES[tile.get('tone', 'blue')], k, i == _latest(shown))
        color = TONES[tile['tone']] if tile.get('tone') in ('red', 'green') else WHITE
        if tile.get('icon'):
            size = 120 if chips else 170
            centre = 310 + (bottom - 310) * 0.3
            head = centre + size / 2 + (60 if chips else 75)
            c.icon(tile['icon'], x + width / 2, centre, size, k)
            below = head + (70 if chips else 85)
        else:
            middle = (310 + bottom) / 2
            head, below = middle - (40 if tile.get('sub') else 0), middle + 70
        c.text(x + width / 2, head, tile['head'], 82, color, k, width - 50, under=CARD)
        c.text(x + width / 2, below, tile.get('sub', ''), 40, GREY, k, width - 40, under=CARD)
    if not chips:
        return
    size = 300
    start = 960 - (size * len(chips) + 80 * (len(chips) - 1)) / 2
    for j, chip in enumerate(chips):
        x = start + j * (size + 80)
        k = shown[len(tiles) + j]
        c.panel((x, 704, x + size, 810), BLUE, k, len(tiles) + j == _latest(shown))
        c.text(x + size / 2, 757, label(chip), 46, WHITE, k, size - 40, under=CARD)


def _compare(c, card, shown):
    c.title(card['title'], shown[0])
    index, latest = 0, _latest(shown)
    for x, side in ((120, card['left']), (990, card['right'])):
        first, k = index, shown[index]
        index += 1
        last = first + sum(isinstance(line, dict) for line in side['lines'])
        color = TONES[side.get('tone', 'blue')]
        c.panel((x, 310, x + 810, 740), color, k, first <= latest <= last)
        c.icon(side.get('icon'), x + 82, 400, 92, k)
        c.text(x + 405, 400, side['head'], 74, color if side.get('tone') != 'blue' else WHITE, k,
               540 if side.get('icon') else 740, under=CARD)
        for j, line in enumerate(side['lines']):
            shown_line = k
            if isinstance(line, dict):
                shown_line = shown[index]
                index += 1
            c.text(x + 405, 590 - 50 * (len(side['lines']) - 1) + j * 100, label(line), 54, WHITE, shown_line, 740, under=CARD)


def _flow(c, card, shown):
    c.title(card['title'], shown[0])
    steps = card['steps']
    gap = 90
    width = (1720 - gap * (len(steps) - 1)) / len(steps)
    for i, step in enumerate(steps):
        x = 100 + i * (width + gap)
        k = shown[i]
        active = i == _latest(shown)
        c.panel((x, 350, x + width, 700), BLUE, k, active)
        picture = step.get('icon')
        c.text(x + width / 2, 396 if picture else 420, str(i + 1), 56, GOLD if active else GREY, k, under=CARD)
        c.icon(picture, x + width / 2, 488, 112, k)
        c.text(x + width / 2, 602 if picture else 530, step['head'], 66, WHITE, k, width - 40, under=CARD)
        c.text(x + width / 2, 668 if picture else 630, step.get('sub', ''), 40, GREY, k, width - 40, under=CARD)
        if i and k > 0.5:
            c.pen.arrow((x - gap + 16, 525), (x - 16, 525), k, GOLD, 8, 24)


def _list(c, card, shown):
    """榜單清單：一列一個名次。"""
    c.title(card['title'], shown[0])
    for i, row in enumerate(card['rows']):
        y = 276 + i * 108
        k = shown[i]
        x = 420
        active = i == _latest(shown)
        c.panel((x, y, x + 1080, y + 92), BLUE, k, active)
        c.text(x + 100, y + 46, f"#{row['rank']}", 52, GOLD, k, under=CARD)
        c.text(x + 580, y + 46, row['name'], 50, WHITE, k, 800, under=CARD)


def _screen(c, card, shown):
    card_screens.draw(c, card, shown, c.ages)


def _latest(shown):
    """最後一個已經出現的項目（金框給它）。"""
    seen = [i for i, k in enumerate(shown) if k > 0.02]
    return seen[-1] if seen else -1


DRAW = {'name': _name, 'number': _number, 'tiles': _tiles, 'compare': _compare, 'flow': _flow, 'word': _word, 'list': _list, 'screen': _screen}


def _counted(text, progress):
    """'+2,909' 依進度往上跳；不是數字就原樣。"""
    digits = text.lstrip('+').replace(',', '')
    if not digits.isdigit():
        return text
    lead = '+' if text.startswith('+') else ''
    return f'{lead}{round(int(digits) * progress):,}'


def draw(card, t, seconds, times=None, count=1.1):
    """回傳畫筆（pen.boxes＝字框、pen.ops＝繪製紀錄）。"""
    c = Card()
    times = times or beats(card, seconds)
    shown = [ease((t - start) / ENTER) for start in times]
    c.ages = [t - start for start in times]
    kind = route(card)['template']
    if kind == 'number' and card.get('count'):
        card = dict(card, big=_counted(card['big'], ease((t - times[0]) / count)))
    motion = route(card)['motion']
    if motion:
        motion_lib.apply(sys.modules[__name__], c, card, motion, shown, t, times, count)
    else:
        DRAW[kind](c, card, shown)
    return c.pen


def camera(move, u, punched):
    """(倍率, 水平位移)。u＝鏡內進度 0–1；punched＝口白是否已唸到重點詞。

    位移上限 36、倍率至少 1.05 時才移動，取景框不會超出畫面。
    """
    if move == 'still':
        return 1.0, 0.0
    if move == 'push_in':
        return 1.0 + 0.045 * u, 0.0
    if move == 'pull_out':
        return 1.0 + 0.045 * (1.0 - u), 0.0                  # 不可小於 1（取景框會超出畫面）
    if move == 'pan':
        return 1.05, 36.0 * (2 * ease(u) - 1)
    if move == 'punch':
        return (1.06 if punched else 1.0), 0.0
    raise ValueError(f'沒有這種運鏡：{move}')


def view(z, dx, centre=(960, 498)):
    """取景框（原圖座標）。"""
    cx, cy = centre
    return cx - cx / z + dx, cy - cy / z, cx + (W - cx) / z + dx, cy + (H - cy) / z


def ranked(title):
    """'#4 某個名字' → (4, '某個名字')；不是名次章節回 None。"""
    match = RANK_TITLE.fullmatch(title)
    return (int(match.group(1)), match.group(2)) if match else None


def rank_reveal(rank, name, t, land):
    """「第 N 名」卡：後面浮水印大數字、下面名次格，原位淡入，在 land 秒（一拍）到位。"""
    c = Card()
    k = ease(t / land)
    pen = c.pen
    pen.draw.text((960, 500), str(rank), font=font(620, 'Bold'), fill=mix(BG, GOLD, 0.10 * k), anchor='mm')
    c.text(960, 236, name, 48, WHITE, k, 1500)
    c.huge(960, 480, f'第 {rank} 名', 220, k)
    for i, value in enumerate((5, 4, 3, 2, 1)):
        x = 718 + i * 100
        on = value == rank and k >= 1.0
        pen.rect((x, 720, x + 84, 788), GOLD if on else CARD, 12, GOLD if on else BLUE, 3)
        c.text(x + 42, 754, str(value), 40, INK if on else GREY, under=GOLD if on else CARD)
    return pen


def chapter_title(title):
    """不是名次的章節（總結、呼籲）。"""
    c = Card()
    c.huge(960, 500, title, 170)
    return c.pen
