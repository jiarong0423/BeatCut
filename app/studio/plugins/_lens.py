"""鏡頭散景：只有背景糊，人和畫面邊緣不會暈色。單眼景深、相機調光共用。"""
import cv2
import numpy as np


def defocus(frame, mask, share, glow=0.0):
    """share＝光斑半徑佔半張圖寬度的幾分之幾（算在縮一半的圖上，大圖小圖看起來一樣）；glow＝亮點放大多少。
    背景顏色和背景權重用同一個核模糊再相除，人的顏色不會暈出來。"""
    h, w = frame.shape[:2]
    size = (max(w // 2, 2), max(h // 2, 2))
    small = cv2.resize(frame, size, interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    person = cv2.resize(mask, size)
    back = np.clip(1 - cv2.dilate(person, np.ones((3, 3), np.uint8)), 0, 1)
    linear = small ** 2.2
    bright = np.clip((small.max(axis=2) - 0.78) / 0.2, 0, 1)
    boosted = linear * (1 + glow * bright)[..., None]
    radius = share if isinstance(share, int) else share * size[0]
    reach = int(np.ceil(radius))
    gy, gx = np.mgrid[-reach:reach + 1, -reach:reach + 1]
    disc = np.clip(radius + 0.5 - np.hypot(gx, gy), 0, 1).astype(np.float32)
    disc /= disc.sum()
    colour = cv2.filter2D(boosted * back[..., None], -1, disc)
    amount = cv2.filter2D(back, -1, disc)[..., None]
    blurred = np.where(amount > 0.02, colour / np.maximum(amount, 0.02), linear)
    blurred = cv2.resize((np.clip(blurred, 0, 1) ** (1 / 2.2) * 255).astype(np.float32), (w, h))
    keep = mask[..., None]
    return np.clip(frame * keep + blurred * (1 - keep) + 0.5, 0, 255).astype(np.uint8)
