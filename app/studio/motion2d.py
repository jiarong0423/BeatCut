"""疊素材（畫中畫）的逐格變換：關鍵格、進場出場、旋轉翻轉、陰影、混合模式。全部自己寫，只用 numpy／OpenCV。

資料（寫在疊素材項目上，都可以不給）：
  rotate   旋轉角度 -180..180（順時針）      flip  'h' 左右／'v' 上下
  shadow   陰影濃度 0..1                      blend 混合模式（BLENDS）
  anim_in／anim_out 進場／出場動法（ANIMS），anim_dur 每一邊幾秒
  move     在畫面上時一直動（MOVES），move_power 力道 0.2..2（1＝一般）
  follow   跟著畫面裡的東西走 {x, y, size, at?}（追蹤在 tracking.py；有設就不看關鍵格的 x／y）
  keys     關鍵格 [{t, x?, y?, scale?, rotate?, opacity?, ease?}]：t＝這段素材的進度 0..1，
           x／y＝左上角在畫面的比例，scale＝寬度佔畫面比例；兩格之間照後一格的 ease 走。
公式：
  關鍵格  v = a + (b − a)·ease(u)，u＝兩格之間的進度；第一格之前、最後一格之後維持端點值。
  緩動    Penner：in＝u²、out＝1−(1−u)²、inout＝平滑兩段、back＝回彈一點（1 + c3·(u−1)³ + c1·(u−1)²）。
  混合    W3C Compositing：multiply＝B·S、screen＝1−(1−B)(1−S)、overlay＝B<½ ? 2BS : 1−2(1−B)(1−S)、
          add＝min(1,B+S)、darken＝min、lighten＝max、difference＝|B−S|；結果＝(1−α)·B + α·blend(B,S)。
  陰影    素材的透明度往右下移、高斯模糊、乘濃度，墊在素材下面。
不變量（test_motion2d.py）：沒設任何一項＝逐格與原本一樣；進場走完、出場還沒開始時＝靜止的樣子；
  normal 混合且不透明＝直接蓋上去；素材整個在畫面外＝畫面不變；同輸入同輸出；不改傳進來的陣列。
"""
import bisect
import math

import numpy as np

import tracking

BLENDS = ('normal', 'multiply', 'screen', 'overlay', 'add', 'darken', 'lighten', 'difference')
ANIMS = ('fade', 'slide_left', 'slide_right', 'slide_up', 'slide_down', 'zoom', 'pop', 'spin')
MOVES = ('shake', 'jump', 'beat', 'swing', 'float', 'jelly', 'turn', 'blink')          # 抖、跳、心跳、搖擺、漂浮、果凍、轉圈、閃
EASES = ('linear', 'in', 'out', 'inout', 'back')
KEY_PROPS = {'x': (-1.0, 2.0), 'y': (-1.0, 2.0), 'scale': (0.05, 1.5), 'rotate': (-720.0, 720.0), 'opacity': (0.0, 1.0)}
MOVING = ('rotate', 'flip', 'shadow', 'blend', 'anim_in', 'anim_out', 'move', 'keys', 'follow')
FOLLOW_AT = ('on', 'above', 'below', 'left', 'right')
MAX_KEYS = 12


def uses(item):
    """這個疊素材有沒有用到本檔的任何一項（沒有就走原本的路，逐格不變）。"""
    return any(item.get(k) for k in MOVING)


def ease(name, u):
    u = min(max(float(u), 0.0), 1.0)
    if name == 'in':
        return u * u
    if name == 'out':
        return 1 - (1 - u) * (1 - u)
    if name == 'inout':
        return 2 * u * u if u < 0.5 else 1 - (-2 * u + 2) ** 2 / 2
    if name == 'back':
        c1 = 1.70158
        return 1 + (c1 + 1) * (u - 1) ** 3 + c1 * (u - 1) ** 2
    return u


