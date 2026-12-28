#!/usr/bin/env python3
"""綜藝風貼紙和花字：胖字、亮漸層、好幾層彩色描邊、上半截反光，不用漫畫的黑線和網點。全部用公式畫，不描圖、不用任何節目的字卡或角色。
用法：python3 tools/draw_variety.py [編號…]，圖放 out/stickers_variety/。"""
import html
import math
import random

from draw_stickers import OUT, P, S, advance, brush, cloud, main, smooth, star, twinkle, uid

WHITE = '#ffffff'
# 一套顏色＝字上面、字下面、內圈深色、白圈、外圈
GOLD = ('#fff56b', '#ff9a00', '#7a2100', WHITE, '#ff4d00')
FIRE = ('#ffe14a', '#ff2a00', '#5c0010', WHITE, '#ff1744')
ROSE = ('#ffe3f1', '#ff4fa0', '#8a0b55', WHITE, '#ff7dc0')
AQUA = ('#e6fbff', '#1fb6ff', '#063a86', WHITE, '#2f7bff')
LIME = ('#f4ffb0', '#3ecb2f', '#0b4f24', WHITE, '#16b364')
GRAPE = ('#f1e2ff', '#9a4dff', '#36107a', WHITE, '#7a3ff0')
SNOW = ('#ffffff', '#dfe9ff', '#18235c', '#ffd400', '#18235c')
GREY = ('#f2f5fa', '#9aa8bd', '#2b3550', WHITE, '#5b6885')
RAINBOW = [('#ff9aa8', '#ff2447'), ('#ffd08a', '#ff7a00'), ('#fff27a', '#f5b400'), ('#b8f58a', '#23b34a'), ('#9be4ff', '#1787ff'), ('#dcb8ff', '#8a3ff0')]


def fade(top, bottom, across=False):
    i = uid()
    return i, f'<linearGradient id="{i}" x1="0" y1="0" x2="{int(across)}" y2="{int(not across)}"><stop offset=".12" stop-color="{top}"/><stop offset=".85" stop-color="{bottom}"/></linearGradient>'


def show(text, size, look=GOLD, font='noto', cx=S/2, cy=S/2, bold=.012, arch=0., tilt=0., jump=0., grow=0., squeeze=.98, skew=0, seed=2, rim=(.075, .15, .20), fall=.07, each=None, gloss=True):
    """綜藝花字：外圈 → 白圈 → 深色圈 → 漸層 → 反光。each＝每個字自己的漸層。"""
    R = random.Random(seed); wide = advance(font, text, size); n = len(text); top, bottom, dark, ring, outer = look
    scale = [1 + grow*(k/(n-1)-.5)*2 if n > 1 else 1 for k in range(n)]
    total = sum(w*s*squeeze for w, s in zip(wide, scale)); x = cx-total/2; one, defs = [], ''
    paints = each or [(top, bottom)]; ids = []
    for a, b in paints:
        i, d = fade(a, b); ids.append(i); defs += d
    for k, c in enumerate(text):
        w = wide[k]*scale[k]*squeeze; q = ((x+w/2)-cx)/(total/2) if total else 0
        y = cy + arch*q*q*size + R.uniform(-1, 1)*jump*size; a = tilt*q + R.uniform(-1, 1)*jump*34
        one.append((f'<text transform="translate({x+w/2:.1f},{y:.1f}) rotate({a:.1f}) skewX({skew}) scale({scale[k]:.3f})" text-anchor="middle" y="{size*.36:.1f}" font-family="{font}" font-weight="900" font-size="{size}"', html.escape(c), ids[k % len(ids)]))
        x += w
    def lay(paint, w): return ''.join(f'{head} fill="{paint}" stroke="{paint}" stroke-width="{w:.1f}">{c}</text>' for head, c, _ in one)
    b, (r1, r2, r3) = size*bold, (size*2*r for r in rim); m = uid(); g = uid()
    out = f'<defs>{defs}</defs><g stroke-linejoin="round"><g transform="translate(0,{size*fall:.1f})">{lay(dark, b+r3)}</g>{lay(outer, b+r3)}{lay(ring, b+r2)}<g transform="translate(0,{size*fall*.6:.1f})">{lay(dark, b+r1)}</g>{lay(dark, b+r1)}'
    out += ''.join(f'{head} fill="url(#{i})" stroke="url(#{i})" stroke-width="{b:.1f}">{c}</text>' for head, c, i in one)
    if gloss:      # 上半截的反光：同一個字，只留上面，往下淡掉
        out += (f'<linearGradient id="{g}" x1="0" y1="0" x2="0" y2="1"><stop offset=".2" stop-color="#fff" stop-opacity=".85"/><stop offset=".5" stop-color="#fff" stop-opacity=".12"/><stop offset=".52" stop-color="#fff" stop-opacity="0"/></linearGradient>'
                f'<mask id="{m}"><g fill="#fff">' + ''.join(f'{head}>{c}</text>' for head, c, _ in one) + '</g></mask>'
                f'<g mask="url(#{m})">' + ''.join(f'{head} fill="url(#{g})">{c}</text>' for head, c, _ in one) + '</g>')
    return out + '</g>'


