"""音效包（assets/sfx-kit，CC0）接進剪輯台：音軌素材名是 kit:代號。

每個音效自帶對點秒數（sync.at：聲音裡該撞上畫面的那一刻）和口白下建議音量，這裡只讀它的 sounds.json。
音軌上的時間點＝撞上的那一刻；混音時往前挪 sync.at 秒開始播。
"""
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

KIT = Path(__file__).resolve().parents[2] / 'assets/sfx-kit'

CATEGORIES = {
    'common': '通用短影音', 'whooshes': '咻聲', 'swishes-and-zips': '快速揮掃', 'swipes': '手指滑動', 'reverse-whooshes': '倒吸',
    'risers-and-fallers': '升降鋪陳', 'bounce-spin-zoom': '彈跳旋轉', 'impacts': '撞擊落定', 'cinematic-hits': '電影重擊',
    'booms-and-bass': '低音轟鳴', 'pops': '啵聲', 'appear-and-vanish': '出現消失', 'shape-changes': '變形', 'interface': '介面點擊',
    'keyboard': '鍵盤', 'writing-and-drawing': '書寫', 'phone': '手機', 'mechanical': '機械', 'foley': '材質擬音',
    'everyday-props': '日常物品', 'notifications': '通知', 'tones': '提示音', 'shimmers': '閃亮', 'logo-stings': '片頭短句',
    'celebration': '慶祝', 'time': '時間', 'money': '金錢', 'digital': '數位故障', 'data': '數據',
}
WORDS = dict(pair.split(':') for pair in (
    'soft:輕 medium:中 firm:實 hard:重 heavy:重 light:輕 strong:強 long:長 short:短 fast:快 slow:慢 success:成功 failure:失敗 '
    'error:錯誤 alert:警示 attention:提醒 fall:下降 rise:上升 slide:滑 touch:碰 latch:扣 tick:答 step:階 bright:亮 big:大 '
    'massive:超大 1s:1秒 2s:2秒 4s:4秒 deep:深 drop:下墜 hit:擊 large:大 small:小 in:進 out:出 swish:揮 zip-in:拉進 zip-out:拉出 '
    'drum:鼓 metal:金屬 slam:甩 thunder:雷 clear:清楚 subtle:低調 warm:暖 countup:跳數 decrease:遞減 land:落定 chart:圖表 bar:長條 '
    'progress:進度 scan:掃描 process:運算 glitch:故障 bounce:彈 spring:彈簧 spin:旋轉 zoom-in:推近 zoom-out:拉遠 tap:點 button:按鈕 '
    'clap:拍 clip:夾 hover:游標 mouse:滑鼠 snap:喀 toggle-on:開 toggle-off:關 toggle:開關 letter:字母鍵 return:換行鍵 space:空白鍵 '
    'steady:連打 quick:急 chalk:粉筆 marker:麥克筆 pen:原子筆 pencil:鉛筆 ding:叮 burst:爆 poof:噗').split())
MOMENTS = (   # 畫面上發生什麼 → 音效。一個情境只列幾個聲音不一樣的
    ('綜藝反應', 'common-laugh-crowd common-laugh-room common-cheer-short common-airhorn-hype common-airhorn-bike'),
    ('錯誤、翻車', 'common-trombone-wahwah common-trombone-fail notification-error-soft'),
    ('鋪陳後揭曉', 'common-drumroll common-rimshot riser-2s-soft shimmer-medium-bright'),
    ('氣氛', 'common-heartbeat common-wind-gust common-fire-whoosh'),
    ('字卡、圖示出現', 'pop-small-in appear-materialise appear-burst'),
    ('東西消失', 'pop-small-out appear-poof appear-dissolve'),
    ('清單一項一項', 'tone-step-1 tone-step-2 tone-step-3 tone-step-4 tone-step-5'),
    ('東西滑過去、換場景', 'whoosh-fast-soft whoosh-medium-soft swish-medium reverse-whoosh-medium-soft'),
    ('落定、大標題砸進來', 'impact-light-firm impact-deep-hard cinematic-drum-big boom-hit-medium'),
    ('推近、彈跳、旋轉', 'move-zoom-in move-zoom-out move-bounce move-spring move-spin'),
    ('點擊、打字', 'click-button-medium click-mouse-medium keyboard-typing-steady-medium keyboard-return-firm'),
    ('打勾、成功', 'notification-success-chime writing-pen-tick'),
    ('數字、圖表', 'data-countup-medium data-number-land data-chart-reveal data-bar-grow'),
    ('錢、價格', 'money-register money-coin-drop money-card-tap'),
    ('時間、期限', 'time-clock time-countdown'),
    ('慶祝', 'celebration-popper celebration-applause-small celebration-fireworks common-cheer-long'),
)


@lru_cache(maxsize=1)
def sounds():
    path = KIT / 'sounds.json'
    if not path.is_file():
        return {}
    return {s['id']: s for s in json.loads(path.read_text(encoding='utf-8'))['sounds']}


def entry(sound_id):
    if sound_id not in sounds():
        raise ValueError(f'音效包沒有這個音效：{sound_id}')
    return sounds()[sound_id]


def path(sound_id):
    file = KIT / entry(sound_id)['file']
    if not file.is_file():
        raise ValueError(f'音效檔不見了：{sound_id}')
    return file


def lead(sound_id):
    return float(entry(sound_id)['sync']['at'])


def default_volume(sound_id):
    """口白下建議音量（dB），夾在音軌允許的範圍內。"""
    return max(min(float(entry(sound_id).get('under_voiceover_db', 0)), 6.0), -40.0)


def listing():
    """頁面用：分類、情境、每個音效的中文名與對點。"""
    names, rows = {}, []
    for s in sounds().values():
        words = [CATEGORIES.get(s['category'], s['category'])] + [WORDS.get(v, v) for v in s['variant'].values()]
        names[s['id']] = '・'.join(words)
    repeats, seen = Counter(names.values()), Counter()
    for s in sounds().values():
        name = names[s['id']]
        if repeats[name] > 1:
            seen[name] += 1
            name = f'{name} {seen[name]}'
        rows.append({'id': s['id'], 'name': name, 'en': re.sub(r'(\.wav| \d{3}| \(\d+\))', '', s['name']), 'cat': s['category'], 'dur': s['duration'], 'db': default_volume(s['id']),
                     'lead': s['sync']['at'], 'more': ' '.join([s['name'], *s.get('use_for', []), *s.get('tags', [])])})
    present = {r['cat'] for r in rows}
    return {'sounds': rows, 'categories': [[k, v] for k, v in CATEGORIES.items() if k in present],
            'moments': [[title, [i for i in ids.split() if i in sounds()]] for title, ids in MOMENTS]} if rows else \
        {'sounds': [], 'categories': [], 'moments': []}
