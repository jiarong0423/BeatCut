#!/usr/bin/env python3
"""遮擋閘門：畫面上的疊圖、文字、字卡、字幕不得蓋到臉與人物，彼此也不得互疊；不過就自動挪位再檢（有上限）。

全部用向量與遮罩算，不看圖：
  保護對象＝每個取樣時間的臉框（外擴一圈）與人像遮罩（64x36 格的二值陣列）。
  物件＝矩形框 (x0, y0, x1, y1)，座標是畫面比例 0～1，加上出現的時間 [t0, t1)。
不變量（每個物件、它出現期間的每個取樣）：
  face    物件與任何臉框的交集面積 = 0
  person  物件蓋住的人像遮罩比例 <= 上限（依種類）
  pair    兩個同時出現的物件，交集 / 較小者面積 <= 上限
  edge    物件完整落在畫面安全邊內
  滿版切走（cutaway）期間人物本來就不在畫面上，該期間不檢查 face／person。
會動的小窗（關鍵格、進出場、旋轉、跟著東西走）：每 MOVE_STEP 秒切一段，每段的框＝那段每一格外框的聯集，位置和出片用同一個函式算；
  跟著走的位置在乾淨小片上跑同一個追蹤得到。這種小窗不可挪，蓋到人就是不可行。
回圈：檢查 → 把違規且可動的物件挪到離原位最近、整段都不違規的位置（不行就縮小）→ 再檢查；最多 MAX_ROUNDS 輪。
  同一個物件整段只有一個位置，不中途跳位。挪不動的列為「不可行」並回報，不靜默放行。

用法：
  cover_gate.py measure <乾淨影片> --out protect.json            量臉框與人像遮罩（影片要和成片同取景、沒有疊圖）
  cover_gate.py check <scene.json> [--fix] [--out 結果.json]     檢查（加 --fix 走修正回圈）
  cover_gate.py studio <reframe.json> --protect protect.json [--fix] [--out 結果.json]   檢查剪輯台的出片計畫
  cover_gate.py plain <segments.json> (--protect FILE | --clean 乾淨版.mp4) [--fix --apply]   16:9 原版面出片（字幕帶固定，字幕不能換位）
結束碼：0 通過｜2 用法錯｜3 讀不到檔或缺模型｜6 不通過
"""
import argparse
import json
import math
import os
import site
import sys
from pathlib import Path

sys.path.append(site.getusersitepackages())        # -I 之下 numpy／cv2 裝在使用者目錄
import numpy as np

HERE = Path(__file__).resolve().parent
ROWS, COLS = 64, 36                                 # 人像遮罩的格數（列, 欄）
MAX_ROUNDS = 3
LIMITS = {
    'face': 0.0,                                    # 蓋到臉：一點都不行
    'face_margin': 0.15,                            # 臉框向外擴的比例（額頭、下巴、耳朵）
    'person': {'overlay': 0.12, 'text': 0.12, 'card': 0.12, 'caption': 0.35},   # 蓋住人像遮罩的比例上限
    'pair': 0.05,                                   # 兩物件交集占較小者的比例上限
    'edge': 0.02,                                   # 畫面安全邊
    'min_scale': 0.6,                               # 自動修正最多縮到原本的幾成
}
ORDER = {'cutaway': 0, 'caption': 1, 'card': 2, 'text': 3, 'overlay': 4}      # 先定位的優先；後面的讓位
KINDS = tuple(ORDER)
FACE_SCORE = 0.8                                    # 有幾分像臉才算
YUNET = (os.environ.get('BEATCUT_YUNET'), str(HERE.parent / 'models' / 'face_detection_yunet_2023mar.onnx'))
HUMANSEG = (os.environ.get('BEATCUT_HUMANSEG'), str(HERE.parent / 'models' / 'human_segmentation_pphumanseg_2023mar.onnx'))


class Bad(ValueError):
    pass


# ---------- 向量基本運算 ----------
def area(b):
    return max(b[2] - b[0], 0.0) * max(b[3] - b[1], 0.0)


def inter(a, b):
    return max(min(a[2], b[2]) - max(a[0], b[0]), 0.0) * max(min(a[3], b[3]) - max(a[1], b[1]), 0.0)


def grow(b, m):
    w, h = b[2] - b[0], b[3] - b[1]
    return (b[0] - w * m, b[1] - h * m, b[2] + w * m, b[3] + h * m)


def within(b, edge):
    """框 b 落在 edge 裡面的部分；完全在外面回傳 None。"""
    cut = (max(b[0], edge[0]), max(b[1], edge[1]), min(b[2], edge[2]), min(b[3], edge[3]))
    return cut if cut[0] < cut[2] and cut[1] < cut[3] else None


def moved(b, cx, cy, scale):
    w, h = (b[2] - b[0]) * scale, (b[3] - b[1]) * scale
    return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)


def mask_cover(grid, total, b):
    """框 b 蓋住的人像遮罩比例。grid＝二維累加表（列+1, 欄+1），total＝遮罩總格數。"""
    if total <= 0:
        return 0.0
    r0, r1 = min(max(int(math.floor(b[1] * ROWS)), 0), ROWS), min(max(int(math.ceil(b[3] * ROWS)), 0), ROWS)
    c0, c1 = min(max(int(math.floor(b[0] * COLS)), 0), COLS), min(max(int(math.ceil(b[2] * COLS)), 0), COLS)
    if r1 <= r0 or c1 <= c0:
        return 0.0
    return float(grid[r1, c1] - grid[r0, c1] - grid[r1, c0] + grid[r0, c0]) / total


# ---------- 讀入與整理 ----------
def finite(values, what):
    out = tuple(float(v) for v in values)
    if not all(math.isfinite(v) for v in out):
        raise Bad(f'{what} 有非有限數（NaN／無限大）')
    return out


def face_box(raw):
    box = finite(raw, '臉框')
    if len(box) != 4 or box[2] < box[0] or box[3] < box[1]:
        raise Bad(f'臉框要是 4 個數且右下不小於左上：{list(raw)}')
    return box