def pop(d, look, ink=20, rim=26, shine=''):
    """圖形版：外圈 → 白圈 → 深色線 → 漸層。"""
    top, bottom, dark, ring, outer = look; i, g = fade(top, bottom)
    return (f'<defs>{g}</defs><g stroke-linejoin="round"><path d="{d}" transform="translate(0,14)" fill="{dark}" stroke="{dark}" stroke-width="{ink+rim*1.7:.0f}"/><path d="{d}" fill="{outer}" stroke="{outer}" stroke-width="{ink+rim*1.7:.0f}"/>'
            f'<path d="{d}" fill="{ring}" stroke="{ring}" stroke-width="{ink+rim:.0f}"/><path d="{d}" fill="url(#{i})" stroke="{dark}" stroke-width="{ink}"/>{shine}</g>')


def strokes(ds, colour, dark, rim=26):
    return ''.join(f'<path d="{d}" fill="{WHITE}" stroke="{WHITE}" stroke-width="{rim*2}" stroke-linejoin="round"/>' for d in ds) + ''.join(f'<path d="{d}" fill="{colour}" stroke="{dark}" stroke-width="12" stroke-linejoin="round"/>' for d in ds)


def ball(cx, cy, r, ry=None):
    ry = ry or r
    return f'M{cx-r},{cy}A{r},{ry} 0 1 1 {cx+r},{cy}A{r},{ry} 0 1 1 {cx-r},{cy}Z'


def rays(cx, cy, r0, r1, n, a0=0, a1=360, w=30, seed=3):
    R = random.Random(seed); out = []
    for k in range(n):
        a = math.radians(a0+(a1-a0)*(k+.5)/n); q = R.uniform(.8, 1.15)
        out.append(brush([(cx+math.cos(a)*r0, cy+math.sin(a)*r0), (cx+math.cos(a)*(r0+(r1-r0)*q), cy+math.sin(a)*(r0+(r1-r0)*q))], w, start=.5, end=.35, peak=.6))
    return out


def tear(cx, cy, r, lean=0):
    d = f'M{cx},{cy-r*1.7}C{cx+r*.3},{cy-r} {cx+r},{cy-r*.5} {cx+r},{cy+r*.1}A{r},{r} 0 0 1 {cx-r},{cy+r*.1}C{cx-r},{cy-r*.5} {cx-r*.3},{cy-r} {cx},{cy-r*1.7}Z'
    return f'<g transform="rotate({lean},{cx},{cy})">' + pop(d, AQUA, 14, 18, f'<ellipse cx="{cx-r*.35}" cy="{cy+r*.1}" rx="{r*.18}" ry="{r*.34}" fill="#fff"/>') + '</g>'


# ---------- 花字 ----------
def watch(): return strokes(rays(600, 600, 470, 590, 7, 200, 340, 36), '#ffe14a', '#7a2100') + show('注意看！', 300, GOLD, arch=.12, tilt=9, jump=.02)
def point():
    d = P([(40, 400), (1160, 330), (1130, 830), (80, 890)]); return pop(d, FIRE, 16, 28) + show('劃重點', 270, SNOW, cy=606, tilt=-3, skew=-6)
