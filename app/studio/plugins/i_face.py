"""臉和人的特效（自己寫的公式）：單眼景深、凸透鏡、搞怪變形、打碼、好氣色、閃光小相機、追臉推近。

只用現有的人臉模型（臉框＋兩眼、鼻尖、兩嘴角）和人物遮罩；沒偵測到臉就原樣。
不做瘦臉、大眼、瘦身這類改完像真的修圖；搞怪變形有最小幅度，一眼看得出是特效。
"""
import cv2
import numpy as np

import fxlib
import registry
from _lens import defocus

add = registry.add


def warp(frame, centre, radius, source):
    """只在圓的外接框內反向取樣；source(x, y) 回傳每個像素要抓的來源座標。圓外要保持原樣由 source 保證。"""
    h, w = frame.shape[:2]
    cx, cy = float(centre[0]), float(centre[1])
    x0, x1 = max(int(cx - radius), 0), min(int(cx + radius) + 2, w)
    y0, y1 = max(int(cy - radius), 0), min(int(cy + radius) + 2, h)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return frame
    gx, gy = np.meshgrid(np.arange(x0, x1, dtype=np.float32), np.arange(y0, y1, dtype=np.float32))
    mx, my = source(gx, gy)
    out = frame.copy()
    out[y0:y1, x0:x1] = cv2.remap(frame, mx.astype(np.float32), my.astype(np.float32), cv2.INTER_LINEAR,
                                  borderMode=cv2.BORDER_REPLICATE)
    return out


def bulge(frame, centre, radius, amount):
    """凸透鏡：中心放大 1/(1−amount) 倍，到半徑邊緣接回原圖。amount < 1 時不會折疊。"""
    cx, cy = float(centre[0]), float(centre[1])

    def source(x, y):
        dx, dy = x - cx, y - cy
        t = np.clip(np.hypot(dx, dy) / radius, 0, 1)
        k = 1 - amount * (1 - t * t) ** 2
        return cx + dx * k, cy + dy * k

    return warp(frame, (cx, cy), radius, source)


def lens(frame, c):
    if c.get('target', 'face') == 'back':
        out = fxlib.apply('barrel', frame, 0.0, {'k': 0.1 + 0.3 * c.strength})
        if c.mask is None:
            return out
        keep = c.mask[..., None]
        return np.clip(out + (frame.astype(np.float32) - out) * keep + 0.5, 0, 255).astype(np.uint8)
    for f in c.faces:
        x0, y0, x1, y1 = f['box']
        frame = bulge(frame, f['points'][2], (y1 - y0) * 0.95, 0.35 + 0.25 * c.strength)
    return frame


def big_mouth(frame, c):
    for f in c.faces:
        right, left = f['points'][3], f['points'][4]
        width = float(np.hypot(*(left - right)))
        if width > 6:
            frame = bulge(frame, (right + left) / 2, width * 1.4, 0.42 + 0.2 * c.strength)
    return frame


def eye_apart(frame, c):
    """兩眼沿著兩眼連線各往外搬（局部平移變形）：內圈整塊搬走，外圈平順接回。"""
    for f in c.faces:
        right, left = f['points'][0], f['points'][1]
        gap = float(np.hypot(*(left - right)))
        if gap < 8:
            continue
        axis = (left - right) / gap
        delta = gap * (0.16 + 0.09 * c.strength)            # 眼距變成 1.34～1.5 倍
        inner = gap * 0.28
        outer = inner + delta * 2.0                          # 過渡帶夠寬，取樣不會折回去
        for eye, sign in ((right, -1), (left, 1)):
            move = axis * sign * delta
            target = eye + move

            def source(x, y, move=move, target=target):
                w = np.clip((outer - np.hypot(x - target[0], y - target[1])) / (outer - inner), 0, 1)
                w = w * w * (3 - 2 * w)
                return x - move[0] * w, y - move[1] * w

            frame = warp(frame, target, outer, source)
    return frame


