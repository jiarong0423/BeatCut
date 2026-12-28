#!/usr/bin/env python3
"""剪輯台的資料層：讀出片資料、存使用者的編輯、把編輯變成出片指令。畫面與 HTTP 在 server.py／ui.html。

原則：出片流程原封不動（film_cards）。使用者的改動只寫在 <工作夾>/studio/，不改專案的卡片資料與口白。
  動法、卡片音效                    → 重建卡片資料後走 film_cards（只改音效時用 remix）。
  切開、換順序、刪掉、剪空白、變速  → 不重算版面，照順序剪接底片（assemble.py）。
  疊加素材、額外音軌                → 用 ffmpeg 疊上去。
  字幕是外掛的一層：底片不畫字幕，編輯時在畫面上外掛顯示，出片最後一步才統一燒（burn.py），另存 .srt。
  特效、轉場（fx.py）與自己拍的影片（footage，接在卡片底片後面當主軌素材）一樣走分段快取。
"""
import hashlib
import io
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
CANVAS = HERE.parent / 'canvas'
COVER = HERE.parent / 'cover' / 'cover_gate.py'
sys.path.insert(0, str(CANVAS))
sys.path.insert(0, str(HERE))
import assemble  # noqa: E402
import burn  # noqa: E402
import adjust  # noqa: E402
import board  # noqa: E402
import captions
import density  # noqa: E402
import dub  # noqa: E402
import clipfx  # noqa: E402
import fonts  # noqa: E402
import motion2d  # noqa: E402
import packs  # noqa: E402
import roughcut  # noqa: E402
import cutlist  # noqa: E402
import textcut  # noqa: E402
import subedit  # noqa: E402
import safezone  # noqa: E402
import slots  # noqa: E402
import brand  # noqa: E402
import glossary  # noqa: E402
import highlights  # noqa: E402
import edl  # noqa: E402
import fx  # noqa: E402
import layouts  # noqa: E402
import meter  # noqa: E402
import machine  # noqa: E402
import polish  # noqa: E402
import registry  # noqa: E402
import sound  # noqa: E402
import talk  # noqa: E402
import typeset  # noqa: E402
from rank_cards import ICONS  # noqa: E402
import film_cards  # noqa: E402
import motion_lib  # noqa: E402
import own_sfx  # noqa: E402
import sfxkit  # noqa: E402
import rank_cards as rc  # noqa: E402

FPS, SR = assemble.FPS, assemble.SR
ROLES = {'video': ('main', 'cover'), 'image': ('card',), 'audio': ('music', 'sfx', 'voice')}      # 素材分六類：先決定每個素材的角色再剪
ROLE_NAMES = {'main': '主畫面', 'cover': '補畫面', 'card': '圖卡', 'music': '音樂', 'sfx': '音效', 'voice': '配音'}
LONG_ASSET = 20.0                                                      # 沒指定時：影片、聲音長過這個秒數當主畫面／音樂


def asset_role(kind, seconds, on_main=False, on_top=False):
    """沒指定時素材算哪一類：已經放上主軌＝主畫面、已經疊在上面＝補畫面；都還沒放就看長度。"""
    if kind == 'image':
        return 'card'
    long = (seconds or 0) >= LONG_ASSET
    if kind == 'audio':
        return 'music' if long else 'sfx'
    return 'main' if on_main else 'cover' if on_top else 'main' if long else 'cover'
KINDS = {'.png': 'image', '.jpg': 'image', '.jpeg': 'image', '.webp': 'image', '.mp4': 'video', '.mov': 'video',
         '.mp3': 'audio', '.wav': 'audio', '.m4a': 'audio', '.aac': 'audio'}
MAX_UPLOAD = 300 * 1024 * 1024
MAX_MEDIA = 4 * 1024 * 1024 * 1024        # 匯入素材邊收邊寫檔，手機原片放得下
PROJECTS = machine.films()      # 專案都放這裡
MUSIC_LIBRARY = PROJECTS / 'music_library'      # 自己的配樂放這裡，素材庫就看得到（模板也會用）
EMPTY = {'motion': {}, 'sfx': {}, 'clips': [], 'overlays': [], 'audio': [], 'titles': {}, 'burn': True, 'card': {}, 'fx': [], 'footage': [], 'adjust': {},
         'look': {}, 'freeze': [], 'substyle': {}, 'voice': {}, 'output': {}, 'captions': {}, 'backdrop': [], 'board': []}
MAX_TITLE, MAX_FIELD = 80, 60
SAFE_DATA = HERE / 'safezone.json'      # 量過的字框座標（只有數字）
FIXED = {'tag', 'template', 'kind', 'cue', 'motion', 'sfx'}      # 卡片裡不是畫面字的欄位
REQUIRED = {'big', 'name'}                                        # 清空會讓版面壞掉
MIN_CLIP = 3                                    # 切出來的片段至少 3 格
QUIET_DB, QUIET_MIN, QUIET_PAD = -45.0, 8, 2    # 低於 -45 dB、連續 8 格以上算空白，前後各留 2 格


def read_json(path, default=None):
    path = Path(path)
    if not path.is_file():
        if default is None:
            raise ValueError(f'缺檔 {path}')
        return default
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f'{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')   # 同時寫也不互踩暫存檔
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    temp.replace(path)


class Conflict(ValueError):
    """兩邊改了同一個地方，不能合併；什麼都沒寫入。"""


_ABSENT = object()


def merge(base, mine, theirs):
    """三方合併：回傳合併結果；同一處兩邊改得不一樣就丟 Conflict。"""
    if mine == base:
        return theirs
    if theirs == base or mine == theirs:
        return mine
    if isinstance(mine, dict) and isinstance(theirs, dict):
        old = base if isinstance(base, dict) else {}
        out = {}
        for key in {*mine, *theirs}:
            value = merge(old.get(key, _ABSENT), mine.get(key, _ABSENT), theirs.get(key, _ABSENT))
            if value is not _ABSENT:
                out[key] = value
        return out
    if isinstance(base, list) and isinstance(mine, list) and isinstance(theirs, list):
        same = len(base) == len(mine) == len(theirs) and all(           # 同一批物件，只是各改各的欄位
            all(isinstance(x, dict) for x in row) and len({(x.get('asset'), x.get('name'), str(x.get('on')), x.get('id')) for x in row}) == 1
            for row in zip(base, mine, theirs))
        if same:
            return [merge(*row) for row in zip(base, mine, theirs)]
        if mine[:len(base)] == base and theirs[:len(base)] == base:     # 兩邊都只是在後面加東西
            return theirs + mine[len(base):]
        if all(isinstance(r, list) and len(r) == 3 and isinstance(r[2], str) for r in base + mine + theirs):       # 字幕：一邊改字，另一邊只是聽到後面的
            for edited, longer in ((mine, theirs), (theirs, mine)):
                if longer[:max(len(base) - 1, 0)] == base[:-1] and len(longer) > len(base) and [longer[len(base) - 1][0], longer[len(base) - 1][2]] == [base[-1][0], base[-1][2]]:
                    return join_captions(edited, longer[len(base):])
    raise Conflict('另一個分頁先改了同一個地方')


def join_captions(rows, more):
    """後來聽到的字幕接在後面：接縫重疊的話，前一句讓後一句。"""
    rows, more = [list(r) for r in rows], [list(r) for r in more]
    if rows and more and rows[-1][1] > more[0][0]:
        edge = max(more[0][0], rows[-1][0] + 1)
        rows[-1][1], more[0][0] = edge, edge
        if more[0][1] <= edge:
            more.pop(0)
    return rows + more


def number(value, low, high, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f'{what} 要在 {low}–{high} 之間：{value!r}')
    return round(float(value), 3)


def edit_weight(state):
    """編輯狀態裡「加上去的東西」有幾項：特效、疊素材、音軌、切開的片段、定格。用來看一次存檔是不是讓東西變少了。"""
    return sum(len(state.get(k) or []) for k in ('fx', 'overlays', 'audio', 'clips', 'freeze'))


MAX_TRACK = 12                                  # 主畫面上面最多疊幾軌


def settle(overlays):
    """每個疊加素材放在第幾軌（1＝緊貼主畫面，數字大的在上面）。同一軌同一時間只能有一個：撞到就往上找空的；
    沒指定軌的，疊在比它早放、時間重疊的那些上面（和以前「後放的在上面」一樣）。"""
    placed, out = [], []
    for item in overlays:
        a, b = item['at'], item['at'] + item['dur']
        over = {t for t, x, y in placed if a < y - 0.02 and x < b - 0.02}
        track = item.get('track') or max(over, default=0) + 1
        while track in over:
            track += 1
        if track > MAX_TRACK:
            raise ValueError(f'同一個時間最多疊 {MAX_TRACK} 軌')
        placed.append((track, a, b))
        out.append(track)
    return out


class NotReady(ValueError):
    """要等背景把那一段做好才看得到。"""


def resolve_clips(units, clips):
    """[[單元, 起格, 迄格或 null, 速度?]] → [(單元, 起, 迄, 速度)]；空清單＝原順序整支。底片重出後長度變了就貼齊。"""
    by_name = {u['u']: u for u in units}
    if not clips:
        return [(u['u'], 0, u['len'], 1.0) for u in units]
    out, used = [], {}
    for item in clips:
        if not isinstance(item, (list, tuple)) or len(item) not in (3, 4):
            raise ValueError(f'片段格式不對：{item!r}')
        name, a, b, speed = [*item, 1.0] if len(item) == 3 else item
        if name not in by_name:
            raise ValueError(f'沒有這一段：{name}')
        length = by_name[name]['len']
        if isinstance(a, bool) or not isinstance(a, int) or a < 0 or not (b is None or isinstance(b, int)):
            raise ValueError(f'片段的起迄要是格數：{item}')
        speed = number(speed, 0.5, 2.0, '速度')
        b = length if b is None else min(b, length)
        if b - a < MIN_CLIP:
            continue
        if any(a < y and x < b for x, y in used.setdefault(name, [])):
            raise ValueError(f'{name} 有重疊的片段')
        used[name].append((a, b))
        out.append((name, a, b, speed))
    if not out:
        raise ValueError('至少要留一段')
    return out


def pack_clips(units, resolved):
    """存檔格式：切到段尾的迄格記 null、原速不記速度；跟原順序一樣就存空清單。"""
    lengths = {u['u']: u['len'] for u in units}
    if resolved == resolve_clips(units, []):
        return []
    return [[u, a, None if b == lengths[u] else b] + ([] if v == 1 else [v]) for u, a, b, v in resolved]


def frame_runs(units, resolved):
    """換算成底片上的 [起格, 迄格, 速度]，相連且同速的併起來。"""
    base = {u['u']: u['base'] for u in units}
    runs = []
    for name, a, b, speed in resolved:
        start, end = base[name] + a, base[name] + b
        if runs and runs[-1][1] == start and runs[-1][2] == speed:
            runs[-1][1] = end
        else:
            runs.append([start, end, speed])
    return runs


def clip_starts(resolved):
    """每一段在成片的起始格，最後多一個總格數。"""
    starts = [0]
    for _, a, b, speed in resolved:
        starts.append(starts[-1] + assemble.out_frames(a, b, speed))
    return starts


def transition_clip(resolved, on):
    """轉場掛在某一段的開頭（跟著那段移動）。回傳第幾段；那段不在、或前面沒有東西可轉就回 None。"""
    found = [i for i, clip in enumerate(resolved) if clip[0] == on[0]]
    if not found:
        return None
    index = next((i for i in found if resolved[i][1] == on[1]), found[0])
    return index or None


def _clip_layout(resolved):
    """[(u, a, b, speed)] → [{'u', 'a', 'b', 'speed', 'out', 'frames'}] 供 ride() 對位。"""
    out, rows = 0, []
    for u, a, b, speed in resolved:
        frames = assemble.out_frames(a, b, speed)
        rows.append({'u': u, 'a': a, 'b': b, 'speed': speed, 'out': out, 'frames': frames})
        out += frames
    return rows


def ride(was, now, fps, at, dur=None, stay=False):
    """純函式（與 ui.html 的 ride 同規則）：主軌從 was 變成 now，原本在 at 秒、長 dur 秒的東西跟著壓著的畫面走。
    從片頭蓋到片尾的跟著片長；從片頭開始的聲音（stay）留在片頭。
    回傳 (at1, dur1, gone)：gone=True 表示壓著的畫面整個被剪掉。"""
    end0 = was[-1]['out'] + was[-1]['frames'] if was else 0
    end1 = now[-1]['out'] + now[-1]['frames'] if now else 0
    f, eps, snap = at * fps, 1e-6, 0.02
    if not was or not now or f >= end0 - snap:
        return at, dur, False

    def near(vals, to):
        return min(vals, key=lambda x: abs(x - to))

    def spot(n, s):
        return n['out'] + (n['frames'] if s >= n['b'] - eps else min((s - n['a']) / n['speed'], n['frames']))

    def locate(pos, tail):
        idx = next((i for i, c in enumerate(was)
                    if (pos <= c['out'] + c['frames'] + snap if tail else pos < c['out'] + c['frames'] - snap)), -1)
        if idx < 0:
            return None
        c = was[idx]
        same = [pos + n['out'] - c['out'] for n in now
                if n['u'] == c['u'] and n['a'] == c['a'] and n['b'] == c['b'] and n['speed'] == c['speed']]
        if same:
            return near(same, pos), True
        s = c['b'] if (tail and pos >= c['out'] + c['frames'] - snap) else min(max(c['a'] + (pos - c['out']) * c['speed'], c['a']), c['b'])
        hit = [spot(n, s) for n in now if n['u'] == c['u'] and
               ((n['a'] < s - eps and s <= n['b'] + eps) if tail else (n['a'] <= s + eps and s < n['b'] - eps))]
        if hit:
            return near(hit, pos), True

        def ahead(j):
            lo, hi = (s if j == idx else was[j]['a']), was[j]['b']
            cands = sorted(((max(lo, n['a']), n) for n in now if n['u'] == was[j]['u'] and n['b'] > lo + eps and n['a'] < hi - eps), key=lambda x: x[0])
            return spot(cands[0][1], cands[0][0]) if cands else None

        def behind(j):
            lo, hi = was[j]['a'], (s if j == idx else was[j]['b'])
            cands = sorted(((min(hi, n['b']), n) for n in now if n['u'] == was[j]['u'] and n['a'] < hi - eps and n['b'] > lo + eps), key=lambda x: -x[0])
            return spot(cands[0][1], cands[0][0]) if cands else None

        order = ((behind, -1), (ahead, 1)) if tail else ((ahead, 1), (behind, -1))
        for look, step in order:
            j = idx
            while 0 <= j < len(was):
                got = look(j)
                if got is not None:
                    return got, False
                j += step
        return None

    whole = f < snap and dur is not None and f + dur * fps >= end0 - 1 - snap
    head = f < snap and (whole or stay or dur is None)
    first = locate(f, False)
    start = (0.0, first[1] if first else True) if head else first
    if start is None:
        return at, dur, False
    at1 = at if abs(start[0] - f) < 1e-4 else round(max(0.0, start[0] / fps), 3)
    if dur is None:
        return at1, dur, (not head and not start[1])
    e = f + dur * fps
    last = None if whole else locate(min(e, end0), True)
    stop = (end1 + (e - end0)) if whole else (last[0] + max(0.0, e - end0) if last else None)
    length = dur if stop is None else (stop - start[0]) / fps
    gone = length < 0.2
    dur1 = dur if (abs(length - dur) < 1e-4 or gone) else round(length, 3)
    return at1, dur1, (gone and not start[1])


def ripple_state(state, was_clips, now_clips, fps=FPS):
    """主軌從 was_clips 變成 now_clips 時，把 state 裡的非轉場特效、疊加素材、音軌跟著原畫面移動。回傳壓著畫面整個被剪掉的件數。"""
    was, now = _clip_layout(was_clips), _clip_layout(now_clips)
    lost = 0
    items = [*(x for x in state.get('fx') or [] if 'on' not in x),
             *(state.get('overlays') or []),
             *(state.get('audio') or [])]
    for item in items:
        if 'at' not in item:
            continue
        at1, dur1, gone = ride(was, now, fps, item['at'], item.get('dur'), any(item is a for a in state.get('audio') or []))
        item['at'] = at1
        if 'dur' in item and dur1 is not None:
            item['dur'] = dur1
        if gone:
            lost += 1
    return lost


def gate_needed(layout):
    """排版型之前要不要過遮擋閘門：有字幕、疊加素材或文字特效（文字特效沒有 events／overlays 也會蓋臉）。"""
    return bool(layout.get('events') or layout.get('overlays')
                or any(str(e.get('name', '')).startswith('text') for e in layout.get('fx') or []))


def layered(overlays):
    """要疊的素材是第幾個，從最下面那一軌排到最上面；藏起來的不算。"""
    tracks = settle(overlays)
    return sorted((i for i, o in enumerate(overlays) if not o.get('off')), key=lambda i: tracks[i])


def fx_frames(resolved, items):
    """換成成片格數：[{name, f0, f1, strength, ...參數}]。"""
    starts = clip_starts(resolved)
    out = []
    for item in items:
        if 'on' in item:
            index = transition_clip(resolved, item['on'])
            if index is None:
                continue
            f0 = starts[index]
        else:
            f0 = round(item['at'] * FPS)
        f1 = min(f0 + max(round(item['dur'] * FPS), 1), starts[-1])
        if f1 > f0:
            extra = {k: v for k, v in item.items() if k not in ('name', 'at', 'dur', 'on', 'strength')}
            out.append({'name': item['name'], 'f0': f0, 'f1': f1, 'strength': item.get('strength', 1.0), **extra})
    return out