def seriously(): return show('真的嗎？？', 250, AQUA, grow=.22, tilt=-8, jump=.03)
def haha():
    out = ''
    for k, (x, y, s, a) in enumerate(((210, 760, 260, -16), (430, 520, 330, 8), (700, 690, 390, -6), (960, 440, 300, 14), (1020, 850, 230, -10))):
        top, bottom = RAINBOW[k]; out += f'<g transform="rotate({a},{x},{y})">' + show('哈', s, (top, bottom, '#3a1050', WHITE, bottom), cx=x, cy=y) + '</g>'
    return out
def what(): return show('蛤～', 480, GRAPE, tilt=-7, jump=.04, seed=5) + question(1010, 250, 230, 16)
def question(x, y, s, a, look=GOLD): return f'<g transform="rotate({a},{x},{y})">' + show('？', s, look, cx=x, cy=y) + '</g>'
def guilty(): return show('（心虛）', 270, GREY, 'round', bold=.07) + tear(1020, 330, 62, 24)
def whisper(): return show('（小聲說）', 220, ROSE, 'round', bold=.07) + strokes([brush([(150+k*34, 380-k*36), (110+k*20, 330-k*44)], 24, start=.8, end=.4) for k in range(3)], '#ff7dc0', '#8a0b55', 16)
def right():
    ring = ''.join(f'<circle cx="600" cy="600" r="430" fill="none" stroke="{c}" stroke-width="{w}"/>' for c, w in (('#8a0014', 196), (WHITE, 168), ('#8a0014', 124), ('#ff2447', 98)))
    return ring + show('答對了', 330, GOLD, tilt=-5)
def wrong():
    bars = [P([(x1-52, y1+s*52), (x1+52, y1-s*52), (x2+52, y2-s*52), (x2-52, y2+s*52)]) for x1, y1, x2, y2, s in ((230, 230, 970, 970, 1), (230, 970, 970, 230, -1))]
    return ''.join(f'<path d="{d}" fill="{c}" stroke="{c}" stroke-width="{w}" stroke-linejoin="round"/>' for c, w in (('#063a86', 100), (WHITE, 76), ('#063a86', 36), ('#2f7bff', 8)) for d in bars) + show('答錯了', 330, SNOW, tilt=5)
def ng(): return show('NG', 640, FIRE, 'dela', bold=.03, tilt=-8, jump=.03, squeeze=.96, rim=(.06, .115, .155))
def ko(): return strokes(rays(600, 600, 430, 600, 18, w=52), '#ffe14a', '#7a2100') + show('K.O.', 430, FIRE, 'dela', bold=.03, skew=-10, squeeze=.95, rim=(.065, .125, .165))
def win(): return ''.join(pop(P(star(x, y, r, r*.48, 5, -math.pi/2+a)), GOLD, 14, 18) for x, y, r, a in ((210, 300, 110, -.3), (600, 210, 150, 0), (990, 300, 110, .3))) + show('WIN!', 420, GOLD, 'dela', cy=660, bold=.03, arch=.1, tilt=9, squeeze=.92, rim=(.065, .125, .165))
def lose(): return show('LOSE…', 290, GREY, 'dela', cy=560, bold=.03, arch=-.02, tilt=6, squeeze=.9, jump=.04, rim=(.065, .125, .165)) + tear(330, 880, 70, 6) + tear(860, 900, 56, -6)
def plus(): return show('+1', 640, LIME, 'dela', bold=.03, tilt=6, squeeze=.92, rim=(.06, .115, .155))
def minus(): return show('−100', 360, GRAPE, 'dela', bold=.03, tilt=-6, squeeze=1.04, rim=(.065, .125, .165))
def tada(): return ''.join(confetti(k) for k in range(26)) + show('登登！', 380, ROSE, each=RAINBOW[:3], arch=.1, tilt=10, jump=.02)
def confetti(k):
    R = random.Random(k+40); a = R.uniform(0, 2*math.pi); r = R.uniform(500, 590); c = RAINBOW[k % 6][1]; x, y = 600+math.cos(a)*r, 600+math.sin(a)*r*.75
    return f'<rect x="{x-26:.0f}" y="{y-14:.0f}" width="52" height="28" rx="7" fill="{c}" stroke="#fff" stroke-width="10" paint-order="stroke" transform="rotate({R.uniform(0, 180):.0f},{x:.0f},{y:.0f})"/>'