def value_at(keys, prop, t, default):
    """關鍵格裡 prop 在進度 t 的值；沒有任何一格寫這個屬性就回 default。"""
    points = [(k['t'], k[prop], k.get('ease', 'linear')) for k in keys or () if prop in k]
    if not points:
        return default
    times = [p[0] for p in points]
    i = bisect.bisect_right(times, t)
    if i == 0:
        return points[0][1]
    if i == len(points):
        return points[-1][1]
    (t0, a, _), (t1, b, how) = points[i - 1], points[i]
    return a + (b - a) * ease(how, (t - t0) / max(t1 - t0, 1e-9))


def anim(kind, p):
    """進場動到 p（0＝剛開始、1＝到位）時相對靜止樣子的差：dx／dy＝位移（畫面寬高的比例）、scale／opacity＝倍數、rotate＝度。"""
    out = {'dx': 0.0, 'dy': 0.0, 'scale': 1.0, 'opacity': 1.0, 'rotate': 0.0}
    if not kind or p >= 1:
        return out
    q = 1 - ease('out', p)                      # 還差多少（1→0，先快後慢）
    if kind == 'fade':
        out['opacity'] = 1 - q
    elif kind == 'slide_left':
        out['dx'], out['opacity'] = -0.25 * q, 1 - q
    elif kind == 'slide_right':
        out['dx'], out['opacity'] = 0.25 * q, 1 - q
    elif kind == 'slide_up':
        out['dy'], out['opacity'] = -0.25 * q, 1 - q
    elif kind == 'slide_down':
        out['dy'], out['opacity'] = 0.25 * q, 1 - q
    elif kind == 'zoom':
        out['scale'], out['opacity'] = 1 - 0.5 * q, 1 - q
    elif kind == 'pop':
        out['scale'], out['opacity'] = max(ease('back', p), 0.05), min(p * 3, 1.0)
    elif kind == 'spin':
        out['rotate'], out['scale'], out['opacity'] = -180 * q, 1 - 0.5 * q, 1 - q
    return out


def move(kind, sec, power=1.0):
    """一直動的動法在第 sec 秒的差：mx／my＝位移（自己寬高的比例）、scale、opacity、rotate。全部從靜止開始，不會一出現就跳一下。"""
    out = {'mx': 0.0, 'my': 0.0, 'scale': 1.0, 'opacity': 1.0, 'rotate': 0.0}
    wave = lambda hz, late=0.0: math.sin(2 * math.pi * hz * max(sec - late, 0.0))
    if kind == 'shake':
        out['mx'], out['my'], out['rotate'] = 0.025 * power * wave(7), 0.025 * power * wave(5.5), 2.0 * power * wave(6.2)
    elif kind == 'jump':
        out['my'] = -0.14 * power * abs(wave(0.9))
    elif kind == 'beat':                        # 咚咚、停：一秒一次
        beat = sec % 1.0
        out['scale'] = 1 + 0.13 * power * (math.sin(math.pi * beat / 0.18) if beat < 0.18 else 0.6 * math.sin(math.pi * (beat - 0.24) / 0.2) if 0.24 < beat < 0.44 else 0.0)
    elif kind == 'swing':
        out['rotate'] = 8.0 * power * wave(1.0)
    elif kind == 'float':
        out['my'], out['mx'] = -0.06 * power * wave(0.45), 0.025 * power * wave(0.3)
    elif kind == 'jelly':
        out['scale'], out['rotate'] = 1 + 0.06 * power * wave(2.4), 3.0 * power * wave(1.2)
    elif kind == 'turn':
        out['rotate'] = 80.0 * power * sec
    elif kind == 'blink':
        out['opacity'] = 1.0 if sec * 2.2 % 1 < 0.62 else max(1 - 0.85 * power, 0.0)
    return out


def room(item, size, seconds=6.0):
    """會動的素材需要多大地方：回傳 (left, top, width, height)，單位是自己靜止時的寬高（不動＝0, 0, 1, 1）。"""
    w, h = size
    spots = [geometry({}, state(item, n / 30, 1e6), size, (0.0, 0.0), (1, 1))[2:] for n in range(int(seconds * 30))]
    left, top = min(min(x for x, *_ in spots) / w, 0.0), min(min(y for _, y, *_ in spots) / h, 0.0)
    return left, top, max(max(x + pw for x, _, pw, _ in spots) / w, 1.0) - left, max(max(y + ph for _, y, _, ph in spots) / h, 1.0) - top