def engine_files():
    """改了就要重做特效段落的程式檔。"""
    return [HERE / 'fx.py', HERE / 'registry.py', HERE / 'cutout.py', HERE / 'backdrop.py', HERE / 'smallmodel.py', HERE / 'typeset.py', HERE / 'adjust.py', HERE / 'clipfx.py', HERE / 'fonts.py',
            HERE.parent / 'effects' / 'fxlib.py', *sorted((HERE / 'plugins').glob('*.py'))]


def has_audio(path):
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries', 'stream=index', '-of', 'csv=p=0',
                          str(path)], capture_output=True, text=True, timeout=60, check=True)
    return bool(out.stdout.strip())


def tone_sites(card):
    """這張卡哪些地方可以換顏色（欄位路徑的前綴）。"""
    kind = rc.route(card)['template']
    if kind == 'word':
        return ['']
    if kind == 'tiles':
        return [f'tiles.{i}.' for i in range(len(card['tiles']))]
    if kind == 'compare':
        return ['left.', 'right.']
    return []


def fields_of(card):
    """畫面上可改的欄位：{路徑: 目前值}。"""
    out = {}

    def walk(node, path):
        items = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else None
        if items is None:
            if isinstance(node, str):
                out[path] = node
            return
        for key, value in items:
            if key not in FIXED:
                walk(value, f'{path}.{key}' if path else str(key))
    walk(card, '')
    for prefix in tone_sites(card):
        out.setdefault(prefix + 'tone', 'red' if prefix == '' else 'blue')
    return out


def set_field(card, path, value):
    """回傳改好一個欄位的卡片複本。"""
    fields = fields_of(card)
    if path not in fields:
        raise ValueError(f'這個物件不能改：{path}')
    if not isinstance(value, str) or '\n' in value or len(value) > MAX_FIELD:
        raise ValueError(f'{path} 的字太長或有換行')
    last = path.rsplit('.', 1)[-1]
    if last == 'icon' and value and value not in {p.stem for p in ICONS.glob('*.png')}:
        raise ValueError(f'沒有這個圖示：{value}')
    if last == 'tone' and value not in rc.TONES:
        raise ValueError(f'沒有這個顏色：{value}')
    if last in REQUIRED and not value.strip():
        raise ValueError(f'{path} 不能清空')
    out = json.loads(json.dumps(card))
    node, keys = out, path.split('.')
    for key in keys[:-1]:
        node = node[int(key)] if isinstance(node, list) else node[key]
    node[int(keys[-1]) if isinstance(node, list) else keys[-1]] = value
    return out


def sub_events(units, runs, marks, texts, captions=None, clocks=None, trace=None):
    """照剪接後的順序算出字幕：[[成片起格, 迄格, 字幕, [金色詞]]]。章節卡沒有字幕。
    自己的影片：一句字幕被剪到只剩一部分，就只顯示還講得到的那幾個字（clocks＝{影片名: 每個字的時間}，沒有就照字數平均分）；
    同一句被剪成幾段、在成片上接著的，併成一句。trace（給一個空清單）會記下 [影片名, 來源起格, 迄格, 第幾個事件, 那句原本的起格, 迄格, 字]。"""
    kept = {u['u']: [(max(s, u['base']) - u['base'], min(e, u['base'] + u['len']) - u['base']) for s, e, _ in runs
                     if s < u['base'] + u['len'] and e > u['base']] for u in units if u.get('footage')}
    events, done, tail = [], 0, None                   # tail＝上一個事件是哪一句字幕、到成片第幾格、留了哪幾個字
    for start, end, speed in runs:
        count = assemble.out_frames(start, end, speed)
        for unit in units:
            lo, hi = max(start, unit['base']), min(end, unit['base'] + unit['len'])
            still = unit.get('freeze')
            own = unit.get('footage') or (still['of'][2:] if still and still['of'].startswith('v:') else None)
            if own:                                     # 自己的影片：自動字幕跟著來源格數走
                for first, last, line in (captions or {}).get(own, []) if lo < hi else []:
                    if still:
                        a, b = (lo, hi) if first <= still['frame'] < last else (lo, lo)
                    else:
                        a, b = max(lo, unit['base'] + first), min(hi, unit['base'] + last)
                    x, y = done + round((a - start) / speed), min(done + round((b - start) / speed), done + count)
                    if y <= x:
                        continue
                    keep = [True] * len(line) if still else subedit.kept_chars(
                        first, last, line, a - unit['base'], b - unit['base'], (clocks or {}).get(own), kept.get(unit['u'], ()))
                    if not any(keep):                   # 這一小段裡一個字都沒講到：不顯示
                        continue
                    key = (own, first, last, line)
                    if tail and tail[0] == key and tail[1] == x and not still:      # 同一句接著來：併成一句
                        keep = [k or t for k, t in zip(keep, tail[2])]
                        events[-1][1], events[-1][2] = y, subedit.shown(line, keep)
                    else:
                        events.append([x, y, subedit.shown(line, keep), []])
                    tail = None if still else (key, y, keep)
                    if trace is not None and not still:
                        trace.append([own, a - unit['base'], b - unit['base'], len(events) - 1, first, last, line])
                continue
            text = texts.get(unit['shot'], '')
            if unit['card'] or lo >= hi or not text:
                continue
            points = marks.get(unit['shot']) or [[0, []]]
            if unit.get('freeze'):                      # 定格：停住那一刻的字幕一直掛著
                words = next((w for first, w in reversed(points) if unit['freeze']['frame'] >= first), [])
                x, y = done + round((lo - start) / speed), min(done + round((hi - start) / speed), done + count)
                if y > x:
                    events.append([x, y, text, [w for w in words if w in text]])
                continue
            for index, (first, words) in enumerate(points):
                last = points[index + 1][0] if index + 1 < len(points) else unit['len']
                a, b = max(lo, unit['base'] + first), min(hi, unit['base'] + last)
                if a >= b:
                    continue
                x, y = done + round((a - start) / speed), min(done + round((b - start) / speed), done + count)
                if y > x:
                    events.append([x, y, text, [w for w in words if w in text]])
        done += count
    return events


def sub_lines(events):
    """字幕事件 → [[起格, 迄格, 字]]：同一句連著的併成一段。"""
    lines = []
    for start, end, text, _ in events:
        if lines and lines[-1][2] == text and lines[-1][1] >= start - 1:
            lines[-1][1] = end
        else:
            lines.append([start, end, text])
    return lines


def stamp(frame, mark=','):
    ms = round(frame * 1000 / FPS)
    return f'{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{mark}{ms % 1000:03d}'


def srt(events):
    """外掛字幕檔（SRT）：同一句連著的併成一段。"""
    return ''.join(f'{n}\n{stamp(a)} --> {stamp(b)}\n{text}\n\n' for n, (a, b, text) in enumerate(sub_lines(events), 1))


def vtt(events):
    """網頁用的字幕檔（WebVTT）：內容和 SRT 同一份，只是格式不同。"""
    return 'WEBVTT\n\n' + ''.join(f'{stamp(a, ".")} --> {stamp(b, ".")}\n{text}\n\n' for a, b, text in sub_lines(events))


def transcript_text(events):
    """純文字逐字稿：一句一行，不帶時間。"""
    return ''.join(text + '\n' for _, _, text in sub_lines(events))


def chapter_marks(units, runs, titles):
    """照剪接後的順序找出每個章節卡在成片的第幾格：[[成片起格, 章節名]]。titles＝{鏡號: 章節名}。同一張卡被切成幾段只算第一次。"""
    marks, done, seen = [], 0, set()
    for start, end, speed in runs:
        for unit in units:
            lo, hi = max(start, unit['base']), min(end, unit['base'] + unit['len'])
            if lo < hi and unit.get('card') and unit['u'] not in seen and titles.get(unit['shot']):
                seen.add(unit['u'])
                marks.append([done + round((lo - start) / speed), titles[unit['shot']]])
        done += assemble.out_frames(start, end, speed)
    return marks


def edit_notes(title, pieces, cuts, fps=30):
    """剪輯說明（純文字）：成片每一段用哪支影片的哪裡，以及剪掉了哪些（原因、被剪的字）。
    pieces＝[{'at': 成片起格, 'len': 佔幾格, 'name': 影片檔名或 None, 'label', 'a', 'b', 'speed'}]；cuts＝cutlist 的列。"""
    def clock(frame):
        sec = frame / fps
        return f'{int(sec // 60)}:{sec % 60:04.1f}'
    total = sum(p['len'] for p in pieces)
    out = [f'剪輯說明：{title}', f'成片長度 {clock(total)}，共 {len(pieces)} 段', '', '一、成片每一段的來源']
    for n, p in enumerate(pieces, 1):
        source = f'{p["name"]}　{clock(p["a"])}–{clock(p["b"])}' if p['name'] else f'剪輯台算的畫面（{p["label"]}）'
        speed = '' if p['speed'] == 1 else f'　{p["speed"]:g} 倍速'
        out.append(f'{n}. 成片 {clock(p["at"])}–{clock(p["at"] + p["len"])}　←　{source}{speed}')
    out += ['', f'二、剪掉的部分（{len(cuts)} 處）' if cuts else '二、剪掉的部分：沒有']
    for n, row in enumerate(cuts, 1):
        text = f'「{row["text"]}」' if row.get('text') else ''
        out.append(f'{n}. {row.get("name") or row["unit"]}　{clock(row["a"])}–{clock(row["b"])}　{row["why"]}{text}')
    return '\n'.join(out) + '\n'


def chapter_text(marks):
    """影片平台說明欄用的章節：「0:00 片頭」一行一個；第一個章節不在片頭就補一行片頭。沒有章節回傳空字串。"""
    if not marks:
        return ''
    rows = ([[0, '片頭']] if marks[0][0] > FPS else []) + marks
    rows[0] = [0, rows[0][1]]

    def clock(frame):
        sec = frame // FPS
        return f'{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}' if sec >= 3600 else f'{sec // 60}:{sec % 60:02d}'
    return ''.join(f'{clock(frame)} {title}\n' for frame, title in rows)


def safe_name(name):
    """上傳檔名只留安全字元，副檔名要在清單裡。"""
    name = Path(str(name).replace('\\', '/')).name
    stem, suffix = Path(name).stem, Path(name).suffix.lower()
    if suffix not in KINDS:
        raise ValueError(f'不支援的檔案類型：{suffix or name}')
    stem = re.sub(r'[^\w\-㐀-鿿 ]', '_', stem).strip()[:60] or 'asset'
    return ('_' if machine.reserved(stem) else '') + stem + suffix


def shown_frame(clips, base, f):
    """成片第 f 格＝（單元, 預覽片第幾格）。"""
    at = 0
    for name, a, b, speed in clips:
        count = assemble.out_frames(a, b, speed)
        if f < at + count:
            return name, base[name] + min(a + int((f - at) * speed), b - 1)
        at += count
    raise ValueError(f'成片沒有第 {f} 格')


def shown_size(path):
    """影片看起來的寬高：手機直拍常存成橫的再加旋轉記號，要照轉過的算。"""
    raw = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height:stream_side_data=rotation',
                          '-of', 'json', str(path)], capture_output=True, text=True, check=True, timeout=60).stdout
    stream = json.loads(raw)['streams'][0]
    turn = next((abs(int(float(d['rotation']))) for d in stream.get('side_data_list', []) if 'rotation' in d), 0)
    return (stream['height'], stream['width']) if turn % 180 == 90 else (stream['width'], stream['height'])


def nearest_ratio(width, height):
    return min(sound.RATIOS, key=lambda r: abs(math.log(width / height) - math.log(sound.RATIOS[r][0] / sound.RATIOS[r][1])))