def doomed(): return show('完蛋了', 370, GRAPE, tilt=-6, jump=.06, seed=8) + ''.join(tear(x, y, r, a) for x, y, r, a in ((150, 330, 54, -16), (1060, 340, 64, 18)))
def crazy(): return pop(smooth([(90, 780), (60, 540), (190, 610), (230, 330), (380, 470), (520, 150), (650, 400), (800, 210), (880, 470), (1040, 340), (1060, 600), (1150, 560), (1110, 800), (850, 930), (350, 930)]), FIRE, 18, 28) + show('太狂了', 340, GOLD, cy=680, tilt=-5, jump=.02)
def nooo(): return show('不要啊啊啊', 230, AQUA, grow=-.28, jump=.07, tilt=8, seed=11)
def cute(): return ''.join(f'<g transform="rotate({a},{x},{y})">' + pop(heart(x, y, r), ROSE, 14, 18) + '</g>' for x, y, r, a in ((190, 330, 90, -18), (1020, 310, 110, 16), (1000, 900, 70, 24), (200, 890, 64, -12))) + show('好可愛', 360, ROSE, 'round', bold=.08, arch=.08, tilt=8, jump=.02)
def coming(): return strokes([brush([(1150, y), (560, y+16), (70, y+34)], w, start=.8, end=0, peak=.1) for y, w in ((300, 44), (400, 26), (850, 50), (945, 28))], '#ffe14a', '#7a2100', 16) + show('來了來了', 290, FIRE, skew=-14, grow=.16, tilt=-4)
def got_it(): return bulb(600, 330, 1.0) + show('懂了！', 370, GOLD, cy=800, tilt=6, jump=.02)
def again(): return show('再來一次', 290, LIME, cy=430, arch=.16, tilt=13) + loop_arrow()
def loop_arrow():
    arc = 'M390,820A230,190 0 0 0 810,820'; tip = P([(735, 800), (905, 850), (850, 680)])
    return ''.join(f'<path d="{arc}" fill="none" stroke="{c}" stroke-width="{w}" stroke-linecap="round"/><path d="{tip}" fill="{c}" stroke="{c}" stroke-width="{w-60}" stroke-linejoin="round"/>' for c, w in (('#0b4f24', 142), (WHITE, 118), ('#0b4f24', 84), ('#3ecb2f', 62)))
def hello_me():
    d = P([(180, 300), (1020, 300), (1020, 720), (690, 720), (600, 900), (510, 720), (180, 720)]); return pop(d, AQUA, 18, 28) + show('本人', 340, SNOW, cy=510)


def heart(cx, cy, r):
    return (f'M{cx},{cy+r*.95}C{cx-r*1.5},{cy+r*.1} {cx-r*1.15},{cy-r} {cx-r*.52},{cy-r*.86}C{cx-r*.2},{cy-r*.8} {cx-r*.05},{cy-r*.6} {cx},{cy-r*.4}'
            f'C{cx+r*.05},{cy-r*.6} {cx+r*.2},{cy-r*.8} {cx+r*.52},{cy-r*.86}C{cx+r*1.15},{cy-r} {cx+r*1.5},{cy+r*.1} {cx},{cy+r*.95}Z')


