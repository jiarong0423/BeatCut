"""字幕、標題、小圖最後放在哪裡：即時預覽和版面試看也先過一次出片的遮擋閘門，看到的位置才會和成片一樣。

怎麼挪的規則全部在 cover/cover_gate.py，這裡不另外寫一套；只決定「哪幾樣東西要一起看、看哪幾格」。
一起出現的東西會互相讓位，所以算同一組；不同時間的組互不影響，可以看到哪裡算到哪裡。
"""
import copy
import sys
from pathlib import Path

import numpy as np

import reframe

COVER = str(Path(__file__).resolve().parent.parent / 'cover')
if COVER not in sys.path:
    sys.path.append(COVER)
import cover_gate  # noqa: E402

STEP = reframe.CLEAN_STEP                           # 每幾格看一次人（和出片的乾淨小片同一批格子）
FEW = 20                                            # 先粗看時，一組最多看幾格


def clean_size(width, height, plain=False):
    """量人時畫面多大：排版型的乾淨小片縮到 360 高，原版面不縮。"""
    return (width, height) if plain else (round(reframe.CLEAN_HEIGHT * width / height / 2) * 2, reframe.CLEAN_HEIGHT)


def shrink(picture, plain=False):
    """成片的一格 → 量人用的 bgr 影像。"""
    import cv2
    size = clean_size(picture.shape[1], picture.shape[0], plain)
    if size != picture.shape[1::-1]:
        picture = cv2.resize(picture, size, interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(picture[..., ::-1])


class Part:
    """同一段時間裡互相影響的字幕、標題、小圖。state：''＝還沒看，'few'＝先粗看過，'all'＝和出片看一樣多格。"""

    def __init__(self, items):
        self.items, self.state, self.left = items, '', 0          # left＝粗看時還有幾格沒看
        self.t0, self.t1 = min(i['t0'] for i in items), max(i['t1'] for i in items)

    def frames(self, total, few=False):
        """要看成片的哪幾格：出現期間加前後各一格。few＝平均挑 FEW 格。"""
        beat = STEP / reframe.FPS
        first, last = max(int(self.t0 / beat) - 1, 0), min(int(self.t1 / beat) + 1, (total - 1) // STEP)
        found = [k * STEP for k in range(min(first, last), last + 1)]
        return [found[round(i * (len(found) - 1) / (FEW - 1))] for i in range(FEW)] if few and len(found) > FEW else found

    def span(self):
        return int(round(self.t0 * reframe.FPS)), int(round(self.t1 * reframe.FPS))


class Places:
    """一份編輯裡的每一組。plan['gate']＝{plain: 是不是 16:9 原版面, height: 出片的高, events: 原版面要燒的字幕}。"""

    def __init__(self, plan, clean=None):
        self.plan, ask = plan, plan['gate']
        self.plain = bool(ask.get('plain'))
        if self.plain:
            items = cover_gate.plain_items({'final': {'events': ask.get('events') or [], 'overlays': plan.get('overlays') or [], 'fx': plan.get('fx') or []},
                                            'substyle': plan.get('substyle')})
        else:
            items = cover_gate.studio_items(dict(plan, height=ask['height']), clean=clean)
        groups = []
        for item in sorted(items, key=lambda i: i['t0']):
            if groups and item['t0'] < groups[-1][1]:
                groups[-1][0].append(item)
                groups[-1][1] = max(groups[-1][1], item['t1'])
            else:
                groups.append([[item], item['t1']])
        self.parts = [Part(group) for group, _ in groups if any(i['kind'] != 'cutaway' for i in group)]

    def judge(self, part, rows, size):
        """rows＝[{t, faces, person}]，size＝量人時畫面多大。回傳閘門的報告（和出片同一個函式）。"""
        rows = [dict(r) for r in rows]
        if not self.plain:
            rows = cover_gate.only_inside_window({'size': list(size), 'protect': rows}, self.plan)['protect']
        return cover_gate.run({'protect': rows, 'items': part.items}, fix=True)

    def put(self, now, part, report):
        """把這一組挪好的位置寫進 now（一份新的計畫）。閘門不過＝出片會停下來，位置就照原本的。"""
        now = dict(now, fx=list(now.get('fx') or []), overlays=list(now.get('overlays') or []), caption_y=dict(now.get('caption_y') or {}))
        for item in part.items:                                     # 先放回原位：粗看過的可能挪過一次
            name = item['id'].partition('@')[0]
            for kind, rows in (('text', 'fx'), ('overlay', 'overlays')):
                if name.startswith(kind):
                    n = int(name[len(kind):])
                    now[rows][n] = copy.deepcopy(self.plan[rows][n])
            if name.startswith('caption'):
                now['caption_y'].pop(name[7:], None)
        if report and report['verdict'] == 'PASS' and report['moves']:
            cover_gate.apply_moves(now, report)
        return now


def moved(plan, now):
    """哪些標題、小圖被挪過，給頁面對位置用：{fx: {編輯裡第幾個: {was: 原本的, x, y, size}}, overlays: {…: {was, x, y, scale}}}。"""
    out = {}
    for rows, keys in (('fx', ('x', 'y', 'size')), ('overlays', ('x', 'y', 'scale'))):
        found, order = {}, (plan.get('gate') or {}).get('order', {}).get(rows) or []
        for n, (a, b) in enumerate(zip(plan.get(rows) or [], now.get(rows) or [])):
            if n < len(order) and any(a.get(k) != b.get(k) for k in keys):
                found[order[n]] = {'was': {k: a.get(k) for k in keys}, **{k: b[k] for k in keys if k in b}}
        out[rows] = found
    return out
