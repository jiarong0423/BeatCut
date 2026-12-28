"""特效、轉場、濾鏡、文字、貼紙、模板的登記表。引擎（fx.py）、頁面、MCP 只讀這裡；加新的＝在 plugins/ 放一支檔案。

項目種類與算法介面（畫面一律 RGB uint8，不准改到傳進來的陣列）：
  overlay    fn(frame, c) -> frame                    cover：background 避開整個人／whole 整個畫面／person 只動背景、沒人就不套
                                                    face／matte 自己決定改哪裡：拿 c.faces（box、5 個點）、c.mask、c.strength（幅度，不做混合）
  motion     fn(frame, c, strength) -> frame          safe(faces, strength, size) -> bool：臉會不會出畫面
  transition fn(a, b, t, c) -> frame                  t=0 等於 a、t=1 等於 b
  element    fn(c) -> (rgba, x0, y0)                  文字、貼紙：畫在自己的透明圖層上，引擎保證不蓋臉
fields 是這個項目可調的參數（頁面照它生欄位、伺服器照它檢查）。
"""
import importlib.util
import logging
import math
import sys
from pathlib import Path

import numpy as np

W, H, FPS = 1920, 1080, 30
KINDS = ('overlay', 'motion', 'transition', 'element')
ENTRIES = {}          # key -> 項目（照登記順序）
TEMPLATES = {}        # key -> 模板
PEEK = False          # 看遮罩：只有即時預覽會打開，出片永遠是關的
FAILED = {}           # 外掛檔名 -> 載入錯誤（不吞掉：catalog 端會印出來）
PLUGINS = Path(__file__).resolve().parent / 'plugins'
log = logging.getLogger('studio.registry')


def unit(img):
    """長邊 1920 的畫面是 1.0，橫拍直拍都一樣：線條粗細照它放大。"""
    return max(img.shape[:2]) / 1920


class Ctx:
    """套用某一格時的資訊。t＝整個區間的進度 0..1、i＝本項目第幾格、sec＝經過秒數、n＝總格數。"""

    def __init__(self, item, i=0, n=1, t=None):
        self.item, self.i, self.n = item, i, max(n, 1)
        self.sec = i / FPS
        self.t = (i / max(n - 1, 1) if t is None else t)
        self.w, self.h = W, H            # 目前畫面大小（縮圖是小的，文字與貼紙照它縮放）
        self.faces, self.mask, self.strength = [], None, 1.0      # 只有 cover＝face／matte 的特效會拿到

    def get(self, key, default=None):
        return self.item.get(key, default)

    def rng(self, salt=0):
        return np.random.default_rng(1009 + salt)


def add(kind, key, name, tab, group, fn, use='', dur=None, cover=None, hold=False, fields=(), safe=None, thumb_fields=None,
        tags=(), presets=()):
    if kind not in KINDS:
        raise ValueError(f'{key}：沒有這種項目 {kind}')
    if key in ENTRIES:
        raise ValueError(f'特效代號重複：{key}')
    ENTRIES[key] = {'key': key, 'kind': kind, 'name': name, 'tab': tab, 'group': group, 'fn': fn, 'use': use,
                    'dur': dur if dur is not None else 0.5 if kind == 'transition' else 3.0 if hold else 1.5,
                    'cover': cover or ('background' if kind == 'overlay' else 'whole'), 'hold': hold,
                    'fields': [dict(f) for f in fields], 'safe': safe, 'thumb_fields': thumb_fields or {}, 'tags': list(tags), 'also': [], 'presets': [list(p) for p in presets]}


def shelve(key, tab, group):
    """同一個項目再擺到另一個分頁的某一類（例如「下雪」也放進濾鏡的天氣類），不重複登記。"""
    ENTRIES[key]['also'].append([tab, group])


