#!/usr/bin/env python3
"""分鏡板：先排每顆鏡頭的圖和秒數，直接就是時間軸；影片做好了再一顆一顆換上去。

每顆鏡頭＝主軌上的一段。還沒有影片時，用圖（沒有圖就用寫著說明的空白卡）做一支靜止小片頂著。
秒數和順序不另外記，一律以時間軸為準，所以在哪一邊改都一樣。
state['board']＝[{'id': 'k1', 'clip': 主軌上的檔名, 'note': 說明, 'image': 圖的檔名（可省）, 'card': 特效字卡的動法（可省，沒有圖時才用）, 'mute': True＝字卡不要音效（可省）}]
"""
import hashlib
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

import fonts
import sound
import textcards

FPS = 30
LONGEST, SHORTEST = 15.0, 0.5                    # 一顆鏡頭幾秒（圖頂著的時候）
MOST, NOTE = 60, 200                             # 最多幾顆、說明幾個字
STILL = re.compile(r'^分鏡_k\d+(m?)_[0-9a-f]{10}\.mp4$')      # 有 m 的會動（特效字卡）
LOOK = 'v2'                                      # 改了畫法就換號，舊的小片會重做


def is_still(name):
    """這個檔是不是分鏡板自己做的頂替小片（不是使用者的素材）。"""
    return bool(STILL.match(str(name)))


def is_moving(name):
    """會動的特效字卡，不能只取一格。"""
    hit = STILL.match(str(name))
    return bool(hit and hit.group(1))


def clean(rows, clips):
    """存檔檢查：只留時間軸上還在的鏡頭，順序照時間軸。"""
    if not isinstance(rows, list):
        raise ValueError('分鏡板格式不對')
    order = {}
    for item in clips:
        order.setdefault(item[0], len(order))
    out, seen = [], set()
    for row in rows:
        if not isinstance(row, dict) or set(row) - {'id', 'clip', 'note', 'image', 'card', 'mute'} or not re.fullmatch(r'k\d{1,5}', str(row.get('id'))):
            raise ValueError('分鏡板格式不對')
        clip, note, image = row.get('clip'), row.get('note', ''), row.get('image')
        if not isinstance(clip, str) or not isinstance(note, str) or not (image is None or isinstance(image, str)) \
                or row.get('card', 'slam') not in textcards.MENU or row.get('mute', True) is not True:
            raise ValueError('分鏡板格式不對')
        if f'v:{clip}' not in order or row['id'] in seen or clip in seen:
            continue
        seen |= {row['id'], clip}
        out.append({'id': row['id'], 'clip': clip, 'note': note.strip()[:NOTE], **({'image': image} if image else {}),
                    **({'card': row['card']} if row.get('card') else {}), **({'mute': True} if row.get('mute') else {})})
    return sorted(out, key=lambda r: order[f"v:{r['clip']}"])


def wrap(text, font, width):
    lines = []
    for part in text.split('\n'):
        line = ''
        for char in part:
            if line and font.getlength(line + char) > width and char not in '，。、！？；：」』）':
                lines.append(line)
                line = ''
            line += char
        lines.append(line)
    return lines


