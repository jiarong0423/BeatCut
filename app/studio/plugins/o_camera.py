"""相機調光：填現場亮度、ISO、光圈、快門、焦距、距離，畫面照真的相機會拍出來的樣子變亮變暗、背景變糊。

亮度：相機設定對應的曝光值＝log2(光圈²×快門分母)−log2(ISO/100)；現場亮度比它高幾級，畫面就亮幾級（在線性光裡乘 2 的幾次方）。
景深：全片幅（寬 36 mm）的光斑直徑＝焦距²÷(光圈×(距離−焦距))×背景離人÷(距離＋背景離人)；只糊背景，沒有人就只調亮度。
影片已經拍好，所以把原本的畫面當成「曝光剛好、背景清楚」來算；腳架和手震只提醒，不會真的把畫面弄晃。
"""
import math

import cv2
import numpy as np

import registry
from _lens import defocus

SENSOR = 36.0            # 全片幅長邊 mm
MOST_STOPS, MOST_BLUR = 6.0, 0.06
FIELDS = (
    registry.field('ev', '現場亮度 EV（大晴天 15、陰天 12、室內 7）', 'number', 13.5, -4, 20, 0.1),
    registry.field('iso', 'ISO', 'number', 100, 25, 102400, 1, log=True),
    registry.field('aperture', '光圈 f/', 'number', 3.5, 0.95, 32, 0.05, log=True),
    registry.field('shutter', '快門 1/幾秒（1/800 就填 800）', 'number', 800, 0.03, 16000, 0.01, log=True),
    registry.field('focal', '焦距 mm', 'number', 85, 8, 600, 1, log=True),
    registry.field('distance', '離人幾公尺', 'number', 4.5, 0.2, 100, 0.1, log=True),
    registry.field('behind', '背景在人後面幾公尺', 'number', 10, 0, 1000, 0.5),
    registry.field('grow', '人的遮罩往外（負的＝往內）', 'number', 0, -100, 100, 1),
    registry.field('soft', '遮罩邊緣柔和', 'number', 0, 0, 100, 1),
    registry.field('auto', '亮度', 'select', 'no', options=(('no', '照上面的數值變亮變暗'), ('yes', '固定不變，只變背景模糊'))),
    registry.field('tripod', '拍法', 'select', 'no', options=(('no', '手持'), ('yes', '用腳架'))),
    registry.field('peek', '看遮罩（只在預覽，出片不會有）', 'select', 'no', options=(('no', '關'), ('yes', '開'))),
)


def stops(v):
    """畫面要亮幾級（負的＝變暗）。"""
    if v['auto'] == 'yes':
        return 0.0
    got = v['ev'] - math.log2(v['aperture'] ** 2 * v['shutter']) + math.log2(v['iso'] / 100)
    return min(max(got, -MOST_STOPS), MOST_STOPS)


def blur(v):
    """背景光斑的直徑佔畫面長邊的幾分之幾。"""
    near, far = v['distance'] * 1000, v['behind'] * 1000
    disc = v['focal'] ** 2 / (v['aperture'] * max(near - v['focal'], 1.0)) * far / (near + far)
    return min(disc / SENSOR, MOST_BLUR)


def trimmed(mask, grow, soft):
    """人的遮罩往外撐或往內收、邊緣變柔（都照畫面大小算，大圖小圖一樣）。"""
    unit = max(mask.shape[:2]) / 1920
    reach = round(abs(grow) / 100 * 24 * unit)
    if reach:
        mask = (cv2.dilate if grow > 0 else cv2.erode)(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (reach * 2 + 1, reach * 2 + 1)))
    return cv2.GaussianBlur(mask, (0, 0), soft / 100 * 20 * unit) if soft * unit > 1 else mask


def camera_light(frame, c):
    entry = registry.ENTRIES[c.item['name']]
    v = {f['key']: registry.value(entry, c.item, f['key']) for f in entry['fields']}
    h, w = frame.shape[:2]
    mask = None if c.mask is None else trimmed(c.mask, v['grow'], v['soft'])
    if v['peek'] == 'yes' and registry.PEEK:
        return frame if mask is None else np.clip(frame + (np.float32((255, 0, 160)) - frame) * mask[..., None] * 0.6, 0, 255).astype(np.uint8)
    gain = 2 ** (stops(v) * c.strength)
    if abs(gain - 1) > 0.005:
        table = np.clip((np.arange(256) / 255) ** 2.2 * gain, 0, 1) ** (1 / 2.2)
        frame = cv2.LUT(np.ascontiguousarray(frame), np.round(table * 255).astype(np.uint8))
    size = blur(v) * c.strength * max(h, w)                  # 光斑直徑幾個像素
    return frame if mask is None or size < 2 else defocus(frame, mask, size / 2 / w, 1.0)


registry.add('overlay', 'camera_light', '相機調光', 'filter', '相機模擬', camera_light, use='照 ISO、光圈、快門、焦距調亮暗和背景虛化，可貼上參數', dur=3.0,
             cover='matte', hold=True, fields=FIELDS, tags=('調光', '曝光', '景深'))
