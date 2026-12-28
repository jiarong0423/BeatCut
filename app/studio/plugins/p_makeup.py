"""美妝：磨皮、膚色均勻、亮膚、去油光、腮紅、唇色、眼神光。每一項都能拉、也能隨時間變（關鍵格在 registry.at）。

遮罩（只改皮膚，不碰頭髮、眼睛、眉毛、背景）：
  皮膚  從兩頰、鼻樑、額頭、下巴各量一次「這個人現在的膚色」，和其中一個接近就算（一邊亮一邊暗、一邊打藍光也認得）；
        再乘上照兩眼一嘴擺正的臉形橢圓。深膚色照他自己的顏色算。
  嘴唇  兩嘴角定出範圍，裡面比膚色更紅的才算；牙齒不會被染色。
磨皮  畫面分成三層：大塊明暗、中等起伏（斑、細紋、泛紅）、毛孔髮絲。只減中間那層，所以皮膚變平整但還有質感。
臉型、五官大小都不動。位置跟著 fx.Track 走。整件事在縮小的臉上算「要改多少」，再放大加回原圖：快，而且原圖的細節不會糊。
"""
import cv2
import numpy as np

import registry

BLUSH = {'pink': (18, -2), 'peach': (13, 14), 'rose': (22, 4)}                          # 腮紅往哪個顏色推（Lab 的 a、b）
LIPS = {'bean': (-6, 14, 5), 'red': (-10, 40, 20), 'coral': (0, 27, 22), 'berry': (-16, 30, -2)}      # 唇色（亮度、a、b）相對這個人的膚色
WORK = 230              # 臉縮到這麼寬來算
FIELDS = (
    registry.field('smooth', '磨皮', 'number', 45, 0, 100, 1),
    registry.field('even', '膚色均勻', 'number', 30, 0, 100, 1),
    registry.field('bright', '膚色亮度', 'number', 12, -50, 100, 1),
    registry.field('warm', '膚色冷暖', 'number', 0, -100, 100, 1),
    registry.field('shine', '去油光', 'number', 25, 0, 100, 1),
    registry.field('blush', '腮紅', 'number', 25, 0, 100, 1),
    registry.field('blush_tone', '腮紅顏色', 'select', 'pink', options=(('pink', '粉紅'), ('peach', '蜜桃'), ('rose', '玫瑰'))),
    registry.field('lips', '唇色', 'number', 35, 0, 100, 1),
    registry.field('lip_tone', '口紅顏色', 'select', 'bean', options=(('bean', '豆沙'), ('red', '正紅'), ('coral', '珊瑚'), ('berry', '莓果'))),
    registry.field('eyes', '眼神光', 'number', 20, 0, 100, 1),
    registry.field('area', '遮罩大小', 'number', 100, 60, 140, 1),
    registry.field('soft', '遮罩邊緣柔和', 'number', 50, 0, 100, 1),
    registry.field('peek', '看遮罩（只在預覽，出片不會有）', 'select', 'no', options=(('no', '關'), ('yes', '開'))),
)


def ramp(x, a, b):
    """a 以下 0、b 以上 1，中間平滑。"""
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def guided(image, radius, eps):
    """保邊平滑（引導濾波，用亮度當引導）：明顯的輪廓留著，小起伏抹平。"""
    size = (radius * 2 + 1, radius * 2 + 1)
    guide = image.mean(axis=2)
    mean = cv2.blur(guide, size)
    spread = cv2.blur(guide * guide, size) - mean * mean
    out = []
    for k in range(3):
        level = cv2.blur(image[..., k], size)
        slope = (cv2.blur(guide * image[..., k], size) - mean * level) / (spread + eps)
        out.append(cv2.blur(slope, size) * guide + cv2.blur(level - slope * mean, size))
    return np.dstack(out)