def picture(size, note, image=None):
    """一顆鏡頭頂著用的畫面：有圖就放圖（比例差很多時，四周用同一張模糊的補滿），沒有就是寫著說明的卡。"""
    w, h = size
    if image:
        with Image.open(image) as opened:
            art = ImageOps.exif_transpose(opened).convert('RGBA')
        flat = Image.new('RGBA', art.size, (24, 25, 29, 255))
        art = Image.alpha_composite(flat, art).convert('RGB')
        if 0.87 < (art.width / art.height) / (w / h) < 1.15:
            return ImageOps.fit(art, size, Image.LANCZOS)
        back = ImageOps.fit(art, (max(2, w // 8), max(2, h // 8))).filter(ImageFilter.GaussianBlur(6)).resize(size, Image.BICUBIC)
        back = Image.blend(back, Image.new('RGB', size, (0, 0, 0)), 0.35)
        art = ImageOps.contain(art, size, Image.LANCZOS)
        back.paste(art, ((w - art.width) // 2, (h - art.height) // 2))
        return back
    card = Image.new('RGB', size, (32, 34, 40))
    draw = ImageDraw.Draw(card)
    edge = round(min(size) * 0.05)
    draw.rounded_rectangle((edge, edge, w - edge, h - edge), edge, outline=(92, 98, 112), width=max(2, edge // 12))
    text = note.strip() or '這一顆還沒有圖'
    for scale in (0.12, 0.1, 0.085, 0.07, 0.055, 0.042, 0.03):           # 字多就縮小，縮到最小還放不下就截掉
        font = fonts.load('noto', round(min(size) * scale))
        lines, step = wrap(text, font, w - edge * 4), round(min(size) * scale * 1.4)
        if len(lines) * step <= h - edge * 4 and (len(lines) <= max(3, text.count('\n') + 1) or scale <= 0.055):
            break
    lines = lines[:max(1, (h - edge * 4) // step)]
    top = (h - len(lines) * step) / 2 + step / 2
    for n, line in enumerate(lines):
        draw.text((w / 2, top + n * step), line, font=font, fill=(238, 240, 245), anchor='mm')
    return card


def why_plain(row, ratio):
    """選了特效字卡卻畫不出來的原因；畫得出來回空字串。"""
    if textcards.stage(ratio) is None:
        return '這個比例還沒有特效字卡，先用一般文字卡'
    try:
        textcards.split(row['note'])
    except ValueError as error:
        return str(error)
    return ''


def still(project, key, note, image, ratio, card=None, mute=False):
    """做好（或沿用）這顆鏡頭的頂替小片，回傳檔名。"""
    if card and not image and not why_plain({'note': note}, ratio):
        name = f"分鏡_{key}m_{hashlib.sha1(repr([textcards.LOOK, card, ratio, note.strip(), bool(mute)]).encode()).hexdigest()[:10]}.mp4"
        out = project.assets / name
        if not out.is_file():
            project.assets.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory() as folder:
                part = Path(folder) / 'a.mp4'
                done = subprocess.run([sys.executable, '-B', str(Path(textcards.__file__)), '--one', card, ratio, str(LONGEST), str(part), note.strip(), *(['--quiet'] if mute else [])],
                                      capture_output=True, text=True, timeout=180)
                if done.returncode:
                    raise ValueError('特效字卡畫不出來：' + done.stderr.strip()[-160:])
                ready = out.with_name(out.name + f'.{os.getpid()}.part')
                ready.write_bytes(part.read_bytes())
                ready.replace(out)
        return name
    size = sound.frame_size({'ratio': ratio, 'height': 1080})
    path = project.asset_path(image) if image else None
    if path and path.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.webp'):
        raise ValueError(f'{image} 不是圖')
    stamp = [LOOK, size, path.name, path.stat().st_mtime_ns, path.stat().st_size] if path else [LOOK, size, note.strip()]
    name = f"分鏡_{key}_{hashlib.sha1(repr(stamp).encode()).hexdigest()[:10]}.mp4"
    out = project.assets / name
    if out.is_file():
        return name
    try:
        drawn = picture(size, note, path)
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError(f'{image} 打不開，換一張圖') from error
    project.assets.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        drawn.save(Path(folder) / 'a.png', compress_level=1)
        part = Path(folder) / 'a.mp4'
        done = subprocess.run(['ffmpeg', '-y', '-v', 'error', '-loop', '1', '-framerate', '2', '-t', str(LONGEST), '-i', str(Path(folder) / 'a.png'),
                               '-c:v', 'libx264', '-preset', 'veryfast', '-tune', 'stillimage', '-crf', '16', '-pix_fmt', 'yuv420p', str(part)],
                              capture_output=True, text=True, timeout=120)
        if done.returncode:
            raise ValueError('分鏡圖轉不成影片：' + done.stderr.strip()[-160:])
        ready = out.with_name(out.name + f'.{os.getpid()}.part')
        ready.write_bytes(part.read_bytes())
        ready.replace(out)
    return name


def seconds_of(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not SHORTEST <= value <= 600:
        raise ValueError(f'秒數要 {SHORTEST} 秒以上')
    return float(value)


def edit(project, ask):
    """改分鏡板，同時改好時間軸。ask['op']：
    add {rows:[{note, seconds, image, card}], index}、set {id, note, seconds, image, card, sound, from}、cards {card, sound}（沒有圖的全部換；card：auto＝輪流、null＝一般；sound：true／false＝字卡音效開關，只帶一個就只改那個）、swap {rows:[{id, video}]}（video＝null 退回圖）、
    move {id, to}、remove {id}、ratio {ratio}。回傳 (存好的編輯, 要告訴使用者的話)。"""
    from core import MIN_CLIP, assemble, resolve_clips, ripple_state
    state = project.state()
    op, said = ask.get('op'), []
    board = [dict(row) for row in state['board']]
    units = project.units_now(state)
    clips = [list(c) for c in resolve_clips(units, state['clips'])]
    blank = project.job.get('blank')
    if blank:
        clips = [c for c in clips if c[0] != blank]
    was = [tuple(c) for c in clips]
    ratio = {**sound.DEFAULT_OUTPUT, **state['output']}['ratio']
    if op == 'ratio' or (op == 'add' and not board and ask.get('ratio')):
        ratio = ask.get('ratio')
        state['output'] = sound.clean_output({**state['output'], 'ratio': ratio, 'height': ask['height']} if 'height' in ask else sound.turned(state['output'], ratio))
        ratio = {**sound.DEFAULT_OUTPUT, **state['output']}['ratio']
    elif blank and not state['footage'] and not state['output']:
        ratio = '9:16'
        state['output'] = sound.clean_output({'ratio': ratio})

    def find(key):
        for row in board:
            if row['id'] == key:
                return row
        raise ValueError('沒有這一顆鏡頭（可能已經從時間軸拿掉了）')

    def frames(name):
        return next(f['len'] for f in project.footage({**state, 'footage': [name]}))

    def rename(row, name, carry):
        """這顆鏡頭改用另一個檔：段落、轉場、調色都跟著改名，時間上的位置不動。"""
        old, new = f"v:{row['clip']}", f'v:{name}'
        if old == new:
            return
        state['footage'] = [name if n == row['clip'] else n for n in state['footage']]
        for item in clips:
            if item[0] == old:
                item[0] = new
        was[:] = [(new, *c[1:]) if c[0] == old else c for c in was]
        for item in [*state['fx'], *state['backdrop']]:
            if item.get('on') and item['on'][0] == old:
                item['on'] = [new, *item['on'][1:]]
        for part in ('adjust', 'look'):
            values = state[part].pop(old, None)
            if values and carry:
                state[part][new] = values
        frozen = {n for n in state['freeze'] if n.startswith(f'z:{old}@')}         # 從舊畫面定格的那幾段沒有來源了
        state['freeze'] = [n for n in state['freeze'] if n not in frozen]
        clips[:] = [c for c in clips if c[0] not in frozen]
        state['captions'].pop(row['clip'], None)
        row['clip'] = name

    def refresh(row):
        if is_still(row['clip']):
            rename(row, still(project, row['id'], row['note'], row.get('image'), ratio, row.get('card'), row.get('mute')), True)

    def ahead(rows):
        """會動的字卡一次畫三張，先畫好放著。"""
        rows = [r for r in rows if r.get('card') and not r.get('image')]
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda r: still(project, r['id'], r['note'], None, ratio, r['card'], r.get('mute')), rows))
        plain = [(board.index(r) + 1 if r in board else 0, why_plain(r, ratio)) for r in rows]
        for reason in dict.fromkeys(w for _, w in plain if w):
            said.append('、'.join(f'第 {n} 顆' for n, w in plain if w == reason) + '：' + reason)

    def card_of(value, turn):
        if value == 'auto':
            return list(textcards.MENU)[turn % len(textcards.MENU)]
        if value and value not in textcards.MENU:
            raise ValueError('沒有這種特效字卡')
        return value or None

    def hush(row, value):
        if not isinstance(value, bool):
            raise ValueError('字卡音效只有開和關')
        row.pop('mute', None)
        if not value:
            row['mute'] = True

    def pieces(row):
        return [c for c in clips if c[0] == f"v:{row['clip']}"]

    def lasting(items):
        return sum(assemble.out_frames(a, b, v) for _, a, b, v in items)

    if op == 'add':
        rows = ask.get('rows')
        if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
            raise ValueError('沒有要加的鏡頭')
        if len(board) + len(rows) > MOST:
            raise ValueError(f'分鏡板最多 {MOST} 顆')
        at = len(clips)
        if ask.get('index') is not None and board and int(ask['index']) < len(board):
            before = f"v:{board[max(0, int(ask['index']))]['clip']}"
            at = next(i for i, c in enumerate(clips) if c[0] == before)
        number = max([int(r['id'][1:]) for r in board] + [int(m.group(1)) for p in project.assets.glob('分鏡_k*')
                                                          for m in [re.match(r'分鏡_k(\d+)m?_', p.name)] if m] + [0])      # 不重用編號：復原時舊的小片還在用
        fresh = []
        for turn, row in enumerate(rows):
            number += 1
            card = card_of(row.get('card'), len(board) + turn)
            fresh.append(({'id': f'k{number}', 'clip': '', 'note': str(row.get('note') or '').strip()[:NOTE], **({'image': row['image']} if row.get('image') else {}),
                           **({'card': card} if card else {})}, min(seconds_of(row.get('seconds', 2.0)), LONGEST)))
        board += [row for row, _ in fresh]
        ahead([row for row, _ in fresh])
        for row, want in fresh:
            name = row['clip'] = still(project, row['id'], row['note'], row.get('image'), ratio, row.get('card'))
            state['footage'].append(name)
            clips.insert(at, [f'v:{name}', 0, min(round(want * FPS), frames(name)), 1.0])
            at += 1
    elif op == 'set':
        row = find(ask.get('id'))
        if 'note' in ask:
            row['note'] = str(ask['note'] or '').strip()[:NOTE]
        if 'image' in ask:
            row.pop('image', None)
            if ask['image']:
                project.asset_path(ask['image'])
                row['image'] = ask['image']
        if 'card' in ask:
            row.pop('card', None)
            if card_of(ask['card'], board.index(row)):
                row['card'] = card_of(ask['card'], board.index(row))
        if 'sound' in ask:
            hush(row, ask['sound'])
        if is_still(row['clip']) and {'note', 'card', 'image', 'sound'} & set(ask):
            ahead([row])
        refresh(row)
        if 'seconds' in ask or 'from' in ask:
            mine, size = pieces(row), frames(row['clip'])
            last = mine[-1]
            if 'from' in ask:
                if len(mine) > 1:
                    raise ValueError('這一顆在時間軸上切成好幾段了，請到時間軸調')
                long = last[2] - last[1]
                last[1] = max(0, min(round(float(ask['from']) * FPS), size - MIN_CLIP))
                last[2] = min(size, last[1] + long)
            if 'seconds' in ask:
                rest = round(seconds_of(ask['seconds']) * FPS) - lasting(mine[:-1])
                if rest < MIN_CLIP:
                    raise ValueError('比前面切好的幾段還短，請到時間軸調')
                room = min([size] + [c[1] for c in mine[:-1] if c[1] >= last[2]])
                last[2] = min(room, last[1] + round(rest * last[3]))
                if last[2] - last[1] < round(rest * last[3]) - 1:
                    said.append(f'這一顆最長只能到 {lasting(mine) / FPS:.1f} 秒')
    elif op == 'swap':
        rows = ask.get('rows')
        if not isinstance(rows, list) or not rows:
            raise ValueError('沒有指定要換哪一顆')
        for ask_row in rows:
            row, video = find(ask_row.get('id')), ask_row.get('video')
            mine = pieces(row)
            keep = lasting(mine)
            if video:
                video = project.asset_path(video).name
                if video == row['clip']:
                    continue
                if video in state['footage']:
                    raise ValueError(f'{video} 已經在主畫面上了，一支影片只能放一顆')
                size = frames(video)
                rename(row, video, False)
            else:
                if is_still(row['clip']):
                    continue
                video = still(project, row['id'], row['note'], row.get('image'), ratio, row.get('card'), row.get('mute'))
                size = frames(video)
                rename(row, video, False)
            first = clips.index(mine[0])
            for piece in mine[1:]:                                    # 換了內容，原本的切點沒有意義：收成一整段
                clips.remove(piece)
            clips[first] = [f'v:{video}', 0, min(size, keep), 1.0]
            if size < keep - 1:
                said.append(f'第 {board.index(row) + 1} 顆的影片只有 {size / FPS:.1f} 秒，這一顆跟著變短')
    elif op == 'move':
        row = find(ask.get('id'))
        mine = pieces(row)
        others = [r for r in board if r is not row]
        to = max(0, min(int(ask.get('to', 0)), len(others)))
        clips[:] = [c for c in clips if c[0] != f"v:{row['clip']}"]
        if to < len(others):
            at = next(i for i, c in enumerate(clips) if c[0] == f"v:{others[to]['clip']}")
        else:
            tail = f"v:{others[-1]['clip']}" if others else None
            at = max((i + 1 for i, c in enumerate(clips) if c[0] == tail), default=len(clips))
        clips[at:at] = mine
    elif op == 'remove':
        row = find(ask.get('id'))
        clips[:] = [c for c in clips if c[0] != f"v:{row['clip']}"]
        state['footage'] = [n for n in state['footage'] if n != row['clip']]
        board.remove(row)
        if not clips and not blank:
            raise ValueError('時間軸至少要留一段')
    elif op in ('ratio', 'cards'):
        if op == 'cards':
            for turn, row in enumerate(r for r in board if is_still(r['clip']) and not r.get('image')):
                if 'card' in ask:
                    row.pop('card', None)
                    if card_of(ask['card'], turn):
                        row['card'] = card_of(ask['card'], turn)
                if 'sound' in ask:
                    hush(row, ask['sound'])
        ahead([r for r in board if is_still(r['clip'])])
        for row in board:
            refresh(row)
    else:
        raise ValueError('分鏡板沒有這個動作')

    state['clips'], state['board'] = clips, board
    if clips:
        ripple_state(state, was, [tuple(c) for c in clips])
    return project.save(state, fit=True), '；'.join(said)


def view(project, state):
    from core import resolve_clips
    return spots(state['board'], resolve_clips(project.units_now(state), state['clips']))


def spots(board, clips):
    """給助理看的分鏡板：每顆第幾秒開始、多長、換影片了沒。"""
    from core import assemble
    rows, at = {}, 0
    for name, a, b, speed in clips:
        long = assemble.out_frames(a, b, speed)
        rows.setdefault(name, [at, 0])[1] += long
        at += long
    return [{**row, 'at': round(rows[f"v:{row['clip']}"][0] / FPS, 2), 'seconds': round(rows[f"v:{row['clip']}"][1] / FPS, 2),
             'filmed': not is_still(row['clip'])} for row in board if f"v:{row['clip']}" in rows]
