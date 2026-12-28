#!/usr/bin/env python3
"""潤稿：口白、字幕、音樂拍點三者對齊。只算計畫和檢查，不配音、不改成片。

口白改短 → 估新的秒數 → 鏡長重新卡在整拍上（和 film_cards 同一條式子）→ 字幕分行、各行跟著口白的時間走。
草稿存 <工作夾>/studio/polish.json：{鏡號: {say, sub}}。匯出的唸稿拿去重配音。
"""
import difflib
import math
import re

import numpy as np

from film_cards import LEAD, MIN_SECONDS, TAIL

LINE = 17                       # 一行字幕最多幾個中文字寬（英數算半個）
NEAR = 0.12                     # 字幕換行時間離拍點這麼近就貼到拍點上（秒）
MAX_TEXT = 200
NUMBER = re.compile(r'百分之[零一二三四五六七八九十百千萬兩點\d.]+|[零一二三四五六七八九十百千萬兩點\d][零一二三四五六七八九十百千萬兩點\d,.]*%?')


def plain(text):
    """比對用：只留中文字和英數。"""
    return ''.join(c.lower() for c in text if c.isalnum())


def width(text):
    return sum(0.5 if ord(c) < 128 else 1 for c in text)


def features(say):
    zh = sum(1 for c in say if '一' <= c <= '鿿')
    latin = sum(1 for c in say if c.isascii() and c.isalnum())
    stops = sum(1 for c in say if c in '，。：；、！？')
    return [zh, latin, stops, 1.0]


def rate_model(shots):
    """用現在這支片的口白長度回推唸一個字要幾秒。"""
    a = np.array([features(s['say']) for s in shots], dtype=float)
    b = np.array([s['speech'] for s in shots], dtype=float)
    k = np.linalg.lstsq(a, b, rcond=None)[0]
    return [float(max(v, 0.0)) for v in k]


def estimate(say, model):
    return float(max(0.6, np.dot(features(say), model)))


def beats_needed(shot, length, beat):
    need = math.ceil((LEAD + length + TAIL) / beat - 1e-6)
    return max(need, math.ceil(MIN_SECONDS / beat - 0.3))


def pieces(sub):
    """在標點後切開；太長的再在空格或字上切，英文單字不拆。"""
    out = []
    for part in re.findall(r'[^，。：；、！？]+[，。：；、！？]*', sub) or [sub]:
        if width(part) <= LINE:
            out.append(part)
            continue
        line = ''
        for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9.,%'_-]*\s*|.", part):
            if line and width(line + token) > LINE:
                out.append(line)
                line = ''
            line += token
        out.append(line)
    return out


def split_lines(sub):
    lines = []
    for part in pieces(sub):
        if lines and width(lines[-1] + part) <= LINE and lines[-1][-1] not in '。！？：':
            lines[-1] += part
        else:
            lines.append(part)
    return [s for s in (line.strip().rstrip('，。：；、') for line in lines) if s]


def timed_lines(sub, speech, at, seconds, beat):
    """[[開始, 結束, 字]]（成片絕對秒數）。第一行跟著鏡頭進場，之後照各行字數分口白時間，離拍點近就貼拍。"""
    lines = split_lines(sub)
    if not lines:
        return []
    weights = [max(width(line), 1) for line in lines]
    cuts, done = [at], 0.0
    for weight in weights[:-1]:
        done += weight
        t = at + LEAD + speech * done / sum(weights)
        nearest = round(t / beat) * beat
        t = nearest if abs(nearest - t) <= NEAR else t
        cuts.append(min(max(t, cuts[-1] + 0.3), at + seconds - 0.3))
    cuts.append(at + seconds)
    return [[round(a, 3), round(b, 3), line] for a, b, line in zip(cuts, cuts[1:], lines)]


def removed(old, new):
    """舊口白哪些字被拿掉：[[字, 是否拿掉]]。"""
    out = []
    for tag, i, j, _, _ in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if j > i:
            out.append([old[i:j], tag != 'equal'])
    return out


def added_words(old, new):
    """新口白是不是只從舊口白刪字；不是就要重新查出處。"""
    rest = iter(plain(old))
    return not all(c in rest for c in plain(new))


def same_words(say, sub):
    """字幕和口白只能差在數字寫法。"""
    return plain(NUMBER.sub('', say)) == plain(NUMBER.sub('', sub))


def clean_drafts(drafts, shots):
    known = {s['id'] for s in shots}
    out = {}
    for key, value in dict(drafts or {}).items():
        if key not in known:
            raise ValueError(f'沒有這一鏡：{key}')
        say, sub = str(value.get('say', '')).strip(), str(value.get('sub', '')).strip()
        if len(say) > MAX_TEXT or len(sub) > MAX_TEXT:
            raise ValueError(f'{key} 太長（上限 {MAX_TEXT} 字）')
        if say or sub:
            out[key] = {'say': say, 'sub': sub or say}
    return out


def plan(shots, drafts, beat):
    """整支片的對齊表。沒改的鏡用實際口白長度，改過的用估的。"""
    model = rate_model(shots)
    rows, start, before = [], 0, 0
    for shot in shots:
        draft = drafts.get(shot['id'])
        say = draft['say'] if draft and draft['say'] else shot['say']
        sub = draft['sub'] if draft and draft['sub'] else shot['sub']
        changed = plain(say) != plain(shot['say'])
        speech = estimate(say, model) if changed else shot['speech']
        hold = max(0, shot['beats'] - beats_needed(shot, shot['speech'], beat))     # 原本多停的拍數照留
        beats = beats_needed(shot, speech, beat) + hold if changed else shot['beats']
        start += shot.get('card_beats', 0)
        before += shot.get('card_beats', 0)
        at, seconds = start * beat, beats * beat
        issues = []
        if not same_words(say, sub):
            issues.append('字幕和口白的字不一樣')
        if added_words(shot['say'], say):
            issues.append('加了原稿沒有的字，出處要再核一次')
        if shot.get('hit') and shot['hit'] in shot['sub'] and shot['hit'] not in sub:
            issues.append(f"重點詞「{shot['hit']}」不見了")
        rows.append({'id': shot['id'], 'old': shot['say'], 'say': say, 'sub': sub, 'diff': removed(shot['say'], say),
                     'changed': changed, 'at': round(at, 3), 'seconds': round(seconds, 3), 'beats': beats,
                     'old_beats': shot['beats'], 'old_at': round(before * beat, 3), 'speech': round(speech, 3),
                     'lines': timed_lines(sub, speech, at, seconds, beat), 'issues': issues})
        start += beats
        before += shot['beats']
    return {'beat': beat, 'lead': LEAD, 'rows': rows,
            'total': {'shots': len(rows), 'changed': sum(r['changed'] for r in rows),
                      'chars': sum(len(plain(s['say'])) for s in shots), 'new_chars': sum(len(plain(r['say'])) for r in rows),
                      'seconds': round(before * beat, 1), 'new_seconds': round(start * beat, 1),
                      'issues': sum(bool(r['issues']) for r in rows)}}


def script(table):
    """給重配用的唸稿：只列改過的鏡。"""
    return {'shots': [{'id': r['id'], 'type': 'vo', 'say': r['say'], 'sub': r['sub']} for r in table['rows'] if r['changed']]}


def srt(table):
    def stamp(seconds):
        ms = round(seconds * 1000)
        return f'{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}'
    lines = [line for row in table['rows'] for line in row['lines']]
    return ''.join(f'{n}\n{stamp(a)} --> {stamp(b)}\n{text}\n\n' for n, (a, b, text) in enumerate(lines, 1))
