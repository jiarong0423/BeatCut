#!/usr/bin/env python3
"""漫畫貼紙和大字：全部用公式畫成向量圖（不描圖、不用別人的角色），再用 Chrome 轉成透明 PNG。改顏色、改字、改尺寸都改這裡重畫。
用法：python3 tools/draw_stickers.py [編號…]，圖放 out/stickers/，每一種風格一張總覽。電腦要有 Google Chrome（或把 CHROME 設成 Chromium 的路徑）。"""
import html, math, os, random, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageFont

HERE = Path(__file__).resolve().parent
FONTS = HERE.parent / 'app/fonts'
OUT = HERE.parent / 'out/stickers'
CHROME = os.environ.get('CHROME') or next((str(p) for p in (Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'), Path(os.environ.get('PROGRAMFILES', ''))/'Google/Chrome/Application/chrome.exe') if p.is_file()),
    shutil.which('google-chrome') or shutil.which('chromium') or 'google-chrome')
S = 1200
INK, PAPER, RED, YEL, BLUE, PINK, GRN, ORG, PUR = '#14101c', '#fffdf6', '#ef2b3d', '#ffd21f', '#1e9bf0', '#ff6fae', '#17b26a', '#ff8a1c', '#7a3ff0'

# ---------- 小工具 ----------
def P(points, close=True):
    return 'M' + 'L'.join(f'{x:.1f},{y:.1f}' for x, y in points) + ('Z' if close else '')

def smooth(points, close=True):
    """通過每個點的圓滑曲線（Catmull-Rom → 貝茲）。"""
    n = len(points); out = f'M{points[0][0]:.1f},{points[0][1]:.1f}'
    for i in range(n if close else n - 1):
        g = (lambda k: points[k % n]) if close else (lambda k: points[min(max(k, 0), n - 1)])
        a, b, c, d = g(i - 1), g(i), g(i + 1), g(i + 2)
        out += f'C{b[0]+(c[0]-a[0])/6:.1f},{b[1]+(c[1]-a[1])/6:.1f} {c[0]-(d[0]-b[0])/6:.1f},{c[1]-(d[1]-b[1])/6:.1f} {c[0]:.1f},{c[1]:.1f}'
    return out + ('Z' if close else '')

def brush(points, wide, start=.12, end=.0, peak=.45, steps=40):
    """沾水筆的線：中間粗、兩頭細。points＝控制點，wide＝最粗幾點。"""
    n = len(points) - 1; mid = []
    for k in range(steps + 1):
        t = k / steps * n; i = min(int(t), n - 1); u = t - i
        a, b, c, d = points[max(i-1, 0)], points[i], points[i+1], points[min(i+2, n)]
        mid.append(tuple(.5*((2*b[m])+(-a[m]+c[m])*u+(2*a[m]-5*b[m]+4*c[m]-d[m])*u*u+(-a[m]+3*b[m]-3*c[m]+d[m])*u**3) for m in (0, 1)))
    left, right = [], []
    for k, (x, y) in enumerate(mid):
        q = k / steps; x2, y2 = mid[min(k+1, steps)]; x1, y1 = mid[max(k-1, 0)]
        L = math.hypot(x2-x1, y2-y1) or 1; nx, ny = -(y2-y1)/L, (x2-x1)/L
        w = wide/2 * (start + (1-start)*math.sin(min(q/peak, 1)*math.pi/2) if q < peak else end + (1-end)*math.cos((q-peak)/(1-peak)*math.pi/2))
        left.append((x+nx*w, y+ny*w)); right.append((x-nx*w, y-ny*w))
    return P(left + right[::-1])

def star(cx, cy, r1, r2, n, turn=0., jag=0., seed=1, sx=1., sy=1.):
    R = random.Random(seed); out = []
    for k in range(n*2):
        r = (r1 if k % 2 == 0 else r2) * (1 + R.uniform(-jag, jag)); a = turn + k*math.pi/n
        out.append((cx+math.cos(a)*r*sx, cy+math.sin(a)*r*sy))
    return out

def cloud(cx, cy, rx, ry, n, puff=.2, turn=0.):
    """一圈圓弧的雲。"""
    pts = [(cx+math.cos(turn+k*2*math.pi/n)*rx, cy+math.sin(turn+k*2*math.pi/n)*ry) for k in range(n)]
    d = f'M{pts[0][0]:.1f},{pts[0][1]:.1f}'
    for k in range(n):
        x1, y1 = pts[k]; x2, y2 = pts[(k+1) % n]; r = math.hypot(x2-x1, y2-y1)*(.5+puff*.4)
        d += f'A{r:.1f},{r:.1f} 0 0 1 {x2:.1f},{y2:.1f}'
    return d + 'Z'

_id = [0]
def uid():
    _id[0] += 1; return f'u{_id[0]}'

def dots(clip, colour, gap=26, big=.62, small=.0, angle=20, way='down', box=(0, 0, S, S)):
    """網點：由大到小漸層，只畫在 clip（路徑或 <text>）裡。way＝往哪邊變大。"""
    i = uid(); x0, y0, x1, y1 = box; ca, sa = math.cos(math.radians(angle)), math.sin(math.radians(angle)); out = []
    span = int(1.6*max(x1-x0, y1-y0)/gap)
    for a in range(-span, span):
        for b in range(-span, span):
            u, v = (a + (b % 2)*.5)*gap, b*gap*.866
            x, y = (x0+x1)/2 + u*ca - v*sa, (y0+y1)/2 + u*sa + v*ca
            if not (x0 <= x <= x1 and y0 <= y <= y1): continue
            t = {'down': (y-y0)/(y1-y0), 'up': 1-(y-y0)/(y1-y0), 'right': (x-x0)/(x1-x0), 'left': 1-(x-x0)/(x1-x0),
                 'out': min(1, math.hypot(x-(x0+x1)/2, y-(y0+y1)/2)/((x1-x0)/2)), 'flat': 1}[way]
            r = gap*(small+(big-small)*t)
            if r > 1.2: out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}"/>')
    shape = clip if clip.startswith('<') else f'<path d="{clip}"/>'
    return f'<clipPath id="{i}">{shape}</clipPath><g clip-path="url(#{i})" fill="{colour}">{"".join(out)}</g>'

def shape(d, fill, ink=22, edge=46, extra=''):
    """白邊 → 黑線 → 填色 → extra（網點、亮點）→ 再描一次黑線，網點才不會壓到線。"""
    return (f'<path d="{d}" fill="{PAPER}" stroke="{PAPER}" stroke-width="{ink+edge}" stroke-linejoin="round"/>'
            f'<path d="{d}" fill="{fill}"/>{extra}<path d="{d}" fill="none" stroke="{INK}" stroke-width="{ink}" stroke-linejoin="round"/>')

def edge(ds, wide=30):
    return ''.join(f'<path d="{d}" fill="{PAPER}" stroke="{PAPER}" stroke-width="{wide}" stroke-linejoin="round"/>' for d in ds)

def inks(ds, colour=INK, wide=30):
    """一組筆觸：先鋪白邊再畫。"""
    return edge(ds, wide) + ''.join(f'<path d="{d}" fill="{colour}"/>' for d in ds)

FACE = {'dela': 'DelaGothicOne-Regular.ttf', 'wdxl': 'WDXLLubrifontTC-Regular.ttf', 'round': 'Huninn-Regular.ttf', 'marker': 'LXGWMarkerGothic-Regular.ttf', 'noto': 'NotoSansTC.ttf'}
def advance(font, text, size):
    f = ImageFont.truetype(str(FONTS/FACE[font]), 200)
    if font == 'noto': f.set_variation_by_axes([900])
    return [f.getlength(c)*size/200 for c in text]

def letters(text, size, font='dela', cx=S/2, cy=S/2, fill=RED, tone=None, ink=30, edgew=44, drop=(16, 20), arch=0., tilt=0., grow=0., jump=0., squeeze=1.0, skew=0, bold=0, way='down', hi=True, seed=2, mark=PAPER):
    """漫畫擬聲字：每個字各自歪、放大、跳高，厚黑邊、立體影子、字裡有網點。"""
    R = random.Random(seed); wide = advance(font, text, size); n = len(text)
    scale = [1 + grow*(k/(n-1)-.5)*2 if n > 1 else 1 for k in range(n)]
    total = sum(w*s*squeeze for w, s in zip(wide, scale)); x = cx-total/2; one = []
    for k, c in enumerate(text):
        w = wide[k]*scale[k]*squeeze; q = ((x+w/2)-cx)/(total/2) if total else 0
        y = cy + arch*q*q*size + (R.uniform(-1, 1)*jump*size) ; a = tilt*q + R.uniform(-1, 1)*jump*30
        one.append(f'<text transform="translate({x+w/2:.1f},{y:.1f}) rotate({a:.1f}) skewX({skew}) scale({scale[k]:.3f})" text-anchor="middle" y="{size*.36:.1f}" font-family="{font}" font-weight="900" font-size="{size}">{html.escape(c)}</text>')
        x += w
    t = ''.join(one); dx, dy = drop
    side = ''.join(f'<g transform="translate({dx*k/8:.1f},{dy*k/8:.1f})" stroke="{INK}" stroke-width="{ink*2}" fill="{INK}">{t}</g>' for k in range(9))
    out = f'<g stroke-linejoin="round"><g transform="translate({dx},{dy})" stroke="{PAPER}" stroke-width="{(ink+edgew)*2}" fill="{PAPER}">{t}</g><g stroke="{PAPER}" stroke-width="{(ink+edgew)*2}" fill="{PAPER}">{t}</g>{side}'
    out += f'<g fill="{fill}" stroke="{fill}" stroke-width="{bold}">{t}</g>'
    box = (cx-total*.62, cy-size*.75, cx+total*.62, cy+size*.75)
    if tone: out += dots(t, tone, gap=max(14, size/15), big=.6, way=way, box=box)
    if hi:       # 字的左上緣一道亮邊：同一個字往右下錯開，留下來的細邊
        i = uid(); out += f'<mask id="{i}"><g fill="#fff">{t}</g><g fill="#000" transform="translate({size*.022:.1f},{size*.03:.1f})">{t}</g></mask><rect width="{S}" height="{S}" fill="{mark}" mask="url(#{i})"/>'
    return out + '</g>'

def speed(cx, cy, r0, r1, n, seed, wide=20, a0=0, a1=360, sy=1.):
    """集中線：外粗內細的長三角。"""
    R = random.Random(seed); out = []
    for k in range(n):
        a = math.radians(a0+(a1-a0)*(k+R.uniform(-.35, .35))/n); w = wide*R.uniform(.35, 1.25); r = r0*R.uniform(.94, 1.3)
        nx, ny = -math.sin(a), math.cos(a)
        out.append(P([(cx+math.cos(a)*r, cy+math.sin(a)*r*sy), (cx+math.cos(a)*r1+nx*w, cy+(math.sin(a)*r1+ny*w)*sy), (cx+math.cos(a)*r1-nx*w, cy+(math.sin(a)*r1-ny*w)*sy)]))
    return out

def twinkle(cx, cy, r, thin=.13, tall=1.25):
    q = r*thin
    return f'M{cx},{cy-r*tall}Q{cx+q},{cy-q} {cx+r},{cy}Q{cx+q},{cy+q} {cx},{cy+r*tall}Q{cx-q},{cy+q} {cx-r},{cy}Q{cx-q},{cy-q} {cx},{cy-r*tall}Z'

# ---------- 日漫 ----------
def anger():
    out = []
    for k in range(4):                     # 四道往外彎的青筋
        a = math.radians(45+90*k); rot = lambda x, y: (600+x*math.cos(a)-y*math.sin(a), 600+x*math.sin(a)+y*math.cos(a))
        out.append(brush([rot(430, -205), rot(215, -165), rot(120, 0), rot(215, 165), rot(430, 205)], 118, start=.28, end=.28, peak=.5))
    return ''.join(f'<path d="{d}" fill="{PAPER}" stroke="{PAPER}" stroke-width="96" stroke-linejoin="round"/>' for d in out) + ''.join(f'<path d="{d}" fill="{RED}" stroke="{INK}" stroke-width="30" stroke-linejoin="round"/>' for d in out)

def drop(cx, cy, r, lean=0):
    d = f'M{cx},{cy-r*1.9}C{cx+r*.25},{cy-r*1.05} {cx+r},{cy-r*.5} {cx+r},{cy+r*.15}A{r},{r} 0 0 1 {cx-r},{cy+r*.15}C{cx-r},{cy-r*.5} {cx-r*.25},{cy-r*1.05} {cx},{cy-r*1.9}Z'
    shine = brush([(cx-r*.62, cy+r*.2), (cx-r*.5, cy+r*.62), (cx-r*.1, cy+r*.86)], r*.2, start=.4, end=.2)
    return f'<g transform="rotate({lean},{cx},{cy})">' + shape(d, '#bfe9ff', ink=r*.13, edge=r*.26, extra=dots(d, BLUE, gap=r*.17, big=.62, way='right', box=(cx-r*.9, cy-r*2, cx+r*1.1, cy+r*1.3))+f'<path d="{shine}" fill="{PAPER}"/>') + '</g>'
def sweat():
    return drop(420, 690, 250, 14) + drop(830, 430, 150, 26) + drop(900, 880, 100, 34)

def shock():
    return inks(speed(600, 600, 330, 640, 64, 5, 26), INK, 12)

def gloom():
    R = random.Random(4); ds = []
    for k in range(25):
        x = 70+k*44.5+R.uniform(-9, 9); n = R.uniform(430, 980)*(1-.3*abs(k-12)/12); w = R.uniform(9, 19)
        ds.append(P([(x-w, 60), (x+w, 60), (x+w*.5, 60+n*.7), (x, 60+n), (x-w*.5, 60+n*.7)]))
    band = P([(50, 60), (1150, 60), (1150, 560), (50, 560)])
    return dots(band, '#4a4066', gap=24, big=.6, way='up', box=(50, 60, 1150, 560)) + inks(ds, INK, 10)

def sparkle():
    out = ''
    for x, y, r, c in ((470, 640, 400, PAPER), (900, 330, 215, YEL), (930, 900, 150, PAPER), (170, 250, 120, YEL)):
        d = twinkle(x, y, r); out += shape(d, c, ink=max(12, r*.055), edge=r*.09, extra=dots(d, '#ffb400' if c == YEL else '#ffc1dc', gap=max(13, r*.075), big=.6, way='down', box=(x-r, y-r*1.25, x+r, y+r*1.25)))
    return out

def blush():
    out = ''
    for cx in (320, 880):
        e = f'M{cx-235},600A235,150 0 1 1 {cx+235},600A235,150 0 1 1 {cx-235},600Z'
        out += dots(e, '#ff5d86', gap=26, big=.12, small=.5, way='out', box=(cx-240, 360, cx+240, 840))
        out += inks([brush([(cx-120+k*105, 505+abs(k-1)*12), (cx-175+k*105, 690-abs(k-1)*6)], 34, start=.3, end=.1, peak=.35) for k in range(3)], '#d3143f', 14)
    return out

def shout_box():
    d = P(star(600, 600, 560, 395, 19, turn=.08, jag=.11, seed=11, sy=.82))
    return shape(d, PAPER, ink=26, edge=40, extra=dots(d, '#c9c3d6', gap=24, big=.55, small=-.75, way='out', box=(40, 140, 1160, 1060)))

def think_box():
    d = cloud(600, 500, 460, 310, 13, .22, .2); out = shape(d, PAPER, ink=26, edge=40, extra=dots(d, '#c9c3d6', gap=24, big=.6, small=-.9, way='down', box=(60, 150, 1140, 900)))
    for x, y, r in ((330, 930, 74), (215, 1045, 46), (135, 1115, 26)):
        out += shape(f'M{x-r},{y}A{r},{r} 0 1 1 {x+r},{y}A{r},{r} 0 1 1 {x-r},{y}Z', PAPER, ink=max(12, r*.3), edge=30)
    return out

def dash():
    puff = [(250, 800, 190), (470, 880, 150), (120, 960, 110), (620, 960, 95), (330, 1010, 120)]
    out = inks([brush([(1160, y), (700+j, y+4), (330+j*2, y+2)], w, start=.9, end=0, peak=.05) for y, j, w in ((330, 40, 34), (450, -90, 48), (560, 60, 26), (665, 10, 42), (770, 120, 24))], INK, 16)
    for x, y, r in puff:
        d = cloud(x, y, r*.86, r*.72, 8, .25, .3); out += shape(d, PAPER, ink=20, edge=34, extra=dots(d, '#a59db8', gap=20, big=.6, small=-.5, way='down', box=(x-r*1.3, y-r*1.1, x+r*1.3, y+r*1.1)))
    return out

def soul():
    d = smooth([(610, 120), (850, 200), (935, 430), (890, 660), (730, 800), (560, 850), (470, 930), (380, 1080), (330, 1110), (330, 980), (300, 800), (270, 600), (275, 390), (375, 200)])
    face = f'<g stroke="{INK}" stroke-width="30" stroke-linecap="round" fill="none"><path d="M420,430l100,46l-100,46M790,430l-100,46l100,46"/></g><path d="M545,610q62,-52 124,0q8,92 -62,96q-70,-4 -62,-96Z" fill="{INK}"/><path d="M577,668q30,-26 62,0q-8,28 -32,30q-24,-2 -30,-30Z" fill="{RED}"/>'
    arms = shape(smooth([(270, 560), (150, 520), (95, 600), (160, 655), (285, 670)]), '#e9f6ff', 24, 40) + shape(smooth([(920, 540), (1050, 480), (1110, 560), (1050, 630), (905, 670)]), '#e9f6ff', 24, 40)
    return arms + shape(d, '#e9f6ff', 26, 42, dots(d, '#8fc7ee', gap=26, big=.6, small=-.45, way='right', box=(260, 100, 960, 1120)) + face)

# ---------- 美漫 ----------
def burst(text, back, front, fill, tone, seed, size, font='dela', n=15, **k):
    a, b = P(star(600, 600, 570, 400, n, .1, .12, seed, sy=.86)), P(star(600, 600, 455, 335, n, .1, .1, seed+3, sy=.84))
    return shape(a, back, 28, 44, dots(a, INK, gap=30, big=.34, small=-.25, way='out', box=(30, 90, 1170, 1110))) + f'<path d="{b}" fill="{front}" stroke="{INK}" stroke-width="16" stroke-linejoin="round"/>' + letters(text, size, font, fill=fill, tone=tone, tilt=-8, arch=.05, **k)

def boom_us(): return burst('BOOM!', RED, YEL, PAPER, '#ff9db0', 21, 300, ink=26, edgew=0, squeeze=.86, jump=.03)
def bam(): return burst('BAM!', BLUE, PAPER, YEL, ORG, 33, 330, ink=28, edgew=0, squeeze=.88, jump=.03, n=12)
def zap():
    d = P([(700, 40), (250, 640), (520, 640), (380, 1160), (990, 470), (690, 470), (900, 40)])
    return shape(d, YEL, 30, 46, dots(d, ORG, gap=30, big=.62, small=-.2, way='down', box=(230, 40, 1000, 1160))) + letters('ZAP!', 360, fill=PAPER, tone='#9ddcff', ink=28, edgew=26, tilt=8, jump=.05, squeeze=.88, seed=5)

def kaboom():
    out = inks(speed(600, 560, 430, 640, 30, 8, 30), INK, 14)
    for x, y, r, c, t in ((600, 560, 460, ORG, RED), (600, 580, 320, YEL, ORG)):
        d = cloud(x, y, r*.88, r*.76, 11 if r > 400 else 9, .3, .25); out += shape(d, c, 26, 40 if r > 400 else 0, dots(d, t, gap=30, big=.6, small=-.35, way='down', box=(x-r*1.1, y-r, x+r*1.1, y+r)))
    return out + letters('轟隆', 400, 'dela', cy=590, fill=PAPER, tone='#ffe2c0', ink=26, edgew=0, tilt=-7, jump=.03)

def dizzy():
    out = f'<ellipse cx="600" cy="640" rx="500" ry="210" fill="none" stroke="{PAPER}" stroke-width="64" transform="rotate(-10,600,640)"/><ellipse cx="600" cy="640" rx="500" ry="210" fill="none" stroke="{INK}" stroke-width="26" stroke-dasharray="190 60" stroke-linecap="round" transform="rotate(-10,600,640)"/>'
    for x, y, r, c, t, a in ((190, 640, 185, YEL, ORG, -.3), (620, 850, 225, YEL, ORG, .1), (1030, 560, 165, YEL, ORG, .4), (540, 420, 125, PINK, RED, .2)):
        d = P(star(x, y, r, r*.47, 5, -math.pi/2+a)); out += shape(d, c, r*.12, r*.2, dots(d, t, gap=r*.12, big=.62, small=-.3, way='down', box=(x-r, y-r, x+r, y+r)))
    return out

def caption(text, fill, tone, ink=INK):
    d = P([(60, 420), (1135, 385), (1150, 760), (75, 800)])
    return f'<path d="{P([(95, 460), (1170, 425), (1185, 800), (110, 840)])}" fill="{INK}"/>' + shape(d, fill, 24, 40, dots(d, tone, gap=26, big=.58, small=-.5, way='left', box=(60, 380, 1160, 805))) + ''.join(
        f'<text x="{600+k*(270 if len(text) == 4 else 250)-(len(text)-1)*(135 if len(text) == 4 else 125):.0f}" y="{690-k*8}" text-anchor="middle" font-family="wdxl" font-weight="900" font-size="290" fill="{ink}" stroke="{ink}" stroke-width="7" transform="rotate(-2,600,600)">{c}</text>' for k, c in enumerate(text))
def later(): return caption('三天後…', YEL, ORG)
def tbc():
    d = P([(60, 440), (860, 440), (860, 300), (1160, 600), (860, 900), (860, 760), (60, 760)])
    return shape(d, PAPER, 28, 44, dots(d, RED, gap=28, big=.62, small=-.6, way='right', box=(60, 300, 1160, 900))) + letters('待續', 280, 'noto', cx=450, cy=598, fill=INK, ink=0, edgew=10, drop=(0, 0), hi=False)

def talk_box():
    d = 'M600,130C900,130 1120,280 1120,520C1120,760 900,900 610,900C540,900 480,892 425,876C360,980 250,1060 120,1090C200,1000 238,900 235,800C130,730 80,630 80,520C80,280 300,130 600,130Z'
    return f'<path d="{d}" transform="translate(26,30)" fill="{INK}" stroke="{INK}" stroke-width="26"/>' + shape(d, PAPER, 28, 0, dots(d, '#8ad0ff', gap=30, big=.6, small=-.7, way='down', box=(80, 130, 1120, 1090)))

def bomb():
    d = 'M160,740A400,400 0 1 1 960,740A400,400 0 1 1 160,740Z'; cap = P([(700, 395), (820, 300), (930, 420), (830, 520)])
    fuse = brush([(870, 360), (930, 240), (1010, 260), (1040, 190)], 44, start=.9, end=.8)
    shine = brush([(265, 720), (300, 560), (430, 455)], 62, start=.2, end=.1)
    fire = P(star(1050, 160, 150, 62, 9, .2, .12, 4))
    return edge([fuse], 70) + f'<path d="{fuse}" fill="#b98a4e" stroke="{INK}" stroke-width="16"/>' + shape(cap, '#4b4560', 24, 44) + shape(d, '#2a2438', 28, 44, dots(d, '#6d64a0', gap=32, big=.6, small=-.45, way='left', box=(160, 340, 960, 1140)) + f'<path d="{shine}" fill="{PAPER}"/><circle cx="505" cy="425" r="24" fill="{PAPER}"/>') + shape(fire, ORG, 20, 36, f'<path d="{P(star(1050, 160, 90, 42, 9, .2, .1, 6))}" fill="{YEL}"/>')

def horn():
    cone = P([(330, 470), (850, 190), (930, 960), (380, 770)]); mouth = 'M850,190C960,170 1050,360 1060,570C1070,780 1020,950 930,960C830,960 770,790 765,570C762,350 780,205 850,190Z'
    body = P([(130, 520), (330, 470), (380, 770), (170, 760)]); grip = P([(290, 770), (420, 780), (470, 1050), (340, 1080)])
    waves = inks([brush([(1090+k*0, 330-k*70), (1150, 260-k*60), (1185, 200-k*50)], 34, start=.5, end=.1) for k in (0,)] + [brush([(1100, 570), (1190, 572)], 34, start=.6, end=.1), brush([(1085, 800), (1140, 865), (1175, 930)], 34, start=.5, end=.1)], INK, 16)
    return shape(grip, '#4b4560', 24, 42) + shape(body, PAPER, 24, 42, dots(body, '#b7b0c6', gap=22, big=.55, small=-.4, way='down', box=(120, 460, 390, 780))) + shape(cone, RED, 26, 42, dots(cone, '#8e0f28', gap=28, big=.62, small=-.5, way='down', box=(320, 190, 940, 970))) + shape(mouth, YEL, 26, 0, dots(mouth, ORG, gap=26, big=.6, small=-.3, way='right', box=(760, 180, 1070, 970)) + f'<ellipse cx="910" cy="572" rx="62" ry="150" fill="{INK}"/>') + waves

# ---------- 台味大字 ----------
def word(text, size, fill, tone, back=None, **k):
    return (back or '') + letters(text, size, fill=fill, tone=tone, **k)
def w_shayan(): return word('傻眼', 480, '#bdb6d0', '#6d6490', jump=.04, tilt=6, seed=3, ink=32) + drop(1050, 330, 74, 18)
def w_haoche(): return word('好扯喔', 380, ORG, RED, grow=.2, tilt=-9, arch=-.03, seed=8, ink=30)
def w_mutang():
    c = '<circle cx="600" cy="600" r="455" fill="none"'; bar = '<path d="M290,290L910,910"'
    ring = ''.join(f'{part} stroke="{ink}" stroke-width="{wide}"/>' for ink, wide in ((PAPER, 170), (INK, 122), (RED, 82)) for part in (c, bar))
    return ring + letters('母湯', 410, fill=YEL, tone=ORG, ink=32, edgew=14, tilt=-6, seed=4)
def w_zanla(): return shape(P(star(600, 600, 560, 430, 22, .1, .05, 9, sy=.8)), RED, 24, 40, dots(P(star(600, 600, 560, 430, 22, .1, .05, 9, sy=.8)), '#8e0f28', gap=28, big=.55, small=-.5, way='out', box=(40, 140, 1160, 1060))) + letters('讚啦', 420, fill=YEL, tone=ORG, ink=30, edgew=0, tilt=-7, jump=.03)
def w_go():
    L = inks([brush([(1150, y), (600, y+30), (60, y+60)], w, start=.7, end=0, peak=.1) for y, w in ((250, 30), (345, 46), (860, 50), (950, 28))], INK, 14)
    return L + letters('衝啊！', 390, fill=RED, tone='#7d0a22', skew=-14, grow=-.16, tilt=-4, seed=6)
def w_result(): return word('結果咧？', 300, BLUE, '#0a4fa8', jump=.07, arch=-.08, tilt=9, seed=12, ink=26, edgew=38)
def w_scare(): return inks(speed(600, 600, 440, 640, 44, 15, 26, sy=.9), INK, 10) + letters('嚇死', 430, fill=PAPER, tone='#a48bff', jump=.06, seed=9, ink=32, edgew=20)
def w_yay():
    out = ''.join(shape(twinkle(x, y, r), YEL, 12, 20) for x, y, r in ((140, 330, 100), (1070, 300, 125), (1060, 910, 84), (160, 900, 70)))
    return out + letters('好耶！', 370, 'round', bold=16, fill=PINK, tone='#ff4f96', jump=.06, arch=.1, tilt=-10, seed=7, ink=34)
def w_no(): return word('不行', 520, RED, '#7d0a22', back=None, tilt=5, seed=5, ink=36, skew=-6)
def w_shua():
    d = cloud(600, 610, 480, 330, 14, .2, .1)
    return shape(d, '#8be0ff', 24, 40, dots(d, BLUE, gap=30, big=.6, small=-.4, way='down', box=(60, 200, 1140, 1020))) + letters('超爽', 420, 'round', bold=18, fill=PAPER, tone='#c8f3ff', ink=32, edgew=0, jump=.05, tilt=-7)

ITEMS = [('日漫', *r) for r in ((anger, '青筋'), (sweat, '冷汗'), (shock, '震驚線'), (gloom, '崩潰黑線'), (sparkle, '閃亮亮'), (blush, '臉紅'), (shout_box, '大叫框'), (think_box, '心聲框'), (dash, '衝刺煙'), (soul, '靈魂出竅'))] + \
        [('美漫', *r) for r in ((boom_us, 'BOOM'), (bam, 'BAM'), (zap, 'ZAP'), (kaboom, '轟隆'), (dizzy, '頭昏星星'), (later, '三天後'), (tbc, '待續'), (talk_box, '對話框'), (bomb, '炸彈'), (horn, '大聲公'))] + \
        [('台味', *r) for r in ((w_shayan, '傻眼'), (w_haoche, '好扯喔'), (w_mutang, '母湯'), (w_zanla, '讚啦'), (w_go, '衝啊'), (w_result, '結果咧'), (w_scare, '嚇死'), (w_yay, '好耶'), (w_no, '不行'), (w_shua, '超爽'))]

def render(k, items=None, folder=OUT):
    group, fn, name = (items or ITEMS)[k]; out = folder/f'{k+1:02d}_{group}_{name}.png'; out.parent.mkdir(parents=True, exist_ok=True)
    face = ''.join(f"@font-face{{font-family:{n};src:url('{(FONTS/f).as_uri()}');font-weight:100 900}}" for n, f in FACE.items())
    M = 100
    page = f'<!doctype html><meta charset=utf-8><style>{face}html,body{{margin:0;background:transparent}}</style><svg xmlns="http://www.w3.org/2000/svg" width="{S+2*M}" height="{S+2*M}" viewBox="{-M} {-M} {S+2*M} {S+2*M}">{fn()}</svg>'
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp)/'p.html').write_text(page, encoding='utf-8')
        subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--allow-file-access-from-files', '--default-background-color=00000000', f'--user-data-dir={tmp}/u', '--virtual-time-budget=3000', f'--window-size={S+2*M},{S+2*M}', f'--screenshot={out}', (Path(tmp)/'p.html').as_uri()], check=True, capture_output=True, timeout=60)
    art = Image.open(out).convert('RGBA'); box = art.getbbox(); cut = art.crop(box); touch = box[0] == 0 or box[1] == 0 or box[2] == art.width or box[3] == art.height
    pad = Image.new('RGBA', (cut.width+24, cut.height+24)); pad.paste(cut, (12, 12)); pad.save(out, optimize=True)
    return out, touch

