#!/usr/bin/env python3
"""漫畫貼紙第二批：和 draw_stickers.py 同一種畫法（黑線、白邊、網點），全部用公式畫。用法：python3 tools/draw_comic_more.py [編號…]，圖放 out/stickers_more/。"""
import math

from draw_stickers import (BLUE, GRN, INK, ORG, OUT, P, PAPER, PINK, PUR, RED, YEL, brush, burst, cloud, dots, edge, inks, letters, main, shape, smooth, star, word)

STEEL, SKY, GOLD = '#4b4560', '#8be0ff', '#ffb400'


def heart(cx, cy, r):
    return (f'M{cx},{cy+r*.95}C{cx-r*1.5},{cy+r*.1} {cx-r*1.15},{cy-r} {cx-r*.52},{cy-r*.86}C{cx-r*.2},{cy-r*.8} {cx-r*.05},{cy-r*.6} {cx},{cy-r*.4}'
            f'C{cx+r*.05},{cy-r*.6} {cx+r*.2},{cy-r*.8} {cx+r*.52},{cy-r*.86}C{cx+r*1.15},{cy-r} {cx+r*1.5},{cy+r*.1} {cx},{cy+r*.95}Z')


def ball(cx, cy, r, ry=None):
    ry = ry or r
    return f'M{cx-r},{cy}A{r},{ry} 0 1 1 {cx+r},{cy}A{r},{ry} 0 1 1 {cx-r},{cy}Z'


def toned(d, fill, tone, box, ink=24, rim=40, gap=26, small=-.4, way='down', extra=''):
    return shape(d, fill, ink, rim, dots(d, tone, gap=gap, big=.6, small=small, way=way, box=box) + extra)


# ---------- 日漫 ----------
def hearts():
    out = ''
    for x, y, r, a in ((420, 720, 330, -12), (890, 420, 210, 14), (930, 900, 120, 22), (360, 240, 100, -20)):
        shine = brush([(x-r*.72, y-r*.1), (x-r*.7, y-r*.45), (x-r*.42, y-r*.62)], r*.15, start=.3, end=.2)
        out += f'<g transform="rotate({a},{x},{y})">' + toned(heart(x, y, r), PINK, '#d3145a', (x-r*1.2, y-r, x+r*1.2, y+r), ink=max(12, r*.09), rim=max(20, r*.14), gap=max(12, r*.09), extra=f'<path d="{shine}" fill="{PAPER}"/>') + '</g>'
    return out


def sleepy():
    return ''.join(letters('Z', s, cx=x, cy=y, fill=SKY, tone=BLUE, ink=s*.065, edgew=s*.08, drop=(s*.03, s*.04), tilt=0, skew=-8) for x, y, s in ((330, 860, 560), (720, 520, 400), (980, 250, 250)))


def note(x, y, s, fill, tone, lean=-8, pair=False):
    def one(dx):
        head = f'<ellipse cx="{dx}" cy="0" rx="62" ry="46" transform="rotate(-20,{dx},0)"/>'
        return head + f'<path d="M{dx+38},-12V-290H{dx+62}V-6Z"/>'
    flag = '<path d="M38,-290H262V-222H38Z"/>' if pair else '<path d="M40,-290C70,-220 170,-200 150,-90C130,-140 90,-160 60,-170Z"/>'
    g = one(0) + (one(200) if pair else '') + flag
    return (f'<g transform="translate({x},{y}) rotate({lean}) scale({s})" stroke-linejoin="round"><g fill="{PAPER}" stroke="{PAPER}" stroke-width="72">{g}</g>'
            f'<g fill="{INK}" stroke="{INK}" stroke-width="36">{g}</g><g fill="{fill}">{g}</g></g>')


def music():
    return note(250, 860, 2.0, PINK, RED, pair=True) + note(860, 560, 1.35, YEL, ORG, 12) + note(890, 1060, 1.1, SKY, BLUE, -4)


