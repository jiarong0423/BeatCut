"""剪了什麼：把主軌上被剪掉的每一刀列出來（原因、被剪的字、幾秒），並且可以單獨救回其中一刀。純函式，不讀檔、不改任何東西。

清單是從「現在的片段」反推的，不是另外記一本帳：每個單元沒被任何片段用到的區間＝被剪掉的。
所以復原、重做、重新整理、換分頁之後清單都還是對的，也不會有帳和實際對不上的問題。

每一刀的原因：
  贅字／口頭禪／口吃／重講／講一半重來   逐詞稿判定的那一段整段都在被剪掉的區間裡（跟「剪贅字」用同一份判定）。
  空白                                   裡面沒有字，而且一半以上是沒聲音的（整個單元都不見不算，那是使用者刪的）。
  自己剪的                               其他（拖邊、切開刪掉、整段刪掉）；有逐詞稿就附上被剪掉的字。

救回＝把那一段原片放回去：緊貼著前後片段就併回去（前後同速才併成一段），不然就照原片順序插回去。
不變量（test_cutlist.py）：剪掉的區間＋用到的區間剛好鋪滿每個單元、互不重疊；每一刀至少 MIN_CLIP 格（整個缺口比這還短除外）；
  救回之後只多出那一段、其他片段的順序和速度都不動、清單只少那一列；全部救回且沒搬動過＝跟原片一樣；同輸入同輸出。
"""
MIN_CLIP = 3
QUIET_SHARE = 0.5       # 沒有字，而且這麼多比例是沒聲音的，才叫空白
RETAKES = ('重講', '講一半重來')
KIND_NAMES = {'filler': '贅字', 'retake': '重講', 'quiet': '空白', 'manual': '自己剪的'}


def removed(resolved, units):
    """每個單元沒被用到的區間：[(單元, 起格, 迄格)]，照單元順序、起格排。定格是加出來的，不算。"""
    used = {}
    for name, a, b, _ in resolved:
        used.setdefault(name, []).append((a, b))
    out = []
    for unit in units:
        if unit.get('freeze'):
            continue
        at = 0
        for a, b in sorted(used.get(unit['u'], [])):
            if a > at:
                out.append((unit['u'], at, a))
            at = max(at, b)
        if unit['len'] > at:
            out.append((unit['u'], at, unit['len']))
    return out


def pieces(a, b, plan):
    """把一個缺口 [a, b) 切成一刀一刀：逐詞稿判定且整段在缺口裡的各自一刀，中間剩下的各自一刀。
    回傳 [[起, 迄, 原因或 None, 字]]；剩下的不到 MIN_CLIP 格就併給前一刀（沒有前一刀就併給後一刀）。"""
    inside = sorted([c[0], c[1], c[2], c[3]] for c in plan if a <= c[0] and c[1] <= b and c[1] > c[0])
    rows, at = [], a
    for cut in inside:
        if cut[0] < at:                                       # 判定互相重疊（不該發生）：後面那個不拆
            continue
        if cut[0] > at:
            rows.append([at, cut[0], None, ''])
        rows.append(cut)
        at = cut[1]
    if b > at:
        rows.append([at, b, None, ''])
    out = []
    for row in rows:
        if row[2] is None and row[1] - row[0] < MIN_CLIP and out:
            out[-1][1] = row[1]
        else:
            out.append(list(row))
    if len(out) > 1 and out[0][2] is None and out[0][1] - out[0][0] < MIN_CLIP:
        out[1][0] = out[0][0]
        out.pop(0)
    return out


def covered(a, b, ranges):
    return sum(max(0, min(b, y) - max(a, x)) for x, y in ranges or ())


def label(a, b, why, text, words, quiet):
    """回傳 (種類, 原因, 字)。words＝[(起格, 迄格, 字)]（沒有逐詞稿就是 None），quiet＝[[起格, 迄格]]。"""
    if why:
        return ('retake' if any(r in why.split('＋') for r in RETAKES) else 'filler'), why, text
    said = ''.join(t for s, e, t in words or () if a <= (s + e) / 2 < b)
    if said:
        return 'manual', '自己剪的', said
    if covered(a, b, quiet) >= (b - a) * QUIET_SHARE:
        return 'quiet', '空白', ''
    return 'manual', '自己剪的', ''


def spot(resolved, units, unit, a, b):
    """[a, b) 放回去要接在哪：('merge', i)＝第 i、i+1 段中間；('left', i)＝接在第 i 段後面；('right', i)＝接在第 i 段前面；
    ('insert', i)＝自己一段，插在第 i 段前面。"""
    left = next((i for i, c in enumerate(resolved) if c[0] == unit and c[2] == a), None)
    right = next((i for i, c in enumerate(resolved) if c[0] == unit and c[1] == b), None)
    if left is not None and right == left + 1 and resolved[left][3] == resolved[right][3]:
        return 'merge', left
    if left is not None:
        return 'left', left
    if right is not None:
        return 'right', right
    before = [(c[2], i) for i, c in enumerate(resolved) if c[0] == unit and c[2] <= a]
    if before:
        return 'insert', max(before)[1] + 1
    after = [(c[1], i) for i, c in enumerate(resolved) if c[0] == unit and c[1] >= b]
    if after:
        return 'insert', min(after)[1]
    order = {u['u']: n for n, u in enumerate(units)}
    later = [i for i, c in enumerate(resolved) if order[c[0]] > order[unit]]
    return 'insert', (later[0] if later else len(resolved))


