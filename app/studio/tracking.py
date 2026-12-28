"""跟著畫面裡的一個東西走（給疊素材當標籤用）。自己寫的樣板比對追蹤，只用 numpy／OpenCV 的 matchTemplate，不用模型。

做法（每一格）：
  1 畫面轉灰階、縮到寬 WORK 以內（快，也比較不受雜訊影響）。
  2 在上一格位置周圍 REACH 倍大小的範圍裡，用正規化相關係數（TM_CCOEFF_NORMED）找最像樣板的地方。
  3 分數 ≥ LOCK＝找到：位置更新；分數 ≥ LEARN 時樣板慢慢跟著變（新的佔 RATE），東西轉向、變亮也跟得上。
  4 分數 < LOCK＝跟丟：停在最後的位置不亂跳（lost 加一），下一格繼續在原地找。
不變量（test_tracking.py）：畫面不動＝位置不動；東西平移＝誤差幾個像素內；東西不見＝停在原地；
  位置永遠在畫面內；同輸入同輸出；不改傳進來的畫面。
"""
import numpy as np

WORK = 480          # 追蹤用的畫面寬度上限
REACH = 1.0         # 往四周找多遠（樣板邊長的倍數）
LOCK = 0.55         # 相關係數到這裡才算找到
LEARN = 0.70        # 到這裡才更新樣板
RATE = 0.08         # 樣板更新的比例
MIN_SIDE = 8        # 樣板最小邊長（縮小後的像素）


def gray(frame, k):
    import cv2
    small = frame if k == 1 else cv2.resize(frame, (max(int(frame.shape[1] * k), 1), max(int(frame.shape[0] * k), 1)),
                                            interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float32)


class Follower:
    """box＝(x0, y0, x1, y1)，第一格畫面上的像素座標。update(frame) 回傳 (中心 x, 中心 y, 分數)，單位是原畫面的像素。"""

    def __init__(self, frame, box):
        h, w = frame.shape[:2]
        self.k = min(WORK / w, 1.0)
        x0, y0, x1, y1 = (float(v) * self.k for v in box)
        sw, sh = w * self.k, h * self.k
        bw, bh = max(x1 - x0, MIN_SIDE), max(y1 - y0, MIN_SIDE)
        cx, cy = min(max((x0 + x1) / 2, bw / 2), sw - bw / 2), min(max((y0 + y1) / 2, bh / 2), sh - bh / 2)
        self.size = (int(round(bw)), int(round(bh)))
        self.centre = (cx, cy)
        self.lost, self.score = 0, 1.0
        self.template = self.crop(gray(frame, self.k), cx, cy).copy()

    def crop(self, image, cx, cy):
        bw, bh = self.size
        x0 = int(round(min(max(cx - bw / 2, 0), image.shape[1] - bw)))
        y0 = int(round(min(max(cy - bh / 2, 0), image.shape[0] - bh)))
        return image[y0:y0 + bh, x0:x0 + bw]

    def update(self, frame):
        import cv2
        image = gray(frame, self.k)
        bw, bh = self.size
        cx, cy = self.centre
        rx, ry = int(bw * REACH), int(bh * REACH)
        x0, y0 = int(max(cx - bw / 2 - rx, 0)), int(max(cy - bh / 2 - ry, 0))
        x1, y1 = int(min(cx + bw / 2 + rx, image.shape[1])), int(min(cy + bh / 2 + ry, image.shape[0]))
        window = image[y0:y1, x0:x1]
        if window.shape[0] < bh or window.shape[1] < bw or float(self.template.std()) < 1e-3:
            self.lost += 1
            self.score = 0.0
            return cx / self.k, cy / self.k, 0.0
        scores = cv2.matchTemplate(window, self.template, cv2.TM_CCOEFF_NORMED)
        scores = np.nan_to_num(scores, nan=-1.0, posinf=-1.0, neginf=-1.0)
        _, best, _, at = cv2.minMaxLoc(scores)
        self.score = float(best)
        if best < LOCK:
            self.lost += 1
            return cx / self.k, cy / self.k, self.score
        self.lost = 0
        cx, cy = x0 + at[0] + bw / 2, y0 + at[1] + bh / 2
        self.centre = (cx, cy)
        if best >= LEARN:
            self.template = self.template * (1 - RATE) + self.crop(image, cx, cy) * RATE
        return cx / self.k, cy / self.k, self.score


def place(centre, target, size, where='on', gap=0):
    """標籤（size＝寬高）要擺在哪：centre＝東西的中心、target＝東西的寬高。回傳左上角 (x, y)。"""
    w, h = size
    tw, th = target
    x, y = centre[0] - w / 2, centre[1] - h / 2
    if where == 'above':
        y = centre[1] - th / 2 - gap - h
    elif where == 'below':
        y = centre[1] + th / 2 + gap
    elif where == 'left':
        x = centre[0] - tw / 2 - gap - w
    elif where == 'right':
        x = centre[0] + tw / 2 + gap
    return x, y