def mask_bits(mask):
    """人像遮罩只認 '0'／'1'（字串列）或 0／1（整數列）；別的符號當格式錯，不得悄悄算成沒有人。"""
    if not isinstance(mask, list) or len(mask) != ROWS or any(len(line) != COLS for line in mask):
        raise Bad(f'人像遮罩要是 {ROWS} 列、每列 {COLS} 個 0／1')
    table = {'0': 0, '1': 1, 0: 0, 1: 1}
    try:
        return np.array([[table[ch] for ch in line] for line in mask], dtype=np.int32)
    except (KeyError, TypeError):
        raise Bad('人像遮罩只准 0／1')


def load_scene(scene):
    if not isinstance(scene, dict) or not isinstance(scene.get('items'), list) or not isinstance(scene.get('protect'), list):
        raise Bad('scene 要有 items 與 protect 兩個清單')
    samples = []
    for row in scene['protect']:
        mask = row.get('person')
        if mask is None:
            bits = np.zeros((ROWS, COLS), dtype=np.int32)
        else:
            bits = mask_bits(mask)
        grid = np.zeros((ROWS + 1, COLS + 1), dtype=np.int64)
        grid[1:, 1:] = bits.cumsum(0).cumsum(1)
        raw = [face_box(f) for f in row.get('faces') or []]
        faces = [grow(f, LIMITS['face_margin']) for f in raw]
        if row.get('window'):                                          # 直播小窗會把框外裁掉：臉（連同外擴的部分）只算到框邊
            edge = face_box(row['window'])
            raw, faces = ([cut for cut in (within(f, edge) for f in group) if cut] for group in (raw, faces))
        samples.append({'t': finite([row['t']], '取樣時間')[0], 'faces': faces, 'bare': raw, 'grid': grid, 'total': int(bits.sum())})
    samples.sort(key=lambda s: s['t'])
    items, seen = [], set()
    if not samples and any(isinstance(r, dict) and r.get('kind') != 'cutaway' for r in scene['items']):
        raise Bad('protect 沒有任何取樣：量測失敗或空檔不得當成通過')
    for raw in scene['items']:
        box = finite(raw['box'], f"物件框 {raw.get('id')}")
        if raw.get('kind') not in KINDS or len(box) != 4 or box[2] <= box[0] or box[3] <= box[1] or raw['id'] in seen:
            raise Bad(f"物件不合規格（種類 {KINDS}、框要有面積、id 不重複）：{raw.get('id')}")
        if not all(math.isfinite(float(raw[k])) for k in ('t0', 't1')) or not float(raw['t1']) > float(raw['t0']):
            raise Bad(f"物件的時間要 t1 > t0：{raw['id']}")
        seen.add(raw['id'])
        items.append({'id': raw['id'], 'kind': raw['kind'], 't0': float(raw['t0']), 't1': float(raw['t1']), 'box': box,
                      'movable': bool(raw.get('movable', raw['kind'] != 'cutaway')), 'slots': raw.get('slots'),
                      'min_scale': float(raw.get('min_scale', LIMITS['min_scale'])), 'origin': box, 'track': raw.get('track'), 'low': raw.get('low')})
    return samples, items


def visible(samples, item, cutaways):
    """這個物件出現期間、人物也在畫面上的取樣。期間內沒有取樣就拿最近的一個。"""
    inside = [s for s in samples if item['t0'] <= s['t'] < item['t1']]
    if not inside and samples:
        mid = (item['t0'] + item['t1']) / 2
        inside = [min(samples, key=lambda s: abs(s['t'] - mid))]
    return [s for s in inside if not any(c['t0'] <= s['t'] < c['t1'] for c in cutaways if c is not item)]


def overlap_time(a, b):
    return min(a['t1'], b['t1']) - max(a['t0'], b['t0'])


MIDDLE = 0.03                                      # 中心離畫面正中間這麼近＝置中的標題
STAY = 0.1                                         # 置中的標題上下挪超過畫面高的一成，不如改放字幕上面那個位置
NEAR_LOW = 0.12                                    # 下緣離「字幕上面」這麼近，就算放在那個位置


def at_low(item, box):
    """置中的標題是不是放在字幕正上方。"""
    return item['kind'] == 'text' and item.get('low') is not None and abs((box[0] + box[2]) / 2 - 0.5) <= MIDDLE \
        and -0.005 <= item['low'] - box[3] <= NEAR_LOW


# ---------- 不變量 ----------
def breaks(item, box, shown, others):
    """物件放在 box 時違反的不變量清單。shown＝visible() 的結果；others＝要和它比互疊的物件。"""
    out = []
    if item['kind'] == 'cutaway':
        return out
    edge = LIMITS['edge']
    slack = 0.002                                   # 位置換回整數像素會差一兩個像素，不算出界
    if box[0] < edge - slack or box[1] < edge - slack or box[2] > 1 - edge + slack or box[3] > 1 - edge + slack:
        out.append({'rule': 'edge', 'id': item['id'], 'value': [round(v, 3) for v in box], 'limit': edge})
    worst_face, worst_person = None, None
    body = LIMITS['person']['caption' if at_low(item, box) else item['kind']]           # 放在字幕正上方的置中標題，和字幕同一個標準
    for s in shown:
        hit = max((inter(box, f) for f in s['bare' if item['kind'] == 'caption' else 'faces']), default=0.0)   # 字幕本來就貼著下巴放：只算臉框本身，不算外擴
        if hit > LIMITS['face'] + 1e-9 and (worst_face is None or hit > worst_face[1]):
            worst_face = (s['t'], hit)
        cover = mask_cover(s['grid'], s['total'], box)
        if cover > body + 1e-9 and (worst_person is None or cover > worst_person[1]):
            worst_person = (s['t'], cover)
    if worst_face:
        out.append({'rule': 'face', 'id': item['id'], 't': worst_face[0], 'value': round(worst_face[1], 4), 'limit': LIMITS['face']})
    if worst_person:
        out.append({'rule': 'person', 'id': item['id'], 't': worst_person[0], 'value': round(worst_person[1], 3),
                    'limit': body})
    for other in others:
        if other is item or other['kind'] == 'cutaway' or overlap_time(item, other) <= 0:
            continue
        if item.get('track') and other.get('track') and item['track'] != other['track']:      # 使用者自己疊在不同軌：上面蓋住下面是故意的
            continue
        share = inter(box, other['box']) / min(area(box), area(other['box']))
        if share > LIMITS['pair'] + 1e-9:
            out.append({'rule': 'pair', 'id': item['id'], 'other': other['id'], 't': round(max(item['t0'], other['t0']), 2),
                        'value': round(share, 3), 'limit': LIMITS['pair']})
    return out