class Project:
    def __init__(self, work):
        self.work = Path(work).expanduser().resolve()
        self.studio = self.work / 'studio'
        self.assets = self.studio / 'assets'
        self.film = self.work / 'full_cards'
        self.job = read_json(self.film / 'full.job.json')
        self.spec_source = self.work / 'work' / 'director' / 'film_script.json'
        for path in (self.spec_source, Path(self.job['cards']), Path(self.job['voice'])):
            if not path.exists():
                raise ValueError(f'缺 {path}')
        self.shapes, self.marks_cache, self.plans, self.fitting = {}, {}, {}, None
        self.footage_cache = {}

    # ── 現況 ──────────────────────────────────────────
    def base_film(self):
        own = self.studio / 'base.mp4'
        return own if own.is_file() else self.film / 'rank_full_cards.mp4'

    def timeline(self):
        own = self.studio / 'base.timeline.json'
        return read_json(own if own.is_file() else self.film / 'rank_full_cards.timeline.json')

    def built(self):
        """聲音（音效、動法）與預覽畫面（卡片、動法）目前各照哪一份編輯做的。"""
        sound = read_json(self.studio / 'built.json', {})
        picture = read_json(self.studio / 'preview.json', {}) if (self.studio / 'preview.mp4').is_file() else {}
        return {'motion': picture.get('motion', sound.get('motion', {})), 'sfx': sound.get('sfx', {}),
                'card': picture.get('card', {}), 'footage': picture.get('footage', []), 'sound_motion': sound.get('motion', {}),
                'adjust': picture.get('adjust', {}), 'look': picture.get('look', {}), 'freeze': picture.get('freeze', []),
                'canvas': picture.get('canvas', [1920, 1080]), 'fits': picture.get('fits', {}),
                'clean': (self.studio / 'preview.mp4').is_file()}

    def placings(self, state):
        """哪幾支影片不是照預設放：{影片名: 放法}。"""
        return {f['name']: f['fit'] for f in self.footage(state) if f.get('fit')}

    def view_film(self):
        """預覽用的片：有分段預覽片就用它（沒燒字幕、關鍵格密），否則用聲音來源那支。"""
        own = self.studio / 'preview.mp4'
        return own if own.is_file() else self.base_film()

    def stale(self):
        """已經有預覽片，而它跟目前的編輯不一樣。"""
        state, built = self.state(), self.built()
        now = (state['card'], state['motion'], state['sfx'], state['motion'], state['footage'], state['adjust'], state['look'], state['freeze'],
               self.canvas(state), self.placings(state))
        return built['clean'] and now != (built['card'], built['motion'], built['sfx'], built['sound_motion'], built['footage'],
                                          built['adjust'], built['look'], built['freeze'], built['canvas'], built['fits'])

    def stamps(self):
        """(編輯版本, 預覽片版本)；頁面靠它發現外部微調與新預覽。"""
        return tuple(str(p.stat().st_mtime_ns) if p.is_file() else ''
                     for p in (self.studio / 'edits.json', self.studio / 'preview.mp4'))

    def context(self):
        """(腳本, job)。"""
        return self.film / 'full.spec.json', self.film / 'full.job.json'

    def marks(self, shots, job_path):
        """每一鏡字幕的金色詞何時亮：{鏡號: [[第幾格起, [詞]]]}。"""
        key = (str(job_path), Path(job_path).stat().st_mtime_ns, len(shots), shots[-1]['frame0'])
        if key not in self.marks_cache:
            job = read_json(job_path)
            data = read_json(job['cards'])
            out = {}
            for shot in shots:
                points = []
                for index in range(shot['frames']):
                    words = film_cards.words_at(data, shot, index, job['beat'])
                    if not points or points[-1][1] != words:
                        points.append([index, words])
                out[shot['id']] = points
            self.marks_cache = {key: out}
        return self.marks_cache[key]

    def fits(self, text):
        """字幕縮到最小字級還放得下才收。"""
        if self.fitting is None:
            self.fitting = burn.Pen(1)
        size = film_cards.sub_size(self.fitting, text)
        return self.fitting.width_of(text, size, 'Bold') <= film_cards.SUB_LIMIT

    def polish_table(self, drafts=None):
        """潤稿表：口白、字幕行、拍點。drafts 有給就先存。"""
        shots = self.timeline()
        if not shots or any('beats' not in s for s in shots):          # 自己的影片沒有照腳本配的口白，沒有拍點可對
            raise ValueError('這支片不是照腳本配音的，用不到潤稿')
        path = self.studio / 'polish.json'
        if drafts is None:
            drafts = read_json(path, {})
            drafts = polish.clean_drafts({k: v for k, v in drafts.items() if k in {s['id'] for s in shots}}, shots)
        else:
            drafts = polish.clean_drafts(drafts, shots)
            write_json(path, drafts)
        return {**polish.plan(shots, drafts, self.job['beat']), 'drafts': drafts}

    def polish_export(self):
        """寫出重配用唸稿（只含改過的鏡）和新時間軸的字幕檔。"""
        table = self.polish_table()
        out = self.studio / 'polish'
        out.mkdir(parents=True, exist_ok=True)
        write_json(out / 'say.json', polish.script(table))
        (out / 'subtitles.srt').write_text(polish.srt(table), encoding='utf-8')
        return {'script': str(out / 'say.json'), 'srt': str(out / 'subtitles.srt'), 'shots': table['total']['changed']}

    def state(self):
        saved = read_json(self.studio / 'edits.json', {})
        return {key: saved.get(key, json.loads(json.dumps(value))) for key, value in EMPTY.items()}

    def asset_path(self, name):
        path = self.assets / safe_name(name)
        if not path.is_file():
            raise ValueError(f'素材不存在：{name}')
        return path

    def add_music(self, track):
        """曲庫裡的一首複製進專案素材；回傳素材名。同一首只複製一次。"""
        if str(track).startswith(packs.SONG):
            return packs.take(self, str(track)[len(packs.SONG):])
        source = (MUSIC_LIBRARY / str(track)).resolve()
        if not source.is_relative_to(MUSIC_LIBRARY.resolve()) or not source.is_file() or KINDS.get(source.suffix.lower()) != 'audio':
            raise ValueError(f'曲庫裡沒有這首：{track}')
        name = safe_name(source.name)
        self.assets.mkdir(parents=True, exist_ok=True)
        if not (self.assets / name).is_file():
            part = self.assets / (name + '.part')
            shutil.copyfile(source, part)
            part.replace(self.assets / name)
        return name

    def template_file(self):
        return self.work.parent / 'my_templates.json'

    def saved_templates(self):
        """自己存的模板；用到的特效已經不在的項目略過，整組沒東西就不列。"""
        out = []
        for row in read_json(self.template_file(), []):
            items = [i for i in row.get('items', []) if 'sound' in i or i.get('name') in registry.ENTRIES]
            if any('name' in i for i in items) or row.get('slots'):
                out.append({**row, 'items': items, 'group': '我的模板', 'mine': True, 'from_start': True})
        return out

    def library_track(self, asset):
        for key, (card, _) in packs.cards().items():
            if card['kind'] == 'music' and asset == f"{card['id']}{Path(card['file']).suffix}":
                return packs.SONG + key
        for path in sorted(MUSIC_LIBRARY.rglob('*')):
            if path.is_file() and KINDS.get(path.suffix.lower()) == 'audio' and safe_name(path.name) == asset:
                return path.relative_to(MUSIC_LIBRARY).as_posix()
        return None

    def save_template(self, title, items, music=None, substyle=None, cuts=None, overlays=None, total=None, ratio=None):
        """把目前的剪法存成模板：特效、字、轉場、音效、曲庫配樂、字幕樣式。同名就蓋掉舊的。
        影片、口白是這支片自己的東西，不存；畫面軌的切點（切法）會存；疊加素材只存位置和樣子，變成「素材欄位」（補畫面 1、圖卡 2…），
        套用時填進那支片自己的素材（overlays＝目前的疊加素材，total＝片長秒數）。ratio＝存的時候的出片比例：同一個名字每種比例各存一份，
        同名同比例才蓋掉。回傳 (代號, 沒存到的說明)。"""
        title = str(title or '').strip()
        if not 0 < len(title) <= 30:
            raise ValueError('模板名稱要 1 到 30 個字')
        if not isinstance(items, list) or len(items) > 300:
            raise ValueError('模板內容不對（最多 300 項）')
        kept, skipped = [], []
        for item in items:
            start = number(item.get('from', 0), 0, 1e6, '起點')
            if 'sound' in item:
                sound_name = str(item['sound'])
                if sound_name.startswith(('kit:', 'sfx:')):
                    kept.append({'sound': sound_name, 'from': start, 'db': number(item.get('db', -10), -40, LOUDEST, '音量'),
                                 **({'dur': number(item['dur'], 0.1, 1e6, '放幾秒')} if item.get('dur') else {})})
                continue
            entry = registry.ENTRIES.get(item.get('name'))
            if entry is None:
                raise ValueError(f"沒有這個特效：{item.get('name')}")
            if fx.kind(item['name']) == 'transition':
                kept.append({'name': item['name'], 'from': start, 'join': True, 'dur': number(item.get('dur', 0.5), 0.1, 3, '轉場長度')})
                continue
            row = {'name': item['name'], 'from': start, 'dur': number(item.get('dur', 2.0), 0.1, 1e6, '長度'),
                   'strength': number(item.get('strength', 1.0), 0.1, 1, '強度'), **registry.clean_fields(entry, item), **registry.clean_keys(entry, item)}
            if item.get('whole'):
                row['whole'] = True
            kept.append(row)
        fields = []
        if isinstance(overlays, list) and overlays:
            kinds = {}
            for item in overlays[:200]:
                try:
                    kinds[str(item.get('asset'))] = KINDS[self.asset_path(str(item.get('asset'))).suffix.lower()]
                except (ValueError, KeyError, OSError):
                    continue                                        # 素材不在了：這一個不變成欄位
            rows = [{**o, 'at': number(o.get('at', 0), 0, 1e6, '起點'), 'dur': number(o.get('dur', 0), 0.2, 1e6, '長度')} for o in overlays[:200] if str(o.get('asset')) in kinds]
            fields = slots.clean(slots.capture(rows, kinds, number(total if total is not None else 1e6, 0.1, 1e6, '片長')))
        if not any('name' in i for i in kept) and not fields:
            raise ValueError('時間軸上還沒有特效、字、轉場或疊加素材可以存')
        ratio = '%d:%d' % sound.shape(ratio or '16:9')                      # 模板每種出片比例各存一份
        row = {'key': 'my_' + hashlib.sha1((title if ratio == '16:9' else f'{title}|{ratio}').encode()).hexdigest()[:10], 'name': title, 'ratio': ratio,
               'use': '自己存的剪法' + (f'（{ratio}）' if ratio != '16:9' else '') + (f'；素材欄位：{slots.summary(fields)}' if fields else ''), 'items': kept}
        if fields:
            row['slots'] = fields
        if isinstance(cuts, list) and cuts:
            row['cuts'] = sorted({round(number(t, 0.1, 1e6, '切點'), 2) for t in cuts[:200]})
        if music:
            track = self.library_track(str(music.get('asset')))
            if track:
                row.update(music=track, volume=number(music.get('volume', -18), -40, LOUDEST, '配樂音量'))
            else:
                skipped.append(f"{music.get('asset')} 不在配樂曲庫，配樂沒存")
        if isinstance(substyle, dict) and substyle.get('style') in typeset.STYLES and substyle.get('font', 'noto') in dict(fonts.available()):
            row['substyle'] = {'style': substyle['style'], 'font': substyle.get('font', 'noto')}
        with self.lock:
            rows = [r for r in read_json(self.template_file(), []) if r.get('key') != row['key']]
            self.write_templates(rows + [row])
        return row['key'], skipped

    def template_fill(self, fields, clips=None, overlays=None, at=0.0, assets=None):
        """套模板時把這支片的素材填進模板的素材欄位（規則在 slots.py）。回傳 {'placed': 要放上疊加軌的項目, 'notes': 白話說明}。
        只算不存：頁面跟模板的其他東西一起套（⌘Z 可復原）。clips、overlays＝頁面現在的片段和疊加素材。"""
        state = self.state()
        resolved = resolve_clips(self.units_now(state), state['clips'] if clips is None else clips)
        busy = []
        for item in (state['overlays'] if overlays is None else overlays):
            busy.append({'asset': str(item.get('asset')), 'at': number(item.get('at', 0), 0, 1e6, '起點'),
                         'dur': number(item.get('dur', 0.2), 0, 1e6, '長度'), 'mode': item.get('mode')})
        return slots.fill(slots.clean(fields), self.asset_list() if assets is None else assets, clip_starts(resolved)[-1] / FPS, busy, number(at, 0, 1e6, '起點'))

    def auto_cover(self, clips=None, overlays=None, captions_now=None):
        """自動補畫面：照字幕的句子開頭，把「補畫面」分類的素材隔一陣子放一段（位置規則在 slots.auto，填法規則在 slots.fill）。
        只算不存，頁面照一般的改動存（⌘Z 可復原）。回傳 {'placed', 'notes', 'want': 想放幾段}。"""
        state = self.state()
        if clips is not None:
            state = {**state, 'clips': clips}
        if captions_now is not None:
            state = {**state, 'captions': captions_now}
        resolved = resolve_clips(self.units_now(state), state['clips'])
        state['clips'] = [list(c) for c in resolved]
        dur = clip_starts(resolved)[-1] / FPS
        listed = [a for a in self.asset_list() if a['name'] not in state['footage']]      # 已經在主軌上的影片不拿來蓋自己
        pool = [a for a in listed if a.get('role') == 'cover' and a['kind'] == 'video']
        if not pool:
            raise ValueError('素材區沒有分在「補畫面」的影片（主軌上那幾支不算）：先加幾段，或在「我的素材」把影片改分到補畫面')
        shots = self.timeline()
        units = self.units(shots, self.footage(state), state['freeze'])
        base = {u['u']: u['base'] for u in units}
        runs = [[base[u] + a, base[u] + b, v] for u, a, b, v in resolved]
        texts = {s['id']: state['titles'].get(s['id'], s['sub']) for s in shots}
        spoken = [[a / FPS, b / FPS, text] for a, b, text in sub_lines(sub_events(units, runs, {}, texts, state['captions'], self.caption_clocks(units)))]
        fields = slots.auto(spoken, dur, len(pool))
        got = self.template_fill(fields, state['clips'], overlays, assets=listed)
        return {**got, 'want': len(fields)}

    # ── 品牌包（字幕樣式、主色、標誌、配樂存成一份；規則在 brand.py） ──
    def brand_file(self):
        return self.work.parent / 'brand_kits.json'

    def brand_dir(self):
        return self.work.parent / 'brand_kits'

    def saved_brands(self):
        return [{**row, 'parts': brand.parts(row)} for row in read_json(self.brand_file(), []) if isinstance(row, dict) and row.get('key')]

    def save_brand(self, name, overlays, audio, substyle, output, total):
        """把這支片的字幕樣式、版型主色、整支都在的角落標誌、曲庫配樂存成品牌包；標誌檔複製一份到品牌包資料夾。同名蓋掉。回傳代號。"""
        kinds, tidy = {}, []
        for item in (overlays or [])[:200]:
            try:
                kinds[str(item.get('asset'))] = KINDS[self.asset_path(str(item.get('asset'))).suffix.lower()]
            except (ValueError, KeyError, OSError):
                continue
            tidy.append({**item, 'at': number(item.get('at', 0), 0, 1e6, '起點'), 'dur': number(item.get('dur', 0), 0, 1e6, '長度')})
        kit = brand.capture(name, tidy, [a for a in (audio or [])[:200] if isinstance(a, dict)], substyle, output, kinds,
                            number(total, 0.1, 1e6, '片長'), self.library_track)
        if 'substyle' in kit and (kit['substyle']['style'] not in typeset.STYLES or kit['substyle']['font'] not in dict(fonts.available())):
            raise ValueError('字幕樣式或字型不認得')
        if 'music' in kit:
            kit['music']['volume'] = number(kit['music']['volume'], -40, LOUDEST, '配樂音量')
        kit['key'] = 'brand_' + hashlib.sha1(kit['name'].encode()).hexdigest()[:10]
        with self.lock:
            if 'logo' in kit:
                source = self.asset_path(kit['logo']['asset'])
                kit['logo']['asset'] = source.name
                folder = self.brand_dir() / kit['key']
                folder.mkdir(parents=True, exist_ok=True)
                part = folder / (source.name + '.part')
                shutil.copyfile(source, part)
                part.replace(folder / source.name)
            rows = [r for r in read_json(self.brand_file(), []) if isinstance(r, dict) and r.get('key') != kit['key']]
            part = self.brand_file().with_suffix('.part')
            part.write_text(json.dumps(rows + [kit], ensure_ascii=False, indent=1), encoding='utf-8')
            part.replace(self.brand_file())
        return kit['key']

    def brand_apply(self, key, overlays=None, clips=None, output=None):
        """把品牌包套到這支片：標誌檔不在這個專案就先複製進來。只算不存，頁面照一般的改動存（⌘Z 可復原）。"""
        kit = next((r for r in read_json(self.brand_file(), []) if isinstance(r, dict) and r.get('key') == key), None)
        if kit is None:
            raise ValueError('沒有這個品牌包')
        state = self.state()
        resolved = resolve_clips(self.units_now(state), state['clips'] if clips is None else clips)
        ready = False
        if kit.get('logo'):
            name = safe_name(kit['logo']['asset'])
            source, target = self.brand_dir() / str(key) / name, self.assets / name
            with self.lock:
                if not target.is_file() and source.is_file():
                    self.assets.mkdir(parents=True, exist_ok=True)
                    part = self.assets / (name + '.part')
                    shutil.copyfile(source, part)
                    part.replace(target)
            ready = target.is_file()
            if ready:
                self.hide_asset(name, False)
        return brand.apply(kit, state['overlays'] if overlays is None else overlays, state['output'] if output is None else output,
                           clip_starts(resolved)[-1] / FPS, ready)

    def delete_brand(self, key):
        key = str(key)
        with self.lock:
            rows = read_json(self.brand_file(), [])
            if not any(isinstance(r, dict) and r.get('key') == key for r in rows):
                return
            part = self.brand_file().with_suffix('.part')
            part.write_text(json.dumps([r for r in rows if r.get('key') != key], ensure_ascii=False, indent=1), encoding='utf-8')
            part.replace(self.brand_file())
            folder = self.brand_dir() / key
            if key.startswith('brand_') and folder.is_dir() and folder.parent == self.brand_dir():
                shutil.rmtree(folder)                       # 只刪這個品牌包自己那一夾（裡面是存的時候複製的標誌檔）

    def delete_template(self, key):
        with self.lock:
            rows = read_json(self.template_file(), [])
            self.write_templates([r for r in rows if r.get('key') != key])

    def write_templates(self, rows):
        part = self.template_file().with_suffix('.part')
        part.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
        part.replace(self.template_file())

    def hidden_assets(self):
        return set(read_json(self.studio / 'hidden.json', []))

    def pinned_assets(self):
        return set(read_json(self.studio / 'pinned.json', []))

    def pin_asset(self, name, on=True):
        """固定素材：清空素材區、全部清光、移除都不動它（生成好的固定素材用）。只記名字。"""
        with self.lock:
            name, names = self.asset_path(name).name, self.pinned_assets()
            names = names | {name} if on else names - {name}
            self.studio.mkdir(parents=True, exist_ok=True)
            write_json(self.studio / 'pinned.json', sorted(names))

    def hide_asset(self, name, hidden=True):
        """素材清單的移除／加回。只記名字，檔案不刪；還在時間軸上的照樣列出來（復原得回來）。"""
        with self.lock:
            name, names = self.asset_path(name).name, self.hidden_assets()
            if hidden and name in self.pinned_assets():
                raise ValueError(f'「{name}」是固定素材，先取消固定才能移除')
            names = names | {name} if hidden else names - {name}
            self.studio.mkdir(parents=True, exist_ok=True)
            write_json(self.studio / 'hidden.json', sorted(names))

    def asset_list(self):
        if not self.assets.is_dir():
            return []
        hidden = self.hidden_assets()
        state = self.state()
        if hidden:
            hidden -= {*state['footage'], *(o['asset'] for o in state['overlays']), *(a['asset'] for a in state['audio'])}
        pinned, chosen = self.pinned_assets(), read_json(self.studio / 'roles.json', {})
        on_main, on_top = set(state['footage']), {o['asset'] for o in state['overlays']}
        out = []
        for p in sorted(self.assets.iterdir()):
            if p.suffix.lower() not in KINDS or p.name in hidden or board.is_still(p.name):
                continue
            kind, seconds = KINDS[p.suffix.lower()], duration(p)
            role = chosen.get(p.name) if chosen.get(p.name) in ROLES[kind] else 'voice' if kind == 'audio' and is_voice(self, p, listen=False) else asset_role(kind, seconds, p.name in on_main, p.name in on_top)
            out.append({'name': p.name, 'kind': kind, 'seconds': seconds, 'role': role, **({'pinned': True} if p.name in pinned else {})})
        return out

    def set_role(self, name, role):
        """使用者指定這個素材是哪一類（主畫面／補畫面、音樂／音效／配音）；role 給 None＝改回自動判斷。"""
        with self.lock:
            path = self.asset_path(name)
            kind, chosen = KINDS[path.suffix.lower()], read_json(self.studio / 'roles.json', {})
            if role is None:
                chosen.pop(path.name, None)
            elif role in ROLES[kind]:
                chosen[path.name] = role
            else:
                raise ValueError(f'{path.name} 只能分到：{"、".join(ROLE_NAMES[r] for r in ROLES[kind])}')
            self.studio.mkdir(parents=True, exist_ok=True)
            write_json(self.studio / 'roles.json', chosen)

    def density(self, state=None):
        """疊太滿提醒：同時疊幾樣、多久沒換畫面、乾淨畫面佔比（只算，不改任何東西，也不擋出片）。"""
        state = state or self.state()
        starts = clip_starts(resolve_clips(self.units_now(state), state['clips']))
        effects, texts, moves = [], [], []
        for item in state['fx']:
            if 'on' in item or item.get('name') not in registry.ENTRIES:      # 轉場掛在切點上，不算一樣東西
                continue
            kind, span = fx.kind(item['name']), (item['at'], item['dur'])
            (texts if kind == 'element' else effects).append(span)
            if kind == 'motion':
                moves.append(item['at'])
        return density.measure(starts[-1] / FPS, [(o['at'], o['dur'], o['mode']) for o in state['overlays']], effects, texts,
                               [f / FPS for f in starts[:-1]], moves, density.limits())

    def safe_zone(self, state=None):
        """安全框：直式出片時字放在哪個範圍裡（自己量的數字；其他比例沒有），並自動檢查疊加小窗與貼字是否超框。只算，不改任何東西。"""
        st = state or self.state()
        ratio = st['output'].get('ratio', '16:9')
        res = safezone.report(read_json(SAFE_DATA, None) if SAFE_DATA.is_file() else None, ratio)
        if res.get('box'):
            warns = safezone.check_items(res['box'], st.get('overlays'), st.get('fx'))
            res['warnings'] = warns
            if warns:
                res['note'] = res['note'] + f'；發現 {len(warns)} 項超出安全框'
        else:
            res['warnings'] = []
        return res

    def route_log(self, features, want, result, chosen=None):
        """每次判斷留一行（素材數字、指定類型、前三名、最後實際套了哪個），之後拿來校正路由條件。"""
        row = {'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'features': features, 'want': want, 'chosen': chosen,
               'guess': result['guess']['kind'], 'top': [(r['key'], r['score']) for r in result['ranked'][:3]], 'missing': result['missing']}
        try:
            self.studio.mkdir(parents=True, exist_ok=True)
            with open(self.studio / 'route_log.jsonl', 'a', encoding='utf-8') as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + '\n')
        except OSError as err:
            logging.getLogger('studio').warning('路由紀錄寫不進去：%s', err)

    def footage(self, state=None):
        """使用者放上主軌的影片：[{'name', 'path', 'len'（30fps 格數）}]。"""
        out = []
        for name in (state or self.state())['footage']:
            path = self.asset_path(name)
            if KINDS[path.suffix.lower()] != 'video':
                raise ValueError(f'{name} 不是影片，不能上主軌')
            key = (str(path), path.stat().st_mtime_ns)
            if key not in self.footage_cache:
                self.footage_cache[key] = round(duration(path) * FPS)
            if self.footage_cache[key] < MIN_CLIP:
                raise ValueError(f'{name} 讀不到長度')
            out.append({'name': path.name, 'path': str(path), 'len': self.footage_cache[key], **self.placing(path, state)})
        return out

    def aspect(self, path):
        """影片寬／高（量過就記住）。"""
        key = ('shape', str(path), path.stat().st_mtime_ns)
        if key not in self.footage_cache:
            self.footage_cache[key] = shown_size(path)
        w, h = self.footage_cache[key]
        return w / h

    def placing(self, path, state=None):
        """這支影片在中間畫面裡怎麼放（segments.place_filter 的 fit）；照預設放就是空的。
        直式影片擺進橫的畫面：左右用模糊的補滿，bars＝一邊補了多寬（畫面寬的比例），之後要再裁才知道影片在哪。"""
        state = state or self.state()
        canvas, fill, shape = self.canvas(state), {**sound.DEFAULT_OUTPUT, **state['output']}['fill'], self.aspect(path)
        if canvas == [1920, 1080]:
            if shape >= 1:
                return {}
            return {'fit': 'black' if fill == 'black' else 'blur', 'bars': round((1 - shape * canvas[1] / canvas[0]) / 2, 4)}
        if fill in ('auto', 'window') and shape < 1 and canvas[0] >= canvas[1] * 1.2:         # 直的裁成橫的只剩一小條：整個放進去
            return {'fit': 'blur'}
        return {'fit': fill} if fill in ('blur', 'crop', 'black') and abs(math.log(shape * canvas[1] / canvas[0])) > 0.08 else {}

    def canvas(self, state=None):
        """中間畫面的大小。整支都是自己的影片、而且每一支的比例都和出片一樣，或都比出片瘦（直式影片出方形）：直接用出片的形狀，畫質不打折。
        出片比 16:9 還寬的時候也是：裝進 1920×1080 會先補一次黑邊。
        分鏡板的卡片一定是出片的比例，所以有卡片時也用出片的形狀，比例不同的影片由 segments.place_filter 擺進來。
        其他情況（有圖卡、有版型、橫的直的混著放）照舊用 1920×1080，再由 reframe.py 裁。"""
        state = state or self.state()
        out = {**sound.DEFAULT_OUTPUT, **state['output']}
        if not self.job.get('blank') or out['theme'] or out['ratio'] == '16:9' or not state['footage']:
            return [1920, 1080]
        want = sound.shape(out['ratio'])
        cards = out['fill'] == 'auto' and any(board.is_still(name) for name in state['footage'])
        off = [] if cards else [math.log(self.aspect(self.asset_path(name)) * want[1] / want[0]) for name in state['footage']]
        if want[0] * 9 <= want[1] * 16 and any(v > 0.08 or (v < -0.08 and out['fill'] == 'window') for v in off):
            return [1920, 1080]
        return list(sound.frame_size({'ratio': out['ratio'], 'height': 1080}))

    def units(self, timeline=None, footage=(), freeze=()):
        """時間軸拆成可搬動的單元：章節卡一段、每一鏡一段，自己的影片排在後面；依格數無縫鋪滿。"""
        out, at = [], 0
        for shot in timeline or self.timeline():
            card = shot.get('card_frames', 0)
            if shot['frame0'] - card != at:
                raise ValueError(f"時間軸在 {shot['id']} 有缺口")
            if card:
                out.append({'u': f"{shot['id']}#card", 'shot': shot['id'], 'base': at, 'len': card, 'card': True})
            out.append({'u': shot['id'], 'shot': shot['id'], 'base': shot['frame0'], 'len': shot['frames'], 'card': False})
            at = shot['frame0'] + shot['frames']
        for item in footage:
            out.append({'u': f"v:{item['name']}", 'shot': None, 'base': at, 'len': item['len'], 'card': False,
                        'footage': item['name'], 'path': item['path'], **{k: item[k] for k in ('fit', 'bars') if item.get(k)}})
            at += item['len']
        known = {u['u']: u for u in out}
        for name in freeze:                              # 定格畫面：排在最後，跟別的段一樣可以搬
            source, frame, length = clipfx.parse_freeze(name)
            of = known.get(source)
            if of is None or frame >= of['len'] or not 3 <= length <= 600:
                raise ValueError(f'定格的來源不在了：{name}')
            out.append({'u': name, 'shot': None if of['card'] or of.get('footage') else of['shot'], 'base': at, 'len': length,
                        'card': False, 'freeze': {'of': source, 'frame': frame}})
            at += length
        return out

    def units_now(self, state, timeline=None):
        return self.units(timeline, self.footage(state), state.get('freeze', []))

    def add_freeze(self, unit, frame, seconds, index=None):
        """把某一段的第 frame 格停住 seconds 秒，插在第 index 段前面（省略＝切開該段、插在中間）。"""
        state = self.state()
        had = self.units_now(state)
        clips = [list(c) for c in resolve_clips(had, state['clips'])]
        source = next((u for u in had if u['u'] == unit), None)
        if source is None or source.get('freeze'):
            raise ValueError('只能定格字卡鏡頭或自己的影片')
        frame = max(0, min(int(frame), source['len'] - 1))
        length = int(round(number(seconds, 0.2, 10, '定格秒數') * FPS))
        name = clipfx.freeze_name(unit, frame, length)
        if name in state['freeze']:
            raise ValueError('同一格已經定格過了')
        was_clips = [tuple(c) for c in clips]
        if index is None:
            at = next((i for i, c in enumerate(clips) if c[0] == unit and c[1] <= frame < c[2]), None)
            if at is None:
                raise ValueError('這一格不在時間軸上')
            u, a, b, v = clips[at]
            if frame - a >= MIN_CLIP and b - frame >= MIN_CLIP:
                clips[at:at + 1] = [[u, a, frame, v], [u, frame, b, v]]
                at += 1
            elif b - frame < MIN_CLIP:
                at += 1
            index = at
        state['freeze'] = [*state['freeze'], name]
        clips.insert(max(0, min(int(index), len(clips))), [name, 0, length, 1.0])
        state['clips'] = clips
        ripple_state(state, was_clips, clips)
        return self.save(state)

    def add_footage(self, name, index=None):
        """把素材夾裡的影片放上主軌第 index 段（省略＝最後）。回傳存好的編輯。"""
        state = self.state()
        name = self.asset_path(name).name
        had = self.units_now(state)
        clips = [list(c) for c in resolve_clips(had, state['clips'])]
        was_clips = [tuple(c) for c in clips]
        if self.job.get('blank') and not state['footage'] and not state.get('output'):      # 新專案：出片比例跟著第一支影片，直式就出直式
            state['output'] = sound.clean_output({'ratio': nearest_ratio(*shown_size(self.asset_path(name)))})
        if name not in state['footage']:
            state['footage'] = [*state['footage'], name]
        unit = f'v:{name}'
        if any(c[0] == unit for c in clips):
            raise ValueError(f'{name} 已經在主軌上了')
        length = next(f['len'] for f in self.footage(state) if f['name'] == name)
        clips.insert(len(clips) if index is None else max(0, min(int(index), len(clips))), [unit, 0, length, 1.0])
        if self.job.get('blank'):                                # 空白專案：有自己的影片了，黑底佔位拿掉
            clips = [c for c in clips if c[0] != self.job['blank']]
        state['clips'] = clips
        ripple_state(state, was_clips, clips)
        return self.save(state)

    def length(self, clips, state=None):
        """照這份剪接，成片幾秒。"""
        units = self.units_now(state or self.state())
        return sum(assemble.out_frames(*run) for run in frame_runs(units, resolve_clips(units, clips))) / FPS

    # ── 自動字幕（自己的影片） ────────────────────────
    def check_captions(self, value, units):
        """{影片名: [[起格, 迄格, 字幕]]}：依序、不重疊、一行放得下；影片拿掉了字幕跟著拿掉。"""
        if not isinstance(value, dict):
            raise ValueError('自動字幕要是 {影片名: [[起格, 迄格, 字幕]]}')
        sizes = {u['footage']: u['len'] for u in units.values() if u.get('footage')}
        out = {}
        for name, rows in value.items():
            if name not in sizes:
                continue
            kept, last = [], 0
            for number_, row in enumerate(rows, 1):
                if not (isinstance(row, list) and len(row) == 3 and isinstance(row[2], str)):
                    raise ValueError(f'{name} 第 {number_} 句格式不對')
                first, end, text = int(row[0]), int(row[1]), row[2].strip()
                if not text:
                    continue
                if not last <= first < end <= sizes[name]:
                    raise ValueError(f'{name} 第 {number_} 句時間重疊或超出影片')
                if '\n' in text or len(text) > MAX_TITLE or not self.fits(text):
                    raise ValueError(f'{name} 第 {number_} 句字幕太長或有換行（一行放不下）')
                kept.append([first, end, text])
                last = end
            if kept:
                out[name] = kept
        return out

    def transcript(self, name):
        return self.studio / 'captions' / f'{safe_name(name)}.json'

    def check_listen(self, name):
        """這支影片能不能聽寫：要在主軌素材裡、有聲音、不超過上限。回傳路徑。"""
        path = self.asset_path(name)
        if path.name not in self.state()['footage']:
            raise ValueError(f'{path.name} 要先放上主軌')
        if not has_audio(path) or board.is_still(path.name):         # 字卡只有音效，沒有人說話
            raise ValueError(f'{path.name} 沒有說話聲')
        seconds = duration(path)
        if seconds > captions.MAX_SECONDS:
            raise ValueError(f'{path.name} 長 {seconds / 60:.0f} 分鐘，自動字幕一支上限 {captions.MAX_SECONDS // 60} 分鐘')
        return path

    def hearing(self, name):
        """正在寫的那份聽寫：{'upto': 聽到第幾秒, 'total', 'again': 是不是重聽}；還沒開始回 None。"""
        out = self.transcript(name)
        again = out.with_suffix('.again')
        data = captions.unfinished(again if again.is_file() else out, self.asset_path(name).stat().st_size)
        return {'upto': data['upto'], 'total': data['total'], 'again': again.is_file()} if data else None

    def ready_to_hear(self, name, role):
        """要從頭聽的話，把「放到第幾秒」歸零；接著聽就留著。"""
        out = self.transcript(name)
        out.with_suffix('.again').unlink(missing_ok=True)
        if not captions.unfinished(out, self.asset_path(name).stat().st_size, captions.model_of(role)):
            out.with_suffix('.taken').unlink(missing_ok=True)

    def half_heard(self):
        """聽到一半的影片：{影片名: [聽到第幾秒, 全長]}。檔案沒變就沿用上次讀的。"""
        out, seen = {}, self.__dict__.setdefault('half_seen', {})
        folder = self.studio / 'captions'
        for path in folder.glob('*.json') if folder.is_dir() else ():
            stamp = path.stat().st_mtime_ns
            if seen.get(path.name, (0,))[0] != stamp:
                data = captions.read(path) or {}
                seen[path.name] = (stamp, None if data.get('done', True) else (data['video'], [data['upto'], data['total']]))
            if seen[path.name][1]:
                out.update([seen[path.name][1]])
        return out

    def plan_captions(self, python, name, role='source'):
        if role not in [m['role'] for m in captions.menu()]:
            raise ValueError(f'沒有這個辨識模型：{role}')
        return [python, '-B', str(HERE / 'captions.py'), str(self.check_listen(name)), str(self.transcript(name)), role]

    def spoken(self, state):
        """成片時間軸上的字幕：[[起秒, 迄秒, 字]]（配音照這個唸）。"""
        shots, footage = self.timeline(), self.footage(state)
        units = self.units(shots, footage, state['freeze'])
        base = {u['u']: u['base'] for u in units}
        runs = [[base[u] + a, base[u] + b, v] for u, a, b, v in resolve_clips(units, state['clips'])]
        texts = {s['id']: state['titles'].get(s['id'], s['sub']) for s in shots}
        events = sub_events(units, runs, self.marks(shots, self.context()[1]), texts, state['captions'], self.caption_clocks(units))
        return [[a / FPS, b / FPS, text] for a, b, text, _ in events]

    def final_audio(self):
        """只要聲音：從出好的成片把聲音原樣取出來（不重新壓縮）。成片比聲音檔新才重取。回傳檔案路徑。"""
        film, sound = self.studio / 'final.mp4', self.studio / 'final.m4a'
        if not film.is_file():
            raise ValueError('還沒出片：先按「出片」，才有聲音檔')
        with self.lock:
            if not sound.is_file() or sound.stat().st_mtime < film.stat().st_mtime:
                part = self.studio / 'final.part.m4a'
                done = subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(film), '-vn', '-c:a', 'copy', str(part)], capture_output=True, timeout=120)
                if done.returncode or not part.is_file() or not part.stat().st_size:
                    part.unlink(missing_ok=True)
                    raise ValueError('取不出聲音（成片可能沒有聲音軌）')
                part.replace(sound)
        return sound

    def text_file(self, kind, state=None):
        """不用出片就能拿的文字檔：字幕（srt、vtt）、純文字逐字稿（txt）、章節（chapters）、時間軸（edl、fcpxml）、剪輯說明（notes）。照現在的剪接算；回傳 (檔名, 內容)。"""
        makers = {'srt': srt, 'vtt': vtt, 'txt': transcript_text}
        if kind not in makers and kind not in ('chapters', 'edl', 'fcpxml', 'notes'):
            raise ValueError('只有 srt、vtt、txt、chapters、edl、fcpxml、notes 七種')
        state = state or self.state()
        shots, footage = self.timeline(), self.footage(state)
        units = self.units(shots, footage, state['freeze'])
        base = {u['u']: u['base'] for u in units}
        runs = [[base[u] + a, base[u] + b, v] for u, a, b, v in resolve_clips(units, state['clips'])]
        if kind in ('edl', 'fcpxml', 'notes'):                    # 時間軸給專業剪輯軟體（規則和會掉什麼寫在 edl.py）；剪輯說明
            by = {u['u']: u for u in units}
            rows = [{'name': by[u].get('footage'), 'label': by[u].get('shot') or u, 'a': a, 'b': b, 'speed': v,
                     'len': assemble.out_frames(base[u] + a, base[u] + b, v)} for u, a, b, v in resolve_clips(units, state['clips'])]
            if kind == 'edl':
                return 'timeline.edl', edl.build(self.work.name, rows, FPS)
            if kind == 'fcpxml':
                out_cfg = {**sound.DEFAULT_OUTPUT, **(state.get('output') or {})}
                w, h = sound.frame_size(out_cfg)
                return 'timeline.fcpxml', edl.build_fcpxml(self.work.name, rows, FPS, w, h)
            at = 0
            for row in rows:
                row['at'], at = at, at + row['len']
            cuts = [{**c, 'name': by[c['unit']].get('footage')} for c in self.cut_list(state)['rows']]
            return 'edit_notes.txt', edit_notes(self.work.name, rows, cuts, FPS)
        if kind == 'chapters':
            body = chapter_text(chapter_marks(units, runs, {s['id']: s.get('chapter') for s in shots}))
            if not body:
                raise ValueError('這支片沒有章節卡，列不出章節')
            return 'chapters.txt', body
        texts = {s['id']: state['titles'].get(s['id'], s['sub']) for s in shots}
        body = makers[kind](sub_events(units, runs, {}, texts, state['captions'], self.caption_clocks(units)))     # 重點詞只影響畫面上的樣式，文字檔用不到
        if not body.strip() or body.strip() == 'WEBVTT':
            raise ValueError('這支片還沒有字幕')
        return ('transcript.txt' if kind == 'txt' else 'subtitles.' + kind), body

    def caption_lines(self, name, since=0.0, data=None):
        """聽寫結果斷成一行一行（since＝只要第幾秒之後聽到的）。影片換過內容就要重聽。"""
        path, saved = self.asset_path(name), self.transcript(name)
        data = data or (read_json(saved, None) if saved.is_file() else None)
        if not data or data.get('size') != path.stat().st_size:
            raise ValueError(f'{path.name} 還沒聽寫')
        frames = next((f['len'] for f in self.footage() if f['name'] == path.name), None)
        if frames is None:
            raise ValueError(f'{path.name} 不在主軌上')
        return captions.lines([s for s in data['segments'] if s['s'] >= since - 0.01], frames, self.fits, FPS)

    def roughcut(self, name, kinds=('filler', 'retake')):
        """依聽寫的逐詞稿找贅字、口吃、重講的句子（只回傳建議，不改任何東西）。"""
        path, saved = self.asset_path(name), self.transcript(name)
        data = read_json(saved, None) if saved.is_file() else None
        if not data or data.get('size') != path.stat().st_size:
            raise ValueError(f'{path.name} 還沒聽寫')
        frames = next((f['len'] for f in self.footage() if f['name'] == path.name), None)
        if frames is None:
            raise ValueError(f'{path.name} 不在主軌上')
        return roughcut.plan(data['segments'], frames, FPS, kinds)

    def heard(self, units):
        """主軌上聽寫過的影片：{單元: 聽寫的段落}。影片換過內容（大小不同）就不算。"""
        out = {}
        for unit in units:
            name = unit.get('footage')
            saved = self.transcript(name) if name else None
            data = read_json(saved, None) if saved and saved.is_file() else None
            if data and data.get('size') == Path(unit['path']).stat().st_size:
                out[unit['u']] = data['segments']
        return out

    def caption_clocks(self, units):
        """{影片名: 每個字實際講的時間}（聽寫過的影片才有）：字幕被剪到只剩一部分時，用來算還講得到哪幾個字。
        字幕手改過幾個字也對得回去（loose）：沒改到的字用實際講的時間，改過的字夾在前後中間。"""
        names, whole = {u['u']: u['footage'] for u in units if u.get('footage')}, {u['u']: u for u in units}
        return {names[u]: subedit.char_clock(captions.characters(subedit.tighten(segments, self.footage_shape(whole[u])[1].get(u, []), FPS)), FPS, 0, loose=True)
                for u, segments in self.heard(units).items()}

    def caption_parts(self):
        """被剪到只剩一部分的字幕現在顯示什麼：{影片名: [[來源起格, 迄格, 顯示的字, 這句原本的起格, 迄格, 字]]}。
        和出片、字幕檔同一個算法（sub_events）；只算不改，頁面預覽照這個顯示。整句都在的不列。"""
        state = self.state()
        shots = self.timeline()
        units = self.units(shots, self.footage(state), state['freeze'])
        base = {u['u']: u['base'] for u in units}
        runs = [[base[u] + a, base[u] + b, v] for u, a, b, v in resolve_clips(units, state['clips'])]
        trace = []
        events = sub_events(units, runs, {}, {}, state['captions'], self.caption_clocks(units), trace)
        out = {}
        for name, a, b, index, first, last, line in trace:
            if events[index][2] != line:
                out.setdefault(name, []).append([a, b, events[index][2], first, last, line])
        return out

    def cut_sources(self, state, units):
        """逐刀清單要的對照資料：逐詞稿的判定與字（有聽寫才有）、沒聲音的區間、整段被刪時顯示的字。"""
        plans, words = {}, {}
        lengths = {u['u']: u['len'] for u in units}
        for name, segments in self.heard(units).items():
            plans[name] = roughcut.plan(segments, lengths[name], FPS)['cuts']
            words[name] = [(w['s'] * FPS, w['e'] * FPS, w['raw'].strip()) for w in roughcut.words_of(segments)]
        labels = {}
        for shot in self.timeline():
            labels[shot['id']] = shot.get('sub') or ''
            labels[f"{shot['id']}#card"] = '章節卡'
        return plans, words, self.shape(units)[1], labels

    def cut_list(self, state=None):
        """剪了什麼：主軌上被剪掉的每一刀（原因、被剪的字、幾秒、在成片的哪裡）。只算，不改任何東西。"""
        state = state or self.state()
        units = self.units_now(state)
        resolved = resolve_clips(units, state['clips'])
        skip = {u['u'] for u in units if board.is_still(u.get('footage')) or u['u'] == self.job.get('blank')}      # 空白專案的黑底也不算
        if not any(name not in skip for name, _, _ in cutlist.removed(resolved, units)):
            return cutlist.listing(resolved, units, fps=FPS, out_frames=assemble.out_frames, skip=skip)
        plans, words, quiet, labels = self.cut_sources(state, units)
        return cutlist.listing(resolved, units, plans, words, quiet, labels, FPS, assemble.out_frames, skip)

    def cut_restore(self, rows, clips=None):
        """救回其中幾刀：回傳新的片段清單（存檔格式）。不存檔，頁面照一般的改動存，所以 ⌘Z 可以復原。
        clips＝頁面現在的片段（還沒存到的也算）；省略就用已存的。"""
        state = self.state()
        units = self.units_now(state)
        resolved = resolve_clips(units, state['clips'] if clips is None else clips)
        if not isinstance(rows, list) or not rows or not all(isinstance(r, (list, tuple)) and len(r) == 3 for r in rows):
            raise ValueError('沒有指定要救回哪一刀')
        return pack_clips(units, cutlist.restore_many(resolved, units, rows))

    def word_view(self, state=None):
        """逐詞稿現在的樣子：每個字留著還是被剪掉、在成片的第幾秒（只算不改）。missing＝主軌上還沒聽寫的影片。"""
        state = state or self.state()
        units = self.units_now(state)
        resolved = resolve_clips(units, state['clips'])
        heard = self.heard(units)
        words = {name: roughcut.words_of(segments) for name, segments in heard.items()}
        rows = self.cut_list(state)['rows'] if words and cutlist.removed(resolved, units) else []
        return {'videos': textcut.view(resolved, units, words, rows, FPS, assemble.out_frames),
                'missing': [u['footage'] for u in units if u.get('footage') and u['u'] not in heard and not board.is_still(u['footage'])]}

    def word_cut(self, unit, first, last, clips=None):
        """刪字等於剪片：把 unit 逐詞稿的第 first～last 個字那一段剪掉，回傳 {'clips': 新的片段清單, 'at': 接縫在成片的第幾秒,
        'seconds': 剪掉幾秒}。不存檔，頁面照一般的改動存（⌘Z 可復原）。clips＝頁面現在的片段。"""
        state = self.state()
        units = self.units_now(state)
        resolved = resolve_clips(units, state['clips'] if clips is None else clips)
        segments = self.heard(units).get(unit)
        if segments is None:
            raise ValueError('這支影片還沒聽寫')
        after, (f0, f1) = textcut.cut_words(resolved, units, unit, roughcut.words_of(segments), first, last, FPS)
        rows = cutlist.listing(after, units, fps=FPS, out_frames=assemble.out_frames)['rows']
        at = next((r['at'] for r in rows if r['unit'] == unit and r['a'] <= f0 < r['b']), 0.0)
        before, now = clip_starts(resolved)[-1], clip_starts(after)[-1]
        return {'clips': pack_clips(units, after), 'at': at, 'seconds': round((before - now) / FPS, 2)}

    def highlight_picks(self, want=30.0, count=3):
        """挑精華：每支聽寫過的主軌影片挑幾段完整的句子（規則在 highlights.py；只回傳建議，不改任何東西）。
        回傳 {'videos': [{'unit', 'name', 'picks': [{first, last, a, b（影片的格）, seconds, why, text}]}], 'missing': 還沒聽寫的影片}。"""
        want, count = number(want, 5, 600, '長度'), int(number(count, 1, 10, '段數'))
        units = self.units_now(self.state())
        heard, out = self.heard(units), []
        for unit in units:
            if unit['u'] not in heard:
                continue
            words = roughcut.words_of(heard[unit['u']])
            picks = [{**p, 'a': max(0, int(p['s'] * FPS)), 'b': min(unit['len'], int(-(-p['e'] * FPS // 1)))} for p in highlights.pick(words, want, count)]
            out.append({'unit': unit['u'], 'name': unit['footage'], 'picks': [p for p in picks if p['b'] - p['a'] >= textcut.MIN_CLIP]})
        return {'videos': out, 'missing': [u['footage'] for u in units if u.get('footage') and u['u'] not in heard and not board.is_still(u['footage'])]}

    def highlight_keep(self, unit, a, b, clips=None):
        """只留這段：unit 這支影片只留 [a, b) 格，其餘剪掉（別支影片和章節卡不動）。
        這段裡面自己剪掉的贅字、空白照樣不在；但頭尾被別段精華剪掉的會整段補回來——同一支長片可以一段一段換著看。
        回傳 {'clips': 新的片段清單, 'seconds': 剪掉幾秒}。不存檔，頁面照一般的改動存（⌘Z 可復原）。"""
        state = self.state()
        units = self.units_now(state)
        size = next((u['len'] for u in units if u['u'] == unit and u.get('footage')), None)
        if size is None:
            raise ValueError('主軌上沒有這支影片')
        a, b = int(number(a, 0, size, '起點')), int(number(b, 0, size, '終點'))
        if b - a < textcut.MIN_CLIP:
            raise ValueError('這段太短')
        resolved = resolve_clips(units, state['clips'] if clips is None else clips)
        mine = [(name, max(x, a), min(y, b), speed) for name, x, y, speed in resolved if name == unit and min(y, b) - max(x, a) >= textcut.MIN_CLIP]
        if not mine or min(c[1] for c in mine) > a + FPS or max(c[2] for c in mine) < b - FPS:
            mine = [(unit, a, b, next((c[3] for c in resolved if c[0] == unit), 1.0))]
        after, placed = [], False
        for clip in resolved:                                     # 留在原來的位置：這支影片第一次出現的地方放留下來的那幾段
            if clip[0] != unit:
                after.append(clip)
            elif not placed:
                after.extend(mine)
                placed = True
        if not placed:
            after.extend(mine)
        before, now = clip_starts(resolved)[-1], clip_starts(after)[-1]
        return {'clips': pack_clips(units, after), 'seconds': round((before - now) / FPS, 2)}

    def caption_edit(self, name, op, index, at=None, rows=None):
        """字幕細修：分行（split，at＝游標前面有幾個字，省略＝自動挑詞的邊界）、合併下一句（merge）、最後一個詞挪到下一句（down）、
        下一句第一個詞挪上來（up）。回傳 {'rows': 這支影片新的字幕}。不存檔，頁面照一般的改動存（⌘Z 可復原）。rows＝頁面現在的字幕。"""
        state = self.state()
        frames = next((f['len'] for f in self.footage(state) if f['name'] == name), None)
        if frames is None:
            raise ValueError(f'{name} 不在主軌上')
        shape = {name: {'footage': name, 'len': frames}}
        now = self.check_captions({name: state['captions'].get(name, []) if rows is None else rows}, shape).get(name, [])
        saved = self.transcript(name)
        data = read_json(saved, None) if saved.is_file() else None
        heard = data and data.get('size') == self.asset_path(name).stat().st_size
        times = subedit.char_clock(captions.characters(data['segments']), FPS, int(captions.HOLD * FPS)) if heard else None      # 字沒改過就用實際講出來的時間
        after = subedit.apply(now, op, index, at, captions.boundaries, lambda text: len(text) <= MAX_TITLE and self.fits(text), times)
        return {'rows': self.check_captions({name: after}, shape).get(name, [])}

    def set_captions(self, name):
        """把聽寫結果放進目前的編輯（先照詞庫把常寫錯的專有名詞換掉），回傳 (這支總共幾句, 是不是接在後面)。
        長片一批一批來：放過的不再放，前面已經改過的字不會被蓋掉。放到第幾秒記在 .taken。"""
        with self.lock:
            taken = self.transcript(name).with_suffix('.taken')
            since = read_json(taken, 0.0) if taken.is_file() else 0.0
            data = read_json(self.transcript(name), {})
            state, rows = self.state(), self.caption_lines(name, since, data)
            rows = glossary.apply(rows, self.glossary_pairs(), lambda text: len(text) <= MAX_TITLE and self.fits(text))['rows']
            state['captions'] = {**state['captions'], name: join_captions(state['captions'].get(name, []), rows) if since else rows}
            saved = self.save(state)
            if data.get('done', True):
                taken.unlink(missing_ok=True)
            else:
                write_json(taken, data['upto'])
            return len(saved['captions'].get(name, [])), bool(since)

    # ── 詞庫（聽寫常寫錯的專有名詞；規則在 glossary.py；所有專案共用一份） ──
    def glossary_file(self):
        return self.work.parent / 'glossary.json'

    def glossary_pairs(self):
        return glossary.clean(read_json(self.glossary_file(), []))

    def save_glossary(self, text):
        """存詞庫（一行一組「聽寫出來的=正確的」）。回傳存下來的文字。"""
        pairs = glossary.parse(text)
        with self.lock:
            part = self.glossary_file().with_suffix('.part')
            part.write_text(json.dumps(pairs, ensure_ascii=False, indent=1), encoding='utf-8')
            part.replace(self.glossary_file())
        return glossary.to_text(pairs)

    def glossary_apply(self, value=None):
        """把頁面現在的字幕（{影片: [[起格, 迄格, 字]]}）照詞庫換。只算不存，頁面照一般的改動存（⌘Z 可復原）。"""
        pairs = self.glossary_pairs()
        if not pairs:
            raise ValueError('詞庫還是空的：先寫幾組「聽寫出來的=正確的」再存')
        state = self.state()
        value = state['captions'] if value is None else value
        shape = {f['name']: {'footage': f['name'], 'len': f['len']} for f in self.footage(state)}
        now = self.check_captions(value, shape)
        out, changed, swaps, skipped = {}, 0, 0, 0
        for name, rows in now.items():
            got = glossary.apply(rows, pairs, lambda text: len(text) <= MAX_TITLE and self.fits(text))
            out[name] = got['rows']
            changed, swaps, skipped = changed + got['changed'], swaps + got['swaps'], skipped + got['skipped']
        return {'captions': self.check_captions(out, shape), 'changed': changed, 'swaps': swaps, 'skipped': skipped}

    # ── 編輯檢查與儲存 ────────────────────────────────
    def cards(self, state=None):
        """卡片資料＋使用者的動法與音效（不寫回專案）。"""
        cards = read_json(self.job['cards'])
        state = state or self.state()
        for shot, edits in state['card'].items():
            if shot not in cards:
                raise ValueError(f'沒有這張卡：{shot}')
            for path, value in edits.items():
                cards[shot] = set_field(cards[shot], path, value)
        for field in ('motion', 'sfx'):
            for shot, value in state[field].items():
                if shot not in cards:
                    raise ValueError(f'沒有這張卡：{shot}')
                cards[shot] = dict(cards[shot], **{field: value})
        for shot, card in cards.items():
            if card.get('sfx') and card['sfx'] not in own_sfx.MAKERS:
                raise ValueError(f'{shot}：沒有這個音效 {card["sfx"]}')
        rc.validate(cards)
        return cards

    def reach(self):
        """現在存著的那一份編輯，疊加素材與音軌最遠能放到第幾秒（全部不剪、最慢速的長度）。讀不出來＝0。"""
        try:
            saved = self.state()
            units = self.units_now(saved)
            return round(max(sum(u['len'] for u in units) * 2 / FPS, self.length(saved['clips'], saved)), 3)
        except (ValueError, KeyError, TypeError, OSError):      # 存著的那份引用的影片已經不在了
            return 0.0

    def check_state(self, state, fit=False):
        """只收認得的欄位與合理範圍；回傳整理過的編輯。"""
        if not isinstance(state, dict) or set(state) - set(EMPTY):
            raise ValueError('編輯資料格式不對')
        out = json.loads(json.dumps({**EMPTY, **state}))
        out['footage'] = list(dict.fromkeys(safe_name(n) for n in out['footage']))
        used = {str(c[0]) for c in out['clips'] if isinstance(c, (list, tuple)) and c}
        if used:                                             # 分鏡板頂著用的小片：時間軸上拿掉就不留
            out['footage'] = [n for n in out['footage'] if not board.is_still(n) or f'v:{n}' in used]
        plain = {u['u']: u for u in self.units(footage=self.footage(out))}
        kept = []                                           # 來源被拿掉的定格跟著拿掉
        for name in dict.fromkeys(out['freeze']):
            source, frame, _ = clipfx.parse_freeze(name)
            if source in plain and frame < plain[source]['len']:
                kept.append(name)
        out['freeze'] = kept
        units = self.units_now(out)
        known = {u['u'] for u in units}
        out['clips'] = [c for c in out['clips'] if not (str(c[0]).startswith('z:') and c[0] not in known)]
        resolved = resolve_clips(units, out['clips'])
        out['freeze'] = [n for n in out['freeze'] if any(c[0] == n for c in resolved)]      # 時間軸上刪掉＝不再留著
        units = self.units_now(out)
        out['clips'] = pack_clips(units, resolved)
        out['board'] = board.clean(out['board'], resolved)
        total = self.length(out['clips'], out)
        limit = round(max(sum(u['len'] for u in units) * 2 / FPS, total), 3)   # 全部不剪、最慢速的長度
        # fit＝主軌剛變短（拿掉影片、全部清光）：留下來的疊加素材與音軌收進現在的長度，不整筆退回。
        # 沒帶 fit 時：上一份存檔收得下的位置這次也收（定格被拿掉、主軌變短的那一次），一樣收進現在的長度；再遠就不收
        far = 1e6 if fit else max(limit, self.reach())
        effects = []
        for item in out['fx']:
            made = len(effects)
            name = item.get('name')
            entry = registry.ENTRIES.get(name)
            if entry is None:
                raise ValueError(f'沒有這個特效：{name}')
            if fx.kind(name) == 'transition':
                on = item.get('on')
                if not (isinstance(on, list) and len(on) == 2):
                    raise ValueError('轉場要指定掛在哪一段的開頭 on=[單元, 起格]')
                index = transition_clip(resolved, on)               # 那段暫時不在：留著，出片時略過
                deleted = str(on[0]) in known and not any([c[0], c[1]] == [on[0], on[1]] for c in resolved)
                if index is None and not deleted:                   # 移到最前面（前面沒畫面）照舊拿掉
                    continue
                effects.append({'name': name, 'on': [resolved[index][0], resolved[index][1]] if index is not None else [on[0], on[1]],
                                'dur': number(item.get('dur', 0.5), 0.1, 3, '轉場長度')})
            else:
                effects.append({'name': name, 'at': min(number(item['at'], 0, 1e6, '起點'), limit),
                                'dur': min(number(item.get('dur', 2.0), 0.1, 1e6, '長度'), max(limit, 0.1)),
                                'strength': number(item.get('strength', 1.0), 0.1, 1, '強度'), **registry.clean_fields(entry, item), **registry.clean_keys(entry, item)})
            if item.get('keep') and len(effects) > made:           # 標了「保留」：清空全部、多選刪除都不動它
                effects[-1]['keep'] = True
        out['fx'] = effects
        known = {u['u'] for u in units}
        if not isinstance(out['adjust'], dict):
            raise ValueError('調節要是 {單元或 *: {欄位: 值}}')
        graded = {name: adjust.clean(values) for name, values in out['adjust'].items() if name == '*' or name in known}
        whole = graded.get('*')                              # 某一鏡跟整支一樣就不用另存；沒有整支時，空的也不用存
        out['adjust'] = {name: values for name, values in graded.items()
                         if (values if name == '*' or not whole else values != whole)}
        if not isinstance(out['look'], dict):
            raise ValueError('畫面工具要是 {單元: {欄位: 值}}')
        out['look'] = {name: kept_look for name, values in out['look'].items()
                       if name in known and (kept_look := clipfx.clean(values))}
        out['captions'] = self.check_captions(out['captions'], plain)
        look = out['substyle']
        if look:
            if set(look) - {'style', 'font'} or look.get('style') not in typeset.STYLES or look.get('font', 'noto') not in dict(fonts.available()):
                raise ValueError('字幕樣式要是 {style, font}，且字型在本機')
            out['substyle'] = {'style': look['style'], 'font': look.get('font', 'noto')}
        out['voice'] = sound.clean_voice(out['voice'])
        out['output'] = sound.clean_output(out['output'])
        cards = self.cards(out)
        marks = {}                                       # 自己影片背後放哪張圖卡（從這一格起）
        for item in out['backdrop']:
            name, start, card = str(item['on'][0]), int(number(item['on'][1], 0, 1e7, '起點')), str(item['card'])
            if card and card not in cards:
                raise ValueError(f'沒有這張圖卡：{card}')
            if not name.startswith('v:'):
                raise ValueError('背後放圖卡只能用在自己的影片')
            marks[(name, start)] = card
        out['backdrop'] = [{'on': [name, start], 'card': card} for (name, start), card in sorted(marks.items())]
        overlays = []
        for item in out['overlays']:
            kind = KINDS[self.asset_path(item['asset']).suffix.lower()]
            if kind == 'audio' or item.get('mode') not in ('full', 'corner', 'broll', 'split', 'cutout'):
                raise ValueError('疊加素材只能是圖片或影片，位置是 broll（滿版蓋住）、full（不裁切）、corner（右上角）、split（上下分版）或 cutout（人物摳圖疊在素材上）')
            overlays.append({'asset': safe_name(item['asset']), 'at': min(number(item['at'], 0, far, '起點'), limit),
                             'dur': min(number(item['dur'], 0.2, far, '長度'), max(limit, 0.2)), 'mode': item['mode']})
            if item.get('chroma'):
                if item['chroma'] not in ('green', 'blue'):
                    raise ValueError('去背色只能是 green 或 blue')
                overlays[-1]['chroma'] = item['chroma']
            if item.get('keep'):
                overlays[-1]['keep'] = True
            if item.get('opacity') is not None and number(item['opacity'], 0.1, 1.0, '透明度') < 1:
                overlays[-1]['opacity'] = round(number(item['opacity'], 0.1, 1.0, '透明度'), 2)
            if item.get('scale') is not None:
                overlays[-1]['scale'] = round(number(item['scale'], 0.15, 0.9, '小窗大小'), 2)
            if item.get('shape') not in (None, 'rect'):
                if item['shape'] not in ('round', 'circle'):
                    raise ValueError('小窗外形只能是 rect、round 或 circle')
                overlays[-1]['shape'] = item['shape']
            if item.get('border'):
                overlays[-1]['border'] = round(number(item['border'], 0, 12, '白邊寬度'), 1)
            if 'x' in item or 'y' in item:
                overlays[-1].update(x=number(item.get('x', 0), 0, 0.95, '左右位置'), y=number(item.get('y', 0), 0, 0.95, '上下位置'))
            moving = motion2d.clean(item, number)                       # 關鍵格、進出場、旋轉翻轉、陰影、混合模式
            if moving and item['mode'] not in ('corner', 'broll'):
                raise ValueError('旋轉、陰影、混合模式、進出場、關鍵格只能用在小窗（corner）或滿版（broll）')
            overlays[-1].update(moving)
            if item.get('off'):
                overlays[-1]['off'] = True
            if kind == 'video' and item.get('from'):
                overlays[-1]['from'] = round(number(item['from'], 0, 1e6, '從素材第幾秒開始'), 3)
            if kind == 'video' and item.get('volume') is not None:       # 沒寫＝不出聲（補畫面時人聲照走）
                overlays[-1]['volume'] = number(item['volume'], -40, 6, '音量 dB')
            if item.get('track') is not None:
                overlays[-1]['track'] = int(number(item['track'], 1, MAX_TRACK, '第幾軌'))
        tracks = settle(overlays)
        for item, track in zip(overlays, tracks):
            item.pop('track', None)
            if max(tracks) > 1:                                         # 都在第 1 軌就不寫，簡單的專案檔案不變；有疊的就每個都寫明
                item['track'] = track
        audio = []
        for item in out['audio']:
            name = str(item['asset'])
            if name.startswith('sfx:'):
                if name[4:] not in own_sfx.MAKERS:
                    raise ValueError(f'沒有這個音效 {name}')
            elif name.startswith('kit:'):
                sfxkit.path(name[4:])
            elif KINDS[self.asset_path(name).suffix.lower()] not in ('audio', 'video'):
                raise ValueError('音軌只能放聲音檔')
            audio.append({'asset': name, 'at': min(number(item['at'], 0, far, '起點'), limit),
                          'volume': number(item.get('volume', 0.0), -40, LOUDEST, '音量 dB')})
            for key, label in (('fade_in', '淡入秒數'), ('fade_out', '淡出秒數')):
                if item.get(key):
                    audio[-1][key] = number(item[key], 0, 10, label)
            if item.get('dur'):                                        # 只放這麼久（從起點算）；沒寫＝整個放完
                audio[-1]['dur'] = round(number(item['dur'], 0.1, 1e6, '放幾秒'), 3)
            if item.get('duck'):                                       # 說話時自動壓低這條（只給配樂類，音效不用）
                if name.startswith(('sfx:', 'kit:')):
                    raise ValueError('自動壓低只能用在配樂，不能用在音效')
                audio[-1]['duck'] = True
            if item.get('keep'):
                audio[-1]['keep'] = True
        out['overlays'], out['audio'] = overlays, audio
        originals = {s['id']: s['sub'] for s in self.timeline()}
        titles = {}
        for shot, text in out['titles'].items():
            if shot not in originals or not isinstance(text, str):
                raise ValueError(f'沒有這一鏡的字幕：{shot}')
            text = text.strip()
            if '\n' in text or len(text) > MAX_TITLE or (text and not self.fits(text)):
                raise ValueError(f'{shot} 字幕太長或有換行（一行放不下）')
            if text != originals[shot]:
                titles[shot] = text
        if not isinstance(out['burn'], bool):
            raise ValueError('burn 只能是 true 或 false')
        out['titles'] = titles
        source = read_json(self.job['cards'])
        out['card'] = {shot: kept for shot, edits in out['card'].items()
                       if (kept := {p: v for p, v in edits.items() if fields_of(source[shot]).get(p) != v})}
        return out

    lock = threading.RLock()                   # 讀—改—寫一次只進一個

    def remember(self, rev, state):
        """記住最近幾版的內容，合併時當共同起點。"""
        history = self.__dict__.setdefault('history', {})
        history.pop(rev, None)
        history[rev] = json.loads(json.dumps(state))
        for old in list(history)[:-200]:
            del history[old]

    def snapshot(self):
        """(編輯內容, 版本)；頁面拿到的版本一定對得上內容。"""
        with self.lock:
            state, rev = self.state(), self.stamps()[0]
            self.remember(rev, state)
            return state, rev

    def commit(self, state, since, fit=False):
        """頁面存檔：since＝它上次看到的版本。版本舊了就和現在的合併。回傳 {state, rev, merged, base?}。"""
        with self.lock:
            current = self.stamps()[0]
            if since is None or since == current:
                saved = self.save(state, fit)
                rev = self.stamps()[0]
                self.remember(rev, saved)
                return {'state': saved, 'rev': rev, 'merged': False}
            base = self.__dict__.get('history', {}).get(since)
            if base is None:
                raise Conflict('這個分頁的內容太舊了')
            mine = {**json.loads(json.dumps(EMPTY)), **state}
            saved = self.save(merge(base, mine, self.state()), fit)
            rev, sent = self.stamps()[0], f'sent-{time.time_ns()}'
            self.remember(rev, saved)
            self.remember(sent, mine)                # 頁面若又改了東西，下一次以它送出的這份當起點
            return {'state': saved, 'rev': rev, 'merged': True, 'base': sent}

    def save(self, state, fit=False):
        with self.lock:
            clean = self.check_state(state, fit)
            path = self.studio / 'edits.json'
            before = read_json(path, {})
            if edit_weight(clean) < edit_weight(before):        # 這次存檔讓東西變少（清空全部、多選刪除）：先把變少前那份留成唯一的退回點
                try:
                    write_json(self.studio / 'edits.prev.json', before)
                except OSError:
                    logging.getLogger('studio').warning('edits.prev.json 沒寫進去', exc_info=True)
            write_json(path, clean)
            return clean

    # ── 給畫面用的資料 ────────────────────────────────
    def shape(self, units):
        """底片聲音：每一格的音量（0–100）與空白段；底片沒換就沿用上次算的。"""
        film = self.base_film()
        key = (str(film), film.stat().st_mtime_ns)
        if key not in self.shapes:
            self.shapes = {key: film_shape(film, [u for u in units if not u.get('footage') and not u.get('freeze')])}
        peaks, quiet = list(self.shapes[key][0]), dict(self.shapes[key][1])
        for unit in units:
            if unit.get('freeze'):
                peaks += [0] * unit['len']
                continue
            if not unit.get('footage'):
                continue
            own = self.footage_shape(unit)
            peaks += own[0]
            if not board.is_still(unit['footage']):                    # 分鏡板頂著用的小片本來就沒聲音，不能當空白剪掉
                quiet.update(own[1])
        return peaks, quiet

    def footage_shape(self, unit):
        """一支自己的影片的音量與空白段（內容沒換就沿用上次算的）。"""
        own = (unit['path'], Path(unit['path']).stat().st_mtime_ns, unit['u'])
        if own not in self.footage_cache:
            self.footage_cache[own] = film_shape(unit['path'], [dict(unit, base=0)])
        return self.footage_cache[own]

    def payload(self):
        state, rev = self.snapshot()
        cards = self.cards()
        chapters = read_json(self.spec_source)['chapters']
        shots = self.timeline()
        units = self.units_now(state, shots)
        peaks, quiet = self.shape(units)
        rows = []
        for shot in shots:
            card = cards[shot['id']]
            rows.append({'id': shot['id'], 'chapter': chapters[shot['chapter']], 'tag': card['tag'], 'sub': shot['sub'],
                         'motion': rc.route(card)['motion'], 'allowed': motion_lib.allowed(card, rc.route(card)['template'])})
        marks = self.marks(shots, self.context()[1])
        built_cards = self.cards({**state, 'sfx': self.built()['sfx']})
        sounds = [{'name': name, 'at': round(at, 3), 'shot': shot_of(units, at)}
                  for name, at, _ in film_cards.sounds(shots, chapters, built_cards, self.job['beat'])]
        style = {'y': film_cards.SUB_Y, 'size': film_cards.SUB_SIZE, 'limit': film_cards.SUB_LIMIT,
                 'white': rc.WHITE, 'gold': rc.GOLD, 'ink': rc.INK}
        return {'project': {'name': self.work.name, 'blank': bool(self.job.get('blank'))},
                'rev': rev, 'fps': FPS, 'units': units, 'peaks': peaks, 'quiet': quiet, 'shots': rows, 'sounds': sounds,
                'marks': marks, 'style': style, 'tones': list(rc.TONES), 'icons': sorted(p.stem for p in ICONS.glob('*.png')),
                'effects': fx.catalog(), 'templates': fx.templates() + self.saved_templates(), 'brands': self.saved_brands(), 'glossary': glossary.to_text(self.glossary_pairs()), 'plugin_errors': registry.FAILED, 'adjustments': adjust.catalog(),
                'voices': [[k, v[0]] for k, v in sound.VOICES.items()], 'fonts': fonts.available(),
                'substyles': [[k, v[0]] for k, v in typeset.STYLES.items()], 'state': state, 'built': self.built(), 'clean': self.built()['clean'], 'assets': self.asset_list(), 'exports': exports(self.studio), 'sfx': sorted(own_sfx.MAKERS), 'kit': sfxkit.listing(), 'asr': captions.menu(), 'dubs': dub.voices(),
                'motions': [{'key': '', 'name': '原本淡入'}] + [
                    {'key': k, 'name': f"{m['no']} {m['name']}"} for k, m in
                    sorted(motion_lib.MOTIONS.items(), key=lambda item: item[1]['no'])]}

    def preview_gif(self, shot_id, motion):
        cards = self.cards()
        shot = next((s for s in self.timeline() if s['id'] == shot_id), None)
        if shot is None:
            raise ValueError(f'沒有這一鏡 {shot_id}')
        card = dict(cards[shot_id], motion=motion)
        rc.validate({shot_id: card})
        times = film_cards.times_of({shot_id: card}, shot, self.job['beat'])
        start = max(times[0] - 0.2, 0.0)
        frames = [rc.draw(card, start + i / 12, shot['seconds'], times, film_cards.COUNT_BEATS * self.job['beat'])
                  .image.resize((640, 360)).convert('P', palette=1, colors=128) for i in range(30)]
        buffer = io.BytesIO()
        frames[0].save(buffer, 'GIF', save_all=True, append_images=frames[1:], duration=[83] * 29 + [900], loop=0)
        return buffer.getvalue()

    # ── 出片 ──────────────────────────────────────────
    def plan_render(self, python, prepare=False):
        """回傳 [(階段名, 指令, 開跑前要做的事或 None)]。prepare＝只更新預覽片。
        畫面一律走分段快取（segments.py）：只重畫改到的鏡頭、只重燒改到的段落。"""
        state, built = self.state(), self.built()
        self.studio.mkdir(parents=True, exist_ok=True)
        cards = self.studio / 'cards.json'
        write_json(cards, self.cards(state))
        spec, job = self.context()
        shots = self.timeline()
        steps, audio = [], self.base_film()
        remix = state['sfx'] != built['sfx'] or state['motion'] != built['sound_motion']
        if remix:                                   # 音效、動法（音效時間跟著動）有改才重混聲音
            remix_job, fresh = self.studio / 'remix.job.json', self.studio / 'base.next.mp4'
            write_json(remix_job, dict(read_json(job), cards=str(cards)))
            steps.append(('重做聲音', [python, '-B', str(CANVAS / 'film_cards.py'), 'remix', str(spec), str(remix_job),
                                       str(audio), str(fresh)], None))
            audio = fresh
        timeline = self.studio / 'timeline.json'
        write_json(timeline, shots)
        footage = self.footage(state)
        plan = {'spec': str(spec), 'job': str(job), 'timeline': str(timeline), 'cards': str(cards), 'footage': footage,
                'canvas': self.canvas(state), 'cache': str(self.studio / 'segments'), 'audio': str(audio),
                'preview': str(self.studio / 'preview.next.mp4'), 'final': None, 'adjust': state['adjust'],
                'look': state['look'], 'freeze': state['freeze'],
                'substyle': state['substyle']}
        mixed, formatted, notes, gate, pregate = None, None, {'kept': 0, 'peak': 0}, [], []
        if not prepare:
            units = self.units(shots, footage, state['freeze'])
            clips = resolve_clips(units, state['clips'])
            base = {u['u']: u['base'] for u in units}
            runs = [[base[u] + a, base[u] + b, v] for u, a, b, v in clips]
            events = sub_events(units, runs, self.marks(shots, job),
                                {s['id']: state['titles'].get(s['id'], s['sub']) for s in shots}, state['captions'], self.caption_clocks(units))
            (self.studio / 'final.next.srt').write_text(srt(events), encoding='utf-8')
            overlays = self.overlay_plan(state)
            mix = bool(state['audio'] or state['voice'] or self.overlay_sounds(state))
            body = self.studio / ('body.next.mp4' if mix or state['output'] else 'final.next.mp4')
            reshape = layouts.reshaping(state)                      # 換版型／比例：字幕和素材排完版才放上去
            effects = fx_frames(clips, state['fx'])
            if reshape:                                     # 鏡頭動作、畫面特效、文字貼紙等裁好比例才畫
                effects = [e for e in effects if not fx.on_canvas(e['name'])]
            plan['final'] = {'out': str(body), 'clips': [list(c) for c in clips],
                             'events': events if state['burn'] and not reshape else [],
                             'overlays': [] if reshape else overlays, 'fx': effects}
            if reshape and any(fx.content_only(e['name']) for e in effects):
                plan['final']['detect'] = str(self.studio / 'detect.next.mp4')
            if mix:
                target = self.studio / ('mixed.next.mp4' if state['output'] else 'final.next.mp4')
                mixed = compose_command(self, state, body, target)
            write_json(self.studio / 'meter.json', {'command': compose_command(self, state, body, body, measure=True),
                                                    'film': str(body), 'total': self.length(state.get('clips', []), state), **self.mix_facts(state)})
            if mix:
                body = target
            if reshape:
                layout, kept = self.layout_plan(state, shots, units, clips, events, overlays)
                layout.pop('content')                       # 出片時改臉改人已經畫在原片上
                layout.update(source=str(body), out=str(self.studio / 'final.next.mp4'), detect=plan['final'].get('detect'))
                write_json(self.studio / 'reframe.json', layout)
                formatted = [python, '-B', str(HERE / 'reframe.py'), str(self.studio / 'reframe.json')]
                matte = layouts.needs_matte(layout)
                notes = {'kept': kept, 'peak': 4100 if matte else 0}
                if gate_needed(layout) and os.environ.get('BEATCUT_COVER_GATE') == 'off':      # 關掉要留痕：舊的 cover_gate.json 不能像還在通過
                    gate = [('遮擋閘門已關（BEATCUT_COVER_GATE=off）', [python, '-B', str(COVER), 'skipped', '--out',
                                                               str(self.studio / 'cover_gate.json')], None)]
                elif gate_needed(layout):
                    small = self.studio / 'cover.clean.mp4'             # 遮擋閘門：字幕和素材不蓋臉與人物、不互疊；挪不動就不出片
                    gate = [('量人物位置', formatted + ['--clean', str(small)], None),
                            ('檢查字和素材有沒有蓋到人', [python, '-B', str(COVER), 'studio', str(self.studio / 'reframe.json'),
                                                    '--clean', str(small), '--fix', '--apply',
                                                    '--out', str(self.studio / 'cover_gate.json')], None)]
            if not reshape:                                 # 16:9 原版面：字幕、疊圖在分段步驟燒入，所以先出乾淨版量人物、挪位，再燒正式片
                if gate_needed(plan['final']) and os.environ.get('BEATCUT_COVER_GATE') == 'off':
                    pregate = [('遮擋閘門已關（BEATCUT_COVER_GATE=off）', [python, '-B', str(COVER), 'skipped', '--out',
                                                               str(self.studio / 'cover_gate.json')], None)]
                elif gate_needed(plan['final']):
                    small = self.studio / 'cover.clean.mp4'
                    write_json(self.studio / 'segments.clean.json',
                               dict(plan, final=None, preview=None,
                                    clean={'out': str(small), 'clips': plan['final']['clips'], 'fx': plan['final']['fx']}))
                    pregate = [('量人物位置（原版面）', [python, '-B', str(HERE / 'segments.py'), str(self.studio / 'segments.clean.json')], None),
                               ('檢查字和素材有沒有蓋到人', [python, '-B', str(COVER), 'plain', str(self.studio / 'segments.json'),
                                                       '--clean', str(small), '--fix', '--apply',
                                                       '--out', str(self.studio / 'cover_gate.json')], None)]
                if state['output']:
                    formatted = sound.format_command(body, self.studio / 'final.next.mp4', {**sound.DEFAULT_OUTPUT, **state['output']},
                                                     ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-threads', '4', '-pix_fmt', 'yuv420p'])
        plan_path = self.studio / 'segments.json'
        write_json(plan_path, plan)
        steps += pregate                                    # 原版面：乾淨版量好、挪好位，才燒正式片
        steps.append(('重做改到的段落', [python, '-B', str(HERE / 'segments.py'), str(plan_path)], None))
        if mixed:
            steps.append(('混音軌', mixed, None))
        if not prepare:
            steps.append(('量聲音大小', [python, '-B', str(HERE / 'meter.py'), str(self.studio / 'meter.json')], None))
        steps += gate
        if formatted:
            steps.append(('排版型、燒字幕' if 'reframe.json' in formatted[-1] else '改比例與解析度', formatted, None))
        self.plans = {'remix': remix, 'final': not prepare, **notes}
        return steps, state

    def layout_plan(self, state, shots, units, clips, events, overlays):
        """選了版型或別的比例時，reframe.py 要的計畫。回傳 (計畫, 保留原畫面的圖卡段數)。"""
        chapters = read_json(self.context()[0])['chapters']
        graded = {u['u'] for u in units if adjust.effective(state['adjust'], u['u']) or state['look'].get(u['u'])}
        effects = fx_frames(clips, state['fx'])
        baked = [e for e in effects if not fx.on_canvas(e['name'])]
        layout, kept = layouts.plan(state, shots, units, clips, self.cards(state), chapters, self.job['beat'],
                                    baked, events, overlays, graded)
        layout['fx'] = [e for e in effects if fx.on_canvas(e['name'])]
        layout['content'] = [e for e in baked if fx.content_only(e['name'])]
        return layout, kept

    def plan_place(self, asset, at, dur, skip=None, moving=None):
        """自動擺位要看的東西：這段時間裡平均取幾格，照出片的樣子裁好。回傳計畫檔。skip＝正在擺的那個素材自己（不用避開自己）。"""
        state, path = self.state(), self.asset_path(asset)
        if KINDS[path.suffix.lower()] != 'image':
            raise ValueError('自動擺位目前只支援圖片（大字、貼紙）')
        shots, footage = self.timeline(), self.footage(state)
        units = self.units(shots, footage, state['freeze'])
        clips = resolve_clips(units, state['clips'])
        total = sum(assemble.out_frames(a, b, v) for _, a, b, v in clips)
        base = {u['u']: u['base'] for u in units}
        f0 = min(max(round(float(at) * FPS), 0), total - 1)
        f1 = min(max(round((float(at) + float(dur)) * FPS) - 1, f0), total - 1)
        frames = sorted({round(f0 + (f1 - f0) * i / 7) for i in range(8)})
        layout = None
        if layouts.reshaping(state):
            layout, _ = self.layout_plan(dict(state, fx=[]), shots, units, clips, [], [])
        preview = self.studio / 'preview.mp4'
        film = preview if preview.is_file() else self.base_film()
        if not preview.is_file() and footage:
            raise ValueError('自己的影片要先建預覽片，等一下再自動擺位')
        card = path.stem
        kind = next((c['kind'] for c, _ in packs.cards().values() if c['id'] == card), 'image')
        taken = []
        for i, o in enumerate(state['overlays']):
            if i != skip and o['mode'] == 'corner' and 'x' in o and o['at'] < at + dur and at < o['at'] + o['dur']:
                wide, high = o.get('scale', 0.27), 0.0
                other = self.asset_path(o['asset'])
                if KINDS[other.suffix.lower()] == 'image':
                    with Image.open(other) as image:
                        w, h = sound.frame_size(sound.clean_output(state.get('output')) or sound.DEFAULT_OUTPUT)
                        high = wide * w * image.height / image.width / h
                taken.append([o['x'], o['y'], o['x'] + wide, o['y'] + (high or 0.25)])
        plan_path = self.studio / 'place.json'
        write_json(plan_path, {'asset': str(path), 'kind': kind if kind in ('word', 'sticker') else 'image', 'layout': layout, 'source': str(film), 'canvas': self.canvas(state),
                               'frames': [[f, shown_frame(clips, base, f)[1]] for f in frames], 'total': total, 'taken': taken,
                               'moving': motion2d.clean(moving or {}, number)})
        return plan_path

    def plan_still(self, frame):
        """版面試看：成片第 frame 格照現在的版型排出來。回傳 (計畫檔, 輸出圖, 記憶體需求 MB)。"""
        state = self.state()
        if not layouts.reshaping(state):
            raise ValueError('16:9 原版面不用試看，畫面就是成品')
        shots, footage = self.timeline(), self.footage(state)
        units = self.units(shots, footage, state['freeze'])
        clips = resolve_clips(units, state['clips'])
        total = sum(assemble.out_frames(a, b, v) for _, a, b, v in clips)
        frame = min(max(int(frame), 0), total - 1)
        base = {u['u']: u['base'] for u in units}
        events = sub_events(units, [[base[u] + a, base[u] + b, v] for u, a, b, v in clips], self.marks(shots, self.context()[1]),
                            {s['id']: state['titles'].get(s['id'], s['sub']) for s in shots}, state['captions'], self.caption_clocks(units))
        layout, _ = self.layout_plan(state, shots, units, clips, events, self.overlay_plan(state))

        def shown(f):
            return shown_frame(clips, base, f)

        name, index = shown(frame)
        now = [e for e in layout['fx'] if e['f0'] <= frame < e['f1']]
        layout['content'] = [e for e in layout['content'] if e['f0'] <= frame < e['f1']]
        if gate_needed(layout) and os.environ.get('BEATCUT_COVER_GATE') != 'off':      # 標題和同時出現的字幕、小圖一起挪：整份都要給
            import reframe
            layout['gate'] = {'height': layout['height'], 'shown': [shown(f)[1] for f in range(0, total, reframe.CLEAN_STEP)]}
        else:
            layout['fx'] = now
        for item in now:
            if fx.kind(item['name']) == 'element':          # 定位要看整段的臉，和出片取同樣那幾格
                item['look'] = [[f, shown(f)[1]] for f in fx.sample_frames(item['f0'], min(item['f1'], total))]
        preview = self.studio / 'preview.mp4'
        film = preview if preview.is_file() else self.base_film()
        if not preview.is_file() and any(u.get('footage') or u.get('freeze') for u in units if u['u'] == name):
            raise ValueError('自己的影片要先建預覽片才看得到版面')
        layout['still'] = {'frame': frame, 'total': total, 'image': ''}
        code = [f.stat().st_mtime_ns for f in (*[HERE / n for n in ('reframe.py', 'person.py', 'console_cards.py', 'layouts.py')],
                                               *engine_files())]
        key = hashlib.sha1(json.dumps([layout, index, film.stat().st_mtime_ns, code], sort_keys=True,
                                      ensure_ascii=False).encode('utf-8')).hexdigest()[:16]
        folder = self.studio / 'layout_stills'
        folder.mkdir(parents=True, exist_ok=True)
        out, image, plan_path = folder / f'{key}.jpg', folder / f'{key}.png', folder / f'{key}.json'
        matte = layouts.needs_matte(dict(layout, theme=dict(layout.get('theme') or {}, pages=[
            p for p in (layout.get('theme') or {}).get('pages', []) if p['at'] <= frame / FPS < p['at'] + p['seconds']]))) \
            if layout.get('theme') else False
        if not out.is_file():
            for old in sorted(folder.glob('*.jpg'), key=lambda p: p.stat().st_mtime_ns)[:-39]:     # 只留最近幾張
                old.unlink()
                old.with_suffix('.json').unlink(missing_ok=True)
            wide, high = self.canvas(state)                # 長片的預覽片小一號：放回正常大小再排版
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-ss', f'{index / FPS:.6f}', '-i', str(film), '-frames:v', '1', '-vf', f'scale={wide}:{high}',
                            str(image)], check=True, timeout=120)
            if not image.is_file():                        # 預覽片還沒更新到這一格
                raise ValueError('預覽片還在更新，等一下再看版面')
            layout['still']['image'] = str(image)
            write_json(plan_path, dict(layout, source=str(film), out=str(out)))
        matte = matte or any(fx.needs_mask(fx.registry.ENTRIES[e['name']], e) for e in now + layout['content']
                             if fx.kind(e['name']) != 'transition')
        return plan_path, out, 4100 if matte else 0

    def page_canvas(self):
        """頁面上文字貼紙要照哪個畫布畫：(出片畫布或 None＝1920×1080, 影片和出片同形狀嗎, 標題高度)。"""
        out = layouts.settings(self.state())
        if out['ratio'] == '16:9' or out['theme']:
            return None, True, None
        size = sound.frame_size(dict(out, height=1080))
        return size, list(size) == list(self.canvas(self.state())), layouts.title_height()

    LIVE = 540                                              # 即時預覽的短邊

    def live_units(self, state, shots, units, clips):
        """即時預覽從哪裡讀每一段的原畫面：做過的分段檔；自己的影片還沒做好就先直接讀原檔。調色、畫面工具由引擎即時套。"""
        import segments
        canvas, cache = self.canvas(state), self.studio / 'segments'
        cards, chapters = self.cards(state), read_json(self.context()[0])['chapters']
        keys = segments.clean_keys(units, shots, cards, chapters)
        rows, place = [], {u['u']: i for i, u in enumerate(units)}
        used = {name for name, *_ in clips} | {u['freeze']['of'] for u in units if u.get('freeze')}
        for u in units:
            row = {'base': u['base'], 'len': u['len'], 'fit': u.get('fit', ''), 'adjust': adjust.effective(state['adjust'], u['u']), 'look': state['look'].get(u['u']) or {}}
            if u.get('freeze'):
                row['of'] = [place[u['freeze']['of']], u['freeze']['frame']]
            else:
                key = segments.shaped(keys[u['u']], canvas)
                made = cache / f'clean-{key}.mp4'
                if u.get('footage') and not made.is_file():             # 長片只有小一號的那份
                    made = cache / segments.light_name(key, canvas)
                row.update(key=key, made=made.is_file(), path=str(made))
                if not row['made']:
                    if not u.get('footage') and u['u'] in used:
                        raise NotReady('這張圖卡還沒畫好')
                    row['path'] = u.get('path', '')
            rows.append(row)
        return canvas, rows

    def plan_live(self):
        """即時預覽的計畫：和出片同一份版面，只是畫布小一號。預覽片就是成品（橫式、沒素材沒特效、也沒改主畫面）回 None。"""
        state = self.state()
        reshape = layouts.reshaping(state)
        if not reshape and not state['fx'] and not state['overlays'] and self.built()['clean'] and not self.stale():
            return None
        shots, footage = self.timeline(), self.footage(state)
        units = self.units(shots, footage, state['freeze'])
        clips = resolve_clips(units, state['clips'])
        if not clips:
            return None
        base = {u['u']: u['base'] for u in units}
        runs = [[base[u] + a, base[u] + b, v] for u, a, b, v in clips]
        events = sub_events(units, runs, self.marks(shots, self.context()[1]),
                            {s['id']: state['titles'].get(s['id'], s['sub']) for s in shots}, state['captions'], self.caption_clocks(units))      # 橫式原版面的字幕由頁面自己畫
        plan, _ = self.layout_plan(state, shots, units, clips, events if reshape else [], self.overlay_plan(state))
        plan.pop('content')
        if os.environ.get('BEATCUT_COVER_GATE') != 'off':       # 出片前會被遮擋閘門挪位：預覽也照同一份東西先算
            plan['gate'] = {'plain': not reshape, 'height': plan['height'], 'events': events if state['burn'] and not reshape else [],
                            'order': {'fx': [i for i, x in enumerate(state['fx']) if fx.on_canvas(x['name']) and fx_frames(clips, [x])], 'overlays': layered(state['overlays'])}}
        canvas, rows = self.live_units(state, shots, units, clips)
        counts = [assemble.out_frames(a, b, v) for a, b, v in runs]
        plan.update(before=[e for e in fx_frames(clips, state['fx']) if not fx.on_canvas(e['name'])], height=self.LIVE, canvas=canvas, units=rows,
                    runs=[[*r, n] for r, n in zip(runs, counts)], total=sum(counts), subs=reshape)
        return plan

    def overlay_plan(self, state):
        """要疊的素材，從最下面那一軌排到最上面；藏起來的不算。"""
        out = []
        for item in (state['overlays'][i] for i in layered(state['overlays'])):
            path = self.asset_path(item['asset'])
            kind = KINDS[path.suffix.lower()]
            out.append(dict(item, path=str(path), kind=kind, **({'seconds': duration(path)} if kind == 'video' else {})))
        return out

    def mix_mark(self, state):
        """聲音怎麼排的記號：音軌、變聲、剪接、有出聲的疊加影片，改了任何一樣就不同。"""
        parts = [state['audio'], state['voice'], state['clips'], state['freeze'], state['sfx'], self.overlay_sounds(state)]
        return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]

    def mix_facts(self, state):
        """量音量時要一起記的：聲音怎麼排的、音效各在第幾秒、配樂是哪一條。"""
        return {'mix': self.mix_mark(state), 'hits': [[a['asset'], a['at']] for a in state['audio'] if is_hit(self, a)],
                'music': next((a['asset'] for a in state['audio'] if sound_kind(self, a) == 'music'), '')}

    def voice_spans(self, state):
        """[(主畫面影片檔名, 起秒, 迄秒)]：成片的每一段是哪支影片的聲音。內建卡片的口白是 ''；章節卡、定格沒有聲音，是 None。"""
        units = self.units_now(state)
        names, out, at = {u['u']: u.get('footage') or (None if u.get('card') or u.get('freeze') else '') for u in units}, [], 0
        for name, a, b, speed in resolve_clips(units, state.get('clips') or []):
            frames = assemble.out_frames(a, b, speed)
            out.append((names[name], at / FPS, (at + frames) / FPS))
            at += frames
        return out

    def loudness(self):
        """上次出片、或一鍵調好時量到的說話、配樂、音效大小。old＝量完之後聲音或剪接又改過；還沒量過只有 say。"""
        path = self.studio / 'loudness.json'
        if not path.is_file():
            return {'say': ['還沒有數字：按「一鍵調好」，或出片一次']}
        found = read_json(path)
        return {**found, 'old': found.get('mix') != self.mix_mark(self.state())}

    def level_sound(self):
        """音量一鍵調好：照存著的剪接量、算，回傳新的音軌與聲音設定（不存檔，頁面照一般的改動存，⌘Z 可復原）；調好之後的數字先寫好，存了就看得到。"""
        import balance                                                 # 它要用到出片的程式，放在這裡才不會互相等
        if not _LEVELING.acquire(blocking=False):
            raise ValueError('正在調音量，等這次好了再按')
        try:
            got = balance.fix(self, self.state())
            write_json(self.studio / 'loudness.json', got['loudness'])
        finally:
            _LEVELING.release()
        return {'audio': got['state']['audio'], 'voice': got['state']['voice'], 'changed': got['changed'], 'say': got['say'], 'loudness': got['loudness']}

    def overlay_sounds(self, state):
        """疊在上面的影片要出聲的，當成一條一條的音軌來混。"""
        return [{'asset': o['asset'], 'at': o['at'], 'volume': o['volume'], 'part': (o.get('from', 0.0), o['dur'])}
                for o in state.get('overlays') or [] if not o.get('off') and o.get('volume') is not None and has_audio(self.asset_path(o['asset']))]

    def plan_window(self, index):
        """某一個特效／轉場的預覽小片：回傳 (計畫檔, 輸出影片)。已經做過就直接拿。"""
        state = self.state()
        if not 0 <= index < len(state['fx']):
            raise ValueError('沒有這個特效')
        shots, footage = self.timeline(), self.footage(state)
        units = self.units(shots, footage, state['freeze'])
        clips = resolve_clips(units, state['clips'])
        window = fx_frames(clips, [state['fx'][index]])
        if not window:
            raise ValueError('這個轉場前面沒有畫面')
        overlays = self.overlay_plan(state)
        code = [p.stat().st_mtime_ns for p in (*engine_files(), HERE / 'segments.py', CANVAS / 'film_cards.py')]
        name = hashlib.sha1(json.dumps([clips, overlays, state['fx'], index, state['card'], state['motion'], footage, state['adjust'],
                                        state['look'], state['freeze'], state['substyle'], self.canvas(state), code],
                                       sort_keys=True).encode('utf-8')).hexdigest()[:16]
        folder = self.studio / 'fxpreview'
        folder.mkdir(parents=True, exist_ok=True)
        out, plan_path = folder / f'{name}.mp4', folder / f'{name}.json'
        if not out.is_file():
            for old in sorted(folder.glob('*.mp4'), key=lambda p: p.stat().st_mtime_ns)[:-11]:   # 只留最近幾支
                old.unlink()
                old.with_suffix('.json').unlink(missing_ok=True)
                old.with_suffix('.cards.json').unlink(missing_ok=True)
            cards, timeline = out.with_suffix('.cards.json'), self.studio / 'timeline.json'
            write_json(cards, self.cards(state))
            write_json(timeline, shots)
            spec, job = self.context()
            write_json(plan_path, {'spec': str(spec), 'job': str(job), 'timeline': str(timeline), 'cards': str(cards),
                                   'footage': footage, 'canvas': self.canvas(state), 'cache': str(self.studio / 'segments'), 'audio': None,
                                   'preview': None, 'final': None, 'adjust': state['adjust'], 'look': state['look'], 'freeze': state['freeze'],
                                   'substyle': state['substyle'],
                                   'window': {'f0': window[0]['f0'], 'f1': window[0]['f1'], 'out': str(out),
                                              'clips': [list(c) for c in clips], 'overlays': overlays,
                                              'fx': fx_frames(clips, state['fx'])}})
        return plan_path, out

    def finish_render(self, state, prepare=False):
        """全部成功才換檔：成片與聲音來源各留一個 .prev；預覽片可重做，直接換。"""
        if self.plans.get('remix'):
            rotate(self.studio / 'base.next.mp4', self.studio / 'base.mp4')
            (self.studio / 'base.next.video.mp4').unlink(missing_ok=True)
            write_json(self.studio / 'built.json', {'motion': state['motion'], 'sfx': state['sfx']})
        fresh, preview = self.studio / 'preview.next.mp4', self.studio / 'preview.mp4'
        if fresh.is_file():
            fresh.replace(preview)
        elif preview.is_file():                                    # 內容沒變，segments.py 沒有重接：只更新時間，頁面才知道做好了
            os.utime(preview)
        else:
            raise RuntimeError('沒有產出預覽片')
        write_json(self.studio / 'preview.json', {**{key: state[key] for key in ('card', 'motion', 'footage', 'adjust', 'look', 'freeze')},
                                                   'canvas': self.canvas(state), 'fits': self.placings(state)})
        (self.studio / 'body.next.mp4').unlink(missing_ok=True)
        (self.studio / 'mixed.next.mp4').unlink(missing_ok=True)
        report = self.studio / 'final.next.person.json'            # 版型出片時的人物分流紀錄
        if report.is_file():
            report.replace(self.studio / 'final.person.json')
        if not self.plans.get('final'):
            return self.studio / 'preview.mp4'
        final = self.studio / 'final.mp4'
        rotate(self.studio / 'final.next.mp4', final)
        (self.studio / 'final.next.srt').replace(self.studio / 'final.srt')
        keep_format(self.studio, state['output'])
        return final


def format_key(output):
    """出片格式的短名：9x16、1x1、16x9_console、16x9_720p；自訂尺寸寫像素：1200x628。"""
    out = {**sound.DEFAULT_OUTPUT, **output}
    if sound.custom(out):
        return '_'.join(['%dx%d' % sound.frame_size(out), *([out['theme']] if out['theme'] else [])])
    tail = ([out['theme']] if out['theme'] else []) + ([f"{out['height']}p"] if out['height'] != 1080 else [])
    return '_'.join([out['ratio'].replace(':', 'x'), *tail])


def keep_format(studio, output):
    """換比例再出片不會蓋掉另一種比例的成片：exports/ 裡每種格式留最新一支。"""
    folder = studio / 'exports'
    folder.mkdir(exist_ok=True)
    for name in ('final.mp4', 'final.srt'):
        target = folder / f'final_{format_key(output)}{Path(name).suffix}'
        target.unlink(missing_ok=True)
        machine.copy_or_link(studio / name, target)


def exports(studio):
    return sorted(p.name for p in (studio / 'exports').glob('final_*.mp4'))


def rotate(new, target):
    if not new.is_file():
        raise RuntimeError(f'沒有產出 {new.name}')
    if target.is_file():
        target.replace(target.with_name(target.stem + '.prev' + target.suffix))
    new.replace(target)


def shot_of(units, at):
    frame = at * FPS
    return next((u['shot'] for u in units if frame < u['base'] + u['len']), units[-1]['shot'])


def check_media(path):
    """匯入前先讀一次：讀不出來的檔案不收，免得出片到一半才壞。"""
    kind = KINDS.get(path.suffix.lower())
    if not kind:
        raise ValueError(f'不收這種檔案：{path.suffix or path.name}')
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,width', '-of', 'csv=p=0', str(path)],
                         capture_output=True, text=True, timeout=60)
    rows = [line.split(',') for line in out.stdout.split()]
    wanted = 'audio' if kind == 'audio' else 'video'
    if out.returncode or not any(r[0] == wanted and (wanted == 'audio' or (len(r) > 1 and r[1].isdigit() and int(r[1]) > 0))
                                 for r in rows):
        raise ValueError('這個檔案讀不出來（可能壞掉或不是真的' + {'image': '圖片', 'video': '影片', 'audio': '聲音檔'}[kind] + '）')


_DURATIONS = {}                                  # {(路徑, 改動時間, 大小): 秒數}；每次開頁都問 ffprobe 要 0.4～1 秒，檔案沒變就不再問


def duration(path):
    if KINDS[path.suffix.lower()] == 'image':
        return 0.0
    try:
        stat = path.stat()
        key = (str(path), stat.st_mtime_ns, stat.st_size)
    except OSError:
        key = None
    if key in _DURATIONS:
        return _DURATIONS[key]
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(path)],
                         capture_output=True, text=True, timeout=60)
    try:
        seconds = round(float(out.stdout.strip()), 2)
    except ValueError:
        return 0.0                               # 讀不出來不記，檔案修好後下一次會重量
    if key is not None:
        _DURATIONS[key] = seconds
    return seconds


