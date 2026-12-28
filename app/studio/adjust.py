"""剪輯台的調節面板（照剪映 Adjustment）：亮度、對比、飽和、曝光、色溫、色調、亮部、陰影、鮮豔、銳化。

全部是自己寫的公式，整個畫面一起調（含人）。值 -100..100（銳化 0..100），0＝不動。
存法：state['adjust'] = {單元或 '*': {欄位: 值}}。單元＝某一鏡、章節卡或自己的影片，切開、排序、變速都跟著走；
'*'＝整支；某一鏡有自己的設定就整組蓋掉 '*'（空的 {} 代表這一鏡不調）。
"""
import subprocess

import numpy as np

FIELDS = (   # (欄位, 中文, 最小, 最大)；順序照剪映
    ('brightness', '亮度', -100, 100), ('contrast', '對比', -100, 100), ('saturation', '飽和度', -100, 100),
    ('exposure', '曝光', -100, 100), ('temperature', '色溫', -100, 100), ('tint', '色調', -100, 100),
    ('highlights', '亮部', -100, 100), ('shadows', '陰影', -100, 100), ('vibrance', '鮮豔度', -100, 100),
    ('sharpen', '銳化', 0, 100),
)


def catalog():
    return [{'key': key, 'name': name, 'min': low, 'max': high} for key, name, low, high in FIELDS]


def clean(values):
    """整理一組調節值：只收認得的欄位與範圍，拿掉 0。"""
    if not isinstance(values, dict):
        raise ValueError('調節要是 {欄位: 值}')
    limits = {key: (name, low, high) for key, name, low, high in FIELDS}
    out = {}
    for key, value in values.items():
        if key not in limits:
            raise ValueError(f'沒有這個調節欄位：{key}（有 {"、".join(limits)}）')
        name, low, high = limits[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f'{name}要在 {low} 到 {high}')
        if round(value):
            out[key] = int(round(value))
    return out


def effective(adjust, unit):
    """這個單元實際套用的值。"""
    adjust = adjust or {}
    return adjust[unit] if unit in adjust else adjust.get('*', {})


def tables(values):
    """逐色版的對照表（256×1×3）：曝光→色溫色調→亮度→對比→陰影→亮部。每一步都單調，不會反轉明暗。"""
    s = {key: values.get(key, 0) / 100 for key, *_ in FIELDS}
    x = np.repeat(np.arange(256, dtype=np.float64)[:, None] / 255, 3, axis=1)
    x *= 2 ** s['exposure']
    x *= np.array([1 + 0.2 * s['temperature'], 1 - 0.2 * s['tint'], 1 - 0.2 * s['temperature']])
    x += 0.25 * s['brightness']
    x = (x - 0.5) * (1 + 0.6 * s['contrast']) + 0.5
    x = np.clip(x, 0, 1)
    x += 0.25 * s['shadows'] * np.clip(1 - 2 * x, 0, 1) ** 2
    x += 0.25 * s['highlights'] * np.clip(2 * x - 1, 0, 1) ** 2
    return np.clip(x * 255 + 0.5, 0, 255).astype(np.uint8)[:, None, :]


def apply(frame, values, table=None, scale=1.0):
    """一格 RGB。values 全 0 就原樣回傳。scale＝這張圖是畫布的幾倍大（即時預覽是小圖，銳化的範圍要跟著縮）。"""
    if not values:
        return frame
    import cv2
    out = cv2.LUT(np.ascontiguousarray(frame), tables(values) if table is None else table)
    saturation, vibrance = values.get('saturation', 0) / 100, values.get('vibrance', 0) / 100
    if saturation or vibrance:
        gray = cv2.cvtColor(cv2.cvtColor(out, cv2.COLOR_RGB2GRAY), cv2.COLOR_GRAY2RGB)
        if saturation:
            out = cv2.addWeighted(out, 1 + saturation, gray, -saturation, 0)
        if vibrance:                                        # 越淡的顏色加得越多，已經很飽和的幾乎不動
            chroma = (out.max(axis=2).astype(np.float32) - out.min(axis=2)) / 255
            factor = (1 + vibrance * (1 - chroma))[..., None]
            out = np.clip(gray + (out.astype(np.float32) - gray) * factor + 0.5, 0, 255).astype(np.uint8)
    if values.get('sharpen'):
        soft = cv2.GaussianBlur(out, (0, 0), max(1.5 * scale, 0.3))
        amount = 1.5 * values['sharpen'] / 100
        out = cv2.addWeighted(out, 1 + amount, soft, -amount, 0)
    return out


def render(source, out, values, encode, k=1.0):
    """整支畫面（畫布大小、30fps）套調節，寫成 out。k＝這個畫面是正常畫布的幾倍大（長片的預覽片比較小）。"""
    import fx                                               # 用到才匯入：濾鏡外掛也匯入本檔
    table = tables(values)
    encoder = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s',
                                f'{fx.W}x{fx.H}', '-r', str(fx.FPS), '-i', '-', *encode, str(out)], stdin=subprocess.PIPE)
    try:
        for frame in fx.read_frames(source):
            encoder.stdin.write(apply(frame, values, table, k).tobytes())
        encoder.stdin.close()
        if encoder.wait(timeout=1800):
            raise RuntimeError('調節編碼失敗')
    finally:
        if encoder.poll() is None:
            encoder.kill()