def flowers():
    out = ''
    for x, y, r, c, t in ((420, 700, 330, '#ffd3e4', PINK), (890, 350, 220, PAPER, '#f5a6c8'), (930, 890, 170, '#fff0b8', GOLD)):
        petals = ''.join(f'<g transform="rotate({k*72},{x},{y})">' + toned(smooth([(x, y-r*.1), (x-r*.42, y-r*.5), (x-r*.3, y-r*.95), (x, y-r*.82), (x+r*.3, y-r*.95), (x+r*.42, y-r*.5)]), c, t,
                         (x-r*.5, y-r, x+r*.5, y), ink=r*.055, rim=r*.16 if stage == 0 else 0, gap=max(12, r*.08), small=-.25) + '</g>' for stage in (0, 1) for k in range(5))
        out += petals + toned(ball(x, y, r*.2), YEL, ORG, (x-r*.2, y-r*.2, x+r*.2, y+r*.2), ink=r*.055, rim=0, gap=max(10, r*.06))
    return out


def spirit():
    d = smooth([(600, 1120), (300, 1060), (170, 830), (230, 600), (330, 690), (330, 440), (470, 260), (500, 420), (590, 300), (640, 70), (770, 260), (790, 460), (880, 380), (960, 560), (940, 660), (1020, 620), (1030, 850), (900, 1060)])
    core = smooth([(600, 1070), (430, 1010), (380, 850), (450, 720), (520, 790), (560, 600), (650, 480), (720, 700), (780, 660), (820, 850), (760, 1010)])
    return toned(d, RED, '#7d0a22', (150, 60, 1050, 1130), 28, 44) + toned(core, YEL, ORG, (370, 470, 830, 1080), 18, 0, way='up')


def menace():
    return ''.join(letters('ゴ', s, 'noto', cx=x, cy=y, fill='#5a2a9c', tone='#1c0b3a', ink=s*.055, edgew=s*.07, drop=(s*.05, s*.05), tilt=0, skew=-10, seed=n) for n, (x, y, s) in enumerate(((300, 270, 400), (620, 600, 480), (900, 960, 400))))


def crack():
    main_line = [(110, 90), (330, 330), (290, 470), (560, 610), (500, 760), (780, 880), (760, 990), (1090, 1140)]
    ds = [brush(main_line, 74, start=.1, end=0, peak=.45), brush([(330, 330), (520, 300), (640, 200), (840, 170)], 40, start=.9, end=0, peak=.05), brush([(560, 610), (760, 560), (900, 620), (1090, 540)], 46, start=.9, end=0, peak=.05),
          brush([(500, 760), (360, 820), (330, 960), (170, 1030)], 42, start=.9, end=0, peak=.05), brush([(290, 470), (170, 520), (90, 480)], 30, start=.9, end=0, peak=.05), brush([(780, 880), (900, 830), (990, 880)], 28, start=.9, end=0, peak=.05)]
    return inks(ds, INK, 30)


def slash():
    cuts = [brush([(330+k*260, 90+abs(k-1)*50), (250+k*240, 600), (110+k*250, 1110-abs(k-1)*60)], 96, start=0, end=0, peak=.45) for k in range(3)]
    return edge(cuts, 60) + ''.join(f'<path d="{d}" fill="{RED}" stroke="{INK}" stroke-width="22" stroke-linejoin="round"/>' for d in cuts)


def splash():
    soft = smooth(star(600, 640, 530, 330, 13, .1, .16, 7, sy=.86))
    drops = ''.join(toned(ball(x, y, r), SKY, BLUE, (x-r, y-r, x+r, y+r), 16, 28, 16) for x, y, r in ((150, 250, 52), (600, 90, 46), (1040, 230, 60), (1120, 480, 34)))
    return drops + toned(soft, SKY, BLUE, (60, 160, 1140, 1110), 26, 42, 30, extra=f'<path d="{smooth(star(600, 640, 260, 170, 11, .2, .12, 8, sy=.8))}" fill="{PAPER}"/>')


def wave_box():
    """電話、機器人說話用的鋸齒框。"""
    top = [(90+k*85, 250 if k % 2 else 190) for k in range(13)]; right = [(1130 if k % 2 else 1070, 270+k*90) for k in range(7)]
    d = P(top + right + [(1110-k*85, 880 if k % 2 else 940) for k in range(13)] + [(70 if k % 2 else 130, 860-k*90) for k in range(7)])
    return shape(d, PAPER, 24, 40, dots(d, '#9fd0ea', gap=26, big=.55, small=-.75, way='out', box=(60, 180, 1140, 950)))


