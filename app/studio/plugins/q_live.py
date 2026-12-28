"""直播切片常用的「定格重擊」：畫面甩一下糊掉、晃兩下停住、四周變暗帶色散、對比拉高，讓定格的那一格變成笑點。"""
import math

import cv2
import numpy as np

import registry

SMEAR, WOBBLE = 3, 9                     # 前 3 格甩糊，接著晃到第 9 格停住


def turned(w, h, scale, degrees, dx=0.0, dy=0.0):
    m = cv2.getRotationMatrix2D((w / 2, h / 2), degrees, scale)
    m[:, 2] += (dx * w, dy * h)
    return m


def smear(frame, k):
    """甩一下：放大又轉的過程疊在一起。"""
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (w // 2, h // 2), interpolation=cv2.INTER_AREA)
    total = np.zeros(small.shape, np.float32)
    for n in range(18):
        a = n / 17
        total += cv2.warpAffine(small, turned(w // 2, h // 2, 1.05 + 0.5 * a * (1 - k), 16 * a * (1 - k), 0.05 * a, -0.03 * a), (w // 2, h // 2),
                                borderMode=cv2.BORDER_REFLECT)
    return cv2.resize(np.clip(total / 18 * 1.12, 0, 255).astype(np.uint8), (w, h))


def live_hit(frame, c):
    h, w = frame.shape[:2]
    if c.i < SMEAR:
        return smear(frame, c.i / SMEAR)
    left = max(1 - (c.i - SMEAR) / (WOBBLE - SMEAR), 0.0)              # 還剩多少晃動
    k = c.strength
    m = turned(w, h, 1 + (0.045 + 0.05 * left) * k, (-1.6 + 3.2 * left * math.cos(c.i * 1.9)) * k)
    art = cv2.warpAffine(frame, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    if left:                                                            # 果凍一樣左右波動
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        art = cv2.remap(art, x + left * k * 0.014 * w * np.sin(y / h * 14 + c.i), y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    soft = cv2.resize(cv2.GaussianBlur(cv2.resize(art, (w // 4, h // 4), interpolation=cv2.INTER_AREA), (0, 0), max(w, h) / 220), (w, h))
    base = art.astype(np.float32)
    base += (base - soft) * 0.55 * k                                    # 局部對比：皺眉、髮絲變明顯
    y, x = np.ogrid[-1:1:h * 1j, -1:1:w * 1j]
    far = np.clip((x * x + y * y) / 2, 0, 1).astype(np.float32)[..., None]
    push = max(w, h) * 0.006 * k
    red = cv2.warpAffine(base[..., 0], turned(w, h, 1 + push / max(w, h) * 2, 0), (w, h), borderMode=cv2.BORDER_REFLECT)
    blue = cv2.warpAffine(base[..., 2], turned(w, h, 1 / (1 + push / max(w, h) * 2), 0), (w, h), borderMode=cv2.BORDER_REFLECT)
    base[..., 0], base[..., 2] = red, blue
    edge = np.clip((far - 0.3) * 1.6, 0, 1) * k
    base += (soft - base) * edge                                        # 四角糊掉
    return np.clip(base * (1.06 - far * 0.62 * k), 0, 255).astype(np.uint8)


registry.add('overlay', 'live_hit', '定格重擊', 'fx', '直播切片', live_hit, use='放在定格上：甩一下停住、四周變暗，配一個音效就是笑點', dur=1.4, cover='whole',
             hold=True, tags=('定格', '直播', '卡點', '吐槽'))