def coverage(samples, item):
    """物件出現期間離最近一個取樣多遠（秒）；期間內有取樣＝0。取樣間距取最大的那個（至少 0.5 秒）當容許值。"""
    if any(item['t0'] <= s['t'] < item['t1'] for s in samples):
        return 0.0, 0.0
    tol = max([b['t'] - a['t'] for a, b in zip(samples, samples[1:])] + [0.5])
    return min(min(abs(s['t'] - item['t0']), abs(s['t'] - item['t1'])) for s in samples), tol


def check(samples, items):
    cutaways = [i for i in items if i['kind'] == 'cutaway']
    found = []
    for item in items:                              # 量測沒涵蓋到的物件：不能拿很遠的取樣當它的證據
        if item['kind'] != 'cutaway' and samples:
            gap, tol = coverage(samples, item)
            if gap > tol + 1e-9:
                found.append({'rule': 'coverage', 'id': item['id'], 'value': round(gap, 3), 'limit': round(tol, 3)})
    for n, item in enumerate(items):
        got = breaks(item, item['box'], visible(samples, item, cutaways), items)
        found += [b for b in got if b['rule'] != 'pair' or n < next(k for k, o in enumerate(items) if o['id'] == b['other'])]
    return found


# ---------- 修正回圈 ----------
def candidates(item):
    """可以挪去的位置：(中心 x, 中心 y, 縮放)。有 slots（字幕備位）就只准用那幾個高度、不縮小。"""
    b = item['origin']
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    if item.get('slots'):
        return [(cx, float(y), 1.0) for y in item['slots']]
    out, scale = [], 1.0
    while scale >= item['min_scale'] - 1e-9:
        w, h = (b[2] - b[0]) * scale, (b[3] - b[1]) * scale
        lo_x, hi_x = LIMITS['edge'] + w / 2, 1 - LIMITS['edge'] - w / 2
        lo_y, hi_y = LIMITS['edge'] + h / 2, 1 - LIMITS['edge'] - h / 2
        if hi_x >= lo_x and hi_y >= lo_y:
            out.append((min(max(cx, lo_x), hi_x), min(max(cy, lo_y), hi_y), scale))      # 原位（夾進安全邊）
            for gy in np.linspace(lo_y, hi_y, 25):
                for gx in np.linspace(lo_x, hi_x, 13):
                    out.append((float(gx), float(gy), scale))
        scale = round(scale - 0.1, 2)
    return out


def titles(items):
    """置中的標題，同時出現、上下挨著的算一組（兩行標題要一起挪，順序和間距才不會亂）。回傳 [[物件…]]。"""
    rows = [i for i in items if i['kind'] == 'text' and i['movable'] and i.get('low') is not None
            and abs((i['origin'][0] + i['origin'][2]) / 2 - 0.5) <= MIDDLE]
    rows.sort(key=lambda i: (i['origin'][1], str(i['id'])))
    groups = []
    for item in rows:
        for group in groups:
            if all(overlap_time(item, o) > 0 for o in group) and \
                    0 < item['origin'][3] - group[-1]['origin'][3] and \
                    item['origin'][1] - group[-1]['origin'][3] < item['origin'][3] - item['origin'][1]:
                group.append(item)
                break
        else:
            groups.append([item])
    return groups


def lift(samples, group, settled, cutaways):
    """整組標題一起挪：先左右維持置中、只上下挪（原位附近，或字幕正上方；不放到字幕下面），不行再一起縮小；
    置中的都不行才整組往旁邊挪。順序和間距都不變。回傳 {id: (新的框, 縮放)}；找不到位置回 None。"""
    at, bottom = {}, None                                  # 每一行的中心高度；直式排好的兩行換到方形、橫式會疊到，先往下推開
    for i in group:
        push = max((bottom if bottom is not None else i['origin'][1]) - i['origin'][1], 0.0)
        at[i['id']], bottom = (i['origin'][1] + i['origin'][3]) / 2 + push, i['origin'][3] + push
    top = group[0]['origin'][1]
    middle, low = (top + bottom) / 2, min(i['low'] for i in group)
    shown = {i['id']: visible(samples, i, cutaways) for i in group}
    wide = max(i['origin'][2] - i['origin'][0] for i in group)
    for sideways in (False, True):
        best, scale = None, 1.0
        while scale >= max(i['min_scale'] for i in group) - 1e-9:
            half, side = (bottom - top) * scale / 2, 0.5 - LIMITS['edge'] - wide * scale / 2
            for y in sorted({middle, *np.linspace(LIMITS['edge'] + half, 1 - LIMITS['edge'] - half, 49).tolist(), low - half}):
                if y + half > low + 1e-6 and abs(y - middle) > STAY:
                    continue
                for x in np.linspace(-side, side, 13).tolist() if sideways and side > 0 else (0.0,):
                    cost = min(abs(y - middle), STAY + abs(y + half - low)) + 2 * (1 - scale) + abs(x)
                    if best is not None and cost >= best[0]:
                        continue
                    boxes = {i['id']: moved(i['origin'], (i['origin'][0] + i['origin'][2]) / 2 + x,
                                            y + (at[i['id']] - middle) * scale, scale) for i in group}
                    if not any(breaks(i, boxes[i['id']], shown[i['id']], settled) for i in group):
                        best = (cost, {name: (box, scale) for name, box in boxes.items()})
            scale = round(scale - 0.1, 2)
        if best:
            return best[1]
    return None