def narrate_box():
    d = P([(80, 330), (1120, 330), (1120, 870), (80, 870)]); tag = P([(80, 330), (420, 330), (80, 560)])
    return f'<path d="{d}" transform="translate(26,30)" fill="{INK}" stroke="{INK}" stroke-width="24"/>' + shape(d, PAPER, 24, 40, dots(d, '#c9c3d6', gap=26, big=.6, small=-.8, way='right', box=(80, 330, 1120, 870)) + f'<path d="{tag}" fill="{INK}"/>')


# ---------- 美漫 ----------
def crash(): return burst('CRASH!', ORG, YEL, RED, '#8e0f28', 41, 250, ink=24, edgew=0, squeeze=.86, jump=.04)
def oops(): return burst('OOPS!', PUR, '#ffe9f3', PINK, '#d3145a', 52, 290, ink=26, edgew=0, squeeze=.86, jump=.06, n=13)
def omg(): return burst('OMG!', PINK, PAPER, PUR, '#3b1a8f', 63, 330, ink=28, edgew=0, squeeze=.86, jump=.04, n=14)


def poof():
    out = ''.join(toned(cloud(x, y, r, r*.8, 9, .28, t), PAPER, '#a59db8', (x-r*1.2, y-r, x+r*1.2, y+r), 22, 38, 24, -.5) for x, y, r, t in ((230, 380, 130, .2), (980, 360, 150, .5), (250, 880, 150, .1), (960, 900, 130, .7)))
    d = cloud(600, 620, 430, 320, 12, .28, .1)
    return out + toned(d, PAPER, '#a59db8', (120, 240, 1080, 1000), 26, 40, 28, -.6) + letters('POOF', 300, cy=620, fill=SKY, tone=BLUE, ink=26, edgew=0, squeeze=.86, arch=-.08, tilt=6)


def skull():
    d = smooth([(600, 110), (880, 170), (1030, 400), (1000, 640), (850, 760), (840, 960), (720, 1010), (600, 1020), (480, 1010), (360, 960), (350, 760), (200, 640), (170, 400), (320, 170)])
    eyes = ''.join(f'<path d="{smooth([(x-120, 470), (x, 390), (x+120, 470), (x+90, 610), (x, 650), (x-100, 610)])}" fill="{INK}"/><circle cx="{x+20}" cy="500" r="24" fill="{RED}"/>' for x in (410, 790))
    teeth = f'<path d="M600,690L555,780H645Z" fill="{INK}"/><path d="M480,860V1000M560,870V1010M640,870V1010M720,860V1000M400,865Q600,905 800,865" fill="none" stroke="{INK}" stroke-width="22" stroke-linecap="round"/>'
    return toned(d, PAPER, '#b7b0c6', (170, 100, 1040, 1030), 28, 44, 28, -.5, extra=eyes + teeth)


def rocket():
    flame = smooth([(600, 1160), (520, 1060), (500, 930), (700, 930), (680, 1060)]); fin = [P([(430, 640), (240, 850), (250, 980), (450, 880)]), P([(770, 640), (960, 850), (950, 980), (750, 880)])]
    body = 'M600,60C780,230 830,480 790,920H410C370,480 420,230 600,60Z'; nose = 'M600,60C690,145 748,250 776,370H424C452,250 510,145 600,60Z'
    art = toned(flame, ORG, RED, (490, 920, 710, 1170), 22, 40, 20) + ''.join(toned(f, RED, '#8e0f28', (230, 630, 970, 990), 24, 40) for f in fin) + \
        toned(body, PAPER, '#b7b0c6', (380, 60, 820, 930), 26, 42, way='right') + toned(nose, RED, '#8e0f28', (420, 60, 780, 380), 22, 0) + toned(ball(600, 560, 100), SKY, BLUE, (500, 460, 700, 660), 24, 0, 18)
    return f'<g transform="rotate(32,600,600)">{art}</g>'


def trophy():
    ears = ''.join(f'<path d="M{x},300C{x+s*250},280 {x+s*230},620 {x-s*30},640" fill="none" stroke="{c}" stroke-width="{w}" stroke-linecap="round"/>' for c, w in ((PAPER, 142), (INK, 96), (GOLD, 52)) for x, s in ((330, -1), (870, 1)))
    cup = 'M290,190H910C910,520 820,760 640,790V900H560V790C380,760 290,520 290,190Z'; foot = P([(420, 900), (780, 900), (840, 1090), (360, 1090)])
    return ears + toned(foot, STEEL, INK, (360, 890, 840, 1100), 24, 42) + toned(cup, YEL, ORG, (290, 180, 910, 910), 28, 42, way='right', extra=f'<path d="{brush([(370, 270), (385, 440), (450, 600)], 44, start=.4, end=.1)}" fill="{PAPER}"/>') + \
        f'<path d="{P(star(600, 440, 130, 60, 5, -math.pi/2))}" fill="{RED}" stroke="{INK}" stroke-width="18" stroke-linejoin="round"/>'


