#!/usr/bin/env python3
"""版型計畫：把剪接結果換成 reframe.py 看得懂的段落、圖卡頁與章節。

原版面 16:9 走原本的分段出片；選了版型或別的比例，分段那一步不燒字幕、不疊素材，
再由 reframe.py 排版、換圖卡、放人物、疊素材，最後燒字幕。
"""
import json
import logging
import sys
from pathlib import Path

import assemble
import motion2d
import sound

HERE = Path(__file__).resolve().parent
CANVAS = HERE.parent / 'canvas'
if str(CANVAS) not in sys.path:
    sys.path.append(str(CANVAS))

FPS = assemble.FPS
log = logging.getLogger('studio.layouts')


def title_height(path=HERE / 'portrait.json'):
    """直式標題中心放在畫面高的幾成（使用者在面板上拖完按儲存的值）；沒有或讀不懂回 None。"""
    try:
        value = float(json.loads(path.read_text(encoding='utf-8'))['title_y'])
    except (OSError, ValueError, KeyError, TypeError) as error:
        log.warning('直式標題高度讀不到，照自動避臉擺：%s', error)
        return None
    return value if 0.02 <= value <= 0.5 else None


def settings(state):
    return {**sound.DEFAULT_OUTPUT, **state['output']}


def reshaping(state):
    out = settings(state)
    return bool(out['theme']) or out['ratio'] != '16:9' or any(o.get('mode') in ('split', 'cutout') or motion2d.uses(o) for o in state.get('overlays', []))


def backdrop_of(marks, name, start):
    """自己影片的這一段背後放哪張圖卡：同一支影片裡，起點不晚於本段的最後一個標記；沒有回 ''。"""
    found = [m for m in marks if m['on'][0] == name and m['on'][1] <= start]
    return max(found, key=lambda m: m['on'][1])['card'] if found else ''


def card_times(cards, shot, beat):
    """每一項在卡內第幾秒出現（和原片同一套：唸到才出現）；算不出來回 None，改用平均分配。"""
    import film_cards
    try:
        return [round(float(t), 3) for t in film_cards.times_of(cards, shot, beat)]
    except (KeyError, ValueError, TypeError) as error:
        log.warning('%s 的出現時間改用平均分配：%s', shot['id'], error)
        return None


def plan(state, shots, units, clips, cards, chapter_titles, beat, effects, events, overlays, graded):
    """回傳 (reframe 計畫（不含 source/out）, 保留原畫面的圖卡段數)。

    effects＝fx_frames 的結果；graded＝調過色或套了畫面工具的單元名；
    使用者在圖卡上加的特效、轉場、調色不能重畫掉，那幾段保留原畫面。
    """
    import rank_cards
    out = settings(state)
    themed = bool(out['theme'])
    by_unit, by_shot = {u['u']: u for u in units}, {s['id']: s for s in shots}
    segments, pages, started, at, kept, before = [], [], {}, 0, 0, None
    for name, a, b, speed in clips:
        frames = assemble.out_frames(a, b, speed)
        unit = by_unit[name]
        still = unit.get('freeze')
        source = by_unit[still['of']] if still else unit
        video = bool(source.get('footage'))
        kind = 'video' if video else 'card'
        card = backdrop_of(state['backdrop'], source['u'], still['frame'] if still else a) if themed and video else ''
        key = (name, a, speed, card)
        if segments and kind == 'video' == segments[-1][2] and before == key:      # 同一支影片接著播：裁切路徑不要斷
            segments[-1][1] = at + frames
        else:
            segments.append([at, at + frames, kind] + ([{'bars': source['bars']}] if video and source.get('bars') else []))
        before = (name, b, speed, card) if kind == 'video' else None
        seconds = frames / FPS
        if card in cards:
            shot = by_shot.get(card) or {}
            pages.append({'at': at / FPS, 'seconds': seconds, 'card': cards[card], 'line': shot.get('note', '')})
        if not video:
            shot = by_shot[source['shot']]
            started.setdefault(shot['chapter'], at)
            touched = name in graded or any(e['f0'] < at + frames and e['f1'] > at for e in effects)
            if themed and touched:
                kept += 1
            elif themed and source['card']:
                title = chapter_titles[shot['chapter']]
                ranked = rank_cards.ranked(title)
                pages.append({'at': at / FPS, 'seconds': seconds,
                              **({'reveal': list(ranked)} if ranked else {'title': title.strip()})})
            elif themed:
                pages.append({'at': at / FPS, 'seconds': seconds, 'card': cards[shot['id']], 'line': shot.get('note', ''),
                              'times': card_times(cards, shot, beat),
                              'offset': (still['frame'] if still else a) / FPS, 'speed': 0 if still else speed})
        at += frames
    result = {'ratio': out['ratio'], 'height': out['height'], 'fill': out['fill'], 'segments': segments, 'title_y': title_height(),
              'events': events if state['burn'] else [], 'overlays': overlays, 'substyle': state['substyle'] or None}
    if themed:
        chapters = []
        for number, title in enumerate(chapter_titles):
            ranked = rank_cards.ranked(title)
            if ranked and number in started:
                chapters.append({'at': started[number] / FPS, 'mark': f'#{ranked[0]}', 'name': ranked[1], 'seconds': 0})
        result['theme'] = {'name': out['theme'], 'accent': out['accent'], 'person': out['person'],
                           'chapters': chapters, 'pages': pages}
    return result, kept


def needs_matte(result):
    """白邊去背而且圖卡真的蓋在自己的影片上：要另外算去背，慢又吃記憶體。"""
    theme = result.get('theme')
    if not theme or theme['person'] != 'sticker':
        return False
    spans = [(a / FPS, b / FPS) for a, b, kind in (s[:3] for s in result['segments']) if kind == 'video']
    return any(a - 1e-6 <= p['at'] < b for p in theme['pages'] for a, b in spans)
