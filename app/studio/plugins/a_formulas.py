"""原有公式庫（app/effects/fxlib.py）的特效、鏡頭動作、轉場接進登記表：名稱、分類、適用情境在這裡。"""
import math

import numpy as np

import fxlib
import registry

W, H = registry.W, registry.H

NAMES = {
    'dissolve': '疊化', 'wipe': '擦除', 'push': '推移', 'iris': '圓形展開', 'flash_cut': '閃白切換', 'whip_pan': '甩鏡',
    'zoom_through': '穿越縮放', 'blinds': '百葉窗', 'radial_wipe': '時鐘擦除', 'pixel_dissolve': '方塊溶解',
    'slide_over': '滑入蓋上', 'split_open': '對開', 'glitch_cut': '故障切換',
    'flash': '閃白', 'invert_flash': '負片閃', 'glitch_slices': '故障條', 'rgb_split': '色散', 'chromatic_radial': '放射色散',
    'glow': '光暈', 'light_leak': '漏光', 'light_streak': '光束', 'particles': '光塵', 'vignette': '暈影',
    'film_grain': '底片顆粒', 'scanlines': '掃描線', 'vhs_wobble': '錄影帶抖動', 'pixelate': '馬賽克', 'blur_in': '模糊淡入',
    'saturation_ramp': '黑白轉彩', 'sepia': '復古棕', 'posterize': '色階分離', 'hue_shift': '色相旋轉',
    'neon_edge': '霓虹描邊', 'tilt_shift': '移軸', 'barrel': '魚眼', 'ripple': '水波', 'mirror': '鏡像',
    'letterbox': '電影黑邊', 'warm_tint': '暖色',
    'shake': '震動', 'punch_zoom': '衝擊放大', 'zoom_blur': '縮放模糊', 'push_in': '慢慢推近', 'rock': '搖晃',
}
USE = {   # 適用情境：清單滑鼠提示，也給 MCP 那端的 AI 挑特效用
    'dissolve': '換段最安全、時間過去', 'wipe': '換章節、前後比較', 'push': '清單下一項、翻頁感', 'iris': '聚焦揭曉重點',
    'flash_cut': '高潮、快切、卡重拍', 'whip_pan': '快節奏換場、換地點', 'zoom_through': '深入下一層細節',
    'blinds': '列表、表格類畫面', 'radial_wipe': '倒數、時間流逝', 'pixel_dissolve': '科技、程式主題', 'slide_over': '新卡片蓋上來',
    'split_open': '開場揭曉', 'glitch_cut': '出錯、反轉、爆料',
    'flash': '強調瞬間、拍照感', 'invert_flash': '震驚、反差', 'glitch_slices': '出錯、警告、反轉', 'rgb_split': '科技感、不安',
    'chromatic_radial': '衝擊、速度感', 'glow': '榮耀、重點數字發亮', 'light_leak': '回憶、溫暖過場', 'light_streak': '金句、高光時刻',
    'particles': '慶祝、夢幻', 'vignette': '把視線集中到中間', 'film_grain': '電影感、紀實', 'scanlines': '監控、老螢幕',
    'vhs_wobble': '復古、翻舊帳', 'pixelate': '打碼、賣關子', 'blur_in': '開場淡入、揭曉', 'saturation_ramp': '從過去回到現在',
    'sepia': '回憶、歷史', 'posterize': '漫畫感', 'hue_shift': '迷幻、換氣氛', 'neon_edge': '科技、線稿感', 'tilt_shift': '俯拍小模型感',
    'barrel': '誇張、監視鏡頭', 'ripple': '夢境、恍神', 'mirror': '對稱趣味', 'letterbox': '電影感、引述', 'warm_tint': '暖和、生活感',
    'shake': '撞擊、重點砸下來', 'punch_zoom': '講到關鍵詞彈一下', 'zoom_blur': '衝刺、強調', 'push_in': '長鏡頭慢慢帶重點',
    'rock': '俏皮、晃神',
}
HOLD = {'vignette', 'film_grain', 'scanlines', 'sepia', 'posterize', 'hue_shift', 'letterbox', 'mirror', 'tilt_shift',
        'neon_edge', 'barrel', 'vhs_wobble', 'pixelate', 'rgb_split', 'glow', 'light_leak', 'chromatic_radial', 'warm_tint'}