def face_mosaic(frame, c):
    """臉的橢圓內整塊打格子（不做半透明，才不會透出原臉）。"""
    for f in c.faces:
        x0, y0, x1, y1 = f['box']
        cover = fxlib.face_mask(frame.shape[:2], [f['box']], 1.15, 0.05) > 0.5
        ys, xs = np.nonzero(cover)
        if not len(ys):
            continue
        top, bottom, left, right = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        part = frame[top:bottom, left:right]
        block = max(int((x1 - x0) * (0.07 + 0.07 * c.strength)), 4)
        small = cv2.resize(part, (max(part.shape[1] // block, 1), max(part.shape[0] // block, 1)), interpolation=cv2.INTER_AREA)
        blocks = cv2.resize(small, (part.shape[1], part.shape[0]), interpolation=cv2.INTER_NEAREST)
        out = frame.copy()
        out[top:bottom, left:right] = np.where(cover[top:bottom, left:right, None], blocks, part)
        frame = out
    return frame


def good_look(frame, c):
    """好氣色：膚色的地方柔一點、亮一點，兩頰加腮紅。"""
    for f in c.faces:
        x0, y0, x1, y1 = f['box']
        pad = (x1 - x0) * 0.2
        left, top = max(int(x0 - pad), 0), max(int(y0 - pad), 0)
        right, bottom = min(int(x1 + pad), frame.shape[1]), min(int(y1 + pad), frame.shape[0])
        if right - left < 16 or bottom - top < 16:
            continue
        part = frame[top:bottom, left:right]
        small = cv2.resize(part, (max(part.shape[1] // 2, 8), max(part.shape[0] // 2, 8)), interpolation=cv2.INTER_AREA)
        smooth = cv2.resize(cv2.bilateralFilter(small, 9, 40, 7), (part.shape[1], part.shape[0])).astype(np.float32)
        ycc = cv2.cvtColor(part, cv2.COLOR_RGB2YCrCb)
        skin = cv2.inRange(ycc, (40, 133, 77), (255, 180, 135)).astype(np.float32) / 255
        face = fxlib.face_mask(part.shape[:2], [(x0 - left, y0 - top, x1 - left, y1 - top)], 1.05, 0.3)
        weight = (cv2.GaussianBlur(skin, (0, 0), 3) * face * (0.4 + 0.35 * c.strength))[..., None]
        out = part + (smooth + 10 * c.strength - part) * weight
        right_eye, left_eye = f['points'][0], f['points'][1]
        gap = max(float(np.hypot(*(left_eye - right_eye))), 8.0)
        axis = (left_eye - right_eye) / gap
        gy, gx = np.mgrid[0:part.shape[0], 0:part.shape[1]].astype(np.float32)
        for eye, corner, sign in ((right_eye, f['points'][3], -1), (left_eye, f['points'][4], 1)):
            cheek = eye + (corner - eye) * 0.55 + axis * sign * gap * 0.2 - (left, top)
            blush = np.exp(-((gx - cheek[0]) ** 2 + (gy - cheek[1]) ** 2) / (2 * (gap * 0.2) ** 2))
            alpha = (blush * face * 0.24 * c.strength)[..., None]
            out = out + (np.array((232, 96, 112), np.float32) - out) * alpha
        frame = frame.copy()
        frame[top:bottom, left:right] = np.clip(out + 0.5, 0, 255).astype(np.uint8)
    return frame


def lens_dof(frame, c):
    """單眼景深：只有背景進圓盤散景（背景顏色和背景權重用同一個核模糊再相除，人的顏色不會暈出來），亮點放大成光斑。"""
    if c.mask is None:
        return frame
    return defocus(frame, c.mask, max(int(round(max(frame.shape[1] // 2, 2) * (0.006 + 0.014 * c.strength))), 2), 3.0)


def flash_cam(frame, c):
    """閃光小相機：主體像被閃光燈打亮、背景壓暗一點、亮部柔光、偏冷白、加一點銳利。沒有人就以畫面中央當主體。"""
    h, w = frame.shape[:2]
    s = c.strength
    if c.mask is None:
        gy, gx = np.ogrid[0:h, 0:w]
        subject = np.clip(1.4 - np.hypot((gx - w / 2) / (w / 2), (gy - h / 2) / (h / 2)) * 1.2, 0, 1).astype(np.float32)
    else:
        edge = max(w // 320, 1) * 2 + 1                       # 遮罩先往內收再羽化，打亮才不會在人外圈鑲一道白邊
        subject = cv2.erode(c.mask, np.ones((edge, edge), np.uint8))
    subject = cv2.GaussianBlur(subject, (0, 0), max(w / 640, 0.8))[..., None]
    f = frame.astype(np.float32) / 255
    lit = np.clip((f ** (1 - 0.22 * s) - 0.5) * (1 + 0.1 * s) + 0.5, 0, 1)
    out = lit * subject + f * (1 - 0.18 * s) * (1 - subject)
    glow = np.clip(out - 0.72, 0, 1)
    glow = cv2.resize(cv2.GaussianBlur(cv2.resize(glow, (max(w // 8, 2), max(h // 8, 2))), (0, 0), max(w / 640, 1)), (w, h))
    out = 1 - (1 - out) * (1 - glow * 0.9 * s)
    out = out * np.array((1 - 0.02 * s, 1.0, 1 + 0.04 * s), np.float32)
    out = out + (out - cv2.GaussianBlur(out, (0, 0), 1.2)) * 0.6 * s
    return np.clip(out * 255 + 0.5, 0, 255).astype(np.uint8)


def face_punch(frame, c):
    """追臉推近：八格內推到位，鏡頭中心跟著最大那張臉（位置已逐格平滑），不露出畫面邊。"""
    if not c.faces:
        return frame
    nose = max(c.faces, key=lambda f: (f['box'][2] - f['box'][0]) * (f['box'][3] - f['box'][1]))['points'][2]
    h, w = frame.shape[:2]
    k = min((c.i + 1) / 8, 1.0)
    zoom = 1 + (0.15 + 0.3 * c.strength) * (1 - (1 - k) ** 3)
    cx = min(max(float(nose[0]), w / (2 * zoom)), w - w / (2 * zoom))
    cy = min(max(float(nose[1]), h / (2 * zoom)), h - h / (2 * zoom))
    matrix = np.array([[zoom, 0, w / 2 - zoom * cx], [0, zoom, h / 2 - zoom * cy]], np.float32)
    return cv2.warpAffine(frame, matrix, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


add('overlay', 'lens_dof', '單眼景深', 'fx', '人物背景', lens_dof, use='人清楚、背景散景（要有人或自己的影片）', dur=3.0,
    cover='matte', hold=True)
for key, name, use, fn in (
        ('face_lens', '凸透鏡', '臉放大鼓起來，或只扭背景', lens),
        ('eye_apart', '眼距分開', '搞怪：兩眼往外搬', eye_apart),
        ('big_mouth', '大嘴', '搞怪：嘴巴放大', big_mouth),
        ('face_mosaic', '臉部打碼', '遮掉臉；偵測不到臉的格子遮不到，出片後看一遍', face_mosaic),
        ('good_look', '好氣色', '膚色柔亮加腮紅', good_look)):
    add('overlay', key, name, 'fx', '臉部', fn, use=use + '（偵測到臉才有作用）', dur=3.0, cover='face', hold=True,
        fields=[registry.field('target', '套到', 'select', 'face', options=(('face', '臉上'), ('back', '只扭背景')))]
        if key == 'face_lens' else ())
add('overlay', 'flash_cam', '閃光小相機', 'filter', '人像', flash_cam, use='暗臉打亮、背景壓一點、柔光偏冷白', dur=3.0,
    cover='matte', hold=True)
registry.shelve('flash_cam', 'filter', '相機模擬')
add('overlay', 'face_punch', '追臉推近', 'motion', '鏡頭動作', face_punch, use='講到重點時推到臉上（偵測到臉才有作用）', dur=2.0,
    cover='face', hold=True)