def bulb(cx, cy, k):
    glass = f'M{cx-150*k},{cy-20*k}A{150*k},{150*k} 0 1 1 {cx+150*k},{cy-20*k}C{cx+150*k},{cy+70*k} {cx+80*k},{cy+90*k} {cx+75*k},{cy+170*k}H{cx-75*k}C{cx-80*k},{cy+90*k} {cx-150*k},{cy+70*k} {cx-150*k},{cy-20*k}Z'
    cap = P([(cx-75*k, cy+180*k), (cx+75*k, cy+180*k), (cx+50*k, cy+262*k), (cx-50*k, cy+262*k)])
    return strokes(rays(cx, cy-20*k, 235*k, 330*k, 9, 165, 375, 36), '#ffe14a', '#7a2100', 18) + pop(cap, GREY, 14, 22) + pop(glass, GOLD, 16, 24, f'<path d="{brush([(cx-100*k, cy), (cx-86*k, cy-70*k), (cx-30*k, cy-118*k)], 30*k, start=.4, end=.2)}" fill="#fff"/>')


# ---------- 表情、道具 ----------
SKIN = ('#fff27a', '#ffb300', '#6b2a00', WHITE, '#ff8a00')


def face(parts, look=SKIN):
    return pop(ball(600, 600, 430), look, 24, 34, '<ellipse cx="430" cy="330" rx="120" ry="56" transform="rotate(-32,430,330)" fill="#fff" opacity=".75"/>' + parts)


def line(d, w=42, c='#5a2200'): return f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/>'
def mouth(y, w, h): return f'<path d="M{600-w},{y}Q600,{y-26} {600+w},{y}C{600+w},{y+h} {600+w*.5},{y+h*1.25} 600,{y+h*1.25}C{600-w*.5},{y+h*1.25} {600-w},{y+h} {600-w},{y}Z" fill="#7a1020"/><path d="M{600-w*.62},{y+h*.92}Q600,{y+h*.45} {600+w*.62},{y+h*.92}Q{600+w*.3},{y+h*1.24} 600,{y+h*1.25}Q{600-w*.3},{y+h*1.24} {600-w*.62},{y+h*.92}Z" fill="#ff6f8d"/>'
def f_laugh(): return face(line('M330,560Q420,440 510,560M690,560Q780,440 870,560') + mouth(690, 220, 170)) + tear(170, 700, 92, 40) + tear(1030, 700, 92, -40)
def f_blank(): return face(line('M340,540H500M700,540H860', 46) + line('M480,790H720', 46)) + tear(1000, 330, 80, 22)
def f_love(): return face(''.join(f'<path d="{heart(x, 540, 130)}" fill="#ff2447" stroke="#8a0014" stroke-width="16"/>' for x in (420, 780)) + mouth(730, 170, 130))
def f_angry(): return face(line('M320,440L520,540M880,440L680,540', 50) + ''.join(f'<circle cx="{x}" cy="610" r="44" fill="#5a0010"/>' for x in (440, 760)) + line('M470,850Q600,740 730,850', 46, '#5a0010'), ('#ffb09a', '#ff2a1a', '#5a0010', WHITE, '#ff1744')) + ''.join(pop(cloud(x, 230, 100, 70, 7, .3), ('#ffffff', '#dfe6f2', '#5b6885', WHITE, '#9aa8bd'), 12, 16) for x in (170, 1030))
def f_shock(): return face(''.join(f'<circle cx="{x}" cy="510" r="112" fill="#fff" stroke="#063a86" stroke-width="16"/><circle cx="{x}" cy="510" r="26" fill="#063a86"/>' for x in (420, 780)) + '<ellipse cx="600" cy="830" rx="92" ry="130" fill="#10204f"/>' + line('M250,330V430M320,290V410M880,290V410M950,330V430', 20, '#2f7bff'), ('#ffffff', '#9fd4ff', '#063a86', WHITE, '#2f7bff'))
def f_smug(): return face(line('M320,470L500,500M880,440Q780,380 690,460', 38) + line('M340,570Q420,520 500,570M700,570Q780,520 860,570', 42) + line('M440,760Q640,880 800,700', 46)) + pop(twinkle(1010, 260, 130, .2), GOLD, 12, 16)