def cash():
    out = ''
    for a, dy in ((-16, 60), (-4, 20), (8, -20)):
        d = P([(110, 380+dy), (1090, 380+dy), (1090, 850+dy), (110, 850+dy)]); mid = 615+dy
        out += f'<g transform="rotate({a},600,900)">' + toned(d, '#8fe3a5', GRN, (110, 370+dy, 1090, 860+dy), 24, 40, 26, -.5, 'left', f'<rect x="165" y="{435+dy}" width="870" height="360" fill="none" stroke="{INK}" stroke-width="12"/><circle cx="600" cy="{mid}" r="140" fill="{PAPER}" stroke="{INK}" stroke-width="18"/>'
               f'<text x="600" y="{mid+76}" text-anchor="middle" font-family="dela" font-size="210" fill="{INK}">$</text>') + '</g>'
    return out


def alarm():
    feet = [P([(330, 960), (420, 1000), (330, 1130), (260, 1090)]), P([(870, 960), (780, 1000), (870, 1130), (940, 1090)])]
    legs = edge(feet, 60) + ''.join(f'<path d="{d}" fill="{INK}"/>' for d in feet)
    bells = ''.join(f'<g transform="rotate({a},{x},290)">' + toned(f'M{x-170},340A170,170 0 0 1 {x+170},340Z', YEL, ORG, (x-170, 160, x+170, 340), 24, 40, 22) + '</g>' for x, a in ((330, -36), (870, 36)))
    shake = inks([brush([(x, 420), (x+s*34, 600), (x, 780)], 34, start=.1, end=.1, peak=.5) for x, s in ((95, -1), (1105, 1))], INK, 18)
    face = ball(600, 660, 390)
    return legs + bells + toned(face, RED, '#8e0f28', (210, 270, 990, 1050), 28, 42) + f'<circle cx="600" cy="660" r="280" fill="{PAPER}" stroke="{INK}" stroke-width="22"/>' + \
        f'<path d="M600,660V460M600,660L740,740" stroke="{INK}" stroke-width="42" stroke-linecap="round"/><circle cx="600" cy="660" r="34" fill="{RED}"/>' + \
        ''.join(f'<circle cx="{600+230*math.cos(k*math.pi/2):.0f}" cy="{660+230*math.sin(k*math.pi/2):.0f}" r="16" fill="{INK}"/>' for k in range(4)) + shake


def gift():
    box, lid = P([(210, 520), (990, 520), (940, 1090), (260, 1090)]), P([(150, 370), (1050, 370), (1050, 540), (150, 540)])
    bow = [smooth([(600, 370), (430, 330), (300, 190), (400, 90), (540, 170)]), smooth([(600, 370), (770, 330), (900, 190), (800, 90), (660, 170)])]
    return toned(box, PINK, '#d3145a', (200, 510, 1000, 1100), 28, 42) + f'<path d="M530,530H670V1080H530Z" fill="{YEL}" stroke="{INK}" stroke-width="20"/>' + ''.join(toned(b, YEL, ORG, (290, 80, 910, 380), 24, 40, 22) for b in bow) + \
        toned(lid, PINK, '#d3145a', (150, 360, 1050, 550), 28, 42) + f'<path d="M520,372H680V538H520Z" fill="{YEL}" stroke="{INK}" stroke-width="20"/>'


def bangs():
    out = ''
    for x, a, s in ((420, -8, 1), (820, 9, .86)):
        bar = f'M{x-125*s},120H{x+125*s}L{x+66*s},760H{x-66*s}Z'
        out += f'<g transform="rotate({a},{x},900)">' + toned(bar, RED, '#7d0a22', (x-140, 110, x+140, 770), 30, 46, 28) + toned(ball(x, 960, 100*s), RED, '#7d0a22', (x-100, 860, x+100, 1060), 30, 46, 22) + '</g>'
    return out


