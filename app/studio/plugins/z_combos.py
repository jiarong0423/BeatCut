"""常用組合：一個動畫或特效配一個音效，一鍵套上。聲音用隨附的 CC0 音效與自製音效。
也在這裡登記「換場自動配的聲音」。檔名排在 z_templates 之前，轉場外掛都已載入。"""
import registry


def sound(name, at=0.0, db=-10):
    return {'sound': name if name.startswith('sfx:') else 'kit:' + name, 'from': at, 'db': db}


def text(anim, words, at=0.0, dur=2.4, size=150, y=0.2):
    return {'name': f'text_in_{anim}', 'from': at, 'dur': dur, 'text': words, 'size': size, 'y': y}


def combo(key, name, use, items):
    registry.template(key, name, '常用組合', use, items)


combo('c_stamp', '蓋章重點', '下結論、蓋章認定', [text('stamp', '重點'), sound('impact-medium-soft', 0.2)])
combo('c_blur', '模糊飛入', '換下一句', [text('blur_left', '接著看'), sound('whoosh-fast-soft', 0.05)])
combo('c_heartbreak', '失望心碎', '翻車、失望', [
    text('slide_down', '怎麼會這樣'), {'name': 'sticker_heartbreak', 'from': 0.2, 'dur': 2.2, 'x': 0.85, 'y': 0.24, 'size': 260},
    sound('common-trombone-wahwah', 0.2, -12)])
combo('c_sling', '彈弓科技', '新功能登場', [text('sling', '新功能'), sound('digital-power-up', 0.05)])
combo('c_rise', '上升叮', '條列一個重點', [text('rise', '第一點'), sound('tone-ding-high', 0.3)])
combo('c_gold', '金粉閃亮', '得獎、好消息', [text('gold_dust', '好消息'), sound('shimmer-medium-sparkle')])
combo('c_electric', '電光衝擊', '很猛的數字', [text('electric', '超猛'), sound('digital-glitch-clear')])
combo('c_money', '滾入收銀', '價格、省錢', [
    text('roll', '省下來了'), {'name': 'sticker_coin', 'from': 0.4, 'dur': 2.0, 'x': 0.85, 'y': 0.24, 'size': 260},
    sound('money-register', 0.4)])
combo('c_idea', '靈機一動', '想到解法', [
    {'name': 'sticker_bulb', 'from': 0, 'dur': 2.0, 'x': 0.5, 'y': 0.16, 'size': 280}, sound('sfx:chime', 0.1)])
combo('c_laugh', '笑場', '好笑的地方', [{'name': 'shake', 'from': 0, 'dur': 0.6}, sound('common-laugh-crowd', 0, -12)])
combo('c_applause', '拍手彩帶', '達成、感謝', [{'name': 'confetti', 'from': 0, 'dur': 3.0}, sound('common-cheer-long', 0, -12)])
combo('c_alert', '預警警告', '踩雷、危險', [{'name': 'alert', 'from': 0, 'dur': 2.0}, sound('notification-error-soft', 0.05)])
combo('c_fire', '火焰燃燒', '燃起來、很拚', [{'name': 'fire_frame', 'from': 0, 'dur': 2.5}, sound('common-fire-whoosh')])
combo('c_gloom', '淒涼風聲', '冷場、心累', [{'name': 'gloom', 'from': 0, 'dur': 2.5}, sound('common-wind-gust', 0, -12)])
combo('c_drum', '鼓滾揭曉', '賣關子再公布', [
    sound('common-drumroll', 0, -10), {'name': 'white_in', 'from': 2.6, 'dur': 0.4}, text('stamp', '答案是', 2.7),
    sound('common-cheer-short', 2.8, -12)])
combo('c_heart', '心跳緊張', '緊張的時刻', [{'name': 'beat_zoom', 'from': 0, 'dur': 3.0}, sound('common-heartbeat', 0, -8)])
combo('c_count', '跑數字', '公布數據', [{'name': 'number_rain', 'from': 0, 'dur': 2.0}, sound('data-countup-medium')])
combo('c_lens', '放大檢查', '指給觀眾看', [{'name': 'magnifier', 'from': 0, 'dur': 2.5}, sound('click-button-medium', 0.1)])

TRANSITION_SOUNDS = {
    'push': 'whoosh-fast-soft', 'slide_over': 'whoosh-medium-soft', 'slide_left': 'whoosh-medium-soft', 'slide_right': 'whoosh-medium-soft',
    'slide_up': 'whoosh-medium-soft', 'slide_down': 'whoosh-medium-soft', 'wipe': 'whoosh-medium-soft', 'cube': 'whoosh-medium-soft',
    'whip_pan': 'whoosh-fast-hard', 'iris': 'move-zoom-in', 'zoom_in': 'move-zoom-in', 'zoom_through': 'move-zoom-in', 'zoom_back': 'move-zoom-out',
    'blinds': 'swish-medium', 'stripes': 'swish-medium', 'split_open': 'swish-medium', 'radial_wipe': 'swish-soft',
    'flash_cut': 'mechanical-shutter-light', 'fade_white': 'shimmer-medium-bright', 'fade_black': 'reverse-whoosh-medium-soft',
    'glitch_cut': 'digital-glitch-clear', 'pixel_dissolve': 'digital-blip-clear', 'spin': 'move-spin', 'swirl': 'move-spin',
    'jolt': 'impact-light-firm', 'tear': 'props-tape', 'page_turn': 'props-page-turn', 'water': 'props-splash', 'stretch': 'move-spring',
    'heart_cut': 'shimmer-medium-sparkle', 'star_cut': 'shimmer-medium-sparkle', 'diamond_cut': 'shimmer-medium-sparkle',
    'film_burn': 'common-fire-whoosh',
}                                                   # 疊化、模糊是安靜的換場，不配聲音
for key, name in TRANSITION_SOUNDS.items():
    if key in registry.ENTRIES:
        registry.ENTRIES[key]['sound'] = 'kit:' + name