def sheet(files, path, cols=5, cell=300, colour=(92, 128, 150)):
    rows = -(-len(files)//cols); art = Image.new('RGB', (cols*cell, rows*cell), colour)
    for k, f in enumerate(files):
        a = Image.open(f).convert('RGBA'); a.thumbnail((cell-26, cell-26), Image.LANCZOS); art.paste(a, (k % cols*cell+(cell-a.width)//2, k//cols*cell+(cell-a.height)//2), a)
    art.save(path, quality=90)

def main(items=None, folder=OUT):
    """畫 items（沒給編號就全畫），每一種風格一張總覽。draw_comic_more.py、draw_variety.py 也用這個。"""
    items = items or ITEMS; pick = [int(a)-1 for a in sys.argv[1:]] or range(len(items))
    with ThreadPoolExecutor(3) as pool:
        for out, touch in pool.map(lambda k: render(k, items, folder), pick): print(out.name, out.stat().st_size//1000, 'KB', '碰到邊！' if touch else '')
    files = sorted(folder.glob('*.png'))
    for g in dict.fromkeys(row[0] for row in items):
        mine = [f for f in files if f'_{g}_' in f.name]
        if mine: sheet(mine, folder/f'sheet_{g}.jpg')

if __name__ == '__main__':
    main()
