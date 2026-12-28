"""拆解模板工具箱：把一支「自己的影片」拆成可勾選的零件，勾哪些就把哪些套到目前的剪輯上。

兩層：
  時間層（切點、轉場種類與長度、同場景跳切、音訊的拍點／停頓）→ parts()，每個零件都能勾選、直接變成模板項目。
  畫面層（整個畫面解耦）→ layers()：人物遮罩（面積、位置）、人臉框、黑邊、分版線、文字帶位置、背景配色。
    畫面層目前只「量並記下來」（存進模板的 layers 欄位當說明），還沒有一鍵套用的對應項目，介面上會直接這樣標。

只吃專案裡自己的影片（asset）；參考別人的影片請照規定只留數字，不丟進來。純函式＋cv2，不寫專案檔。
"""
import subprocess

import numpy as np

MAX_SECONDS = 90          # 超過就只量前 90 秒
COARSE = 0.2
SR = 8000


def _median(xs):
    return float(np.median(xs)) if len(xs) else 0.0


def audio_stats(path, cuts, limit):
    """50 毫秒一格的音量：停頓、聲音起頭、拍點週期；沒有音軌就回 None。"""
    out = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-t', str(limit), '-vn', '-ac', '1', '-ar', str(SR), '-f', 's16le', '-'],
                         capture_output=True, timeout=120)
    raw = np.frombuffer(out.stdout, np.int16).astype(np.float32) / 32768
    n = int(SR * 0.05)
    if len(raw) < n * 20:
        return None
    frames = raw[:len(raw) // n * n].reshape(-1, n)
    db = 10 * np.log10((frames ** 2).mean(axis=1) + 1e-10)
    order = np.sort(db)
    pct = lambda p: float(order[int(p * (len(order) - 1))])
    thr = pct(.9) - 20
    pauses, start = [], -1
    for i, x in enumerate(db):
        if x < thr:
            start = i if start < 0 else start
        else:
            if start >= 0 and i - start >= 3:
                pauses.append((start * .05, i * .05))
            start = -1
    onsets = [i * .05 for i in range(2, len(db)) if db[i] - db[i - 2] > 6]
    onsets = [t for k, t in enumerate(onsets) if k == 0 or t - onsets[k - 1] > 0.1]
    env = np.maximum(0, np.diff(db, prepend=db[0]))
    best, lag = -1.0, 6
    for g in range(6, 21):
        s = float((env[g:] * env[:-g]).sum())
        if s > best:
            best, lag = s, g
    period, share = lag * .05, 0.0
    ts = [c['t'] for c in cuts]
    if ts:
        for ph in np.arange(0, period, 0.02):
            k = sum(1 for t in ts if abs((t - ph) / period - round((t - ph) / period)) * period < 0.08)
            share = max(share, k / len(ts))
    return {'loud': round(pct(.9), 1), 'floor': round(pct(.05), 1), 'quiet_share': round(float((db < thr).mean()), 2),
            'in_pause': round(sum(any(a - .1 <= t <= b + .1 for a, b in pauses) for t in ts) / len(ts), 2) if ts else None,
            'on_onset': round(sum(any(abs(o - t) < .1 for o in onsets) for t in ts) / len(ts), 2) if ts else None,
            'beat_period': round(period, 2), 'beat_aligned': round(share, 2), 'beat_chance': round(0.16 / period, 2)}


def _decode(path, seconds, width=48, fps=25):
    """整支影片一次解成小灰階（ffmpeg 縮到 48 寬、25fps）：不用逐點跳轉，快很多，也不吃一堆核心。"""
    h = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', str(path)],
                       capture_output=True, text=True, timeout=60).stdout.strip().split(',')
    w0, h0 = int(h[0]), int(h[1])
    height = max(8, round(width * h0 / w0 / 2) * 2)
    out = subprocess.run(['ffmpeg', '-v', 'error', '-threads', '2', '-i', str(path), '-t', str(seconds), '-an',
                          '-vf', f'fps={fps},scale={width}:{height}:flags=area,format=gray', '-f', 'rawvideo', '-'], capture_output=True, timeout=300)
    raw = np.frombuffer(out.stdout, np.uint8)
    n = len(raw) // (width * height)
    if n < 10:
        raise ValueError('讀不開這支影片')
    return raw[:n * width * height].reshape(n, height, width).astype(np.float32), (w0, h0)


