#!/usr/bin/env python3
"""疊太滿提醒：同一時間畫面上疊了幾樣東西（純函式，不讀檔、不出片）。

物件＝時間區間 [at, at+dur)（成片秒數）。三種：疊加素材（小窗、B-roll、去背）、特效（濾鏡、鏡頭動作）、文字貼紙。
字幕是底，不算；轉場掛在切點上，不算；蓋住片長 look_share 以上的特效是整支的色調、同樣長的疊加素材是整支的背景，也不算。
每 step 秒一格，逐格數各有幾個：
  busy     三種加起來 > at_once，連續 >= hold 秒                        → 「同時疊了 N 樣」
  stacked  疊加素材 > overlays_at_once，連續 >= hold 秒                 → 「同時有 N 個疊加素材」
  still    兩次「畫面換了」（切點、滿版素材進出、鏡頭動作開始）相隔 > still 秒 → 「這一段太久沒換畫面」
  plain    什麼都沒疊的格數佔比 < plain_share（片長 >= short 秒才看）    → 「幾乎沒有乾淨畫面」
只提醒，不改任何東西，也不擋出片。上限放在 density.json。
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
COVERS = ('broll', 'full', 'cutout', 'split')          # 會換掉整個畫面的疊加方式
DEFAULT = {'step': 0.1, 'at_once': 2, 'overlays_at_once': 1, 'hold': 0.5, 'plain_share': 0.2, 'still': 10.0, 'short': 10.0, 'look_share': 0.5}


def limits():
    try:
        saved = json.loads((HERE / 'density.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        saved = {}
    return {k: float(saved[k]) if isinstance(saved.get(k), (int, float)) and not isinstance(saved.get(k), bool) and saved[k] > 0 else v
            for k, v in DEFAULT.items()}


def spans(rows, total):
    """[(at, dur), ...] → 夾進 [0, total) 的 [(t0, t1)]；片尾之後的不算。"""
    out = []
    for at, dur in rows:
        t0, t1 = max(float(at), 0.0), min(float(at) + float(dur), total)
        if math.isfinite(t0) and math.isfinite(t1) and t1 > t0:
            out.append((t0, t1))
    return out


def counts(rows, total, step):
    """每一格（第 k 格＝[k·step, (k+1)·step)）有幾個區間蓋到那一格的中點。"""
    n = max(int(math.ceil(round(total / step, 6))), 0)
    out = [0] * n
    for t0, t1 in spans(rows, total):
        first = max(int(math.ceil(round(t0 / step - 0.5, 6))), 0)
        last = min(int(math.ceil(round(t1 / step - 0.5, 6))), n)
        for k in range(first, last):
            out[k] += 1
    return out


def runs(flags, values, step, hold):
    """連續為真且夠長的區段 → [[t0, t1, 這段裡最大的值]]。"""
    out, start = [], None
    for k in range(len(flags) + 1):
        on = k < len(flags) and flags[k]
        if on and start is None:
            start = k
        elif not on and start is not None:
            if (k - start) * step >= hold - 1e-9:
                out.append([round(start * step, 2), round(k * step, 2), max(values[start:k])])
            start = None
    return out


def measure(total, overlays=(), effects=(), texts=(), cuts=(), moves=(), limit=None):
    """total＝片長（秒）；overlays＝[(at, dur, mode)]；effects／texts＝[(at, dur)]；cuts＝每段開頭的秒數；moves＝鏡頭動作開始的秒數。
    回傳 {'total', 'plain_share', 'busy', 'stacked', 'still', 'notes', 'ok'}；notes＝白話提醒，依時間排。"""
    limit = {**DEFAULT, **(limit or {})}
    step, total = limit['step'], max(float(total), 0.0)
    overlays = [(a, d, *mode) for a, d, *mode in overlays
                if not spans([(a, d)], total) or (lambda t: t[1] - t[0])(spans([(a, d)], total)[0]) < limit['look_share'] * total]   # 整支的背景不算一樣東西
    over = counts([(a, d) for a, d, *_ in overlays], total, step)
    effects = [(t0, t1 - t0) for t0, t1 in spans(effects, total) if t1 - t0 < limit['look_share'] * total]      # 整支的色調不算一樣東西
    fx = counts(effects, total, step)
    text = counts(texts, total, step)
    every = [over[k] + fx[k] + text[k] for k in range(len(over))]
    busy = runs([v > limit['at_once'] for v in every], every, step, limit['hold'])
    stacked = runs([v > limit['overlays_at_once'] for v in over], over, step, limit['hold'])
    plain = sum(1 for v in every if v == 0) / len(every) if every else 1.0
    covers = spans([(a, d) for a, d, *mode in overlays if mode and mode[0] in COVERS], total)
    changes = sorted({0.0, total, *(t for t in cuts if 0 < t < total), *(t for t in moves if 0 < t < total),
                      *(t for span in covers for t in span)})
    still = [[round(a, 2), round(b, 2)] for a, b in zip(changes, changes[1:]) if b - a > limit['still'] + 1e-9]
    notes = [{'kind': 'busy', 't0': a, 't1': b, 'text': f'{a:.1f}～{b:.1f} 秒同時疊了 {n} 樣東西（最多 {int(limit["at_once"])} 樣）'} for a, b, n in busy]
    notes += [{'kind': 'stacked', 't0': a, 't1': b, 'text': f'{a:.1f}～{b:.1f} 秒同時有 {n} 個疊加素材（最多 {int(limit["overlays_at_once"])} 個）'}
              for a, b, n in stacked if not any(x <= a + 1e-9 and b <= y + 1e-9 for x, y, _ in busy)]     # 已經在「同時疊了 N 樣」裡講過的不重複講
    notes += [{'kind': 'still', 't0': a, 't1': b, 'text': f'{a:.1f}～{b:.1f} 秒有 {b - a:.0f} 秒沒換畫面（超過 {limit["still"]:.0f} 秒）'} for a, b in still]
    notes.sort(key=lambda n: (n['t0'], n['kind']))
    if total >= limit['short'] and plain < limit['plain_share'] - 1e-9:
        notes.append({'kind': 'plain', 't0': 0.0, 't1': round(total, 2),
                      'text': f'整支只有 {plain:.0%} 的時間是乾淨畫面（至少 {limit["plain_share"]:.0%}）'})
    return {'total': round(total, 2), 'plain_share': round(plain, 3), 'busy': busy, 'stacked': stacked, 'still': still,
            'notes': notes, 'ok': not notes}