def in_place(item):
    """只在原地動（彈出、抖、搖…），沒有滑進滑出、關鍵格、跟著走：這種整個挪開也不會變味，遮擋閘門可以幫它換位置。"""
    return not (item.get('keys') or item.get('follow') or any(str(item.get(k) or '').startswith('slide') for k in ('anim_in', 'anim_out')))


def state(item, sec, dur):
    """這段素材播到第 sec 秒（共 dur 秒）時的樣子：x／y（None＝照原本的位置）、scale（None＝原本大小）、rotate、opacity、dx、dy。"""
    t = min(max(sec / max(dur, 1e-9), 0.0), 1.0)
    keys = item.get('keys')
    out = {'x': value_at(keys, 'x', t, None), 'y': value_at(keys, 'y', t, None), 'scale': value_at(keys, 'scale', t, None),
           'rotate': value_at(keys, 'rotate', t, float(item.get('rotate', 0.0))),
           'opacity': value_at(keys, 'opacity', t, 1.0), 'dx': 0.0, 'dy': 0.0, 'mx': 0.0, 'my': 0.0, 'zoom': 1.0}
    if item.get('move'):
        go = move(item['move'], sec, float(item.get('move_power', 1.0)))
        out.update(mx=go['mx'], my=go['my'], zoom=go['scale'])
        out['opacity'] *= go['opacity']
        out['rotate'] += go['rotate']
    side = min(float(item.get('anim_dur', 0.4)), dur / 2)
    for kind, p in ((item.get('anim_in'), sec / side if side > 0 else 1.0),
                    (item.get('anim_out'), (dur - sec) / side if side > 0 else 1.0)):
        a = anim(kind, p)
        out['dx'] += a['dx']
        out['dy'] += a['dy']
        out['zoom'] *= a['scale']
        out['opacity'] *= a['opacity']
        out['rotate'] += a['rotate']
    return out


def blend(base, top, alpha, mode='normal'):
    """base、top＝同大小的 RGB uint8；alpha＝0..1（H×W 或 H×W×1）。回傳新的 RGB uint8。"""
    b = base.astype(np.float32) / 255
    s = top.astype(np.float32) / 255
    if mode == 'multiply':
        mixed = b * s
    elif mode == 'screen':
        mixed = 1 - (1 - b) * (1 - s)
    elif mode == 'overlay':
        mixed = np.where(b < 0.5, 2 * b * s, 1 - 2 * (1 - b) * (1 - s))
    elif mode == 'add':
        mixed = np.minimum(b + s, 1.0)
    elif mode == 'darken':
        mixed = np.minimum(b, s)
    elif mode == 'lighten':
        mixed = np.maximum(b, s)
    elif mode == 'difference':
        mixed = np.abs(b - s)
    else:
        mixed = s
    a = np.asarray(alpha, np.float32)
    if a.ndim == 2:
        a = a[..., None]
    return np.clip((b * (1 - a) + mixed * a) * 255 + 0.5, 0, 255).astype(np.uint8)


def turned_size(w, h, degrees):
    """轉 degrees 度之後外框的寬高（和 turned() 算出來的一樣）。"""
    degrees = float(degrees) % 360
    if degrees < 1e-6 or degrees > 360 - 1e-6:
        return w, h
    rad = math.radians(degrees)
    return (int(math.ceil(round(abs(w * math.cos(rad)) + abs(h * math.sin(rad)), 6))),
            int(math.ceil(round(abs(w * math.sin(rad)) + abs(h * math.cos(rad)), 6))))