def analyze(path, with_audio=True):
    """切點與轉場。回傳 {'dur','size','cuts':[{'t','type','same','ms'}], 'stats', 'audio'}。"""
    fps = 25
    dur = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(path)],
                               capture_output=True, text=True, timeout=60).stdout.strip() or 0)
    limit = min(dur, MAX_SECONDS)
    gray, (w0, h0) = _decode(path, limit, fps=fps)
    bright = gray.mean(axis=(1, 2))
    hist = np.stack([np.bincount((g // 16).astype(int).ravel(), minlength=16)[:16] / g.size for g in gray])
    step = 5                                                    # 0.2 秒一個粗取樣
    idx = list(range(1, len(gray) - 1, step))
    d = [((idx[i] + idx[i + 1]) / 2 / fps, float(np.abs(gray[idx[i]] - gray[idx[i + 1]]).mean()), abs(float(bright[idx[i + 1]] - bright[idx[i]]))) for i in range(len(idx) - 1)]
    cand = []
    for i, (t, x, bd) in enumerate(d):
        near = _median([z[1] for z in d[max(0, i - 6):i + 7]])
        if ((x > 12 and x > 2 * near) or bd > 20) and (not cand or t - cand[-1] > 0.5):
            cand.append(t)
    cuts = []
    for c in cand:
        lo, hi = max(0, int(round((c - 0.32) * fps))), min(len(gray) - 1, int(round((c + 0.32) * fps)))
        if hi - lo < 4:
            continue
        ds = [float(np.abs(gray[i] - gray[i + 1]).mean()) for i in range(lo, hi)]
        total, peak_step = sum(ds), max(ds)
        if total < 10:
            continue
        at = (lo + int(np.argmax(ds))) / fps + 0.02
        b0, b1, bs = float(bright[lo]), float(bright[hi]), bright[lo:hi + 1]
        kind, run, best = 'hard', 0, 0
        if float(bs.max()) - max(b0, b1) > 28:
            kind = 'flash'
        elif min(b0, b1) - float(bs.min()) > 40:
            kind = 'dip'
        else:
            for x in ds:
                run = run + 1 if x > 2.5 else 0
                best = max(best, run)
            if best >= 4 and peak_step < 0.55 * total:
                kind = 'dissolve'
        cuts.append({'t': round(float(at), 2), 'type': kind, 'same': bool(np.minimum(hist[lo], hist[hi]).sum() > 0.8),
                     'ms': sum(1 for x in ds if x > 2.5) * 40})
    merged = []                                                 # 一個疊化會被抓成相鄰兩個候選：疊化對疊化、間隔不到 0.7 秒就併成一個（留較長的）
    for c in cuts:
        if merged and c['type'] == 'dissolve' and merged[-1]['type'] == 'dissolve' and c['t'] - merged[-1]['t'] < 0.7:
            if c['ms'] > merged[-1]['ms']:
                merged[-1] = c
            continue
        merged.append(c)
    cuts = merged
    gaps = [round(b['t'] - a['t'], 2) for a, b in zip(cuts, cuts[1:])]
    kinds = {k: sum(1 for c in cuts if c['type'] == k) for k in ('dissolve', 'hard', 'flash', 'dip')}
    stats = {'cuts': len(cuts), 'rate': round(len(cuts) / max(limit, 1), 2), 'first': cuts[0]['t'] if cuts else None,
             'gap': round(_median(gaps), 2), 'types': kinds, 'same_scene': sum(1 for c in cuts if c['same'])}
    audio = None
    if with_audio:
        try:
            audio = audio_stats(path, cuts, limit)
        except (OSError, subprocess.SubprocessError):
            audio = None
    return {'dur': round(dur, 1), 'size': f'{w0}x{h0}', 'cuts': cuts, 'stats': stats, 'audio': audio, 'limit': round(limit, 1)}


def parts(an):
    """可勾選的零件。每個零件：{'key','label','detail','cuts','items','applies'}；applies＝False 的只是說明，不能套。"""
    cuts = an['cuts']
    if not cuts:
        return []
    every = [c['t'] for c in cuts]
    pick = lambda kind: [c for c in cuts if c['type'] == kind]
    out = [{'key': 'cut', 'label': f'切點 {len(cuts)} 刀', 'detail': f'間隔中位 {an["stats"]["gap"]} 秒；首刀 {an["stats"]["first"]} 秒',
            'cuts': every, 'items': [], 'applies': True}]
    for key, kind, trans, label, floor, cap in (('dissolve', 'dissolve', 'dissolve', '疊化', 0.3, 0.8), ('flash', 'flash', 'flash_cut', '閃白', 0.3, 0.5), ('dip', 'dip', 'fade_black', '閃黑／淡黑', 0.4, 0.8)):
        rows = pick(kind)
        if rows:
            out.append({'key': key, 'label': f'{label} {len(rows)} 個', 'detail': '掛在對應的切點上（會一併切開）',
                        'cuts': [c['t'] for c in rows], 'applies': True,
                        'items': [{'name': trans, 'from': c['t'], 'join': True, 'dur': round(min(cap, max(floor, c['ms'] / 1000)), 2)} for c in rows]})
    hard = pick('hard')
    if hard:
        out.append({'key': 'hard', 'label': f'硬切 {len(hard)} 刀', 'detail': '只切開、不掛轉場', 'cuts': [c['t'] for c in hard], 'items': [], 'applies': True})
    same = [c for c in cuts if c['same']]
    if same:
        nxt = {c['t']: (cuts[i + 1]['t'] - c['t'] if i + 1 < len(cuts) else 2.0) for i, c in enumerate(cuts)}
        out.append({'key': 'pushin', 'label': f'同場景跳切 {len(same)} 個加推近', 'detail': '推近遮住同一場景的跳切（人像不出畫面由特效保證）',
                    'cuts': [c['t'] for c in same], 'applies': True,
                    'items': [{'name': 'push_in', 'from': c['t'], 'dur': round(min(2.0, max(0.5, nxt[c['t']])), 2)} for c in same]})
    loud = [c for c in cuts if c['type'] in ('flash', 'hard')][:12]
    if loud:
        out.append({'key': 'whoosh', 'label': f'換鏡音效 {len(loud)} 個', 'detail': '在閃白與硬切的切點放輕的換鏡聲',
                    'cuts': [c['t'] for c in loud], 'applies': True,
                    'items': [{'sound': 'kit:whoosh-fast-soft', 'from': c['t'], 'db': -22} for c in loud]})
    return out


def build(chosen, parts_list):
    """勾選的零件 → 模板內容 {'items','cuts'}。掛轉場的零件會一併帶上它自己的切點，轉場才有接縫可掛。"""
    items, cuts = [], set()
    for p in parts_list:
        if p['key'] in chosen and p.get('applies'):
            items += p['items']
            cuts |= set(p['cuts'])
    return {'items': sorted(items, key=lambda i: i.get('from', 0)), 'cuts': sorted(cuts)}


def layers(path, count=6):
    """整個畫面解耦：均勻取幾格，量人物遮罩、人臉、黑邊、分版線、文字帶、背景配色。模型缺就回 {'error': ...}。"""
    import cv2
    import fx
    cap = cv2.VideoCapture(str(path))
    dur = cap.get(cv2.CAP_PROP_FRAME_COUNT) / (cap.get(cv2.CAP_PROP_FPS) or 30)
    people = fx.People()
    rows, text_rows, seam_rows, palette_px = [], [], [], []
    for k in range(count):
        cap.set(cv2.CAP_PROP_POS_MSEC, min(dur, MAX_SECONDS) * (k + 0.5) / count * 1000)
        ok, frame = cap.read()
        if not ok:
            continue
        h, w = frame.shape[:2]
        frame = cv2.resize(frame, (540, round(540 * h / w)))
        h, w = frame.shape[:2]
        try:
            mask = people.matte(frame)
            faces = people.faces(frame)
        except RuntimeError as err:
            return {'error': str(err)}
        solid = mask > 0.5
        ys, xs = np.nonzero(solid)
        person = {'area': round(float(solid.mean()), 3)}
        if len(xs) > 200:
            person.update(box=[round(float(xs.min()) / w, 3), round(float(ys.min()) / h, 3), round(float(xs.max()) / w, 3), round(float(ys.max()) / h, 3)],
                          cy=round(float(ys.mean()) / h, 3))
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        rowmean = gray.mean(axis=1)
        top = next((i for i, v in enumerate(rowmean) if v > 14), h)
        bottom = next((i for i, v in enumerate(rowmean[::-1]) if v > 14), h)
        edges = cv2.Canny(gray, 100, 200).astype(np.float32) / 255
        edges[solid] = 0                                        # 人身上的線不算文字
        text_rows.append(edges.mean(axis=1) > 0.06)
        grad = np.abs(np.diff(gray.astype(np.float32), axis=0)).mean(axis=1)
        seam_rows.append(grad > grad.mean() + 5 * grad.std() + 8)
        palette_px.append(frame[~(mask > 0.2)][::37])
        face = max(faces, key=lambda f: (f[2] - f[0]) * (f[3] - f[1])) if faces else None
        rows.append({'person': person, 'face': None if face is None else [round(face[0] / w, 3), round(face[1] / h, 3), round(face[2] / w, 3), round(face[3] / h, 3)],
                     'bars': [round(top / h, 3), round(bottom / h, 3)]})
    cap.release()
    if not rows:
        return {'error': '取不到畫格'}
    n = len(rows)

    def runs(stack, share, min_rows):
        keep = np.stack(stack).mean(axis=0) >= share
        out, i = [], 0
        while i < len(keep):
            if keep[i]:
                j = i
                while j < len(keep) and keep[j]:
                    j += 1
                if j - i >= min_rows:
                    out.append([round(i / len(keep), 3), round(j / len(keep), 3)])
                i = j
            else:
                i += 1
        return out

    hh = len(text_rows[0])
    bands = runs(text_rows, 0.6, max(3, hh // 60))
    seams = [round((a + b) / 2, 3) for a, b in runs([np.pad(s, (0, 1)) for s in seam_rows], 0.7, 1)]
    areas = [r['person']['area'] for r in rows]
    cys = [r['person']['cy'] for r in rows if 'cy' in r['person']]
    colours = []
    pix = np.concatenate([p for p in palette_px if len(p)]) if any(len(p) for p in palette_px) else np.zeros((0, 3), np.uint8)
    if len(pix) >= 30:
        _, _, centers = cv2.kmeans(pix.astype(np.float32), 3, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0), 2, cv2.KMEANS_PP_CENTERS)
        colours = ['#%02x%02x%02x' % (int(c[2]), int(c[1]), int(c[0])) for c in centers]
    return {'frames': n, 'person_area': round(float(np.median(areas)), 3), 'person_cy': round(float(np.median(cys)), 3) if cys else None,
            'person_seen': sum(1 for a in areas if a > 0.02), 'face_seen': sum(1 for r in rows if r['face']),
            'bars': [round(float(np.median([r['bars'][0] for r in rows])), 3), round(float(np.median([r['bars'][1] for r in rows])), 3)],
            'text_bands': bands, 'split_lines': seams, 'palette': colours}
