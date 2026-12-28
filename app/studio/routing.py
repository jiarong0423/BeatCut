"""模板路由：依「這次的素材」判斷該用哪個風格模板，並且說清楚為什麼；資訊不夠就直說缺什麼，不硬猜。

輸入 features（頁面算得出的數字；拿不到的給 None，不要編）：
  dur      主軌總長（秒）          orient  'v' 直式／'h' 橫式
  units    主軌鏡數                avg_len 平均每鏡秒數
  speech   有沒有人聲（有字幕或口白音軌）  person  畫面有沒有人（None＝還沒偵測）
  want     使用者指定的類型（模板 route.kinds 裡的一種），指定了就優先照它

輸出：{'guess': {...素材判斷}, 'ranked': [{'key','name','score','confidence','why','against','missing'}], 'missing': [...]}
規則寫在模板的 route 欄位（registry.annotate），這裡只負責比對與解釋，不寫死任何一個模板。
"""
import registry

KIND_LABEL = {'talk': '口播', 'talk_broll': '口播＋B-roll', 'travel': '多短鏡（旅行／生活）', 'oneshot': '一鏡到底', 'tutorial': '教學步驟', 'cards': '字卡'}
KNOWN = ('dur', 'orient', 'units', 'avg_len', 'speech', 'person')


def classify(f):
    """素材大概是哪一類。只用有的數字；缺的列出來，信心跟著降。"""
    missing = [k for k in ('dur', 'units', 'avg_len', 'speech') if f.get(k) is None]
    units, avg, speech = f.get('units'), f.get('avg_len'), f.get('speech')
    kind, basis = None, []
    if units is not None and avg is not None:
        if speech is True and units <= 3 and avg >= 12:
            kind, basis = 'talk', ['有人聲、鏡數少、每鏡很長']
        elif speech is True and units > 3:
            kind, basis = 'talk_broll', ['有人聲、鏡數多（口播加 B-roll）']
        elif speech is False and units >= 6 and avg <= 4:
            kind, basis = 'travel', ['沒人聲、鏡數多、每鏡很短']
        elif speech is False and units <= 2 and avg >= 15:
            kind, basis = 'oneshot', ['沒人聲、鏡數少、每鏡很長']
        elif speech is None:
            basis = ['不知道有沒有人聲']
    conf = '資訊不足' if (kind is None or missing) else '中'
    return {'kind': kind, 'basis': basis, 'confidence': conf, 'missing': missing}


def _score(t, f, guess, want):
    r = t.get('route')
    if not r:
        return None
    score, why, against, missing = 0.0, [], [], []
    kinds = r.get('kinds') or []
    k = want or guess['kind']
    if want:
        (why if want in kinds else against).append(('你指定的類型「%s」' % KIND_LABEL.get(want, want)) + ('符合' if want in kinds else '不在這個模板的適用類型'))
        score += 3 if want in kinds else -3
    elif k:
        if k in kinds:
            score += 2; why.append('素材看起來是「%s」，模板適用' % KIND_LABEL.get(k, k))
        elif kinds:
            score -= 1; against.append('素材看起來是「%s」，這個模板主要給 %s' % (KIND_LABEL.get(k, k), '、'.join(KIND_LABEL.get(x, x) for x in kinds)))
    else:
        missing.append('素材類型')
    for key, label in (('speech', '人聲'), ('person', '人物')):
        need, have = r.get(key), f.get(key)
        if need is None:
            continue
        if have is None:
            missing.append(label)
        elif have == need:
            score += 1; why.append('%s%s，符合' % ('有' if need else '沒有', label))
        else:
            score -= 2; against.append('模板需要%s%s，這批素材%s' % ('有' if need else '沒有', label, '有' if have else '沒有'))
    if r.get('orient') and f.get('orient'):
        if r['orient'] == f['orient']:
            score += 0.5
        else:
            score -= 1.5; against.append('畫幅不同（模板是%s式）' % ('直' if r['orient'] == 'v' else '橫'))
    gap = registry.describe(t)['gap']                       # 節奏：素材平均鏡長跟模板切點間隔越接近越加分（最多 +1）
    if gap and f.get('avg_len'):
        near = min(gap, f['avg_len']) / max(gap, f['avg_len'])
        score += near
        if near >= 0.6:
            why.append('素材平均每鏡 %.1f 秒，與模板切點間隔 %.1f 秒接近' % (f['avg_len'], gap))
    lo, hi = (r.get('dur') or (None, None))
    if f.get('dur') is not None and lo is not None:
        if lo <= f['dur'] <= hi:
            score += 1; why.append('長度 %.0f 秒在 %d–%d 秒內' % (f['dur'], lo, hi))
        else:
            score -= 0.5; against.append('長度 %.0f 秒不在 %d–%d 秒內（套完要自己拉長／裁短）' % (f['dur'], lo, hi))
    elif lo is not None:
        missing.append('總長')
    return score, why, against, missing


def route(f, want=None):
    f = {k: f.get(k) for k in KNOWN}
    guess = classify(f)
    rows = []
    for t in registry.TEMPLATES.values():
        got = _score(t, f, guess, want)
        if got is None:
            continue
        score, why, against, missing = got
        conf = '資訊不足' if missing and not why else ('高' if score >= 4 and not missing else '中' if score >= 2 else '低')
        rows.append({'key': t['key'], 'name': t['name'], 'score': round(score, 2), 'confidence': conf,
                     'why': why, 'against': against, 'missing': sorted(set(missing))})
    rows.sort(key=lambda r: -r['score'])
    allmiss = sorted({m for r in rows for m in r['missing']} | set(guess['missing']) | ({'人物'} if f.get('person') is None and any(registry.TEMPLATES[r['key']].get('route', {}).get('person') is not None for r in rows) else set()))
    return {'guess': guess, 'ranked': rows, 'missing': allmiss}