ALIVE = {'glow', 'light_leak', 'scanlines', 'rgb_split', 'chromatic_radial'}
NOISY = {'film_grain', 'glitch_slices', 'vhs_wobble', 'glitch_cut'}          # 逐格換亂數
MOTION_AMOUNT = {'shake': ('amp', 0.0), 'punch_zoom': ('peak', 1.0), 'zoom_blur': ('strength', 0.0),
                 'push_in': ('zoom', 0.0), 'rock': ('deg', 0.0)}             # (參數, 不動時的值)
GROUPS = (   # (左側分頁, 分類名, 項目)
    ('fx', '光影', ('flash', 'glow', 'light_leak', 'light_streak', 'particles', 'vignette')),
    ('fx', '故障', ('glitch_slices', 'rgb_split', 'chromatic_radial')),
    ('fx', '復古', ('film_grain', 'scanlines', 'vhs_wobble')),
    ('fx', '扭曲', ('barrel', 'ripple', 'mirror')),
    ('fx', '模糊與風格', ('blur_in', 'tilt_shift', 'pixelate', 'neon_edge', 'letterbox')),
    ('motion', '鏡頭動作', ('punch_zoom', 'push_in', 'shake', 'rock', 'zoom_blur')),
    ('filter', '只套背景', ('warm_tint', 'sepia', 'saturation_ramp', 'hue_shift', 'posterize', 'invert_flash')),
    ('trans', '基礎', ('dissolve', 'iris')),
    ('trans', '滑動', ('push', 'slide_over', 'wipe')),
    ('trans', '運鏡', ('whip_pan', 'zoom_through')),
    ('trans', '分割', ('blinds', 'split_open', 'radial_wipe')),
    ('trans', '光效', ('flash_cut',)),
    ('trans', '故障', ('glitch_cut', 'pixel_dissolve')),
)


def seeded(name, c):
    return {'seed': c.i} if name in NOISY and 'seed' in fxlib.CATALOG[name]['params'] else {}


def breathe(name, frame, c):
    """持續型裡本來就該動的：光暈呼吸、漏光流動、掃描線往下捲、色散抖一下。"""
    wave = 0.5 + 0.5 * math.sin(c.sec * 2 * math.pi / 1.6)
    if name == 'glow':
        return fxlib.apply(name, frame, 0.0, {'strength': 0.2 + 0.7 * wave})
    if name == 'light_leak':
        return fxlib.apply(name, frame, 0.0, {'peak': 0.25 + 0.55 * wave, 'spread': 0.25 + 0.5 * wave})
    if name == 'scanlines':
        step = c.i % 4
        return np.roll(fxlib.apply(name, np.roll(frame, -step, axis=0), 0.0), step, axis=0)
    burst = 1.0 - min((c.sec % 0.8) / 0.25, 1.0)                        # 色散：每 0.8 秒彈一下
    return fxlib.apply(name, frame, 0.65 * (1 - burst))


def overlay(name):
    if name in ALIVE:
        return lambda frame, c: breathe(name, frame, c)
    return lambda frame, c: fxlib.apply(name, frame, 0.0 if name in HOLD else c.t, seeded(name, c))


def transition(name):
    return lambda a, b, t, c: fxlib.apply(name, a, t, seeded(name, c), frame_b=b)


def motion_params(name, strength):
    key, still = MOTION_AMOUNT[name]
    return {key: still + (fxlib.CATALOG[name]['params'][key] - still) * strength}


def motion(name):
    return (lambda frame, c, strength: fxlib.apply(name, frame, c.t, motion_params(name, strength)),
            lambda faces, strength, size: fxlib.motion_safe(name, faces, motion_params(name, strength), size)[0])


fxlib.load_plugins()
listed = [(tab, group, key) for tab, group, keys in GROUPS for key in keys if key in fxlib.CATALOG]
listed += [('trans' if e['kind'] == 'transition' else 'fx', '其他', key) for key, e in fxlib.CATALOG.items()
           if key not in {k for _, _, k in listed} and e['kind'] in ('overlay', 'motion', 'transition')]
for tab, group, key in listed:
    kind = fxlib.CATALOG[key]['kind']
    options = {'use': USE.get(key, ''), 'hold': key in HOLD, 'dur': 0.5 if kind == 'transition' else 3.0 if key in HOLD else 1.0}
    if kind == 'motion':
        run, safe = motion(key)
        registry.add(kind, key, NAMES.get(key, key), tab, group, run, safe=safe, **options)
    else:
        registry.add(kind, key, NAMES.get(key, key), tab, group, (transition if kind == 'transition' else overlay)(key), **options)