def crow():
    body = smooth([(330, 560), (470, 440), (700, 430), (860, 500), (960, 640), (860, 660), (720, 730), (500, 730), (350, 660)]); wing = smooth([(520, 540), (560, 300), (740, 170), (760, 330), (860, 300), (800, 430), (850, 480), (740, 580)])
    look = ('#5b6192', '#20264f', '#0c1030', WHITE, '#6a72a8'); trail = ''.join(f'<circle cx="{1040+k*66}" cy="{690+k*8}" r="22" fill="#20264f" stroke="#fff" stroke-width="16" paint-order="stroke"/>' for k in range(3))
    return pop(P([(350, 540), (170, 600), (350, 640)]), GOLD, 16, 24) + pop(body, look, 18, 28, '<circle cx="450" cy="570" r="44" fill="#fff"/><circle cx="440" cy="574" r="18" fill="#0c1030"/>') + pop(wing, look, 18, 0) + trail
def wind():
    ds = [brush([(80, 480), (520, 470), (900, 420), (960, 270), (820, 220), (770, 330)], 46, start=.1, end=.3, peak=.6), brush([(160, 620), (620, 610), (1130, 590)], 38, start=.1, end=.1), brush([(90, 760), (480, 760), (780, 800), (830, 930), (710, 980), (650, 890)], 46, start=.1, end=.3, peak=.6)]
    leaf = ''.join(f'<g transform="rotate({a},{x},{y})">' + pop(smooth([(x-s, y), (x-s*.2, y-s*.55), (x+s, y), (x-s*.2, y+s*.55)]), GOLD, 12, 16, f'<path d="M{x-s*.7},{y}H{x+s*.6}" stroke="#7a2100" stroke-width="10"/>') + '</g>' for x, y, s, a in ((330, 330, 95, -30), (1010, 760, 105, 24), (430, 950, 78, 60)))
    return strokes(ds, '#9be4ff', '#063a86', 18) + leaf
def questions(): return question(280, 640, 420, -16, AQUA) + question(660, 430, 560, 6, GOLD) + question(990, 760, 360, 18, ROSE)
def spotlight():
    i = uid(); return (f'<defs><linearGradient id="{i}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff9c4" stop-opacity=".95"/><stop offset="1" stop-color="#fff176" stop-opacity=".18"/></linearGradient></defs><path d="M540,190L130,1040A470,90 0 0 0 1070,1040L660,190Z" fill="url(#{i})"/>'
                       f'<ellipse cx="600" cy="1040" rx="470" ry="90" fill="#fff59d" opacity=".55"/>') + pop(P([(480, 60), (720, 60), (770, 240), (430, 240)]), GREY, 16, 24)
def sunburst():
    out = ''
    for k in range(24):
        a, b = math.radians(k*15), math.radians(k*15+7.5); i = k % 2; c = ('#ffe14a', '#ff9a00')[i]
        out += f'<path d="{P([(600+math.cos(a)*190, 600+math.sin(a)*190), (600+math.cos(a)*(620 if i else 540), 600+math.sin(a)*(620 if i else 540)), (600+math.cos(b)*(620 if i else 540), 600+math.sin(b)*(620 if i else 540)), (600+math.cos(b)*190, 600+math.sin(b)*190)])}" fill="{c}" stroke="#fff" stroke-width="10" stroke-linejoin="round"/>'
    return out
def magnifier():
    ring = ''.join(f'<path d="M740,740L1020,1020" stroke="{c}" stroke-width="{w}" stroke-linecap="round"/><circle cx="480" cy="480" r="330" fill="none" stroke="{c}" stroke-width="{w-40}"/>' for c, w in (('#063a86', 218), (WHITE, 186), ('#063a86', 142), ('#2f7bff', 112)))
    return ring + f'<circle cx="480" cy="480" r="295" fill="#e6fbff" opacity=".28"/><path d="{brush([(270, 480), (300, 350), (420, 260)], 50, start=.4, end=.2)}" fill="#fff"/>'
def count(n, look): return pop(ball(600, 600, 450), look, 26, 40, '<circle cx="600" cy="600" r="360" fill="none" stroke="#fff" stroke-width="16" stroke-dasharray="46 32"/>') + show(n, 640, SNOW, 'dela', bold=.03, rim=(.05, .095, .125))
def c3(): return count('3', AQUA)
def c2(): return count('2', GOLD)
def c1(): return count('1', FIRE)


