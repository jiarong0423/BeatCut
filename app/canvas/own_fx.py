"""自製畫面特效（素材能自己做就自己做、做完留底）。出片引擎和剪輯台共用同一份。"""
import math

from PIL import Image, ImageChops, ImageDraw, ImageFilter

BURST_SECONDS = 0.9


def gold_burst(image, since):
    """金圈爆開：畫面放大一下再收回，兩圈金光往外擴。只做放大與加亮，不震動（「太多奇怪抖動」）。
    不變量：since 在 0 之前或 BURST_SECONDS 之後原圖不動；大小不變。"""
    if not 0 <= since < BURST_SECONDS:
        return image
    w, h = image.size
    unit, k, cx, cy = w / 1920, since / BURST_SECONDS, w / 2, h * 480 / 1080
    ring = Image.new('RGB', (w, h))
    pen = ImageDraw.Draw(ring)
    for offset, width, level in ((0, 26, 1.0), (-130, 10, 0.6)):
        r = (260 + 900 * (1 - (1 - k) ** 3) + offset) * unit
        tone = tuple(int(c * level * (1 - k) ** 1.5) for c in (255, 205, 90))
        pen.ellipse((cx - r, cy - r, cx + r, cy + r), outline=tone, width=max(round(width * unit), 1))
    out = ImageChops.screen(image.convert('RGB'), ring.filter(ImageFilter.GaussianBlur(4 * unit)))
    z = 1 + 0.17 * math.exp(-since * 11)
    return out.resize((w, h), Image.BICUBIC, box=(cx - cx / z, cy - cy / z, cx + (w - cx) / z, cy + (h - cy) / z))