def template(key, name, group, use, items, music=None, volume=-18, cuts=None):
    """items：[{'name': 特效代號, 'from': 起點相對秒, 'dur': 秒, ...該項目的參數}]；'join': True＝掛在這一段開頭的轉場。
    聲音項目是 {'sound': 'kit:代號' 或 'sfx:名稱', 'from': 秒, 'db': 音量}，撞點落在 from 那一刻。
    cuts：把畫面軌切開的秒數（相對片頭）；套用時先切再放項目，'join' 轉場就掛在這些切點上。"""
    if key in TEMPLATES:
        raise ValueError(f'模板代號重複：{key}')
    TEMPLATES[key] = {'key': key, 'name': name, 'group': group, 'use': use, 'items': items}
    if cuts:
        TEMPLATES[key]['cuts'] = [round(float(t), 2) for t in cuts]
    if music:                                   # 配樂：曲庫裡的相對路徑，套用時複製進專案素材再上音軌
        TEMPLATES[key].update(music=music, volume=volume)


def annotate(key, tags, when, route=None):
    """替模板補標籤、適用說明、路由條件。route：kinds（適用類型表）、speech／person（True＝需要、False＝不能有、None＝不限）、
    orient（'v'／'h'）、dur（(最短, 最長) 秒）。判斷邏輯在 routing.py，這裡只存資料。"""
    TEMPLATES[key].update(tags=list(tags), when=when)
    if route:
        TEMPLATES[key]['route'] = route


