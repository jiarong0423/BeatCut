#!/usr/bin/env python3
"""卡片動法模板庫。全部自繪，數學式自己寫。

怎麼挑：路由表 rank_data/routes.json 某個標籤加 "motion": "roll"（整類套用），
或卡片資料某一鏡加 "motion": "pop"（只換那一鏡）；寫 "motion": "" ＝回到原本的淡入。
列出選單：python3 -B app/canvas/motion_lib.py
不變量：每一種都在出現後停住、之後一個像素都不動；文字框位置始終是定版位置。

apply() 的 rc 是 rank_cards 模組（配色、版型、字型由它提供，避免互相匯入）。
"""
import math

from PIL import Image, ImageDraw

MOTIONS = {
    'roll': {'no': 1, 'name': '數字滾輪', 'template': 'number', 'about': '每位數像轉輪往上滾、左邊先停，圖示外圈同步填滿'},
    'pop': {'no': 2, 'name': '星星點亮', 'template': 'number', 'about': '圖示由灰變金、放大一次就收，火花往外散'},
    'steps': {'no': 3, 'name': '步驟打勾', 'template': 'flow', 'about': '亮點沿線走到哪一步，那一步打勾'},
    'ripple': {'no': 4, 'name': '方塊波紋', 'template': 'number', 'about': '數字幾份就排幾塊，一波亮起後定住（整數 1–150）'},
}
STAGGER = 0.14                  # 滾輪相鄰兩位停下的時間差（秒）
ICON_XY, ICON_SIZE = (370, 500), 220
TRACK = (36, 56, 98)


def clamp(x):
    return min(max(x, 0.0), 1.0)


def out_cubic(x):
    return 1 - (1 - clamp(x)) ** 3


def allowed(card, template):
    """這張卡能用哪些動法（'' ＝淡入，一定可以）。"""
    out = ['']
    for name in MOTIONS:
        try:
            check(card, name, template)
        except ValueError:
            continue
        out.append(name)
    return out


def check(card, motion, template):
    """模板與卡片不合就丟例外，不默默退回淡入。"""
    if motion not in MOTIONS:
        raise ValueError(f'沒有這種動法：{motion}')
    if MOTIONS[motion]['template'] != template:
        raise ValueError(f'{MOTIONS[motion]["name"]} 只能用在 {MOTIONS[motion]["template"]} 版型，這張是 {template}')
    if motion == 'pop' and not card.get('icon'):
        raise ValueError('星星點亮要有 icon')
    if motion == 'ripple':
        big = str(card.get('big', ''))
        if not (big.isdigit() and 1 <= int(big) <= 150):
            raise ValueError(f'方塊波紋的 big 要是 1–150 的整數：{big}')


def _frame(rc, c, card, shown, icon=True):
    """數字卡除了大字以外的部分（位置與 rank_cards._number 相同）。"""
    c.title(card['title'], shown[0])
    c.text(960, 330, card['label'], 50, rc.WHITE, shown[0], 1400)
    if icon:
        c.icon(card.get('icon'), *ICON_XY, ICON_SIZE, shown[0])
    for i, line in enumerate(card.get('lines', [])):
        c.text(960, 700 + i * 90, rc.label(line), 60 if i == 0 else 40, rc.WHITE if i == 0 else rc.GREY, shown[i + 1], 1600)


def _ring(rc, c, fill, k):
    x, y = ICON_XY
    area = [x - 140, y - 140, x + 140, y + 140]
    c.pen.draw.arc(area, -90, 270, fill=rc.mix(rc.BG, TRACK, k), width=10)
    if fill > 0:
        c.pen.draw.arc(area, -90, -90 + 360 * fill, fill=rc.mix(rc.BG, rc.GOLD, k), width=10)


def _digits(rc, c, string, t, start, count, k):
    """滾動中的大字。字框仍登記定版位置。"""
    size = 250
    while size > 40 and c.pen.width_of(string, size, 'Bold') > 1600:
        size -= 4
    face = rc.font(size, 'Bold')
    left = 960 - c.pen.width_of(string, size, 'Bold') / 2
    spots = [i for i, ch in enumerate(string) if ch.isdigit()]
    window = round(size * 0.84)                       # 轉輪窗口只比字高一點，上下不碰到標籤
    for i, ch in enumerate(string):
        x = left + c.pen.width_of(string[:i], size, 'Bold')
        layer = Image.new('L', (int(c.pen.width_of(ch, size, 'Bold')) + 4, window), 0)
        pen = ImageDraw.Draw(layer)
        if ch.isdigit():
            n = spots.index(i)
            stop = max(count - (len(spots) - 1 - n) * STAGGER, count * 0.3)
            turn = (20 + 10 * n + int(ch)) * out_cubic((t - start) / stop)
            base, part = int(turn), turn - int(turn)
            for step in (0, 1):
                pen.text((2, (step - part) * size + window / 2), str((base + step) % 10), font=face, fill=255, anchor='lm')
        else:
            pen.text((2, window / 2), ch, font=face, fill=255, anchor='lm')
        if k < 1.0:
            layer = layer.point(lambda v: int(v * k))
        c.pen.image.paste(rc.GOLD, (round(x) - 2, round(500 - window / 2)), layer)
    c.pen.draw = ImageDraw.Draw(c.pen.image)
    box = c.pen.measure(960, 500, string, size, 'Bold', 'mm')
    c.pen.boxes.append((string, box))
    c.pen.ops.append(('text', box, string))