# ---------- 台味大字 ----------
def spiky(text, size, back, tone, fill, dot, n=20, seed=9, **k):
    d = P(star(600, 600, 565, 430, n, .1, .06, seed, sy=.78))
    return shape(d, back, 24, 40, dots(d, tone, gap=28, big=.55, small=-.5, way='out', box=(30, 130, 1170, 1070))) + letters(text, size, fill=fill, tone=dot, ink=30, edgew=0, **k)


def w_yaoshou(): return spiky('夭壽', 430, PUR, '#2c1066', YEL, ORG, tilt=-6, jump=.04)
def w_awkward(): return word('尷尬', 480, '#a9c4d6', '#4d6d86', jump=.03, tilt=5, seed=3, ink=32) + inks([brush([(1010+k*52, 120), (1006+k*52, 330-k*34)], 24, start=.9, end=0, peak=.1) for k in range(3)], INK, 14)
def w_fragrant(): return inks([brush([(x, 330), (x-46, 240), (x+36, 150), (x-10, 50)], 40, start=.2, end=0, peak=.5) for x in (380, 600, 820)], PINK, 26) + letters('真香', 480, cy=720, fill=YEL, tone=ORG, ink=32, tilt=-5, seed=5)
def w_tired(): return word('心好累', 360, '#8d8aa8', '#4a4766', arch=.14, tilt=12, seed=4, ink=28, edgew=38)
def w_cheer(): return ''.join(f'<g transform="rotate({a},{x},{y})">' + note_mark(x, y) + '</g>' for x, y, a in ((120, 380, -30), (1080, 380, 30))) + letters('加油！', 400, cy=640, fill=RED, tone='#7d0a22', arch=-.12, tilt=-7, seed=6, ink=32)
def note_mark(x, y): return inks([brush([(x+k*60, y+abs(k)*30), (x+k*84, y-150+abs(k)*50)], 36, start=.9, end=.1, peak=.1) for k in (-1, 0, 1)], ORG, 24)
def w_wait(): return word('先不要', 370, BLUE, '#0a4fa8', jump=.05, tilt=-6, seed=11, ink=28)
def w_look(): return letters('讓我看看', 280, cy=470, fill=PAPER, tone='#ffd0e2', ink=26, edgew=36, arch=-.12, tilt=7, seed=8) + ''.join(shape(ball(x, 830, 130, 100), PAPER, 22, 38, f'<circle cx="{x+34}" cy="842" r="56" fill="{INK}"/><circle cx="{x+52}" cy="822" r="18" fill="{PAPER}"/>') for x in (430, 770))
def w_fine(): return word('可以喔', 370, '#36cf8a', '#0c7a48', grow=.14, tilt=-7, seed=7, ink=28)
def w_hot(): return spiky('有夠讚', 330, YEL, ORG, RED, '#7d0a22', n=24, seed=14, tilt=-7, jump=.03, squeeze=.96)
def w_really(): return word('是在哈囉', 285, PINK, '#d3145a', jump=.07, tilt=7, arch=.07, seed=13, ink=26, edgew=38)


ITEMS = [('日漫', *r) for r in ((hearts, '愛心'), (sleepy, '睡著'), (music, '音符'), (flowers, '少女花朵'), (spirit, '燃燒鬥志'), (menace, '壓迫感'), (crack, '裂痕'), (slash, '爪痕'), (splash, '水花'), (wave_box, '電話框'), (narrate_box, '旁白框'))] + \
        [('美漫', *r) for r in ((crash, 'CRASH'), (oops, 'OOPS'), (omg, 'OMG'), (poof, 'POOF'), (skull, '骷髏'), (rocket, '火箭'), (trophy, '獎盃'), (cash, '鈔票'), (alarm, '鬧鐘'), (gift, '禮物'), (bangs, '雙驚嘆號'))] + \
        [('台味', *r) for r in ((w_yaoshou, '夭壽'), (w_awkward, '尷尬'), (w_fragrant, '真香'), (w_tired, '心好累'), (w_cheer, '加油'), (w_wait, '先不要'), (w_look, '讓我看看'), (w_fine, '可以喔'), (w_hot, '有夠讚'), (w_really, '是在哈囉'))]

if __name__ == '__main__':
    main(ITEMS, OUT.parent/'stickers_more')