def starts_of(resolved, out_frames):
    starts = [0]
    for _, a, b, speed in resolved:
        starts.append(starts[-1] + out_frames(a, b, speed))
    return starts


def listing(resolved, units, plans=None, words=None, quiet=None, labels=None, fps=30, out_frames=None, skip=()):
    """skip＝不算的單元（分鏡板頂著用的靜止小片，沒放完不是被剪掉）。回傳 {'rows': [...], 'removed_seconds', 'count': {種類: 幾刀}, 'seconds': {種類: 秒}}。
    plans＝{單元: roughcut.plan 的 cuts}，words＝{單元: [(起格, 迄格, 字)]}，quiet＝{單元: [[起格, 迄格]]}，
    labels＝{單元: 整段被刪時顯示的字}。每列的 at＝這一刀在現在成片的第幾秒（救回後那一段會出現的地方）。"""
    plans, words, quiet, labels = plans or {}, words or {}, quiet or {}, labels or {}
    out_frames = out_frames or (lambda a, b, speed: max(1, round((b - a) / speed)))
    starts = starts_of(resolved, out_frames)
    lengths = {u['u']: u['len'] for u in units}
    rows = []
    for unit, a, b in removed(resolved, units):
        if unit in skip:
            continue
        for x, y, why, text in pieces(a, b, plans.get(unit, ())):
            kind, why, text = label(x, y, why, text, words.get(unit), quiet.get(unit))
            whole = x == 0 and y == lengths[unit]
            if whole and kind == 'quiet':                       # 整段都不見是使用者刪的，剪空白不會把整段剪光
                kind, why = 'manual', '自己剪的'
            if whole and not text:
                text = labels.get(unit, '')
            how, i = spot(resolved, units, unit, x, y)
            at = starts[i + 1] if how in ('merge', 'left') else starts[i]
            rows.append({'id': f'{unit}:{x}:{y}', 'unit': unit, 'a': x, 'b': y, 'frames': y - x, 'seconds': round((y - x) / fps, 2),
                         'source': round(x / fps, 2), 'kind': kind, 'why': why, 'text': text, 'at': round(at / fps, 3),
                         'whole': whole})
    rows.sort(key=lambda r: (r['at'], [u['u'] for u in units].index(r['unit']), r['a']))
    count, seconds = {}, {}
    for row in rows:
        count[row['kind']] = count.get(row['kind'], 0) + 1
        seconds[row['kind']] = round(seconds.get(row['kind'], 0) + row['frames'] / fps, 2)
    return {'rows': rows, 'removed_seconds': round(sum(r['frames'] for r in rows) / fps, 2), 'count': count, 'seconds': seconds}


def restore(resolved, units, unit, a, b):
    """把 unit 的 [a, b) 放回去，回傳新的片段清單（不改傳進來的）。那一段只要有一格已經在片子裡就拒絕。"""
    lengths = {u['u']: u['len'] for u in units if not u.get('freeze')}
    if unit not in lengths:
        raise ValueError(f'沒有這一段：{unit}')
    if isinstance(a, bool) or isinstance(b, bool) or not isinstance(a, int) or not isinstance(b, int) or not 0 <= a < b <= lengths[unit]:
        raise ValueError(f'要救回的範圍不對：{a}～{b}')
    if any(name == unit and a < y and x < b for name, x, y, _ in resolved):
        raise ValueError('這一段已經在片子裡了')
    how, i = spot(resolved, units, unit, a, b)
    out = [tuple(c) for c in resolved]
    if how == 'merge':
        out[i:i + 2] = [(unit, out[i][1], out[i + 1][2], out[i][3])]
    elif how == 'left':
        out[i] = (unit, out[i][1], b, out[i][3])
    elif how == 'right':
        out[i] = (unit, a, out[i][2], out[i][3])
    else:
        if b - a < MIN_CLIP:
            raise ValueError('這一段太短，放不回去')
        out.insert(i, (unit, a, b, 1.0))
    return out


def restore_many(resolved, units, rows):
    """一次救回好幾刀：rows＝[(單元, 起格, 迄格)]；有一刀不行就整個不做。"""
    out = [tuple(c) for c in resolved]
    for unit, a, b in sorted((str(u), a, b) for u, a, b in rows):
        out = restore(out, units, unit, a, b)
    return out