class Face:
    """一張臉的座標：以兩眼中點為原點、兩眼距離為 1，歪頭也跟著轉。lab 是裁下來那一塊。"""

    def __init__(self, lab, points, area=1.0, soft=0.5):
        self.lab = lab
        eyes, nose, mouth = points[:2], points[2], points[3:]
        across = eyes[1] - eyes[0]
        down = mouth.mean(axis=0) - eyes.mean(axis=0)
        self.gap = max(float(np.hypot(*across)), float(np.hypot(*down)) * 0.8, 4.0)          # 側臉兩眼擠在一起：改用眼到嘴的長度
        axis = across / max(float(np.hypot(*across)), 1e-3)
        self.x_axis, self.y_axis = axis, np.array((-axis[1], axis[0]))
        if self.y_axis @ down < 0:
            self.y_axis = -self.y_axis
        self.origin = eyes.mean(axis=0)
        h, w = lab.shape[:2]
        gy, gx = np.mgrid[0:h, 0:w].astype(np.float32)
        self.u = ((gx - self.origin[0]) * axis[0] + (gy - self.origin[1]) * axis[1]) / self.gap
        self.v = ((gx - self.origin[0]) * self.y_axis[0] + (gy - self.origin[1]) * self.y_axis[1]) / self.gap
        self.eyes, self.mouth, self.nose = [self.local(p) for p in eyes], [self.local(p) for p in mouth], self.local(nose)
        self.near = self.likeness()
        middle = (self.nose[0] * 0.35, 0.5)
        round_ = np.hypot((self.u - middle[0]) / (1.2 * area), (self.v - middle[1]) / (1.95 * area))
        shape = 1 - ramp(round_, 1 - 0.1 - 0.3 * soft, 1.0)
        for x, y in self.eyes:                                                          # 眼睛挖掉
            shape = shape * ramp(np.hypot((self.u - x) / 0.34, (self.v - y) / 0.19), 0.8, 1.25)
        calm = cv2.GaussianBlur(lab[..., 0], (0, 0), max(self.gap * 0.02, 0.5))
        size = max(round(self.gap * 0.32), 3)
        darker = cv2.dilate(calm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))) - calm      # 比旁邊的皮膚暗多少
        for x, y in self.eyes:                                                          # 眉毛：眼睛上方、比旁邊暗的
            brow = 1 - ramp(np.hypot((self.u - x * 1.08) / 0.55, (self.v - y + 0.36) / 0.27), 0.75, 1.1)
            shape = shape * (1 - brow * ramp(darker, self.tone[0] * 0.08, self.tone[0] * 0.2))
        self.lip = self.lips()
        blur = max(self.gap * (0.01 + 0.05 * soft), 0.4)
        self.skin = np.clip(cv2.GaussianBlur(shape * self.near * (1 - self.lip), (0, 0), blur), 0, 1)

    def local(self, point):
        d = np.asarray(point) - self.origin
        return float(d @ self.x_axis) / self.gap, float(d @ self.y_axis) / self.gap

    def spot(self, x, y, rx, ry):
        return np.exp(-((self.u - x) / rx) ** 2 - ((self.v - y) / ry) ** 2)

    def sample(self, x, y, size=0.16):
        """那一小塊的顏色（中位數）；太靠邊、量不到就回 None。"""
        some = self.lab[np.hypot(self.u - x, self.v - y) < size]
        return np.median(some, axis=0) if len(some) >= 6 else None

    def likeness(self):
        """每一點和這個人的膚色多像（0..1）。順便記下 tone（整張臉的膚色）。"""
        inner = [self.sample((e[0] + m[0]) / 2, (e[1] + m[1]) / 2) for e, m in zip(self.eyes, self.mouth)] + [self.sample(self.nose[0] * 0.6, self.nose[1] * 0.6)]
        inner = [t for t in inner if t is not None] or [np.median(self.lab.reshape(-1, 3), axis=0)]
        self.tone = max(inner, key=lambda t: t[0]) * 0.5 + np.median(inner, axis=0) * 0.5
        chin = (self.mouth[0][1] + self.mouth[1][1]) / 2 + 0.5
        cheeks = [(e[0] * 1.5, (e[1] + m[1]) / 2 + 0.05) for e, m in zip(self.eyes, self.mouth)]
        more = [self.sample(x, y, 0.12) for x, y in ((self.nose[0] * 0.3, -0.75), (self.nose[0] * 0.3 - 0.4, -0.7), (self.nose[0] * 0.3 + 0.4, -0.7),
                                                     (sum(m[0] for m in self.mouth) / 2, chin), *cheeks)]
        found = inner + [t for t in more if t is not None and t[0] > self.tone[0] * 0.3                       # 瀏海、鬍子、背景混進來的不要
                         and np.hypot(t[1] - self.tone[1], t[2] - self.tone[2]) < 24]
        best = np.zeros(self.u.shape, np.float32)
        for t in found:
            away = np.hypot(self.lab[..., 1] - t[1], self.lab[..., 2] - t[2]) / 8
            best = np.maximum(best, (1 - ramp(away, 1.0, 2.0)) * ramp(self.lab[..., 0], t[0] * 0.45, t[0] * 0.7))
        return best

    def lips(self):
        """嘴唇：在兩嘴角附近、比「嘴巴周圍的皮膚」更紅的地方。周圍的膚色用一個斜面去量，半邊臉在陰影裡也不會認錯。"""
        (ax, ay), (bx, by) = self.mouth
        cx, cy, half = (ax + bx) / 2, (ay + by) / 2, max(abs(bx - ax) / 2, 0.2)
        L = self.lab[..., 0]
        same = np.minimum((self.tone[0] + 16) / (L + 16), 2.2)                          # 換算成一樣亮時的顏色：陰影裡的上唇也比得出來
        A, B = self.lab[..., 1] * same, self.lab[..., 2] * same
        x, y = (self.u - cx) / half, (self.v - cy) / half
        tall = np.where(y < 0, max(half * 0.7, 0.2), max(half * 1.3, 0.36)) / half       # 上唇薄；下唇在張嘴時會往下很多
        far = np.hypot(x / 1.22, y / tall)
        around = (np.abs(x) < 1.7) & (y > max((self.nose[1] + 0.2 - cy) / half, -1.4)) & (y < 2.0) & (L > self.tone[0] * 0.45) & (self.near > 0.3)
        if around.sum() < 40:
            return np.zeros(self.u.shape, np.float32)
        px, py, pa, pb = x[around], y[around], A[around], B[around]
        base = np.column_stack([np.ones_like(px), px, py])
        use = np.hypot(px / 1.22, py / np.where(py < 0, 0.7, 1.3)) > 0.95
        if use.sum() < 30:
            use[:] = True
        for _ in range(4):                                                              # 每次把特別紅的（嘴唇）排掉再量
            fit_a, fit_b = (np.linalg.lstsq(base[use], p[use], rcond=None)[0] for p in (pa, pb))
            off = pa - base @ fit_a - 0.35 * (pb - base @ fit_b)
            limit = max(float(np.median(np.abs(off[use]))) * 2.5, 1.0)
            keep = np.abs(off) < limit
            if keep.sum() < 30:
                break
            use = keep
        plane = lambda f: f[0] + f[1] * np.clip(x, -1.7, 1.7) + f[2] * np.clip(y, -1.4, 2.0)
        red = A - plane(fit_a) - 0.35 * (B - plane(fit_b))
        lit = ramp(L, self.tone[0] * 0.2, self.tone[0] * 0.36)                           # 嘴巴裡面是黑的，不算
        there = red[(far < 0.85) & (lit > 0.5)]
        top = float(np.percentile(there, 88)) if len(there) > 10 else 0.0
        sure = float(ramp(np.float32(top), 2.0, 5.0))                                   # 唇色和膚色太像、分不清楚：淡一點，免得塗到嘴巴外面
        if not sure:
            return np.zeros(self.u.shape, np.float32)
        mask = (1 - ramp(far, 0.85, 1.05)) * ramp(red, top * 0.35, top * 0.75) * lit
        count, label, stats, _ = cv2.connectedComponentsWithStats((mask > 0.35).astype(np.uint8))
        if count > 2:                                                                   # 只留嘴唇本身（張嘴時上下兩片），旁邊的紅點不要
            most = stats[1:, cv2.CC_STAT_AREA].max()
            keep = np.isin(label, [n for n in range(1, count) if stats[n, cv2.CC_STAT_AREA] > most * 0.2]).astype(np.uint8)
            mask = mask * cv2.dilate(keep, np.ones((3, 3), np.uint8))
        return np.clip(cv2.GaussianBlur(mask.astype(np.float32), (0, 0), max(self.gap * 0.018, 0.4)), 0, 1) * sure

    def cheeks(self):
        """兩頰的位置；轉頭時看不到的那一邊淡掉。"""
        out = np.zeros_like(self.u)
        for k, side in ((0, -1), (1, 1)):
            (ex, ey), (mx, my) = self.eyes[k], self.mouth[k]
            seen = float(np.clip(abs(self.nose[0] - ex) / 0.3, 0, 1))
            out = np.maximum(out, self.spot(ex + (mx - ex) * 0.4 + side * 0.16, ey + (my - ey) * 0.52, 0.36, 0.25) * seen)
        return out