def fix_once(samples, items):
    """依優先序逐個定位：已定位的不再動，後面的物件避開它們。回傳 (挪動紀錄, 不可行清單)。"""
    cutaways = [i for i in items if i['kind'] == 'cutaway']
    settled, moves, stuck = [], [], []
    group_of, placed = {i['id']: g for g in titles(items) for i in g}, {}
    for item in sorted(items, key=lambda i: (i['movable'], ORDER[i['kind']], i['t0'], str(i['id']))):   # 不能挪的先定位，能挪的（例如字幕換備位）去避開它
        shown = visible(samples, item, cutaways)
        got = breaks(item, item['box'], shown, settled)
        group = group_of.get(item['id'])
        if group and group[0]['id'] not in placed:               # 置中的標題：整組先試只上下挪
            placed[group[0]['id']] = True
            why = {i['id']: sorted({g['rule'] for g in breaks(i, i['box'], visible(samples, i, cutaways), settled + group)}) for i in group}
            spots = lift(samples, group, settled, cutaways) if any(why.values()) and not any(i in settled for i in group) else None
            for i in group if spots else ():
                box, scale = spots[i['id']]
                moves.append({'id': i['id'], 'from': [round(v, 4) for v in i['box']], 'to': [round(v, 4) for v in box],
                              'scale': scale, 'because': why[i['id']] or ['group']})
                i['box'] = box
            got = breaks(item, item['box'], shown, settled)
        if got and item['movable']:
            b = item['origin']
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            best = None
            for x, y, scale in candidates(item):
                cost = math.hypot(x - cx, y - cy) + 2 * (1 - scale)
                if best is not None and cost >= best[0]:
                    continue
                box = moved(b, x, y, scale)
                if not breaks(item, box, shown, settled):
                    best = (cost, box, scale)
            if best:
                moves.append({'id': item['id'], 'from': [round(v, 4) for v in item['box']], 'to': [round(v, 4) for v in best[1]],
                              'scale': best[2], 'because': sorted({g['rule'] for g in got})})
                item['box'] = best[1]
                got = []
        if got:
            stuck.append({'id': item['id'], 'movable': item['movable'], 'breaks': got})
        settled.append(item)
    return moves, stuck


def run(scene, fix=False):
    samples, items = load_scene(scene)
    first = check(samples, items)
    report = {'layer': 'cover_gate', 'limits': LIMITS, 'samples': len(samples), 'items': len(items), 'before': first,
              'rounds': 0, 'moves': [], 'stuck': [], 'after': first}
    if fix and first:
        for round_no in range(1, MAX_ROUNDS + 1):
            moves, stuck = fix_once(samples, items)
            report['rounds'], report['stuck'] = round_no, stuck
            report['moves'] += [dict(m, round=round_no) for m in moves]
            report['after'] = check(samples, items)
            if not report['after'] or not moves:
                break
    report['verdict'] = 'PASS' if not report['after'] else 'FAIL'
    report['boxes'] = {i['id']: [round(v, 4) for v in i['box']] for i in items}
    return report


# ---------- 量測：臉框與人像遮罩 ----------
def near(name):
    """旁邊的程式夾放進搜尋路徑（只放一次；常駐的即時預覽會一直呼叫）。"""
    folder = str(HERE.parent / name)
    if folder not in sys.path:
        sys.path.insert(0, folder)


def watcher():
    """量一格的函式 f(bgr 影像) → {faces: [比例框…], person: 人像遮罩或 None}。出片的閘門和即時預覽共用。"""
    import cv2
    near('studio')
    import machine
    face_model = next((p for p in YUNET if p and Path(p).is_file()), None)
    seg_model = next((p for p in (Path(c).expanduser() for c in HUMANSEG if c) if p.is_file()), None)
    if face_model is None or seg_model is None:
        raise FileNotFoundError('缺模型：' + ('人臉 YuNet ' if face_model is None else '') + ('人形 PPHumanSeg' if seg_model is None else ''))
    net, state = machine.net(seg_model), {}

    def look(frame):
        h, w = frame.shape[:2]
        small = (640, max(int(round(640 * h / w / 2)) * 2, 2)) if w >= h else (max(int(round(640 * w / h / 2)) * 2, 2), 640)
        if state.get('size') != small:
            state['det'], state['size'] = machine.face_finder(face_model, small, FACE_SCORE), small
        tiny = cv2.resize(frame, small, interpolation=cv2.INTER_AREA)
        _, faces = state['det'].detect(tiny)
        boxes = [] if faces is None else [[round(float(f[0]) / small[0], 4), round(float(f[1]) / small[1], 4),
                                           round(float(f[0] + f[2]) / small[0], 4), round(float(f[1] + f[3]) / small[1], 4)] for f in faces]
        net.setInput(cv2.dnn.blobFromImage(cv2.cvtColor(tiny, cv2.COLOR_BGR2RGB), 1 / 127.5, (192, 192), (127.5,) * 3))
        scores = net.forward()[0]
        bits = cv2.resize((scores[1] > scores[0]).astype(np.uint8), (COLS, ROWS), interpolation=cv2.INTER_AREA)
        return {'faces': boxes, 'person': [''.join('1' if v else '0' for v in line) for line in bits] if bits.mean() >= 0.02 else None}
    return look


def measure(video, step=0.5):
    import cv2
    look = watcher()
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise FileNotFoundError(f'開不了影片：{video}')
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    rows, hop, index = [], max(int(round(fps * step)), 1), 0
    while index < count:
        cap.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, frame = cap.read()
        if not ok:
            break
        rows.append({'t': round(index / fps, 3), **look(frame)})
        index += hop
    cap.release()
    return {'video': str(video), 'size': [w, h], 'step': step, 'protect': rows}


def only_inside_window(protect, plan):
    """直播小窗：人只可能在框裡。人形模型有時會把身體「補」到框外的底圖上，框外那幾格不算人，臉框也只算到框邊。
    有鏡頭動作（小窗會放大、搖晃）或不是影片的段落，照原樣檢查。"""
    if plan.get('fill') != 'window':
        return protect
    near('studio')
    import reframe
    w, h = protect['size']
    layout = reframe.Layout(w, h)
    x, y, bw, bh = reframe.Window.place(layout)
    rim = 8 * layout.u
    rows = [(r + 1) / ROWS * h > y - rim and r / ROWS * h < y + bh + rim for r in range(ROWS)]
    cols = [(c + 1) / COLS * w > x - rim and c / COLS * w < x + bw + rim for c in range(COLS)]
    moving = [(e['f0'], e['f1']) for e in plan.get('fx') or [] if not e['name'].startswith(('text_', 'sticker_'))]
    moving += [(a, b) for a, b, kind in (s[:3] for s in plan.get('segments') or []) if kind != 'video']
    for row in protect['protect']:
        f = row['t'] * reframe.FPS
        if any(a <= f + 0.01 < b for a, b in moving):
            continue
        row['window'] = [(x - rim) / w, (y - rim) / h, (x + bw + rim) / w, (y + bh + rim) / h]
        if row.get('person'):
            row['person'] = [''.join(v if rows[r] and cols[c] else '0' for c, v in enumerate(line)) for r, line in enumerate(row['person'])]
    return protect


