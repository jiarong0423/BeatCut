#!/usr/bin/env python3
"""把畫好的貼紙收進 packs/comic：縮到長邊 900、寫素材卡（名稱、用途、授權、sha256）。先跑 draw_comic_more.py、draw_variety.py 再跑這個；重跑會蓋掉同名的卡，不會重複。"""
import hashlib
import json
from pathlib import Path

from PIL import Image

import draw_comic_more
import draw_variety

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / 'packs' / 'comic'
FONT = {'dela': 'Dela Gothic One (OFL-1.1)', 'noto': 'Noto Sans TC (OFL-1.1)', 'round': 'Huninn (OFL-1.1)'}
# 函式名：(代號, 種類, 中文, 英文, 用途, 用到的字型)
COMIC = {
    'hearts': ('hearts', 'sticker', '好多愛心', 'Hearts', '心動、喜歡', ''), 'sleepy': ('zzz', 'sticker', '睡著 Zzz', 'Sleeping', '想睡、無聊', 'dela'), 'music': ('music-notes', 'sticker', '音符', 'Music notes', '唱歌、心情好', ''),
    'flowers': ('shojo-flowers', 'sticker', '少女花朵', 'Shojo flowers', '漂亮、溫柔', ''), 'spirit': ('fighting-spirit', 'sticker', '燃燒鬥志', 'Fighting spirit', '放在人後面：有鬥志', ''), 'menace': ('menace', 'sticker', '壓迫感 ゴゴゴ', 'Menace', '氣氛緊張、大魔王', 'noto'),
    'crack': ('crack', 'sticker', '裂痕', 'Crack', '心碎、打破', ''), 'slash': ('claw-marks', 'sticker', '爪痕', 'Claw marks', '攻擊、被罵', ''), 'splash': ('splash', 'sticker', '水花', 'Splash', '噴水、清涼', ''),
    'wave_box': ('radio-box', 'sticker', '電話框', 'Radio box', '電話、旁白聲音，裡面自己放字', ''), 'narrate_box': ('caption-box', 'sticker', '旁白框', 'Caption box', '旁白，裡面自己放字', ''),
    'crash': ('crash-burst', 'word', 'CRASH!', 'CRASH!', '撞到、搞砸', 'dela'), 'oops': ('oops', 'word', 'OOPS!', 'OOPS!', '出錯、不小心', 'dela'), 'omg': ('omg', 'word', 'OMG!', 'OMG!', '驚訝、誇張', 'dela'), 'poof': ('poof', 'word', 'POOF', 'POOF', '消失、變身', 'dela'),
    'skull': ('skull', 'sticker', '骷髏', 'Skull', '笑死、危險', ''), 'rocket': ('rocket', 'sticker', '火箭', 'Rocket', '起飛、暴漲', ''), 'trophy': ('trophy', 'sticker', '獎盃', 'Trophy', '冠軍、推薦', ''), 'cash': ('cash', 'sticker', '鈔票', 'Cash', '賺錢、花錢', 'dela'),
    'alarm': ('alarm-clock', 'sticker', '鬧鐘', 'Alarm clock', '時間到、限時', ''), 'gift': ('gift', 'sticker', '禮物', 'Gift', '抽獎、福利', ''), 'bangs': ('double-exclaim', 'sticker', '雙驚嘆號', 'Double exclamation', '嚇到、重要', ''),
    'w_yaoshou': ('oh-my', 'word', '夭壽', 'Oh my', '誇張、嚇到', 'dela'), 'w_awkward': ('awkward', 'word', '尷尬', 'Awkward', '尷尬、冷場', 'dela'), 'w_fragrant': ('smells-great', 'word', '真香', 'Smells great', '好吃、反悔', 'dela'), 'w_tired': ('so-tired', 'word', '心好累', 'So tired', '累、無奈', 'dela'),
    'w_cheer': ('go-for-it', 'word', '加油！', 'Go for it!', '打氣、加油', 'dela'), 'w_wait': ('not-yet', 'word', '先不要', 'Not now', '拒絕、先等等', 'dela'), 'w_look': ('let-me-see', 'word', '讓我看看', 'Let me see', '好奇、檢查', 'dela'), 'w_fine': ('fine-by-me', 'word', '可以喔', 'Fine by me', '同意、稱讚', 'dela'),
    'w_hot': ('so-awesome', 'word', '有夠讚', 'So awesome', '稱讚、推薦', 'dela'), 'w_really': ('hello', 'word', '是在哈囉', 'Excuse me?', '傻眼、吐槽', 'dela')}
