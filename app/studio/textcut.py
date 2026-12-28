"""刪字等於剪片：逐詞稿上每個字現在是留著還是被剪掉、在成片的第幾秒；選幾個字刪掉＝把那一段原片剪掉。純函式，不讀檔、不改任何東西。

句子中間的字跟「剪贅字」用同一條換算（roughcut.span）：連前後的停頓一起剪，只各留一點，句子才順；
接縫落在句子和句子之間（前一個字是句尾、或刪掉的最後一個字是句尾、或那裡本來就停了半秒以上）就留一口氣 BREATH，不接太緊。
往內取整，所以留下來的字一格都不會被吃到。被剪掉的字要救回，走逐刀清單（cutlist.restore），這裡不另外做一套。
不變量（test_textcut.py）：每個字不是留著就是被剪掉；選到的字刪完一定是被剪掉的；整支沒剪過時刪字不影響其他字；
  刪字不動別支影片、不動其他片段的順序和速度；刪完再救回＝原樣；全部刪光會被拒絕；同輸入同輸出。
"""
import math

import cutlist
import roughcut

MIN_CLIP = 3
BREATH = 0.3            # 整句刪掉之後，前後兩句之間留這麼久（秒）；句子中間的字照剪贅字的規則接緊


def carve(resolved, unit, f0, f1):
    """把 unit 的 [f0, f1) 從所有片段扣掉，回傳新的片段清單；剩不到 MIN_CLIP 格的碎片一起丟。至少要留一段。"""
    out = []
    for name, a, b, speed in resolved:
        if name != unit or b <= f0 or a >= f1:
            out.append((name, a, b, speed))
            continue
        if f0 - a >= MIN_CLIP:
            out.append((name, a, f0, speed))
        if b - f1 >= MIN_CLIP:
            out.append((name, f1, b, speed))
    if not out:
        raise ValueError('至少要留一段，不能全部刪光')
    return out


def word_range(words, first, last, fps, frames):
    """第 first～last 個字要剪掉的範圍（格數）。句子之間留一口氣；太短（不到 MIN_CLIP 格）就以這幾個字的正中間為準湊滿。"""
    if isinstance(first, bool) or isinstance(last, bool) or not isinstance(first, int) or not isinstance(last, int) \
            or not 0 <= first <= last < len(words):
        raise ValueError('選到的字不在逐詞稿裡')
    if frames < MIN_CLIP:
        raise ValueError('這支影片太短')
    f0, f1 = roughcut.span(words, first, last, fps, frames)
    if first > 0 and last + 1 < len(words):
        before = max(words[first]['s'] - words[first - 1]['e'], 0.0)
        after = max(words[last + 1]['s'] - words[last]['e'], 0.0)
        if words[first - 1]['end'] or before >= roughcut.SENTENCE_GAP or words[last]['end'] or after >= roughcut.SENTENCE_GAP:
            # 接縫在句子和句子之間：前後合起來留一口氣（一邊不夠就由另一邊補，原本的停頓比這短就全留），不要接得太緊
            keep_after = min(after, BREATH / 2)
            keep_before = min(before, BREATH - keep_after)
            keep_after = min(after, BREATH - keep_before)
            f0 = math.ceil((words[first - 1]['e'] + keep_before) * fps - 1e-6)
            f1 = min(math.floor((words[last + 1]['s'] - keep_after) * fps + 1e-6), frames)
    if f1 - f0 < MIN_CLIP:
        middle = round((words[first]['s'] + words[last]['e']) / 2 * fps)
        f0 = max(0, min(middle - MIN_CLIP // 2, frames - MIN_CLIP))
        f1 = f0 + MIN_CLIP
    return f0, f1


def cut_words(resolved, units, unit, words, first, last, fps=30):
    """把 unit 的第 first～last 個字剪掉。回傳 (新的片段清單, (起格, 迄格))。那一段已經整段不在片子裡就拒絕。"""
    lengths = {u['u']: u['len'] for u in units if not u.get('freeze')}
    if unit not in lengths:
        raise ValueError(f'沒有這一段：{unit}')
    f0, f1 = word_range(words, first, last, fps, lengths[unit])
    if not any(name == unit and a < f1 and f0 < b for name, a, b, _ in resolved):
        raise ValueError('這幾個字已經剪掉了')
    return carve(resolved, unit, f0, f1), (f0, f1)


def view(resolved, units, words, rows=(), fps=30, out_frames=None):
    """逐詞稿現在的樣子。words＝{單元: roughcut.words_of(...)}，rows＝cutlist.listing(...)['rows']。
    回傳 [{'unit', 'name', 'kept', 'gone', 'words': [{'i', 't', 'a', 'b', 's', 'd', 'cut', 'hint', 'end'}]}]：
      s、d＝這個字在成片的第幾秒、佔幾秒（被剪掉就是 None）；cut＝被剪掉的話是哪一刀 [起格, 迄格]（拿去救回）；
      hint＝贅字、重講之類的建議（只是標出來）；end＝句尾（頁面在這裡換行）。"""
    out_frames = out_frames or (lambda a, b, speed: max(1, round((b - a) / speed)))
    starts = cutlist.starts_of(resolved, out_frames)
    out = []
    for unit in units:
        mine = words.get(unit['u'])
        if mine is None:
            continue
        clips = [(i, a, b, speed) for i, (name, a, b, speed) in enumerate(resolved) if name == unit['u']]
        cuts = [(r['a'], r['b']) for r in rows if r['unit'] == unit['u']]
        hints = roughcut.hints(mine)
        ends = {b for _, b in roughcut.sentences(mine)}
        items, kept = [], 0
        for w in mine:
            a, b = w['s'] * fps, w['e'] * fps
            middle = (a + b) / 2
            clip = next((c for c in clips if c[1] <= middle < c[2]), None)
            row = {'i': w['i'], 't': w['raw'].strip(), 'a': round(a), 'b': round(b), 's': None, 'd': None, 'cut': None,
                   'hint': hints.get(w['i']), 'end': w['i'] in ends}
            if clip:
                i, x, y, speed = clip
                row['s'] = round((starts[i] + (max(a, x) - x) / speed) / fps, 3)
                row['d'] = round(max(min(b, y) - max(a, x), 1) / speed / fps, 3)
                kept += 1
            else:
                row['cut'] = next(([x, y] for x, y in cuts if x <= middle < y), None)
            items.append(row)
        out.append({'unit': unit['u'], 'name': unit.get('footage') or unit['u'], 'kept': kept, 'gone': len(items) - kept, 'words': items})
    return out