def film_shape(film, units):
    """(每格音量 0–100, {單元: [[起格, 迄格]]} 空白段)。章節卡本來就沒聲音，不算空白。"""
    silent = not has_audio(film)
    raw = b'' if silent else subprocess.run(
        ['ffmpeg', '-v', 'error', '-i', str(film), '-vn', '-ac', '1', '-ar', str(SR), '-f', 's16le', '-'],
        capture_output=True, timeout=600, check=True).stdout
    per = SR // FPS
    samples = np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768
    total = units[-1]['base'] + units[-1]['len']
    samples = np.pad(samples[:total * per], (0, max(total * per - len(samples), 0)))
    frames = samples.reshape(total, per)
    peaks = np.minimum(np.abs(frames).max(axis=1) * 110, 100).astype(int)
    quiet = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-9) < QUIET_DB
    edges = np.flatnonzero(np.diff(np.concatenate([[False], quiet, [False]])))
    spans = [(a + QUIET_PAD, b - QUIET_PAD) for a, b in zip(edges[::2], edges[1::2]) if b - a >= QUIET_MIN]
    out = {}
    for unit in [] if silent else units:                  # 沒聲音軌的影片不當空白（不然剪空白會整支剪掉）
        if unit['card']:
            continue
        lo, hi = unit['base'], unit['base'] + unit['len']
        inside = [[int(max(a, lo) - lo), int(min(b, hi) - lo)] for a, b in spans if min(b, hi) - max(a, lo) >= MIN_CLIP]
        if inside:
            out[unit['u']] = inside
    return peaks.tolist(), out