# ---------- 剪輯台出片計畫 → 物件 ----------
def text_width(text, size):
    return sum(size * (1.0 if ord(ch) > 0x2E7F else 0.56) for ch in text)


def text_block(look, size):
    """花字的寬、高：一行一行疊起來的算整塊（行距和 typeset.rows 一樣；有底框的連框一起算）。"""
    rows = [r for r in str(look('text')).split('\n') if r.strip()] or ['']
    wide = max(text_width(r.strip(), size) for r in rows)
    if len(rows) == 1:
        return wide, size * 1.25
    try:
        boxed = str(look('style')) in ('black_box', 'gold_box', 'white_pill', 'red_tag')
    except KeyError:
        boxed = False
    return wide, size * (1.52 * (len(rows) - 1) + 1.46 if boxed else 1.24 * (len(rows) - 1) + 1.25)


TEXT_SIZE = 120                                                   # 文字特效 size 欄位的登錄預設（plugins/g_text.py）
TEXT_DEFAULTS = {'text': '輸入文字', 'size': TEXT_SIZE, 'x': 0.5, 'y': 0.32}     # 登錄載不進來時退回（plugins/g_text.py 的預設）


def effect_values(effect):
    """文字特效 → 取參數的函式（沒給的欄位用登錄預設，剪輯台只存使用者改過的欄位）；不是文字特效回 None。"""
    entry = None
    try:
        near('studio')
        import fx
        import registry
        entry = registry.ENTRIES.get(effect.get('name'))
    except (ImportError, OSError):
        pass
    if entry is not None:
        if not any(f['key'] == 'text' for f in entry['fields']):
            return None
        if not {'text', 'size', 'x', 'y'} <= {f['key'] for f in entry['fields']}:      # 漫畫大字畫在人後面，沒有自己的框，不會擋臉
            return None
        return lambda key: registry.value(entry, effect, key)
    if not effect.get('text'):
        return None
    return lambda key: effect.get(key, TEXT_DEFAULTS[key])


def strict_plan(build):
    """計畫缺欄位或型別不對（例如素材沒有 mode）→ Bad，不讓 KeyError／TypeError 漏出去。"""
    def wrapped(*args, **kwargs):
        try:
            return build(*args, **kwargs)
        except Bad:
            raise
        except (KeyError, TypeError, ValueError, IndexError) as err:
            raise Bad(f'出片計畫缺欄位或格式不對（{build.__name__}）：{err!r}')
    wrapped.__name__, wrapped.__doc__ = build.__name__, build.__doc__
    return wrapped


MOVE_STEP = 0.1                                                    # 會動的小窗每幾秒切一段來檢查
SEEN_OPACITY = 0.05                                                # 透明度低於這個當作還沒出現
FOLLOW_SLACK = 0.01                                                # 跟著走的小窗：閘門在縮小、隔格的小片上追蹤，和出片逐格追蹤差幾個像素（實測 4 像素內），框四邊各放寬畫面的 1%


def follow_centres(clean, item, first, last, size, fps):
    """跟著走的小窗：在乾淨小片上跑和出片同一個追蹤，回傳 {成片格: 東西的中心（成片像素）}。
    小片第 k 格＝成片第 k×step 格；中間的格沿用前一個量到的位置。clean 也可以是函式 f(first, last)，直接交出 {成片格: 中心（0～1）}（即時預覽）。"""
    import cv2
    import tracking
    if callable(clean):
        return every_frame({n: (x * size[0], y * size[1]) for n, (x, y) in clean(item, first, last).items()}, first, last)
    cap = cv2.VideoCapture(str(clean))
    if not cap.isOpened():
        raise Bad(f'開不了乾淨小片，沒辦法算跟著走的小窗位置：{clean}')
    cw, ch = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    step = max(int(round(fps / (cap.get(cv2.CAP_PROP_FPS) or fps))), 1)
    w, h = size
    f = item['follow']
    side = f['size'] * cw
    out, follower, k = {}, None, -1
    while (k + 1) * step < last:                                   # 從頭一格一格讀（跳著讀不保證停在對的格）
        ok, frame = cap.read()
        if not ok:
            break
        k += 1
        if k * step < first:
            continue
        frame = np.ascontiguousarray(frame[..., ::-1])
        if follower is None:
            cx, cy = f['x'] * cw, f['y'] * ch
            follower = tracking.Follower(frame, (cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2))
        else:
            cx, cy = follower.update(frame)[:2]
        out[k * step] = (cx * w / cw, cy * h / ch)
    cap.release()
    return every_frame(out, first, last)


def every_frame(out, first, last):
    if not out:
        raise Bad('乾淨小片在這個小窗出現的時間沒有畫面，沒辦法算它跟到哪裡')
    known = sorted(out)
    for n in range(first, last):                                   # 沒量到的格：用前一個（開頭用第一個）
        if n not in out:
            before = [q for q in known if q <= n]
            out[n] = out[before[-1] if before else known[0]]
    return out


