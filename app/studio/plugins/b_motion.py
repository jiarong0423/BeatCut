"""鏡頭動作：每個動作是一條曲線 (t, 秒) → (放大, 左右, 上下, 角度)。位移是畫面寬高的比例。
不變量：永遠放大到蓋住整個畫面（不露黑邊）；臉的四角在任何時刻都留在畫面裡（不行就降幅度）。
"""
import math

import cv2
import numpy as np

import registry


def pose(curve, t, sec, strength, width, height):
    """該時刻的仿射矩陣（原圖座標 → 畫面座標）。放大倍率自動補到不露邊。"""
    scale, dx, dy, deg = curve(t, sec)
    scale, dx, dy, deg = 1 + (scale - 1) * strength, dx * strength, dy * strength, deg * strength
    a = math.radians(deg)
    cos, sin = abs(math.cos(a)), abs(math.sin(a))
    need = max(cos + sin * height / width + 2 * abs(dx) * cos + 2 * abs(dy) * sin * height / width,
               cos + sin * width / height + 2 * abs(dy) * cos + 2 * abs(dx) * sin * width / height)
    scale = max(scale, need, 1.0)
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), deg, scale)
    matrix[0, 2] += dx * width
    matrix[1, 2] += dy * height
    return matrix


def register(key, name, use, curve, dur=1.5):
    def run(frame, c, strength):
        h, w = frame.shape[:2]
        return cv2.warpAffine(frame, pose(curve, c.t, c.sec, strength, w, h), (w, h), flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_REFLECT)

    def safe(faces, strength, size):
        width, height = size
        corners = np.array([[x, y, 1] for x0, y0, x1, y1 in faces for x in (x0, x1) for y in (y0, y1)], np.float64)
        for k in range(25):
            moved = corners @ pose(curve, k / 24, k / 8, strength, width, height).T
            if (moved[:, 0] < 0).any() or (moved[:, 0] > width).any() or (moved[:, 1] < 0).any() or (moved[:, 1] > height).any():
                return False
        return True

    registry.add('motion', key, name, 'motion', '鏡頭動作', run, use=use, dur=dur, safe=safe)


def beat(t, sec):
    phase = sec % 1.0
    return (1 + 0.09 * math.exp(-phase * 14) + 0.06 * math.exp(-abs(phase - 0.22) * 18), 0, 0, 0)


register('heartbeat', '心跳', '緊張、期待揭曉', beat, 3.0)
register('snap_zoom', '急推', '關鍵詞砸下來', lambda t, s: (1 + 0.22 * min(t * 5, 1) ** 0.5, 0, 0, 0), 1.0)
register('pull_out', '拉遠', '從細節拉回全貌', lambda t, s: (1.22 - 0.22 * (1 - (1 - t) ** 3), 0, 0, 0), 1.5)
register('pan_right', '向右移', '橫向帶看清單', lambda t, s: (1.14, 0.06 - 0.12 * t, 0, 0), 3.0)
register('pan_left', '向左移', '橫向帶看清單', lambda t, s: (1.14, -0.06 + 0.12 * t, 0, 0), 3.0)
register('tilt_up', '向上移', '由下往上帶出標題', lambda t, s: (1.14, 0, -0.06 + 0.12 * t, 0), 3.0)
register('spin_in', '旋轉進場', '換大章節', lambda t, s: (1 + 0.5 * (1 - t) ** 3, 0, 0, -18 * (1 - t) ** 3), 1.0)
register('pendulum', '鐘擺', '俏皮、猶豫', lambda t, s: (1.04, 0, 0, 2.6 * math.sin(s * 2 * math.pi * 0.8)), 3.0)
register('bounce', '彈跳', '可愛、節奏感',
         lambda t, s: (1.06, 0, -0.035 * abs(math.sin(s * math.pi * 2.2)) * math.exp(-t * 1.2), 0), 1.5)
register('drunk', '暈眩', '搞不清楚、頭昏',
         lambda t, s: (1.08, 0.015 * math.sin(s * 2.1), 0.015 * math.cos(s * 1.7), 1.4 * math.sin(s * 1.3)), 3.0)
register('beat_zoom', '節拍放大', '卡點、快節奏',
         lambda t, s: (1 + 0.1 * math.exp(-(s % 0.5) * 16), 0, 0, 0), 3.0)
