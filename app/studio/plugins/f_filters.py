"""濾鏡：一組調色配方（跟調節面板同一套公式＋分離色調），整個畫面套用（含人，跟剪映一樣）。"""
import cv2
import numpy as np

import adjust
import registry


def recipe(adjust_values, shadows=(0, 0, 0), highlights=(0, 0, 0), fade=0.0, mono=False):
    """shadows／highlights：暗部、亮部各加的 RGB 量；fade：黑位抬高。"""
    base = adjust.tables(adjust_values)
    tone = np.arange(256, dtype=np.float32) / 255
    dark, light = (1 - tone) ** 2, tone ** 2
    lut = np.empty((1, 256, 3), np.uint8)
    for ch in range(3):
        out = tone * 255 + dark * shadows[ch] + light * highlights[ch]
        out = fade * 255 + out * (1 - fade)
        lut[0, :, ch] = np.clip(np.maximum.accumulate(out), 0, 255).round()

    def run(frame, c):
        out = adjust.apply(frame, adjust_values, base)
        if mono:
            out = cv2.cvtColor(cv2.cvtColor(out, cv2.COLOR_RGB2GRAY), cv2.COLOR_GRAY2RGB)
        return cv2.LUT(out, lut)
    return run


FILTERS = (   # (代號, 名稱, 分類, 適用情境, 配方)
    ('clear', '清晰', '基礎', '畫面變銳利', recipe({'contrast': 14, 'sharpen': 55, 'vibrance': 20})),
    ('bright', '透亮', '基礎', '畫面偏暗時', recipe({'exposure': 14, 'shadows': 30, 'saturation': 6})),
    ('warm_sun', '暖陽', '基礎', '溫暖、生活感', recipe({'temperature': 28, 'brightness': 6, 'saturation': 8}, highlights=(10, 4, -8))),
    ('cool', '冷調', '基礎', '理性、科技', recipe({'temperature': -30, 'contrast': 8}, shadows=(-6, 0, 14))),
    ('teal_orange', '青橙電影', '電影', '電影感、人像', recipe({'contrast': 16, 'saturation': 6}, shadows=(-22, 6, 26), highlights=(22, 6, -22))),
    ('film', '膠片', '電影', '紀實、回顧', recipe({'contrast': -8, 'saturation': -10, 'temperature': 8}, shadows=(4, 8, 6), highlights=(6, 2, -8), fade=0.06)),
    ('black_gold', '黑金', '電影', '質感、榜首', recipe({'saturation': -55, 'contrast': 28, 'temperature': 40}, shadows=(-10, -12, -14), highlights=(26, 8, -30))),
    ('cyberpunk', '賽博龐克', '電影', '科技夜景', recipe({'saturation': 30, 'contrast': 18, 'tint': 26}, shadows=(-10, -14, 40), highlights=(30, -12, 22))),
    ('japanese', '日系', '清新', '清爽、日常', recipe({'exposure': 14, 'contrast': -18, 'saturation': -8, 'temperature': -8}, shadows=(10, 18, 22), fade=0.08)),
    ('cream', '奶油', '清新', '柔和、甜', recipe({'brightness': 8, 'contrast': -16, 'temperature': 18, 'saturation': -6}, highlights=(8, 4, -6), fade=0.07)),
    ('sakura', '櫻花粉', '清新', '少女感', recipe({'tint': 22, 'brightness': 8, 'contrast': -10}, shadows=(14, 0, 14), highlights=(10, -2, 6))),
    ('forest', '森系', '清新', '戶外、植物', recipe({'saturation': -10, 'temperature': -6, 'contrast': 4}, shadows=(-6, 12, -2), highlights=(-4, 8, -8), fade=0.05)),
    ('hk', '港風', '復古', '老電影、夜市', recipe({'contrast': 20, 'saturation': 14, 'temperature': 14}, shadows=(8, -10, -4), highlights=(10, 8, -20), fade=0.04)),
    ('sunset', '夕陽', '復古', '傍晚、收尾', recipe({'temperature': 40, 'exposure': -6, 'saturation': 14}, shadows=(10, -6, 10), highlights=(24, 4, -26))),
    ('old_photo', '老照片', '復古', '很久以前', recipe({'contrast': -6}, shadows=(18, 8, -6), highlights=(16, 4, -30), fade=0.09, mono=True)),
    ('faded', '褪色', '復古', '淡淡的回憶', recipe({'saturation': -40, 'contrast': -20}, fade=0.14)),
    ('food', '美食', '氛圍', '食物、暖色物件', recipe({'saturation': 26, 'temperature': 16, 'exposure': 6, 'sharpen': 30})),
    ('grey_premium', '高級灰', '氛圍', '沉穩、商務', recipe({'saturation': -48, 'contrast': 10, 'temperature': -6}, fade=0.05)),
    ('morandi', '莫蘭迪', '氛圍', '低飽和、安靜', recipe({'saturation': -35, 'contrast': -14, 'brightness': 4}, shadows=(10, 8, 6), fade=0.08)),
    ('bw', '黑白', '黑白', '嚴肅、回顧', recipe({'contrast': 6}, mono=True)),
    ('bw_hard', '高反差黑白', '黑白', '強烈、衝突', recipe({'contrast': 45, 'sharpen': 30}, mono=True)),
    ('bw_soft', '柔黑白', '黑白', '溫柔回憶', recipe({'contrast': -20, 'brightness': 8}, fade=0.08, mono=True)),
)



