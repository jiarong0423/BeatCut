"""素材包：packs/<名稱>/catalog.json 一包一份，放進去就會出現在素材庫，不用改程式。
每件素材一張卡：id、kind、zh、en、use、file、preview、licence、sha256；motion＝放進去時先套好的動法（可不給）。沒寫授權、檔案不見或內容對不上的一律不列，也拿不走。
"""
import hashlib
import json
import logging
import shutil
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / 'packs'
GROUPS = {'background': '漫畫背景', 'overlay': '綠底疊圖', 'word': '漫畫大字', 'sticker': '貼紙', 'sound': '音效', 'music': '配樂'}
TYPES = {'background': 'video', 'overlay': 'video', 'word': 'image', 'sticker': 'image', 'sound': 'audio', 'music': 'audio'}
PLACE = {'background': {'mode': 'cutout'}, 'overlay': {'mode': 'full', 'chroma': 'green'}}          # 大字和貼紙不寫死：放進去時看人在哪再算（autoplace.py）
SONG = 'pack:'                                  # 配樂代號的開頭：和使用者自己放的曲子分開
log = logging.getLogger('studio.packs')


@lru_cache(maxsize=8)
def read(path, stamp):
    return json.loads(Path(path).read_text(encoding='utf-8'))['items']


def cards():
    """{'包名/id': (卡片, 資料夾)}：全部素材包合在一起。壞掉的包略過並留紀錄，其他包照用。"""
    out = {}
    for path in sorted(ROOT.glob('*/catalog.json')):
        try:
            rows = read(str(path), path.stat().st_mtime)
        except (OSError, ValueError, KeyError) as error:
            log.warning('素材包 %s 讀不到：%s', path.parent.name, error)
            continue
        for card in rows:
            if card.get('licence') and card.get('kind') in TYPES and inside(path.parent, card['file']).is_file():
                out[f"{path.parent.name}/{card['id']}"] = (card, path.parent)
    return out


# 大家會打的字 → 素材上寫的字：搜尋時一起算
ALIAS = {'驚嘆': '驚訝 吃驚 嚇到', '真的假的': '驚訝 懷疑 不敢相信', '蛤？': '驚訝 疑惑 傻眼', 'WOW!': '驚訝 哇 厲害', '日漫閃光': '驚訝 震驚', '崩潰黑線': '尷尬 無言 難過', '崩潰': '難過 生氣 尷尬',
         '心碎': '難過 傷心 失戀', '我累了': '累 疲勞 厭世', '笑死': '好笑 搞笑 哈哈', '太神啦': '厲害 稱讚', '漫畫慶祝': '開心 恭喜 高興', '搞定': '完成 成功 開心', '打叉': '錯 不對 失敗', '打勾': '對 正確 成功',
         '金幣': '錢 賺錢 省錢', '第一名': '贏 冠軍 排名', '燈泡': '點子 想到 靈感', '問號': '疑問 為什麼', '按讚': '喜歡 推薦', '愛心': '喜歡', '訂閱': '追蹤 關注', '重點來了': '注意 重要', '火焰': '熱門 燃',
         '青筋': '生氣 火大', '冷汗': '緊張 尷尬 怕', '震驚線': '驚訝 嚇到', '黑線陰影': '無言 尷尬', '閃亮亮': '漂亮 新 乾淨', '臉紅': '害羞 喜歡', '靈魂出竅': '累 厭世 傻眼', '頭昏星星': '暈 昏倒',
         '炸彈': '危險 地雷 爆炸', '大聲公': '宣傳 公告 重要', '傻眼': '無言 誇張', '好扯喔': '誇張 驚訝', '母湯': '不行 不可以 錯', '讚啦': '厲害 稱讚 推薦', '衝啊！': '加油 出發 快', '結果咧？': '然後 反轉 疑問',
         '嚇死': '驚訝 嚇到 怕', '好耶！': '開心 高興 成功', '不行': '錯 拒絕 不可以', '超爽': '開心 滿足', '待續': '結尾 下集', '三天後…': '時間 後來',
         '好多愛心': '喜歡 告白', '睡著 Zzz': '累 無聊 睡覺', '鈔票': '錢 省錢 便宜', '獎盃': '第一名 贏', '夭壽': '驚訝 太扯', '尷尬': '無言 冷場', '真香': '好吃 美食', '心好累': '累 厭世', '讓我看看': '偷看 眼睛', '是在哈囉': '無言 傻眼',
         '真的嗎？？': '不敢相信 疑問', '哈哈哈': '笑死 搞笑', '蛤～': '無言 疑問', '答對了': '打勾 圈', '答錯了': '打叉 不對', '登登！': '驚喜 恭喜', '完蛋了': '崩潰 難過', '太狂了': '稱讚 火', '不要啊啊啊': '難過 不行', '懂了！': '燈泡 靈感',
         '笑到流淚': '笑死 哈哈 表情', '無言臉': '傻眼 表情', '愛心眼': '表情 可愛', '氣到冒煙': '表情 憤怒', '嚇到臉白': '表情 震驚', '得意臉': '表情 厲害', '烏鴉飛過': '尷尬', '冷風吹過': '尷尬 無言', '滿頭問號': '為什麼 傻眼'}