def describe(t):
    """模板的細節（從 items 算，不手寫）：切幾刀、切點間隔、轉場／特效／文字／音效各幾個、各用了哪些。"""
    names = [i for i in t['items'] if 'name' in i]
    trans = [i['name'] for i in names if i.get('join')]
    texts = [i['name'] for i in names if i['name'].startswith('text_')]
    fx = [i['name'] for i in names if not i.get('join') and not i['name'].startswith('text_')]
    cuts = t.get('cuts') or []
    gaps = sorted(round(b - a, 2) for a, b in zip(cuts, cuts[1:]))
    tally = lambda xs: {k: xs.count(k) for k in sorted(set(xs))}
    return {'cuts': len(cuts), 'gap': gaps[len(gaps) // 2] if gaps else None, 'transitions': tally(trans), 'effects': tally(fx),
            'texts': len(texts), 'sounds': sum(1 for i in t['items'] if 'sound' in i), 'music': t.get('music'),
            'span': round(max([i.get('from', 0) + i.get('dur', 0) for i in t['items']] + [0]), 1)}


def field(key, label, kind, default, low=None, high=None, step=None, options=None, log=False):
    """kind：text／select／range（滑桿）／number（滑桿＋可以直接打數字，也可以隨時間變）。log＝照倍數變（ISO、快門這種 100→200→400）。"""
    out = {'key': key, 'label': label, 'type': kind, 'default': default}
    if log:
        out['log'] = True
    if low is not None:
        out.update(min=low, max=high, step=step or 0.01)
    if options is not None:
        out['options'] = [list(o) for o in options]
    return out


def clean_fields(entry, item):
    """使用者給的參數照欄位表檢查；沒給的不存（用預設）。回傳乾淨的 dict。"""
    out = {}
    for spec in entry['fields']:
        key = spec['key']
        if key not in item:
            continue
        value = item[key]
        if spec['type'] == 'text':
            if not isinstance(value, str) or len(value) > 60:
                raise ValueError(f"{spec['label']} 要是 60 字以內的文字")
        elif spec['type'] in ('range', 'number'):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not spec['min'] <= value <= spec['max']:
                raise ValueError(f"{spec['label']} 要在 {spec['min']}–{spec['max']} 之間：{value!r}")
            value = round(float(value), 3 if spec['type'] == 'range' else 6)
        elif value not in [o[0] for o in spec['options']]:
            raise ValueError(f"{spec['label']} 沒有這個選項：{value!r}")
        out[key] = value
    return out


MAX_KEYS = 24


def clean_keys(entry, item):
    """隨時間變的數值 keys＝[{t: 這段特效的進度 0..1, 欄位: 值, …}]，照時間排好；沒有就回空的。只有 number 欄位可以變。"""
    keys = item.get('keys')
    if not keys:
        return {}
    specs = [f for f in entry['fields'] if f['type'] == 'number']
    if not specs or entry['kind'] != 'overlay':
        raise ValueError(f"{entry['name']} 的數值不能隨時間變")
    if not isinstance(keys, list) or len(keys) > MAX_KEYS:
        raise ValueError(f'數值變化最多記 {MAX_KEYS} 個時間點')
    out = []
    for key in keys:
        t = key.get('t') if isinstance(key, dict) else None
        if isinstance(t, bool) or not isinstance(t, (int, float)) or not 0 <= t <= 1:
            raise ValueError('數值變化的時間 t 要在 0–1（這段特效的進度）')
        if set(key) - {'t'} - {f['key'] for f in specs}:
            raise ValueError(f"可以隨時間變的只有：{'、'.join(f['key'] for f in specs)}")
        values = clean_fields({'fields': specs}, key)
        if values:
            out.append({'t': round(float(t), 4), **values})
    out.sort(key=lambda k: k['t'])
    if any(a['t'] == b['t'] for a, b in zip(out, out[1:])):
        raise ValueError('同一個時間點不能記兩次')
    return {'keys': out} if out else {}


def glide(points, t):
    """points＝[(時間, 值)]，照時間排好。平滑經過每一點，起步和停下都是慢的，中間不會衝過頭（單調三次曲線）。"""
    if t <= points[0][0]:
        return points[0][1]
    if t >= points[-1][0]:
        return points[-1][1]
    i = next(n for n in range(1, len(points)) if t < points[n][0])
    slope = lambda n: (points[n][1] - points[n - 1][1]) / (points[n][0] - points[n - 1][0])

    def tangent(n):
        if n in (0, len(points) - 1):
            return 0.0
        a, b = slope(n), slope(n + 1)
        return 0.0 if a * b <= 0 else 2 * a * b / (a + b)
    (t0, a), (t1, b) = points[i - 1], points[i]
    d, u = t1 - t0, (t - t0) / (t1 - t0)
    return (a * (1 + 2 * u) + tangent(i - 1) * d * u) * (1 - u) ** 2 + (b * (3 - 2 * u) - tangent(i) * d * (1 - u)) * u * u


def at_time(entry, item, t):
    """這個項目在進度 t 的樣子：有記時間點的欄位換成當下的值。"""
    keys = item.get('keys')
    if not keys:
        return item
    out = {k: v for k, v in item.items() if k != 'keys'}
    for spec in entry['fields']:
        points = [(k['t'], k[spec['key']]) for k in keys if spec['key'] in k]
        if points:
            log_scale = spec.get('log')
            got = glide([(a, math.log(v)) for a, v in points] if log_scale else points, t)
            out[spec['key']] = min(max(math.exp(got) if log_scale else got, spec['min']), spec['max'])
    return out


def value(entry, item, key):
    """項目某個參數目前的值（沒設就用預設）。"""
    if key in item:
        return item[key]
    return next(f['default'] for f in entry['fields'] if f['key'] == key)


def catalog():
    """給頁面與 MCP 的清單（不含函式）。"""
    keys = ('key', 'name', 'kind', 'tab', 'group', 'use', 'dur', 'cover', 'fields', 'tags', 'also', 'presets')
    return [{**{k: e[k] for k in keys}, 'sound': e.get('sound', '')} for e in ENTRIES.values()]


def load():
    """載入 plugins/ 下所有外掛（只載一次）。壞掉的外掛記進 FAILED，不影響其他。"""
    if ENTRIES or FAILED:
        return
    sys.path.append(str(PLUGINS))                 # 外掛之間共用的小工具（_ 開頭）
    for path in sorted(PLUGINS.glob('*.py')):
        if path.name.startswith('_'):
            continue
        before = set(ENTRIES)
        try:
            spec = importlib.util.spec_from_file_location(f'studio_plugin_{path.stem}', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except Exception as error:  # 外掛是任意程式：任何錯都只停用那一支，但一定留下紀錄
            for key in set(ENTRIES) - before:
                del ENTRIES[key]
            FAILED[path.name] = f'{type(error).__name__}: {error}'
            log.error('ERROR 外掛 %s 載入失敗：%s', path.name, FAILED[path.name])