def bloom(frame, amount, threshold=170):
    """亮部往外暈開（濾色疊回去）。範圍跟著畫面寬度，縮圖和 1080p 看起來一樣。"""
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (max(w // 4, 2), max(h // 4, 2)), interpolation=cv2.INTER_AREA).astype(np.float32)
    bright = np.clip((small - threshold) / (255 - threshold), 0, 1) * small
    halo = cv2.resize(cv2.GaussianBlur(bright, (0, 0), max(w / 4 / 90, 0.6)), (w, h), interpolation=cv2.INTER_LINEAR)
    out = 255 - (255 - frame.astype(np.float32)) * (1 - halo * amount / 255)
    return np.clip(out, 0, 255).astype(np.uint8)


Y2K = recipe({'temperature': -22, 'contrast': -6, 'saturation': -8, 'exposure': 8, 'sharpen': 35},
             shadows=(4, 8, 20), highlights=(-4, 2, 10), fade=0.06)
DUSK = recipe({'exposure': -12, 'temperature': -34, 'contrast': 14, 'saturation': -8, 'tint': 14},
              shadows=(-6, -2, 34), highlights=(22, 4, 10), fade=0.04)
WINTER = recipe({'temperature': -36, 'saturation': -18, 'brightness': 6, 'contrast': -8},
                shadows=(2, 8, 18), highlights=(-6, 0, 8), fade=0.08)
FLASH = recipe({'contrast': 18, 'temperature': -10, 'saturation': -4, 'sharpen': 30})


def y2k(frame, c):
    """早期數位相機：偏冷、黑位抬高、亮部暈開、細顆粒。"""
    out = bloom(Y2K(frame, c), 0.45)
    h, w = out.shape[:2]
    grain = c.rng(c.i).integers(-7, 8, (max(h // 2, 2), max(w // 2, 2)), dtype=np.int16)
    grain = cv2.resize(grain.astype(np.float32), (w, h), interpolation=cv2.INTER_NEAREST)[..., None]
    return np.clip(out + grain, 0, 255).astype(np.uint8)


def dusk_cool(frame, c):
    return bloom(DUSK(frame, c), 0.25)


def winter_blue(frame, c):
    return bloom(WINTER(frame, c), 0.35, 150)


def night_flash(frame, c):
    """夜景閃光燈：中間打亮、四周掉光。"""
    out = FLASH(frame, c)
    h, w = out.shape[:2]
    y, x = np.ogrid[0:h, 0:w]
    far = ((x - w / 2) / (w * 0.62)) ** 2 + ((y - h * 0.52) / (h * 0.66)) ** 2
    gain = np.clip(1.22 - 0.78 * far, 0.42, 1.22).astype(np.float32)[..., None]
    return np.clip(out * gain, 0, 255).astype(np.uint8)


def star_glint(frame, c):
    """星芒：只在孤立的小亮點（燈、反光）上拉十字光，最多十二個。文字和大片白色不算。"""
    h, w = frame.shape[:2]
    grey = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
    count, _, stats, centres = cv2.connectedComponentsWithStats((grey > 222).astype(np.uint8))
    limit, found = max(w // 70, 3), []
    for i in range(1, count):
        x, y, bw, bh, area = stats[i]
        if max(bw, bh) > limit or area < max(w * w // 400000, 2):
            continue
        around = grey[max(y - 2 * limit, 0):y + bh + 2 * limit, max(x - 2 * limit, 0):x + bw + 2 * limit]
        if float(np.median(around)) < 120 and float((around > 222).mean()) < 0.06:      # 周圍要夠暗、夠乾淨
            found.append((int(area), int(centres[i][0]), int(centres[i][1])))
    rays = np.zeros((h, w), np.float32)
    length = max(w // 22, 6)
    for _, x, y in sorted(found, reverse=True)[:12]:
        for dx, dy in ((1, 0), (0, 1)):
            for step in range(8, 0, -1):
                reach = length * step // 8
                cv2.line(rays, (x - dx * reach, y - dy * reach), (x + dx * reach, y + dy * reach),
                         255 * (1 - step / 9) ** 1.3, max(w // 900, 1), cv2.LINE_AA)
        cv2.circle(rays, (x, y), max(w // 300, 1), 255, -1, cv2.LINE_AA)
    rays = cv2.GaussianBlur(rays, (0, 0), max(w / 1400, 0.5))[..., None]
    out = 255 - (255 - frame.astype(np.float32)) * (1 - np.clip(rays, 0, 255) / 255)
    return np.clip(out, 0, 255).astype(np.uint8)


def auto_enhance(frame, c):
    """智能優化：黑白點拉開一些、色偏往中性修三成、顏色略提。幅度刻意保守，避免每格忽明忽暗。"""
    small = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA).astype(np.float32)
    low, high = np.percentile(small.mean(axis=2), (1, 99))
    low = min(float(low), 30.0)
    gain = float(np.clip(235.0 / max(float(high) - low, 1.0), 1.0, 1.25))
    means = small.reshape(-1, 3).mean(axis=0)
    balance = 1 + (float(means.mean()) / np.maximum(means, 1) - 1) * 0.3
    out = np.clip((frame.astype(np.float32) - low) * gain * np.clip(balance, 0.9, 1.1), 0, 255).astype(np.uint8)
    return adjust.apply(out, {'vibrance': 14, 'sharpen': 20}, adjust.tables({'vibrance': 14, 'sharpen': 20}))


def fog(frame, c):
    """起霧：整片提亮發白，上方較濃。"""
    h, w = frame.shape[:2]
    soft = cv2.GaussianBlur(frame, (0, 0), max(w / 420, 0.6)).astype(np.float32)
    thick = np.linspace(0.46, 0.22, h, dtype=np.float32)[:, None, None]
    return np.clip(soft * (1 - thick) + np.array((214, 220, 228), np.float32) * thick, 0, 255).astype(np.uint8)


FILTERS += (
    ('y2k', '千禧數位', '相機模擬', '冬天、復古數位相機感', y2k),
    ('night_flash', '夜景閃光燈', '相機模擬', '夜拍、主角跳出來', night_flash),
    ('dusk_cool', '冷調暮色', '冬季', '傍晚、冷色氛圍', dusk_cool),
    ('winter_blue', '冬日藍', '冬季', '下雪感、安靜', winter_blue),
    ('star_glint', '星芒', '光效', '燈飾、夜景、聖誕', star_glint),
    ('auto_enhance', '智能優化', '基礎', '不知道選什麼時', auto_enhance),
    ('fog', '起霧', '天氣', '早晨、朦朧', fog),
)

NEW = ('y2k', 'night_flash', 'dusk_cool', 'winter_blue', 'star_glint', 'auto_enhance', 'fog')
HOT = ('y2k', 'dusk_cool', 'night_flash', 'star_glint', 'auto_enhance', 'teal_orange', 'japanese')

for key, name, group, use, fn in FILTERS:
    registry.add('overlay', key, name, 'filter', group, fn, use=use, dur=4.0, cover='whole', hold=True,
                 tags=[tag for tag, keys in (('熱門', HOT), ('最新', NEW)) if key in keys])
registry.shelve('film', 'filter', '相機模擬')
for _key in ('snow', 'rain'):
    registry.shelve(_key, 'filter', '天氣')