def moving_items(n, item, over, size, fps, clean=None):
    """會動的小窗（關鍵格、進出場、旋轉、跟著走）：每 MOVE_STEP 秒一段，框＝這一段裡每一格外框的聯集。
    位置用 motion2d.geometry（出片用同一個函式）。會移動的東西沒辦法靠挪一個位置修好，所以不可挪：蓋到人就是不可行。只在原地動的圖片不走這裡（studio_items 用動的範圍當框，可以挪）。
    滑進滑出本來就會經過畫面邊，所以框先夾進安全邊再檢查（不算出界）。"""
    import motion2d
    w, h = size
    first, last = over.first, over.last
    centres = None
    if item.get('follow'):
        if not clean:
            raise Bad('有「跟著東西走」的小窗：要給 --clean（乾淨小片）才算得出它跟到哪裡，不能只給 --protect')
        centres = follow_centres(clean, item, first, last, size, fps)
    edge, chunk = LIMITS['edge'], max(int(round(fps * MOVE_STEP)), 1)
    groups = {}
    for f in range(first, last):
        s = motion2d.state(item, (f - first) / fps, (last - first) / fps)
        if s['opacity'] * float(item.get('opacity', 1.0)) < SEEN_OPACITY:
            continue
        _, _, x, y, pw, ph = motion2d.geometry(item, s, over.size, over.at, (w, h), centres[f] if centres else None)
        pad = FOLLOW_SLACK if centres else 0.0
        box = (max(x / w - pad, edge), max(y / h - pad, edge), min((x + pw) / w + pad, 1 - edge), min((y + ph) / h + pad, 1 - edge))
        if box[2] <= box[0] or box[3] <= box[1]:                   # 整個在畫面外
            continue
        k = (f - first) // chunk
        got = groups.get(k)
        groups[k] = (f, f, box) if got is None else (got[0], f, (min(got[2][0], box[0]), min(got[2][1], box[1]),
                                                                 max(got[2][2], box[2]), max(got[2][3], box[3])))
    return [{'id': f'overlay{n}@{f0 / fps:.2f}', 'kind': 'overlay', 't0': f0 / fps, 't1': (f1 + 1) / fps, 'box': box, 'movable': False}
            for f0, f1, box in (groups[k] for k in sorted(groups))]                  # 時間＝這一段裡真的看得見的那幾格


def nudges(item):
    """會動、但只在原地動的圖片。"""
    import motion2d
    return item['mode'] == 'corner' and item.get('kind') == 'image' and item.get('shape') in (None, 'rect') and motion2d.uses(item) and motion2d.in_place(item)


@strict_plan
def studio_items(plan, size=None, clean=None):
    """把剪輯台的出片計畫（reframe.json）換成物件清單：字幕、文字特效、疊加素材。位置算法沿用剪輯台自己的。
    clean＝乾淨小片的路徑（有「跟著東西走」的小窗時要用它算位置）。"""
    near('studio')
    import reframe
    import sound
    w, h = size or sound.frame_size({'ratio': plan.get('ratio', '9:16'), 'height': int(plan.get('height', 1080))})
    layout, fps, items = reframe.Layout(w, h), reframe.FPS, []
    slots = [layout.caption_y / h, 0.18 if layout.tall else 0.12]      # 字幕只准在原位與上方備位之間換
    chosen = plan.get('caption_y') or {}
    reframe.use_canvas()
    for n, event in enumerate(plan.get('events') or []):
        f0, f1, text = event[0], event[1], str(event[2])
        if not text.strip() or f1 <= f0:
            continue
        try:                                                           # 用剪輯台自己的斷行與字寬：框和畫出來的一樣
            rows, fs = reframe.fit_lines(text, 'noto', layout.caption_size, w * 0.86, 2, int(28 * layout.u))
            tw = max(reframe.text_width(row, 'noto', fs) for row in rows)
            th = fs * 1.24 * len(rows)
        except (OSError, ImportError, ValueError):                     # 字型載不到才退回用字數估
            tw, th = min(text_width(text, layout.caption_size), w - 2 * layout.margin), layout.caption_size * 1.3
        cy = float(chosen[str(n)]) * h if str(n) in chosen else layout.caption_y
        box = ((w - tw) / 2 / w, (cy - th / 2) / h, (w + tw) / 2 / w, (cy + th / 2) / h)
        items.append({'id': f'caption{n}', 'kind': 'caption', 't0': f0 / fps, 't1': f1 / fps, 'box': box, 'slots': slots})
    for n, fx in enumerate(plan.get('fx') or []):
        look = effect_values(fx)
        if look is None:
            continue
        fs = float(look('size')) * layout.u
        tw, th = text_block(look, fs)
        tw = min(tw, w * 0.96)
        cx, cy = float(look('x')) * w, float(look('y')) * h
        items.append({'id': f'text{n}', 'kind': 'text', 't0': fx['f0'] / fps, 't1': fx['f1'] / fps,
                      'box': ((cx - tw / 2) / w, (cy - th / 2) / h, (cx + tw / 2) / w, (cy + th / 2) / h),
                      'low': (layout.caption_y - layout.caption_size * 1.4) / h})             # 上面放不下時，標題放到字幕（兩行）上面
    for n, item in enumerate(plan.get('overlays') or []):
        if item['mode'] == 'cutout':                                   # 素材當背景、人物摳出來疊上面：人物還在，這層本身不遮人
            continue
        over = reframe.Overlay(item, layout)
        over.place()
        (ow, oh), (ox, oy) = over.size, over.at
        if nudges(item):                                               # 原地動的貼紙：框＝動的範圍，和不會動的一樣可以挪
            left, top, wide, high = reframe.motion2d.room(item, (ow, oh))
            ox, oy, ow, oh = ox + left * ow, oy + top * oh, wide * ow, high * oh
        elif item['mode'] == 'corner' and reframe.motion2d.uses(item):  # 會移動的小窗：逐段算位置
            items += [dict(part, track=item.get('track', 1)) for part in moving_items(n, item, over, (w, h), fps, clean)]
            continue
        if item['mode'] in ('broll', 'full'):
            kind, box = 'cutaway', (0.0, 0.0, 1.0, 1.0)
        elif item['mode'] == 'split':
            kind, box = 'card', (ox / w, oy / h, (ox + ow) / w, (oy + oh) / h)
        else:
            kind, box = 'overlay', (ox / w, oy / h, (ox + ow) / w, (oy + oh) / h)
        items.append({'id': f'overlay{n}', 'kind': kind, 't0': item['at'], 't1': item['at'] + item['dur'], 'box': box,
                      'movable': item['mode'] == 'corner', 'track': item.get('track', 1)})
    return items


PLAIN_CORNER_W = 520                                              # 原版面角落素材的預設寬（segments.overlay_chain）
PLAIN_STEP = 0.2                                                  # 原版面乾淨版的量測間隔（秒）：任何 ≥0.2 秒的遮擋一定被量到


