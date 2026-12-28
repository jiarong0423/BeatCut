"""開場收尾、分屏、動感、邊框資訊。畫面構圖類套整個畫面（cover=whole），重影類只套背景。"""
import math

import cv2
import numpy as np
from PIL import Image

import own_fx
import registry

add = registry.add


def ease(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


def blend_to(frame, colour, amount):
    if amount <= 0:
        return frame
    return np.clip(frame + (np.array(colour, np.float32) - frame) * min(amount, 1.0), 0, 255).astype(np.uint8)


def bars(frame, gap):
    """上下黑幕；gap＝中間露出的比例 0..1。"""
    h = frame.shape[0]
    half = int(round(h / 2 * (1 - gap)))
    if half <= 0:
        return frame
    out = frame.copy()
    out[:half] = 0
    out[h - half:] = 0
    return out


def circle(frame, radius):
    """只露出中心圓；radius＝相對對角線半徑 0..1。"""
    h, w = frame.shape[:2]
    if radius >= 1:
        return frame
    mask = np.zeros((h, w), np.uint8)
    cv2.circle(mask, (w // 2, h // 2), int(math.hypot(w, h) / 2 * max(radius, 0)), 255, -1, cv2.LINE_AA)
    return (frame * (mask[..., None].astype(np.float32) / 255)).astype(np.uint8)


for key, name, use, fn in (
        ('open_bars', '開幕', '片子或章節開場', lambda f, c: bars(f, ease(c.t))),
        ('close_bars', '閉幕', '片子收尾', lambda f, c: bars(f, 1 - ease(c.t))),
        ('open_circle', '圓形開場', '聚焦開場', lambda f, c: circle(f, ease(c.t))),
        ('close_circle', '圓形收尾', '卡通式收尾', lambda f, c: circle(f, 1 - ease(c.t))),
        ('fade_in', '黑場淡入', '安靜開場', lambda f, c: blend_to(f, (0, 0, 0), 1 - ease(c.t))),
        ('fade_out', '淡出到黑', '安靜收尾', lambda f, c: blend_to(f, (0, 0, 0), ease(c.t))),
        ('white_in', '白場淡入', '回憶開場', lambda f, c: blend_to(f, (255, 255, 255), 1 - ease(c.t))),
        ('white_out', '淡出到白', '夢境收尾', lambda f, c: blend_to(f, (255, 255, 255), ease(c.t)))):
    add('overlay', key, name, 'fx', '開場收尾', fn, use=use, dur=1.0, cover='whole')


add('overlay', 'gold_burst', '金圈爆開', 'fx', '開場收尾', lambda f, c: np.asarray(own_fx.gold_burst(Image.fromarray(f), c.sec)),
    use='名次或重點進場', dur=own_fx.BURST_SECONDS, cover='whole', thumb_fields={})


def split(frame, cols, rows):
    """每格放中間裁切的同一個畫面。"""
    h, w = frame.shape[:2]
    cw, ch = w // cols, h // rows
    scale = max(cw / w, ch / h)
    small = cv2.resize(frame, (math.ceil(w * scale), math.ceil(h * scale)), interpolation=cv2.INTER_AREA)
    x, y = (small.shape[1] - cw) // 2, (small.shape[0] - ch) // 2
    cell = small[y:y + ch, x:x + cw]
    out = np.zeros_like(frame)
    for j in range(rows):
        for i in range(cols):
            out[j * ch:(j + 1) * ch, i * cw:(i + 1) * cw] = cell
    for i in range(1, cols):
        out[:, i * cw - 2:i * cw + 2] = 0
    for j in range(1, rows):
        out[j * ch - 2:j * ch + 2] = 0
    return out


def mirror4(frame):
    h, w = frame.shape[:2]
    quarter = cv2.resize(frame, (w // 2, h // 2), interpolation=cv2.INTER_AREA)
    top = np.hstack([quarter, quarter[:, ::-1]])
    return cv2.resize(np.vstack([top, top[::-1]]), (w, h))


def kaleido(frame, turn):
    h, w = frame.shape[:2]
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    x, y = x - w / 2, y - h / 2
    radius, angle = np.hypot(x, y), np.arctan2(y, x) + turn
    wedge = math.pi / 4
    angle = np.abs((angle % (2 * wedge)) - wedge)
    mx, my = w / 2 + radius * np.cos(angle), h / 2 + radius * np.sin(angle)
    return cv2.remap(frame, mx.astype(np.float32), my.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


for key, name, cols, rows in (('split2', '二分屏', 2, 1), ('split3', '三分屏', 3, 1), ('split4', '四宮格', 2, 2), ('split9', '九宮格', 3, 3)):
    add('overlay', key, name, 'fx', '分屏', (lambda c_, r_: lambda f, c: split(f, c_, r_))(cols, rows),
        use='重複強調、卡點', dur=1.5, cover='whole')
add('overlay', 'split_mirror', '四面鏡', 'fx', '分屏', lambda f, c: mirror4(f), use='迷幻對稱', cover='whole')
add('overlay', 'kaleido', '萬花筒', 'fx', '分屏', lambda f, c: kaleido(f, c.sec * 0.6), use='迷幻、轉換氣氛', cover='whole')


def zoomed(frame, scale):
    h, w = frame.shape[:2]
    return cv2.warpAffine(frame, cv2.getRotationMatrix2D((w / 2, h / 2), 0, scale), (w, h), borderMode=cv2.BORDER_REFLECT)


def soul(frame, c):
    """靈魂出竅：放大的半透明分身往外散。"""
    phase = (c.sec % 0.6) / 0.6
    return cv2.addWeighted(frame, 1 - 0.45 * (1 - phase), zoomed(frame, 1 + 0.45 * phase), 0.45 * (1 - phase), 0)


def ghost(frame, c):
    shift = int(frame.shape[1] * 0.022 * (0.6 + 0.4 * math.sin(c.sec * 7)))
    out = cv2.addWeighted(frame, 0.6, np.roll(frame, shift, axis=1), 0.2, 0)
    return cv2.addWeighted(out, 1.0, np.roll(frame, -shift, axis=1), 0.2, 0)


def strobe(frame, c):
    return blend_to(frame, (255, 255, 255), 0.75) if int(c.sec * 10) % 2 == 0 and c.t < 0.85 else frame


def rainbow_flash(frame, c):
    colours = ((255, 60, 90), (255, 200, 40), (60, 220, 140), (60, 160, 255), (180, 90, 255))
    return blend_to(frame, colours[int(c.sec * 8) % 5], 0.28)


add('overlay', 'soul', '靈魂出竅', 'fx', '動感', soul, use='震驚、恍神', dur=1.2)
add('overlay', 'ghost', '重影', 'fx', '動感', ghost, use='暈、快速')
add('overlay', 'strobe', '頻閃', 'fx', '動感', strobe, use='卡點重拍（避免太長）', dur=0.6, cover='whole')
add('overlay', 'rainbow_flash', '彩色閃', 'fx', '動感', rainbow_flash, use='熱鬧、開趴', dur=1.0)


def thin_border(frame, c):
    h, w = frame.shape[:2]
    out = frame.copy()
    m = w // 48
    cv2.rectangle(out, (m, m), (w - m, h - m), (255, 255, 255), max(w // 480, 1), cv2.LINE_AA)
    return out


def corner_frame(frame, c):
    h, w = frame.shape[:2]
    out = frame.copy()
    m, L, t = w // 40, int(w * 0.07 * ease(c.sec * 3)), max(w // 240, 1)
    for x, dx in ((m, 1), (w - m, -1)):
        for y, dy in ((m, 1), (h - m, -1)):
            cv2.line(out, (x, y), (x + dx * L, y), (255, 214, 102), t, cv2.LINE_AA)
            cv2.line(out, (x, y), (x, y + dy * L), (255, 214, 102), t, cv2.LINE_AA)
    return out


def progress_bar(frame, c):
    h, w = frame.shape[:2]
    out = frame.copy()
    high = max(h // 90, 2)
    out[h - high:] = (out[h - high:] * 0.35).astype(np.uint8)
    out[h - high:, :int(w * c.t)] = (255, 202, 74)
    return out


def countdown(frame, c):
    h, w = frame.shape[:2]
    out = frame.copy()
    left = max(1, math.ceil((c.n - c.i) / registry.FPS - 1e-6))
    pop = 1 + 0.35 * max(0, 1 - (c.i % registry.FPS) / registry.FPS * 4)          # 每秒換數字時彈一下
    centre, radius = (int(w * 0.9), int(h * 0.17)), int(w * 0.045)
    cv2.circle(out, centre, radius, (20, 22, 28), -1, cv2.LINE_AA)
    cv2.ellipse(out, centre, (radius, radius), -90, 0, 360 * (1 - c.t), (255, 202, 74), max(w // 240, 2), cv2.LINE_AA)
    scale = w / 640 * pop * (1.0 if left < 10 else 0.75)
    thick = max(int(w / 320), 1)
    size = cv2.getTextSize(str(left), cv2.FONT_HERSHEY_DUPLEX, scale, thick)[0]
    cv2.putText(out, str(left), (centre[0] - size[0] // 2, centre[1] + size[1] // 2), cv2.FONT_HERSHEY_DUPLEX, scale,
                (255, 255, 255), thick, cv2.LINE_AA)
    return out


add('overlay', 'thin_border', '細框', 'fx', '邊框資訊', thin_border, use='畫面變正式', dur=3.0, cover='whole', hold=True)
add('overlay', 'corner_frame', '四角框', 'fx', '邊框資訊', corner_frame, use='框出重點畫面', dur=3.0, cover='whole')
add('overlay', 'progress_bar', '進度條', 'fx', '邊框資訊', progress_bar, use='讓人知道還剩多少', dur=5.0, cover='whole')
add('overlay', 'countdown', '倒數', 'fx', '邊框資訊', countdown, use='揭曉前倒數', dur=3.0, cover='whole')


def dv_frame(frame, c):
    h, w = frame.shape[:2]
    out = frame.copy()
    m, L, t = w // 30, w // 24, max(w // 400, 1)
    for x, dx in ((m, 1), (w - m, -1)):
        for y, dy in ((m, 1), (h - m, -1)):
            cv2.line(out, (x, y), (x + dx * L, y), (255, 255, 255), t, cv2.LINE_AA)
            cv2.line(out, (x, y), (x, y + dy * L), (255, 255, 255), t, cv2.LINE_AA)
    scale, thick = w / 1500, max(w // 640, 1)
    if int(c.sec * 2) % 2 == 0:
        cv2.circle(out, (m + L, int(m + L * 0.8)), w // 110, (235, 60, 60), -1, cv2.LINE_AA)
    cv2.putText(out, 'REC', (m + L + w // 60, int(m + L * 0.8 + w / 190)), cv2.FONT_HERSHEY_DUPLEX, scale, (255, 255, 255), thick, cv2.LINE_AA)
    total = int(c.sec * registry.FPS)
    code = f'{total // 1800:02d}:{total // 30 % 60:02d}:{total % 30:02d}'
    cv2.putText(out, code, (w - m - int(L * 3.6), h - m - L // 2), cv2.FONT_HERSHEY_DUPLEX, scale, (255, 255, 255), thick, cv2.LINE_AA)
    return out


def old_tv(frame, c):
    h, w = frame.shape[:2]
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    nx, ny = x / w * 2 - 1, y / h * 2 - 1
    bend = 1 + 0.06 * (nx * nx + ny * ny)
    warped = cv2.remap(frame, ((nx * bend + 1) * w / 2).astype(np.float32), ((ny * bend + 1) * h / 2).astype(np.float32), cv2.INTER_LINEAR)
    edge = np.clip((1 - np.maximum(np.abs(nx) ** 8, np.abs(ny) ** 8)) * 1.6, 0, 1)[..., None]
    lines = (0.86 + 0.14 * ((np.arange(h) // max(h // 360, 1)) % 2))[:, None, None]
    roll = 1 + 0.08 * np.exp(-((np.arange(h) / h - (c.sec * 0.45) % 1.3) ** 2) / 0.004)[:, None, None]
    return np.clip(warped * edge * lines * roll, 0, 255).astype(np.uint8)


def film_frame(frame, c):
    h, w = frame.shape[:2]
    out = (frame * 0.97).astype(np.uint8)
    band = h // 11
    out[:band] = out[h - band:] = (18, 16, 14)
    step, hole = w // 14, band // 2
    offset = int(c.sec * w * 0.12) % step
    for x in range(-step + offset, w + step, step):
        for y in (band // 4, h - band + band // 4):
            cv2.rectangle(out, (x, y), (x + int(hole * 1.3), y + hole), (232, 226, 214), -1, cv2.LINE_AA)
    return out


def polaroid(frame, c):
    h, w = frame.shape[:2]
    photo_w = int(w * 0.66)
    photo_h = int(h * 0.66)
    pad = w // 60
    card = np.full((photo_h + pad * 5, photo_w + pad * 2, 3), 245, np.uint8)
    card[pad:pad + photo_h, pad:pad + photo_w] = cv2.resize(frame, (photo_w, photo_h), interpolation=cv2.INTER_AREA)
    back = (cv2.GaussianBlur(cv2.resize(frame, (w // 8, h // 8)), (0, 0), 3) * 0.5).astype(np.uint8)
    out = cv2.resize(back, (w, h))
    drop = 1 - ease(c.sec * 3)
    angle = -3.5 - 8 * drop
    matrix = cv2.getRotationMatrix2D((card.shape[1] / 2, card.shape[0] / 2), angle, 1 + 0.25 * drop)
    matrix[0, 2] += (w - card.shape[1]) / 2
    matrix[1, 2] += (h - card.shape[0]) / 2
    cv2.warpAffine(card, matrix, (w, h), dst=out, borderMode=cv2.BORDER_TRANSPARENT, flags=cv2.INTER_LINEAR)
    return out


def scratches(frame, c):
    h, w = frame.shape[:2]
    rng = c.rng(c.i // 2)
    out = frame.copy()
    for _ in range(4):
        x = int(rng.integers(0, w))
        cv2.line(out, (x, int(rng.integers(0, h // 3))), (x + int(rng.integers(-w // 100, w // 100)), h), (215, 210, 200), max(w // 1200, 1), cv2.LINE_AA)
    for _ in range(35):
        cv2.circle(out, (int(rng.integers(0, w)), int(rng.integers(0, h))), int(rng.integers(1, max(w // 320, 2))), (25, 22, 20), -1, cv2.LINE_AA)
    return np.clip(out.astype(np.int16) + int(rng.integers(-10, 11)), 0, 255).astype(np.uint8)


add('overlay', 'dv_frame', 'DV 錄影框', 'fx', '復古', dv_frame, use='生活紀錄、回憶', dur=4.0, cover='whole')
add('overlay', 'old_tv', '老電視', 'fx', '復古', old_tv, use='懷舊、歷史畫面', dur=3.0, cover='whole')
add('overlay', 'film_frame', '膠片框', 'fx', '復古', film_frame, use='回顧、電影感', dur=3.0, cover='whole')
add('overlay', 'polaroid', '拍立得', 'fx', '復古', polaroid, use='定格紀念、回顧', dur=2.5, cover='whole')
add('overlay', 'scratches', '舊片刮痕', 'fx', '復古', scratches, use='很久以前', dur=3.0)
