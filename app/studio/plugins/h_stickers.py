"""貼紙：全部用程式畫（不用任何外來圖檔）。畫在 600×600 的透明畫布上再縮到要的大小。"""
import math

import cv2
import numpy as np

import fonts
import registry
import typeset
from _element import ANIMS, place, position_fields

S = 600
WHITE, INK = (255, 255, 255, 255), (20, 22, 30, 255)


def rgba(colour):
    return (*colour, 255)


def poly(img, points, colour, edge=True):
    pts = np.array(points, np.int32)
    cv2.fillPoly(img, [pts], colour, cv2.LINE_AA)
    if edge:
        cv2.polylines(img, [pts], True, WHITE, 16, cv2.LINE_AA)


def stroke(img, points, colour, thick=40):
    pts = np.array(points, np.int32)
    cv2.polylines(img, [pts], False, WHITE, thick + 26, cv2.LINE_AA)
    cv2.polylines(img, [pts], False, colour, thick, cv2.LINE_AA)


def words(img, text, centre, size, colour=(255, 255, 255)):
    from PIL import Image, ImageDraw
    layer = Image.new('L', (S, S), 0)
    ImageDraw.Draw(layer).text(centre, text, font=fonts.load('noto', size), fill=255, anchor='mm')
    mask = np.asarray(layer).astype(np.float32)[..., None] / 255
    img[:] = (img * (1 - mask) + np.array((*colour, 255), np.float32) * mask).astype(np.uint8)


def arrow(img, colour):
    poly(img, [(40, 250), (340, 250), (340, 150), (560, 300), (340, 450), (340, 350), (40, 350)], rgba(colour))


def curved_arrow(img, colour):
    t = np.linspace(math.pi * 1.05, math.pi * 1.85, 40)
    pts = np.stack([320 + 250 * np.cos(t), 390 + 230 * np.sin(t)], 1)
    stroke(img, pts, rgba(colour))
    end = pts[-1]
    poly(img, [end + (70, 70), end + (-60, 30), end + (40, -70)], rgba(colour))


def circle(img, colour):
    t = np.linspace(-1.9, 4.9, 90)
    pts = np.stack([300 + (250 + 8 * np.sin(t * 3)) * np.cos(t), 300 + (170 + t * 6) * np.sin(t)], 1)
    stroke(img, pts, rgba(colour), 26)


def underline(img, colour):
    x = np.linspace(40, 560, 60)
    stroke(img, np.stack([x, 320 + 26 * np.sin(x / 55)], 1), rgba(colour), 30)


def check(img, colour):
    stroke(img, [(90, 320), (240, 460), (510, 150)], rgba(colour), 70)


def cross(img, colour):
    stroke(img, [(130, 130), (470, 470)], rgba(colour), 70)
    stroke(img, [(470, 130), (130, 470)], rgba(colour), 70)


def heart(img, colour):
    t = np.linspace(0, 2 * math.pi, 100)
    poly(img, np.stack([300 + 250 * np.sin(t) ** 3, 280 - 250 * (13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t)) / 16], 1), rgba(colour))


def star_shape(points, outer, inner, turn=0.0):
    out = []
    for k in range(points * 2):
        a = math.pi * k / points - math.pi / 2 + turn
        r = outer if k % 2 == 0 else inner
        out.append((300 + r * math.cos(a), 310 + r * math.sin(a)))
    return out


def star(img, colour):
    poly(img, star_shape(5, 270, 120), rgba(colour))


def burst(img, colour):
    poly(img, star_shape(14, 285, 205), rgba(colour))
    words(img, '爆', (300, 310), 230)


def exclaim(img, colour):
    stroke(img, [(300, 90), (300, 360)], rgba(colour), 100)
    cv2.circle(img, (300, 500), 70, WHITE, -1, cv2.LINE_AA)
    cv2.circle(img, (300, 500), 55, rgba(colour), -1, cv2.LINE_AA)