def sfx_file(studio, name):
    wav, at = own_sfx.load(name)
    path = studio / 'sfx' / f'{name}.wav'
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), 'wb') as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(own_sfx.SR)
            out.writeframes((np.clip(wav, -1, 1) * 32767).astype('<i2').tobytes())
    return path, at


def sound_kind(project, item):
    """音軌上的這個聲音算哪一種：voice＝配音、sfx＝音效、music＝配樂。自己的檔案：使用者指定的優先；說話時會自動壓低的是配樂；其餘聽是不是口白，不是就看長短。"""
    asset = item['asset']
    if asset.startswith(('sfx:', 'kit:')):
        return 'sfx'
    if asset.startswith('dub_'):
        return 'voice'
    chosen = read_json(project.studio / 'roles.json', {}).get(asset)
    if item.get('duck') and chosen != 'voice':
        return 'music'
    if chosen in ROLES['audio']:
        return chosen
    path = project.asset_path(asset)
    return 'voice' if is_voice(project, path) else asset_role('audio', duration(path), False, False)


def is_voice(project, path, listen=True):
    """自己放進來的聲音檔是不是口白。聽過就記在 heard.json，檔案沒換不重聽；listen=False 只看記過的。"""
    path = Path(path)
    if path.name.startswith('dub_'):
        return True
    if not path.is_file():
        return False
    book, stat = project.studio / 'heard.json', path.stat()
    mark = [stat.st_mtime_ns, stat.st_size]
    known = read_json(book, {}).get(path.name)
    if known and known[:2] == mark:
        return known[2]
    if not listen:
        return False
    found = bool(talk.is_narration(path))
    with _HEARD:
        write_json(book, {**read_json(book, {}), path.name: [*mark, found]})
    return found