def asset_aspect(path, kind):
    """素材的 高／寬。讀不到就當 9/16（出片時真的讀不到，算圖那一步會自己報錯）。"""
    import cv2
    near('studio')
    import machine
    try:
        if kind == 'image':
            img = machine.picture(path)
            if img is not None:
                return img.shape[0] / img.shape[1]
        else:
            cap = cv2.VideoCapture(str(path))
            w, h = cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
            cap.release()
            if w > 0 and h > 0:
                return h / w
    except cv2.error:
        pass
    return 9 / 16


@strict_plan
def plain_items(plan):
    """16:9 原版面出片（segments.py 的計畫，plan['final']）換成物件清單：字幕、畫面上的文字、疊加素材。
    位置算法沿用原版面自己的：字幕帶是 burn.strip 畫出來的實際像素範圍，角落素材是 overlay_chain 的寬與位置。
    字幕在這條路徑不能換位（burn 的字幕帶固定）：蓋到人就是不可行，不出片。"""
    near('studio')
    import burn
    final = plan['final']
    w, h, fps = burn.W, burn.H, 24.0
    try:
        import assemble
        fps = float(assemble.FPS)
    except ImportError:
        pass
    burn.LOOK = plan.get('substyle') or None
    items = []
    for n, event in enumerate(final.get('events') or []):
        f0, f1, text, words = event[0], event[1], str(event[2]), (event[3] if len(event) > 3 else [])
        if not text.strip() or f1 <= f0:
            continue
        band = np.frombuffer(burn.strip(text, words), dtype=np.uint8).reshape(burn.BAND, w, 4)
        ys, xs = np.nonzero(band[..., 3] > 8)
        if not len(xs):
            continue
        box = (int(xs.min()) / w, (burn.BAND_TOP + int(ys.min())) / h, (int(xs.max()) + 1) / w, (burn.BAND_TOP + int(ys.max()) + 1) / h)
        items.append({'id': f'caption{n}', 'kind': 'caption', 't0': f0 / fps, 't1': f1 / fps, 'box': box,
                      'slots': [(box[1] + box[3]) / 2]})                  # 只有原位一個備位＝不能換位
    for n, effect in enumerate(final.get('fx') or []):
        look = effect_values(effect)
        if look is None:
            continue
        u = h / 1080
        fs = float(look('size')) * u
        tw, th = text_block(look, fs)
        tw = min(tw, w * 0.96)
        cx, cy = float(look('x')) * w, float(look('y')) * h
        items.append({'id': f'text{n}', 'kind': 'text', 't0': effect['f0'] / fps, 't1': effect['f1'] / fps,
                      'box': ((cx - tw / 2) / w, (cy - th / 2) / h, (cx + tw / 2) / w, (cy + th / 2) / h), 'low': burn.BAND_TOP / h - 0.01})
    for n, item in enumerate(final.get('overlays') or []):
        if item['mode'] in ('broll', 'full'):
            kind, box = 'cutaway', (0.0, 0.0, 1.0, 1.0)
        elif item['mode'] == 'corner':
            ow = round(float(item['scale']) * w / 2) * 2 if item.get('scale') else PLAIN_CORNER_W
            oh = ow * asset_aspect(item.get('path', ''), item.get('kind', 'image'))
            ox, oy = (float(item['x']) * w, float(item['y']) * h) if 'x' in item else (w - ow - 48, 64)
            kind, box = 'overlay', (ox / w, oy / h, (ox + ow) / w, (oy + oh) / h)
        else:
            raise Bad(f"原版面不該有「{item['mode']}」模式的素材（那是排版型路徑）")
        items.append({'id': f'overlay{n}', 'kind': kind, 't0': item['at'], 't1': item['at'] + item['dur'], 'box': box,
                      'movable': item['mode'] == 'corner', 'track': item.get('track', 1)})
    return items


def apply_moves(plan, report):
    """把回圈挪過的位置寫回剪輯台計畫：字幕記中心高度、角落素材記左上角與寬度、文字特效記中心與字級。
    回傳寫了幾個；沒寫回去的 id 放進 report['unapplied']（挪了卻沒寫回＝出片時還在原位，不能當通過）。"""
    last = {}
    for move in report['moves']:                                   # 同一物件多輪挪動只認最後一次（縮放是相對原位）
        last[move['id']] = move
    done, unapplied = 0, []
    for name, move in last.items():
        x0, y0, x1, y1 = report['boxes'][name]
        if name.startswith('caption'):
            plan.setdefault('caption_y', {})[name[7:]] = round((y0 + y1) / 2, 4)
        elif name.startswith('overlay'):
            item = plan['overlays'][int(name[7:])]
            left = top = 0.0
            wide = high = 1.0
            near('studio')
            if nudges(item):                                       # 挪的是「動的範圍」，換回靜止時的左上角和寬
                import motion2d
                left, top, wide, high = motion2d.room(item, (1000, 1000 * asset_aspect(item['path'], 'image')))
            sw, sh = (x1 - x0) / wide, (y1 - y0) / high
            item.update(x=round(x0 - left * sw, 4), y=round(y0 - top * sh, 4), scale=round(sw, 4))
        elif name.startswith('text') and name[4:].isdigit() and int(name[4:]) < len(plan.get('fx') or []):
            effect = plan['fx'][int(name[4:])]
            size = float(effect.get('size', TEXT_SIZE)) * float(move.get('scale', 1.0))
            effect.update(x=round((x0 + x1) / 2, 4), y=round((y0 + y1) / 2, 4), size=max(int(round(size)), 1))
        else:
            unapplied.append(name)
            continue
        done += 1
    report['unapplied'] = unapplied
    return done


def summary(report):
    count = lambda rows: {r: sum(1 for b in rows if b['rule'] == r) for r in ('face', 'person', 'pair', 'edge', 'coverage') if any(b['rule'] == r for b in rows)}
    return (f"{'COVER_GATE_PASS' if report['verdict'] == 'PASS' else 'ERROR COVER_GATE_FAIL'} 物件 {report['items']} 取樣 {report['samples']} "
            f"修正前違規 {count(report['before']) or 0} 挪動 {len(report['moves'])} 輪數 {report['rounds']} "
            f"修正後違規 {count(report['after']) or 0} 不可行 {[s['id'] for s in report['stuck']]}")