def inside(folder, name):
    path = (folder / name).resolve()
    if folder.resolve() not in path.parents:
        raise ValueError(f'素材不在素材包裡：{name}')
    return path


def items(_project=None):
    """配樂另外放在「配樂曲庫」那一頁（songs）。"""
    return [{'id': key, 'name': card['zh'], 'en': card.get('en', ''), 'kind': TYPES[card['kind']], 'seconds': card.get('seconds') or None, 'group': '綜藝' if card.get('style') == 'variety' else GROUPS[card['kind']],
             'use': card.get('use', ''), 'licence': card['licence'], 'words': ' '.join(str(card.get(k, '')) for k in ('zh', 'en', 'use', 'style')).lower() + ' ' + ALIAS.get(card['zh'], ''),
             'chroma': 'green' if card['kind'] == 'overlay' else '', 'place': PLACE.get(card['kind']) or ('auto' if TYPES[card['kind']] == 'image' else None), 'motion': card.get('motion')} for key, (card, _) in cards().items() if card['kind'] != 'music']


def songs():
    return [{'id': SONG + key, 'name': card['zh'], 'en': card.get('en', ''), 'kind': 'audio', 'seconds': card['seconds'], 'group': GROUPS['music'], 'bpm': card['bpm'], 'use': f"{card['use']}・每分鐘 {card['bpm']} 拍", 'licence': card['licence'],
             'words': ' '.join(str(card.get(k, '')) for k in ('zh', 'en', 'use', 'find')).lower() + ' 配樂 音樂'} for key, (card, _) in cards().items() if card['kind'] == 'music']


def find(key):
    try:
        return cards()[str(key)]
    except KeyError:
        raise ValueError(f'素材包裡沒有這個：{key}') from None


def locate(key):
    card, folder = find(key)
    return inside(folder, card['file'])


def preview(key):
    card, folder = find(key)
    return inside(folder, card['preview'])


def take(project, key):
    """複製進專案素材夾，回傳素材名；內容跟卡片對不上就拒絕。"""
    card, source = find(key)[0], locate(key)
    if hashlib.sha256(source.read_bytes()).hexdigest() != card['sha256']:
        raise ValueError(f"「{card['zh']}」的檔案被換過，和素材卡對不上，先不用它")
    name = f"{card['id']}{source.suffix}"
    project.assets.mkdir(parents=True, exist_ok=True)
    if not (project.assets / name).is_file():
        part = project.assets / (name + '.part')
        shutil.copyfile(source, part)
        part.replace(project.assets / name)
    return name