def sound_path(project, asset):
    """音軌上的名字 → (聲音檔, 撞點在檔案的第幾秒)。"""
    if asset.startswith('sfx:'):
        return sfx_file(project.studio, asset[4:])
    if asset.startswith('kit:'):
        return sfxkit.path(asset[4:]), sfxkit.lead(asset[4:])
    return project.asset_path(asset), 0.0


_HEARD = threading.Lock()                                        # 記「是不是口白」時不互相蓋掉
_LEVELING = threading.Lock()                                    # 一次只調一支


def is_hit(project, item):
    """是不是一下一下的音效（短的），要一個一個看大小聲。"""
    return sound_kind(project, item) == 'sfx' and (item['asset'].startswith(('sfx:', 'kit:')) or duration(project.asset_path(item['asset'])) < LONG_ASSET)


LOUDEST = 20.0                                                  # 音軌最多調大幾 dB：錄得很小聲的口白才夠大聲
CUT_SOFT = 0.25                                                 # 聲音只放前幾秒時，最後多久淡掉


def compose_command(project, state, source, out, measure=False):
    """把額外音軌混進片子（畫面直接複製；疊加素材在分段出片時就疊好了）。"""
    command = ['ffmpeg', '-y', '-v', 'error', '-i', str(source)]
    chains, index = [], 1
    sounds = []
    voice = sound.voice_chain(state.get('voice'), project.voice_spans(state) if (state.get('voice') or {}).get('gain') else ())
    main = '[0:a]'
    extra = [*state['audio'], *project.overlay_sounds(state)]
    if voice and extra:
        chains.append(f'[0:a]{voice}[main]')
        main = '[main]'
    kinds = [sound_kind(project, item) if i < len(state['audio']) else 'sfx' for i, item in enumerate(extra)] if measure or any(a.get('duck') for a in state['audio']) else []
    ducked = sum(1 for item in state['audio'] if item.get('duck'))
    spoken = [i + 1 for i, k in enumerate(kinds) if k == 'voice' and not extra[i].get('duck')] if ducked else []       # 配音也算說話
    if ducked:                                                  # 說話聲複製幾份，每條要壓低的配樂各用一份當側鏈
        keys = ''.join(f'[sc{k}]' for k in range(ducked))
        if spoken:
            chains.append(f'{main}asplit=2[mm][said]')
            chains.append('[said]' + ''.join(f'[k{i}]' for i in spoken) + f'amix=inputs={len(spoken) + 1}:normalize=0:duration=first' + (f',asplit={ducked}{keys}' if ducked > 1 else keys))
        else:
            chains.append(f'{main}asplit={ducked + 1}[mm]{keys}')
        main = '[mm]'
    duck_at = 0
    for item in extra:
        path, lead = sound_path(project, item['asset'])
        start = max(item['at'] - lead, 0.0)
        if item.get('part'):                                        # 上層影片：只取用到的那一段
            command += ['-ss', f'{item["part"][0]:.3f}', '-t', f'{item["part"][1]:.3f}']
        command += ['-i', str(path)]
        delay = int(round(start * 1000))
        fades, cut = 'alimiter=limit=0.89:level=false,' if item['volume'] > 6 else '', 0.0        # 調很大的：最大聲的地方自己先壓一下，不破音、也不會連配樂一起壓
        if item['asset'].startswith('kit:') and item['at'] < lead:      # 片頭放不下前段：剪掉頭，撞點仍落在原地
            cut = lead - item['at']
            fades += f'atrim=start={cut:.3f},asetpts=PTS-STARTPTS,'
        room = duration(path) - cut                                     # 聽得到多長：整個檔，或只放前幾秒（從起點算，提早開始的前段另計）
        if item.get('dur') and item['at'] - start + item['dur'] < room:
            room = item['at'] - start + item['dur']
            soft = 0 if item.get('fade_out') else min(CUT_SOFT, room / 2)       # 自己沒設淡出：收尾也不硬切
            fades += f'atrim=duration={room:.3f},asetpts=PTS-STARTPTS,' + (f'afade=t=out:st={room - soft:.3f}:d={soft:.3f},' if soft else '')
        if item.get('fade_in'):
            fades += f'afade=t=in:st=0:d={item["fade_in"]},'
        if item.get('fade_out'):
            # 淡出要收在聽得到的結尾：聲音自己的結尾和片尾，先到的那個
            heard = min(room, max(project.length(state.get('clips', []), state) - start, 0.0))
            fades += f'afade=t=out:st={max(heard - item["fade_out"], 0):.3f}:d={item["fade_out"]},'
        if item.get('duck'):
            chains.append(f'[{index}:a]aresample=48000,aformat=channel_layouts=stereo,volume={item["volume"]}dB,{fades}'
                          f'adelay={delay}|{delay}[r{index}]')
            # 兩條都補靜音到比成片長：ffmpeg 7 遇到其中一條先結束，會把配樂最後一兩秒丟掉
            long = f'apad=whole_dur={project.length(state.get("clips", []), state) + 2:.3f}'
            chains += [f'[r{index}]{long}[rr{index}]', f'[sc{duck_at}]{long}[ss{duck_at}]']
            chains.append(f'[rr{index}][ss{duck_at}]sidechaincompress=threshold=0.03:ratio=8:attack=15:release=400:makeup=1[a{index}]')
            duck_at += 1
        else:
            chains.append(f'[{index}:a]aresample=48000,aformat=channel_layouts=stereo,volume={item["volume"]}dB,{fades}'
                          f'adelay={delay}|{delay}' + (f',asplit=2[a{index}][k{index}]' if index in spoken else f'[a{index}]'))
        sounds.append(f'[a{index}]')
        index += 1
    if measure:                                                     # 不混在一起，三種聲音各量各的
        if not extra:
            chains, main = ([f'[0:a]{voice}[main]'], '[main]') if voice else ([], '[0:a]')
        chains, maps = meter.stems(chains, main, sounds, kinds, project.length(state.get('clips', []), state))
        return command + ['-filter_complex', ';'.join(chains)] + maps
    if sounds:
        chains.append(f'{main}{"".join(sounds)}amix=inputs={len(sounds) + 1}:normalize=0:duration=first,'
                      'alimiter=limit=0.89:level=false[aout]')      # level 不關會自動加大音量
    elif voice:
        chains.append(f'[0:a]{voice}[aout]')
    command += ['-filter_complex', ';'.join(chains), '-map', '0:v', '-c:v', 'copy', '-map', '[aout]', '-c:a', 'aac', '-b:a', '192k']
    return command + ['-t', f'{project.length(state.get("clips", []), state):.3f}', '-movflags', '+faststart', str(out)]