VARIETY = {
    'watch': ('watch-this', 'word', '注意看！', 'Watch this!', '重點來了、提醒', 'noto'), 'point': ('key-point', 'word', '劃重點', 'Key point', '重點、筆記', 'noto'), 'seriously': ('seriously', 'word', '真的嗎？？', 'Seriously??', '懷疑、驚訝', 'noto'), 'haha': ('haha', 'word', '哈哈哈', 'Hahaha', '大笑、好笑', 'noto'),
    'what': ('what', 'word', '蛤～', 'Whaaat', '疑惑、傻眼', 'noto'), 'guilty': ('guilty', 'word', '（心虛）', '(Guilty)', '心虛、尷尬', 'round'), 'whisper': ('whisper', 'word', '（小聲說）', '(Whispers)', '偷講、秘密', 'round'), 'right': ('correct', 'word', '答對了', 'Correct', '正確、成功', 'noto'),
    'wrong': ('wrong', 'word', '答錯了', 'Wrong', '錯誤、失敗', 'noto'), 'ng': ('ng', 'word', 'NG', 'NG', '失敗、重來', 'dela'), 'ko': ('ko', 'word', 'K.O.', 'K.O.', '打倒、完敗', 'dela'), 'win': ('win', 'word', 'WIN!', 'WIN!', '贏了、成功', 'dela'), 'lose': ('lose', 'word', 'LOSE…', 'LOSE...', '輸了、難過', 'dela'),
    'plus': ('plus-one', 'word', '+1', '+1', '加分、同意', 'dela'), 'minus': ('minus-100', 'word', '−100', '-100', '扣分、受傷', 'dela'), 'tada': ('tada', 'word', '登登！', 'Ta-da!', '公布、登場', 'noto'), 'doomed': ('doomed', 'word', '完蛋了', 'Doomed', '慘了、緊張', 'noto'), 'crazy': ('insane', 'word', '太狂了', 'Insane', '厲害、誇張', 'noto'),
    'nooo': ('nooo', 'word', '不要啊啊啊', 'Nooooo', '崩潰、拒絕', 'noto'), 'cute': ('so-cute', 'word', '好可愛', 'So cute', '可愛、喜歡', 'round'), 'coming': ('here-it-comes', 'word', '來了來了', 'Here it comes', '登場、期待', 'noto'), 'got_it': ('got-it', 'word', '懂了！', 'Got it!', '點子、想通', 'noto'),
    'again': ('one-more-time', 'word', '再來一次', 'One more time', '重播、重來', 'noto'), 'hello_me': ('its-me', 'word', '本人', "It's me", '放在人頭上：介紹人物', 'noto'),
    'f_laugh': ('tears-of-joy', 'sticker', '笑到流淚', 'Tears of joy', '好笑、大笑', ''), 'f_blank': ('blank-face', 'sticker', '無言臉', 'Blank face', '無言、尷尬', ''), 'f_love': ('heart-eyes', 'sticker', '愛心眼', 'Heart eyes', '喜歡、心動', ''), 'f_angry': ('fuming', 'sticker', '氣到冒煙', 'Fuming', '生氣、火大', ''),
    'f_shock': ('pale-with-shock', 'sticker', '嚇到臉白', 'Pale with shock', '驚訝、嚇到', ''), 'f_smug': ('smug', 'sticker', '得意臉', 'Smug', '得意、耍帥', ''), 'crow': ('crow', 'sticker', '烏鴉飛過', 'Crow flies by', '冷場、無言', ''), 'wind': ('cold-wind', 'sticker', '冷風吹過', 'Cold wind', '冷場、冷笑話', ''),
    'questions': ('question-marks', 'sticker', '滿頭問號', 'So many questions', '疑惑、聽不懂', 'noto'), 'spotlight': ('spotlight', 'sticker', '聚光燈', 'Spotlight', '放在人上面：主角登場', ''), 'sunburst': ('sunburst', 'sticker', '放射光', 'Sunburst', '放在東西後面：閃亮登場', ''), 'magnifier': ('magnifier', 'sticker', '放大鏡', 'Magnifier', '仔細看、找東西', ''),
    'c3': ('countdown-3', 'sticker', '倒數 3', 'Countdown 3', '倒數、計時', 'dela'), 'c2': ('countdown-2', 'sticker', '倒數 2', 'Countdown 2', '倒數、計時', 'dela'), 'c1': ('countdown-1', 'sticker', '倒數 1', 'Countdown 1', '倒數、計時', 'dela'),
    'ribbon': ('ribbon', 'sticker', '空白緞帶', 'Blank ribbon', '標題、人名，裡面自己放字', ''), 'title_bar': ('title-bar', 'sticker', '空白標題條', 'Blank title bar', '標題，裡面自己放字', ''), 'reaction': ('reaction-ring', 'sticker', '反應圓框', 'Reaction ring', '中間是空的：框住臉或子畫面', ''),
    'score': ('scoreboard', 'sticker', '空白計分板', 'Blank scoreboard', '比分，裡面自己放字', '')}