WHY = {'face': '蓋到臉', 'person': '蓋到人物', 'pair': '和別的東西疊在一起'}


def explain_moving(report):
    """疊加素材不過時的白話說明（剪輯台出片失敗時頁面只看得到最後幾行）：第幾個、幾秒到幾秒、蓋到什麼。"""
    found, crowded = {}, set()
    for row in report['after']:
        name, _, at = str(row.get('id', '')).partition('@')
        if not name.startswith('overlay') or row['rule'] not in WHY:
            continue
        if not at:                                                 # 挪過了還是沒有空位
            crowded.add(int(name[7:]))
            continue
        got = found.setdefault((int(name[7:]), row['rule']), [float(at), float(at), 0.0])
        got[0], got[1], got[2] = min(got[0], float(at)), max(got[1], float(at)), max(got[2], float(row.get('value', 0)))
    lines = []
    for (index, rule), (t0, t1, worst) in sorted(found.items()):
        share = f"（最多蓋住 {worst:.0%}，上限 {LIMITS['person']['overlay']:.0%}）" if rule == 'person' else ''
        lines.append(f'第 {index + 1} 個疊加素材在 {t0:.1f}～{t1 + MOVE_STEP:.1f} 秒{WHY[rule]}{share}；它會動，沒辦法自動挪開：請改它的路徑、縮小或換時間')
    return lines + [f'第 {n + 1} 個疊加素材找不到不擋人的空位：請縮小、換時間，或拿掉它' for n in sorted(crowded)]


def main(argv=None):
    parser = argparse.ArgumentParser(description='遮擋閘門：疊圖不蓋臉與人物、素材不互疊')
    sub = parser.add_subparsers(dest='cmd', required=True)
    m = sub.add_parser('measure'); m.add_argument('video'); m.add_argument('--out', required=True); m.add_argument('--step', type=float, default=0.5)
    c = sub.add_parser('check'); c.add_argument('scene'); c.add_argument('--fix', action='store_true'); c.add_argument('--out')
    s = sub.add_parser('studio'); s.add_argument('plan'); s.add_argument('--protect'); s.add_argument('--clean')
    s.add_argument('--fix', action='store_true'); s.add_argument('--out'); s.add_argument('--apply', action='store_true')
    pl = sub.add_parser('plain'); pl.add_argument('plan'); pl.add_argument('--protect'); pl.add_argument('--clean')
    pl.add_argument('--fix', action='store_true'); pl.add_argument('--out'); pl.add_argument('--apply', action='store_true')
    pl.add_argument('--step', type=float, default=PLAIN_STEP)
    k = sub.add_parser('skipped'); k.add_argument('--out', required=True); k.add_argument('--reason', default='BEATCUT_COVER_GATE=off')   # 閘門沒跑時留痕（被關掉、或這條出片路徑沒接）
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 2 if stop.code else 0
    if args.cmd == 'skipped':
        try:
            Path(args.out).write_text(json.dumps({'layer': 'cover_gate', 'verdict': 'SKIPPED', 'reason': args.reason}, ensure_ascii=False, indent=1), encoding='utf-8')
        except OSError as err:
            print(f'ERROR COVER_GATE_UNREADABLE {err}')
            return 3
        print(f'WARN COVER_GATE_SKIPPED 遮擋閘門沒有檢查（{args.reason}）：字幕、文字、素材沒有檢查會不會蓋到人')
        return 0
    try:
        if args.cmd == 'measure':
            got = measure(args.video, args.step)
            Path(args.out).write_text(json.dumps(got, ensure_ascii=False), encoding='utf-8')
            faces = sum(1 for r in got['protect'] if r['faces']); people = sum(1 for r in got['protect'] if r['person'])
            print(f"COVER_MEASURE_OK 取樣 {len(got['protect'])} 有臉 {faces} 有人物 {people} → {args.out}")
            return 0
        if args.cmd == 'check':
            scene = json.loads(Path(args.scene).read_text(encoding='utf-8'))
        else:
            if bool(args.protect) == bool(args.clean):
                raise Bad('--protect（量好的檔）和 --clean（乾淨小片，量完就刪）要給其中一個')
            plan = json.loads(Path(args.plan).read_text(encoding='utf-8'))
            try:
                if args.clean:                                         # 剪輯台出片：乾淨小片（排版型路徑每格都量；原版面路徑每 0.2 秒量一格）
                    protect = measure(args.clean, step=args.step if args.cmd == 'plain' else 0.0)
                else:
                    protect = json.loads(Path(args.protect).read_text(encoding='utf-8'))
                if args.cmd == 'studio' and protect.get('size'):
                    protect = only_inside_window(protect, plan)
                items = plain_items(plan) if args.cmd == 'plain' else studio_items(plan, clean=args.clean)   # 跟著走的小窗要在小片上追蹤
            finally:
                if args.clean:                                         # 量完就刪（出錯也刪）
                    Path(args.clean).unlink(missing_ok=True)
            scene = {'protect': protect['protect'], 'items': items}
        report = run(scene, fix=args.fix)
        if args.cmd in ('studio', 'plain') and args.apply and report['verdict'] == 'PASS' and report['moves']:
            report['applied'] = apply_moves(plan['final'] if args.cmd == 'plain' else plan, report)
            if report['unapplied']:
                report['verdict'] = 'FAIL'
                report['after'] = report['after'] + [{'rule': 'unapplied', 'id': i} for i in report['unapplied']]
            else:
                Path(args.plan).write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding='utf-8')
    except (OSError, json.JSONDecodeError) as err:
        print(f'ERROR COVER_GATE_UNREADABLE {err}')
        return 3
    except (Bad, KeyError, TypeError, ValueError) as err:
        print(f'ERROR COVER_GATE_BAD_INPUT {err!r}')
        return 2
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    for row in report['after'][:12]:
        print('  不過', json.dumps(row, ensure_ascii=False))
    for row in report['moves'][:12]:
        print('  挪動', json.dumps(row, ensure_ascii=False))
    print(summary(report))
    for line in explain_moving(report)[:3]:
        print(line)
    return 0 if report['verdict'] == 'PASS' else 6


if __name__ == '__main__':
    sys.exit(main())