def geometry(item, s, size, at, canvas, centre=None):
    """這一格小窗在哪、多大（像素，不含陰影）。出片（reframe.Overlay）和遮擋閘門（cover_gate）共用，兩邊算的一定一樣。
    s＝state() 的結果；size／at＝靜止時的寬高與左上角；canvas＝畫面寬高；centre＝跟著走時東西的中心。
    回傳 (nw, nh, x, y, pw, ph)：縮放後寬高、轉過之後外框的左上角與寬高。"""
    w, h = size
    cw, ch = canvas
    x, y = float(at[0]), float(at[1])
    if s['x'] is not None:
        x = s['x'] * cw
    if s['y'] is not None:
        y = s['y'] * ch
    keyed = s['scale'] * cw / w if s['scale'] else 1.0                # 關鍵格的大小：左上角不動
    k = keyed * s['zoom']                                             # 進出場的縮放：中心不動
    nw, nh = max(int(round(w * k)), 1), max(int(round(h * k)), 1)
    if (nw, nh) != (w, h):
        x += (w * keyed - nw) / 2
        y += (h * keyed - nh) / 2
    pw, ph = turned_size(nw, nh, s['rotate'])
    follow = item.get('follow')
    if follow and centre is not None:                                 # 用轉過之後的外框擺，斜的標籤也不會壓到東西
        side = follow['size'] * cw
        x, y = tracking.place(centre, (side, side), (pw, ph), follow.get('at', 'on'), max(nw / 20, 4))
    else:
        x -= (pw - nw) / 2
        y -= (ph - nh) / 2
    return nw, nh, x + s['dx'] * cw + s['mx'] * w, y + s['dy'] * ch + s['my'] * h, pw, ph


def turned(rgba, degrees=0.0, flip=None):
    """旋轉（順時針，畫布放大到裝得下）＋翻轉。0 度不翻＝原樣回傳。"""
    import cv2
    out = rgba
    if flip == 'h':
        out = out[:, ::-1]
    elif flip == 'v':
        out = out[::-1]
    degrees = float(degrees) % 360
    if degrees < 1e-6 or degrees > 360 - 1e-6:
        return out if out is rgba else np.ascontiguousarray(out)
    h, w = out.shape[:2]
    nw, nh = turned_size(w, h, degrees)
    matrix = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), -degrees, 1.0)       # 像素中心對中心，轉 90 度才不會漏一排
    matrix[0, 2] += (nw - w) / 2
    matrix[1, 2] += (nh - h) / 2
    return cv2.warpAffine(np.ascontiguousarray(out), matrix, (nw, nh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                          borderValue=(0, 0, 0, 0))


def shadowed(rgba, strength, unit):
    """墊一層陰影。回傳（變大的 RGBA、往左上多出來的邊）；strength＝0 原樣回傳、邊＝0。"""
    import cv2
    if not strength or strength <= 0:
        return rgba, 0
    blur = max(int(unit * 1.2), 2)
    shift = max(int(unit * 0.5), 1)
    pad = blur * 2 + shift
    h, w = rgba.shape[:2]
    big = np.zeros((h + pad * 2, w + pad * 2, 4), np.uint8)
    shade = np.zeros((h + pad * 2, w + pad * 2), np.float32)
    shade[pad + shift:pad + shift + h, pad + shift:pad + shift + w] = rgba[..., 3].astype(np.float32) / 255
    shade = cv2.GaussianBlur(shade, (0, 0), blur) * min(float(strength), 1.0) * 0.75
    alpha = rgba[..., 3].astype(np.float32) / 255
    under = shade[pad:pad + h, pad:pad + w]
    big[..., 3] = np.clip(shade * 255, 0, 255).astype(np.uint8)
    total = alpha + under * (1 - alpha)                                   # 素材蓋在陰影上
    big[pad:pad + h, pad:pad + w, :3] = np.where(total[..., None] > 1e-6,
                                                 rgba[..., :3] * (alpha / np.maximum(total, 1e-6))[..., None], 0).astype(np.uint8)
    big[pad:pad + h, pad:pad + w, 3] = np.clip(total * 255, 0, 255).astype(np.uint8)
    return big, pad


def paste(canvas, rgba, x, y, mode='normal', opacity=1.0):
    """把 RGBA 貼到 canvas 的 (x, y)（可以超出畫面，超出的部分不畫）。直接改 canvas。"""
    h, w = rgba.shape[:2]
    ch, cw = canvas.shape[:2]
    x, y = int(round(x)), int(round(y))
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, cw), min(y + h, ch)
    if x0 >= x1 or y0 >= y1 or opacity <= 0:
        return
    part = rgba[y0 - y:y1 - y, x0 - x:x1 - x]
    area = canvas[y0:y1, x0:x1]
    if mode == 'normal' and opacity >= 1:                                # 和原本的整數算法一模一樣
        alpha = part[..., 3:4].astype(np.uint16)
        canvas[y0:y1, x0:x1] = ((area.astype(np.uint16) * (255 - alpha) + part[..., :3].astype(np.uint16) * alpha + 127) // 255
                                ).astype(np.uint8)
        return
    canvas[y0:y1, x0:x1] = blend(area, part[..., :3], part[..., 3].astype(np.float32) / 255 * min(float(opacity), 1.0), mode)