# ---------- 空白框：字自己打 ----------
def ribbon():
    tails = [P([(60, 520), (300, 520), (300, 860), (60, 860), (150, 690)]), P([(1140, 520), (900, 520), (900, 860), (1140, 860), (1050, 690)])]
    return ''.join(pop(d, ('#ff6b8d', '#c4124a', '#6b0026', WHITE, '#ff7dc0'), 16, 26) for d in tails) + pop(P([(180, 420), (1020, 420), (1020, 770), (180, 770)]), ('#ff8fb0', '#ff2f6d', '#6b0026', WHITE, '#ff7dc0'), 18, 28, '<path d="M196,440H1004V500H196Z" fill="#fff" opacity=".35"/>')
def title_bar():
    d = 'M200,430H1000A170,170 0 0 1 1000,770H200A170,170 0 0 1 200,430Z'
    return pop(d, GOLD, 20, 36, '<path d="M210,462H990A60,40 0 0 1 990,540H210A60,40 0 0 1 210,462Z" fill="#fff" opacity=".5"/>') + ''.join(pop(P(star(x, y, r, r*.48, 5, -math.pi/2+a)), ROSE, 12, 16) for x, y, r, a in ((120, 420, 90, -.3), (1090, 780, 80, .3)))
def reaction():
    """圓框：中間是空的，把反應畫面放在它下面。"""
    out = ''.join(f'<circle cx="600" cy="600" r="455" fill="none" stroke="{c}" stroke-width="{w}"/>' for c, w in (('#8a0b55', 190), (WHITE, 164), ('#ff4fa0', 116)))
    return out + ''.join(f'<circle cx="{600+455*math.cos(k*math.pi/10):.0f}" cy="{600+455*math.sin(k*math.pi/10):.0f}" r="24" fill="{"#fff56b" if k % 2 else "#fff"}"/>' for k in range(20))
def score():
    d = P([(90, 330), (1110, 330), (1110, 880), (90, 880)]); return pop(d, ('#4a55c8', '#1c2470', '#0c1030', WHITE, '#ffd400'), 20, 34, '<path d="M150,390H570V820H150ZM630,390H1050V820H630Z" fill="#0c1030" stroke="#ffd400" stroke-width="14" stroke-linejoin="round"/>') + ''.join(pop(ball(x, 250, 52), GOLD, 12, 14) for x in (300, 600, 900))


ITEMS = [('綜藝花字', *r) for r in ((watch, '注意看'), (point, '劃重點'), (seriously, '真的嗎'), (haha, '哈哈哈'), (what, '蛤'), (guilty, '心虛'), (whisper, '小聲說'), (right, '答對了'), (wrong, '答錯了'), (ng, 'NG'), (ko, 'KO'), (win, 'WIN'), (lose, 'LOSE'),
                                  (plus, '加一'), (minus, '扣一百'), (tada, '登登'), (doomed, '完蛋了'), (crazy, '太狂了'), (nooo, '不要啊'), (cute, '好可愛'), (coming, '來了來了'), (got_it, '懂了'), (again, '再來一次'), (hello_me, '本人'))] + \
        [('綜藝貼紙', *r) for r in ((f_laugh, '笑到流淚'), (f_blank, '無言臉'), (f_love, '愛心眼'), (f_angry, '氣到冒煙'), (f_shock, '嚇到臉白'), (f_smug, '得意臉'), (crow, '烏鴉飛過'), (wind, '冷風吹過'), (questions, '滿頭問號'), (spotlight, '聚光燈'), (sunburst, '放射光'), (magnifier, '放大鏡'),
                                  (c3, '倒數3'), (c2, '倒數2'), (c1, '倒數1'), (ribbon, '空白緞帶'), (title_bar, '空白標題條'), (reaction, '反應圓框'), (score, '空白計分板'))]

if __name__ == '__main__':
    main(ITEMS, OUT.parent/'stickers_variety')