def roll(rc, c, card, shown, t, times, count):
    start, k = times[0], shown[0]
    _frame(rc, c, card, shown)
    if k <= 0.02:
        return
    if card.get('icon'):
        _ring(rc, c, out_cubic((t - start) / count), k)
    if t - start >= count:
        c.huge(960, 500, card['big'], 250, k)
    else:
        _digits(rc, c, card['big'], t, start, count, k)


def pop(rc, c, card, shown, t, times, count):
    age, k = t - times[0] - 0.1, shown[0]
    _frame(rc, c, card, shown, icon=False)
    c.huge(960, 500, card['big'], 250, k)
    if k <= 0.02:
        return
    lit = clamp(age / 0.18)
    scale = 1 + 0.16 * math.sin(math.pi * clamp(age / 0.36))
    size = round(ICON_SIZE * scale)
    if lit >= 1:
        c.icon(card['icon'], *ICON_XY, size, k)
    else:
        picture, _ = rc.sprite(card['icon'], size, size)
        grey = Image.new('RGBA', picture.size, (90, 108, 140, 255))
        grey.putalpha(picture.getchannel('A'))
        mixed = Image.blend(grey, picture.convert('RGBA'), lit)
        alpha = mixed.getchannel('A').point(lambda v: int(v * k))
        c.pen.image.paste(mixed, (round(ICON_XY[0] - mixed.width / 2), round(ICON_XY[1] - mixed.height / 2)), alpha)
        c.pen.draw = ImageDraw.Draw(c.pen.image)
    if 0 < age < 0.8:
        radius = 130 + 70 * out_cubic(age / 0.8)
        fade = 1 - clamp((age - 0.35) / 0.45)
        colours = [rc.GOLD, rc.WHITE, rc.BLUE, rc.GREEN, rc.GOLD, rc.RED, rc.BLUE, rc.WHITE]
        for i, colour in enumerate(colours):
            angle = math.pi * (i / 4 + 0.125)
            x = ICON_XY[0] + radius * math.cos(angle)
            y = ICON_XY[1] + radius * math.sin(angle)
            arm = 14 * fade + 2
            for dx, dy in ((arm, 0), (0, arm)):
                c.pen.draw.line([x - dx, y - dy, x + dx, y + dy], fill=rc.mix(rc.BG, colour, fade), width=6)


def steps(rc, c, card, shown, t, times, count):
    rc.DRAW['flow'](c, card, shown)
    items = card['steps']
    gap = 90
    width = (1720 - gap * (len(items) - 1)) / len(items)
    centres = [100 + i * (width + gap) + width / 2 for i in range(len(items))]
    head = centres[0]
    for i in range(1, len(items)):
        head += (centres[i] - centres[i - 1]) * out_cubic((t - (times[i] - 0.3)) / 0.3)
    k = shown[0]
    if k <= 0.02:
        return
    c.pen.draw.line([centres[0], 752, centres[-1], 752], fill=rc.mix(rc.BG, TRACK, k), width=8)
    c.pen.draw.line([centres[0], 752, head, 752], fill=rc.mix(rc.BG, rc.BLUE, k), width=8)
    for i, x in enumerate(centres):
        done = out_cubic((t - times[i] - 0.15) / 0.3)
        c.pen.draw.ellipse([x - 16, 736, x + 16, 768], fill=rc.mix(TRACK, rc.BLUE, done))
        if done > 0:
            a, b = clamp(done * 2), clamp(done * 2 - 1)
            right = 100 + i * (width + gap) + width - 74
            c.pen.draw.line([right, 396, right + 14 * a, 396 + 14 * a], fill=rc.GREEN, width=10)
            if b > 0:
                c.pen.draw.line([right + 14, 410, right + 14 + 28 * b, 410 - 32 * b], fill=rc.GREEN, width=10)


def ripple(rc, c, card, shown, t, times, count):
    k = shown[0]
    c.title(card['title'], k)
    c.text(960, 285, card['label'], 44, rc.WHITE, k, 1400)
    c.huge(960, 400, card['big'], 160, k)
    for i, line in enumerate(card.get('lines', [])):
        c.text(960, 510 + i * 50, rc.label(line), 40, rc.GREY, shown[i + 1], 1600)
    total, cols, gap, size = int(card['big']), 17, 38, 28
    colours = [rc.BLUE, rc.GOLD, rc.GREEN, rc.RED, (150, 132, 214)]
    for n in range(total):
        row, col = divmod(n, cols)
        age = t - times[0] - (col + row * 1.6) * 0.03
        show = out_cubic(age / 0.3)
        if show <= 0:
            continue
        angle = 24 * math.sin(math.pi * clamp(age / 0.5)) * (1 - clamp(age / 0.5))
        tile = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        ImageDraw.Draw(tile).rounded_rectangle([0, 0, size - 1, size - 1], radius=6,
                                               fill=colours[(col + 2 * row) % 5] + (int(255 * show),))
        if angle:
            tile = tile.rotate(angle, Image.BICUBIC, expand=True)
        x = 960 + (col - (min(cols, total - row * cols) - 1) / 2) * gap
        y = (610 if card.get('lines') else 560) + row * gap
        c.pen.image.paste(tile, (round(x - tile.width / 2), round(y - tile.height / 2)), tile)
    c.pen.draw = ImageDraw.Draw(c.pen.image)


DRAWERS = {'roll': roll, 'pop': pop, 'steps': steps, 'ripple': ripple}


def apply(rc, c, card, motion, shown, t, times, count):
    DRAWERS[motion](rc, c, card, shown, t, times, count)


def menu():
    return '\n'.join(f"{m['no']}. {m['name']}（{key}，{m['template']} 版型）：{m['about']}"
                     for key, m in sorted(MOTIONS.items(), key=lambda item: item[1]['no']))


if __name__ == '__main__':
    print(menu())