# 放進時間軸時先套好的動法（motion2d.MOVES）：進場都用彈出，之後一直動；空白框不動，才好放字
MOVE = {'watch': 'beat', 'point': 'beat', 'seriously': 'jelly', 'haha': 'shake', 'what': 'jelly', 'guilty': 'float', 'whisper': 'float', 'right': 'jump', 'wrong': 'shake', 'ng': 'shake', 'ko': 'beat', 'win': 'jump', 'lose': 'float', 'plus': 'jump', 'minus': 'shake', 'tada': 'jelly',
        'doomed': 'shake', 'crazy': 'beat', 'nooo': 'shake', 'cute': 'swing', 'coming': 'shake', 'got_it': 'jump', 'again': 'swing', 'hello_me': 'float', 'f_laugh': 'shake', 'f_blank': 'float', 'f_love': 'beat', 'f_angry': 'shake', 'f_shock': 'shake', 'f_smug': 'swing',
        'crow': 'float', 'wind': 'float', 'questions': 'swing', 'spotlight': '', 'sunburst': 'turn', 'magnifier': 'swing', 'c3': 'beat', 'c2': 'beat', 'c1': 'beat',
        'hearts': 'beat', 'sleepy': 'float', 'music': 'swing', 'spirit': 'jelly', 'menace': 'shake', 'rocket': 'float', 'alarm': 'shake', 'gift': 'jump', 'bangs': 'jump', 'trophy': 'swing', 'cash': 'float'}
STYLE = {'日漫': 'manga', '美漫': 'american', '台味': 'taiwan', '綜藝花字': 'variety', '綜藝貼紙': 'variety'}


def main():
    path = PACK / 'catalog.json'
    book = json.loads(path.read_text(encoding='utf-8'))
    cards = {c['id']: c for c in book['items']}
    for module, table, folder in ((draw_comic_more, COMIC, 'stickers_more'), (draw_variety, VARIETY, 'stickers_variety')):
        for k, (group, draw, name) in enumerate(module.ITEMS):
            code, kind, zh, en, use, font = table[draw.__name__]
            key = f'{kind}-{code}'
            made = f'tools/{module.__name__}.py:{draw.__name__}'
            if key in cards and cards[key]['made_with'] != made:
                raise SystemExit(f'ERROR 代號重複：{key}')
            art = Image.open(ROOT / 'out' / folder / f'{k + 1:02d}_{group}_{name}.png').convert('RGBA')
            art.thumbnail((900, 900), Image.LANCZOS)
            file = PACK / f'{kind}s' / f'{code}.png'
            art.save(file, optimize=True)
            data = file.read_bytes()
            rel = f'{kind}s/{code}.png'
            go = MOVE.get(draw.__name__)
            cards[key] = {'file': rel, 'preview': rel, 'width': art.width, 'height': art.height, 'seconds': None, 'licence': 'CC0-1.0', 'maker': 'facefx contributors', 'bytes': len(data),
                          'sha256': hashlib.sha256(data).hexdigest(), 'id': key, 'kind': kind, 'zh': zh, 'en': en, 'style': STYLE[group], 'use': use, 'made_with': made, 'fonts': [FONT[font]] if font else [], **({'motion': {'anim_in': 'pop', 'anim_dur': 0.3, 'move': go}} if go else {})}
    book['items'] = list(cards.values())
    path.write_text(json.dumps(book, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(len(cards), '件')


if __name__ == '__main__':
    main()