def question(img, colour):
    cv2.circle(img, (300, 300), 270, WHITE, -1, cv2.LINE_AA)
    cv2.circle(img, (300, 300), 250, rgba(colour), -1, cv2.LINE_AA)
    words(img, '?', (300, 300), 390)


def like(img, colour):
    cv2.circle(img, (300, 300), 270, WHITE, -1, cv2.LINE_AA)
    cv2.circle(img, (300, 300), 250, rgba(colour), -1, cv2.LINE_AA)
    poly(img, [(215, 290), (285, 270), (320, 150), (370, 150), (385, 195), (360, 280), (450, 280), (470, 320), (440, 440), (215, 440)], WHITE, False)
    poly(img, [(130, 290), (190, 290), (190, 440), (130, 440)], WHITE, False)


def subscribe(img, colour):
    cv2.rectangle(img, (20, 190), (580, 410), WHITE, -1, cv2.LINE_AA)
    cv2.rectangle(img, (34, 204), (566, 396), rgba(colour), -1, cv2.LINE_AA)
    words(img, '訂閱', (240, 300), 140)
    poly(img, [(415, 345), (430, 330), (430, 280), (452, 250), (478, 240), (504, 250), (526, 280), (526, 330), (541, 345)], WHITE, False)
    cv2.circle(img, (478, 362), 16, WHITE, -1, cv2.LINE_AA)


def fire(img, colour):
    outer = [(300, 40), (400, 180), (430, 140), (500, 290), (490, 440), (410, 540), (300, 565), (190, 540), (110, 440), (105, 310), (175, 200), (200, 270), (235, 160)]
    poly(img, outer, rgba(colour))
    poly(img, [(300, 270), (370, 370), (380, 455), (345, 525), (300, 535), (250, 520), (220, 455), (235, 385), (270, 405)], (255, 214, 82, 255), False)


def bubble(img, colour):
    cv2.ellipse(img, (300, 270), (280, 200), 0, 0, 360, WHITE, -1, cv2.LINE_AA)
    poly(img, [(170, 420), (120, 560), (290, 455)], WHITE, False)
    cv2.ellipse(img, (300, 270), (262, 182), 0, 0, 360, rgba(colour), 14, cv2.LINE_AA)
    words(img, '重點', (300, 272), 150, (24, 28, 36))


def badge(label):
    def draw(img, colour):
        poly(img, star_shape(20, 280, 248), rgba(colour))
        words(img, label, (300, 312), 190 if len(label) <= 3 else 140)
    return draw


def crown(img, colour):
    poly(img, [(80, 430), (60, 170), (200, 290), (300, 110), (400, 290), (540, 170), (520, 430)], rgba(colour))
    poly(img, [(80, 450), (520, 450), (520, 510), (80, 510)], rgba(colour))
    for x, y in ((60, 160), (300, 100), (540, 160)):
        cv2.circle(img, (x, y), 34, WHITE, -1, cv2.LINE_AA)


COLOUR_DEFAULT = {'arrow': 'red', 'curved_arrow': 'gold', 'circle': 'red', 'underline': 'gold', 'check': 'green', 'cross': 'red',
                  'heart': 'pink', 'star': 'gold', 'burst': 'red', 'exclaim': 'red', 'question': 'blue', 'like': 'blue',
                  'subscribe': 'red', 'fire': 'red', 'bubble': 'blue', 'new': 'red', 'hot': 'red', 'first': 'gold', 'crown': 'gold',
                  'bulb': 'gold', 'heartbreak': 'red', 'zap': 'gold', 'coin': 'gold'}


def bulb(img, colour):
    for k in range(5):
        a = math.pi * (1.0 + k / 4)
        stroke(img, [(300 + 220 * math.cos(a), 250 + 220 * math.sin(a)), (300 + 275 * math.cos(a), 250 + 275 * math.sin(a))], rgba(colour), 18)
    cv2.circle(img, (300, 250), 175, WHITE, -1, cv2.LINE_AA)
    cv2.circle(img, (300, 250), 155, rgba(colour), -1, cv2.LINE_AA)
    poly(img, [(225, 390), (375, 390), (360, 520), (240, 520)], INK)
    for y in (432, 472):
        cv2.line(img, (235, y), (365, y), WHITE, 14, cv2.LINE_AA)