def clean(item, number):
    """檢查使用者給的設定，回傳只含合格項目的 dict（沒給的不存）。number＝core.number。"""
    out = {}
    if item.get('rotate'):
        out['rotate'] = round(number(item['rotate'], -180, 180, '旋轉角度'), 1)
    if item.get('flip'):
        if item['flip'] not in ('h', 'v'):
            raise ValueError('翻轉只能是 h（左右）或 v（上下）')
        out['flip'] = item['flip']
    if item.get('shadow'):
        out['shadow'] = round(number(item['shadow'], 0, 1, '陰影濃度'), 2)
    if item.get('blend') not in (None, '', 'normal'):
        if item['blend'] not in BLENDS:
            raise ValueError(f"混合模式只能是 {'、'.join(BLENDS)}")
        out['blend'] = item['blend']
    for key, label in (('anim_in', '進場動法'), ('anim_out', '出場動法')):
        if item.get(key):
            if item[key] not in ANIMS:
                raise ValueError(f"{label}只能是 {'、'.join(ANIMS)}")
            out[key] = item[key]
    if item.get('anim_dur') is not None and (out.get('anim_in') or out.get('anim_out')):
        out['anim_dur'] = round(number(item['anim_dur'], 0.1, 2.0, '進出場秒數'), 2)
    if item.get('move'):
        if item['move'] not in MOVES:
            raise ValueError(f"一直動的動法只能是 {'、'.join(MOVES)}")
        out['move'] = item['move']
        if item.get('move_power') is not None and abs(float(item['move_power']) - 1) > 1e-6:
            out['move_power'] = round(number(item['move_power'], 0.2, 2.0, '力道'), 2)
    if item.get('follow'):                                         # 跟著畫面裡的東西走：起點那一格東西的中心與大小（佔畫面的比例）
        f = item['follow']
        if not isinstance(f, dict):
            raise ValueError('跟著走的設定格式不對')
        out['follow'] = {'x': number(f.get('x'), 0, 1, '跟著走的中心 x'), 'y': number(f.get('y'), 0, 1, '跟著走的中心 y'),
                         'size': number(f.get('size', 0.12), 0.03, 0.6, '跟著走的範圍大小')}
        if f.get('at') not in (None, 'on'):
            if f['at'] not in FOLLOW_AT:
                raise ValueError(f"標籤位置只能是 {'、'.join(FOLLOW_AT)}")
            out['follow']['at'] = f['at']
    if item.get('keys'):
        keys = item['keys']
        if not isinstance(keys, list) or not 2 <= len(keys) <= MAX_KEYS:
            raise ValueError(f'關鍵格要 2–{MAX_KEYS} 格')
        cleaned = []
        for k in keys:
            if not isinstance(k, dict):
                raise ValueError('關鍵格格式不對')
            one = {'t': number(k.get('t'), 0, 1, '關鍵格時間')}
            for prop, (low, high) in KEY_PROPS.items():
                if k.get(prop) is not None:
                    one[prop] = number(k[prop], low, high, f'關鍵格 {prop}')
            if k.get('ease') not in (None, 'linear'):
                if k['ease'] not in EASES:
                    raise ValueError(f"緩動只能是 {'、'.join(EASES)}")
                one['ease'] = k['ease']
            if len(one) == 1:
                raise ValueError('關鍵格至少要寫一個屬性')
            cleaned.append(one)
        cleaned.sort(key=lambda k: k['t'])
        if any(b['t'] - a['t'] < 1e-6 for a, b in zip(cleaned, cleaned[1:])):
            raise ValueError('兩個關鍵格不能在同一個時間')
        out['keys'] = cleaned
    return out