def makeup(frame, c):
    entry = registry.ENTRIES[c.item['name']]
    v = {f['key']: registry.value(entry, c.item, f['key']) for f in entry['fields']}
    k = {key: v[key] / 100 * c.strength for key in ('smooth', 'even', 'bright', 'warm', 'shine', 'blush', 'lips', 'eyes')}
    peek = v['peek'] == 'yes' and registry.PEEK
    if not peek and not any(k.values()):
        return frame
    done = frame
    for f in c.faces:
        x0, y0, x1, y1 = f['box']
        side, tall = (x1 - x0) * 0.35, (y1 - y0) * 0.3
        left, top = max(int(x0 - side), 0), max(int(y0 - tall), 0)
        right, bottom = min(int(x1 + side), frame.shape[1]), min(int(y1 + tall), frame.shape[0])
        if x1 - x0 < 24 or right - left < 24 or bottom - top < 24:
            continue
        part = done[top:bottom, left:right]
        size = (right - left, bottom - top)
        scale = min(WORK / (x1 - x0), 1.0)
        small = cv2.resize(part, (max(round(size[0] * scale), 16), max(round(size[1] * scale), 16)), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
        lab = cv2.cvtColor(small, cv2.COLOR_RGB2LAB)                                                # L 0..100
        face = Face(lab, (np.asarray(f['points'], np.float32) - (left, top)) * scale, v['area'] / 100, v['soft'] / 100)
        if peek:
            new = np.dstack([face.skin * 1.0, face.lip * 1.0])
            new = cv2.resize(new.astype(np.float32), size, interpolation=cv2.INTER_LINEAR)
            new = part + (np.float32((255, 0, 160)) - part) * new[..., :1] * 0.6
            lip = cv2.resize(face.lip.astype(np.float32), size, interpolation=cv2.INTER_LINEAR)[..., None] * 0.7
            new = new + (np.float32((255, 210, 0)) - new) * lip
        else:
            more = cv2.cvtColor(paint(lab, face, k, v), cv2.COLOR_LAB2RGB) - small
            new = part + cv2.resize(more, size, interpolation=cv2.INTER_LINEAR) * 255
        if done is frame:
            done = frame.copy()
        done[top:bottom, left:right] = np.clip(new + 0.5, 0, 255).astype(np.uint8)
    return done


def paint(lab, face, k, v):
    """縮小的臉要變成什麼顏色（Lab）。"""
    out, skin, tone = lab.copy(), face.skin, face.tone
    if k['smooth'] or k['even'] or k['shine']:
        gap = face.gap
        fine = cv2.GaussianBlur(lab, (0, 0), max(gap * 0.012, 0.5))                     # 比這更細的是毛孔、髮絲：留著
        flat = guided(guided(fine, max(round(gap * 0.1), 1), 30.0), max(round(gap * 0.07), 1), 12.0)
        out += (flat - fine) * (skin * min(k['smooth'] * 1.15, 1.0))[..., None]
        if k['even']:                                                                   # 顏色往附近皮膚的平均靠，明暗不動
            tiny = cv2.resize(np.dstack([fine[..., 1:] * skin[..., None], skin]), None, fx=0.2, fy=0.2, interpolation=cv2.INTER_AREA)
            tiny = cv2.GaussianBlur(tiny, (0, 0), gap * 0.09)                           # 要很模糊：在更小的圖上做
            around = cv2.resize(tiny[..., :2] / (tiny[..., 2:] + 1e-3), skin.shape[::-1], interpolation=cv2.INTER_LINEAR)
            out[..., 1:] += (around - flat[..., 1:]) * (skin * k['even'] * 0.8)[..., None]
        if k['shine']:
            over = np.clip(fine[..., 0] - tone[0] * 1.12, 0, None)
            out[..., 0] -= over * skin * k['shine'] * 0.7
    if k['bright']:
        level = np.clip(out[..., 0] / 100, 0, 1)
        out[..., 0] += (level ** (1 - 0.35 * k['bright']) - level) * 100 * skin
    if k['warm']:
        out[..., 2] += 12 * k['warm'] * skin
        out[..., 1] += 3 * k['warm'] * skin
    if k['blush']:
        a, b = BLUSH[v['blush_tone']]
        cheek = face.cheeks() * skin * k['blush']
        out[..., 1] += a * cheek
        out[..., 2] += b * cheek
        out[..., 0] -= 3 * cheek
    if k['lips']:
        light, a, b = LIPS[v['lip_tone']]
        amount = face.lip * k['lips']
        out[..., 0] += light * amount                                                   # 唇紋和反光照留，只換顏色
        out[..., 1] += (tone[1] + a - out[..., 1]) * amount * 0.85
        out[..., 2] += (tone[2] + b - out[..., 2]) * amount * 0.85
    if k['eyes']:
        for x, y in face.eyes:
            spot = face.spot(x, y, 0.27, 0.13) * k['eyes']
            level = float((lab[..., 0] * spot).sum() / max(spot.sum(), 1e-6))
            out[..., 0] += (0.35 * (out[..., 0] - level) + 4) * spot
    return np.clip(out, (0, -127, -127), (100, 127, 127)).astype(np.float32)


registry.add('overlay', 'makeup', '美妝磨皮', 'filter', '人像', makeup, use='磨皮、膚色、腮紅、口紅，跟著臉走（偵測到臉才有作用）', dur=3.0, cover='face', hold=True,
             fields=FIELDS, presets=(
                 ('自然', dict(smooth=30, even=25, bright=8, warm=0, shine=20, blush=15, blush_tone='peach', lips=20, lip_tone='bean', eyes=15)),
                 ('上鏡', dict(smooth=55, even=40, bright=18, warm=0, shine=40, blush=30, blush_tone='pink', lips=45, lip_tone='coral', eyes=30)),
                 ('濃妝', dict(smooth=70, even=55, bright=22, warm=0, shine=55, blush=55, blush_tone='rose', lips=80, lip_tone='red', eyes=45))), tags=('磨皮', '美妝', '美顏', '腮紅', '口紅'))