def heartbreak(img, colour):
    heart(img, colour)
    cv2.polylines(img, [np.array([(315, 110), (255, 230), (345, 310), (265, 420), (300, 520)], np.int32)], False, WHITE, 30, cv2.LINE_AA)


def zap(img, colour):
    poly(img, [(355, 25), (130, 345), (275, 345), (225, 575), (475, 225), (325, 225), (420, 25)], rgba(colour))


def coin(img, colour):
    cv2.circle(img, (300, 300), 270, WHITE, -1, cv2.LINE_AA)
    cv2.circle(img, (300, 300), 250, rgba(colour), -1, cv2.LINE_AA)
    cv2.circle(img, (300, 300), 195, WHITE, 18, cv2.LINE_AA)
    words(img, '$', (300, 300), 320)


STICKERS = (   # (代號, 名稱, 分類, 預設動畫, 畫法)
    ('arrow', '箭頭', '指示', 'bounce', arrow), ('curved_arrow', '彎箭頭', '指示', 'wipe', curved_arrow),
    ('circle', '圈起來', '指示', 'wipe', circle), ('underline', '波浪底線', '指示', 'wipe', underline),
    ('check', '打勾', '判定', 'wipe', check), ('cross', '打叉', '判定', 'punch', cross),
    ('exclaim', '驚嘆', '情緒', 'shake', exclaim), ('question', '問號', '情緒', 'swing', question),
    ('heart', '愛心', '情緒', 'heartbeat', heart), ('fire', '火焰', '情緒', 'jelly', fire), ('star', '星星', '情緒', 'pulse', star),
    ('like', '按讚', '互動', 'heartbeat', like), ('subscribe', '訂閱', '互動', 'bounce', subscribe),
    ('burst', '爆炸框', '標籤', 'pulse', burst), ('bubble', '對話框', '標籤', 'swing', bubble),
    ('new', 'NEW', '標籤', 'blink', badge('NEW')), ('hot', 'HOT', '標籤', 'punch', badge('HOT')),
    ('first', '第一名', '標籤', 'shine', badge('No.1')), ('crown', '皇冠', '標籤', 'swing', crown),
    ('bulb', '燈泡', '情緒', 'pulse', bulb), ('heartbreak', '心碎', '情緒', 'shake', heartbreak),
    ('zap', '閃電', '情緒', 'punch', zap), ('coin', '金幣', '互動', 'roll', coin),
)


def build(key, anim, painter):
    fields = [registry.field('colour', '顏色', 'select', COLOUR_DEFAULT[key], options=[c for c in typeset.COLOURS if c[0]]),
              registry.field('size', '大小', 'range', 300, 60, 900, 10),
              registry.field('anim', '動畫', 'select', anim, options=ANIMS),
              registry.field('angle', '角度', 'range', 0, -180, 180, 5)] + position_fields(0.4)
    cache = {}

    def draw(c):
        entry = registry.ENTRIES[f'sticker_{key}']
        v = lambda name: registry.value(entry, c.item, name)
        shade = v('colour')
        if shade not in cache:
            img = np.zeros((S, S, 4), np.uint8)
            painter(img, typeset.NAMED[shade])
            cache[shade] = img
        size = max(int(v('size')), 8)
        layer = cv2.resize(cache[shade], (size, size), interpolation=cv2.INTER_AREA)
        return place(layer, c, v('x'), v('y'), v('anim'), v('angle'))
    return draw, fields


for key, name, group, anim, painter in STICKERS:
    fn, fields = build(key, anim, painter)
    registry.add('element', f'sticker_{key}', name, 'sticker', group, fn, use='拖到畫面任意位置', dur=2.0, fields=fields,
                 thumb_fields={'size': 760, 'x': 0.5, 'y': 0.5})
