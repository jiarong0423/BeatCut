"""字幕細修：分行、合行、把詞挪到上一句或下一句。純函式，不讀檔、不改任何東西。

字幕＝[[起格, 迄格, 字]]（來源影片的格數），照順序、不重疊。每個動作只動被點到的那一句（和它的下一句），其他句原樣。
切開的時間點：有逐詞稿、而且這句的字沒被改過，就用那個字實際講出來的時間；不然照字數比例分。
改時間（拖邊、早一點晚一點）在頁面上算（subRetime，test_subtime.py），這裡不重做。
不變量（test_subedit.py）：動完之後照順序、不重疊、每句至少 MIN 格；被動到的兩句合起來的起訖時間不變；
  照實際講的時間切的時候，詞挪下去再挪回來＝原樣（中間的停頓不會被字幕蓋掉）；
  所有字一個都不多、一個都不少；其他句原樣；分行再合行＝原樣；放不下、太短、只剩一個詞都會拒絕；同輸入同輸出。
"""
import bisect
import difflib
import math

MIN = 3


def joined(left, right):
    """兩段字接起來：兩邊都是英數就補一個空白，中文直接接。"""
    gap = ' ' if left[-1:].isascii() and left[-1:].isalnum() and right[:1].isascii() and right[:1].isalnum() else ''
    return left + gap + right


def letters(rows):
    """所有字（不算空白），拿來驗字有沒有多或少。"""
    return ''.join(''.join(row[2].split()) for row in rows)


def row_at(rows, i, need_next=False):
    if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(rows):
        raise ValueError('沒有這一句')
    if need_next and i + 1 >= len(rows):
        raise ValueError('這是最後一句，後面沒有句子了')
    return rows[i]


def edges(a, b, text, k, times=None):
    """第 k 個字前面切開：回傳 (前半句的迄格, 後半句的起格)。
    times(a, b, text)＝每個字的 [開始講的格, 講完再多留一下的格]（對不上逐詞稿就回傳 None）：有就照實際講的時間，
    後半句從第 k 個字開始講的那一格起，前半句停在前一個字講完（中間有停頓就空著）；沒有就照字數比例，兩句接在同一格。"""
    found = times(a, b, text) if times else None
    if found and len(found) == len(text):
        start = max(a + MIN, min(int(found[k][0]), b - MIN))
        return max(a + MIN, min(int(found[k - 1][1]), start)), start
    cut = max(a + MIN, min(a + round((b - a) * k / len(text)), b - MIN))
    return cut, cut


def middle_spot(text, starts):
    """自動分行切在哪：最靠中間的詞開頭；沒有詞的邊界就切正中間。"""
    spots = sorted(k for k in (starts or ()) if 0 < k < len(text) and text[k - 1:k].strip() and text[k:k + 1].strip()) \
        or sorted(k for k in (starts or ()) if 0 < k < len(text))
    if not spots:
        return len(text) // 2
    return min(spots, key=lambda k: (abs(k - len(text) / 2), k))


def split(rows, i, at=None, starts=None, times=None):
    """第 i 句在第 at 個字前面切成兩句（at 省略＝自動挑最靠中間的詞邊界）。"""
    a, b, text = row_at(rows, i)
    if len(text) < 2:
        raise ValueError('這一句只有一個字，分不開')
    if at is None:
        at = middle_spot(text, starts(text) if starts else None)
    if isinstance(at, bool) or not isinstance(at, int) or not 0 < at < len(text):
        raise ValueError('游標要放在這一句的中間才能分行')
    left, right = text[:at].strip(), text[at:].strip()
    if not left or not right:
        raise ValueError('分開之後有一邊是空的')
    if b - a < MIN * 2:
        raise ValueError('這一句太短，分不開')
    end, start = edges(a, b, text, at, times)
    return [list(r) for r in rows[:i]] + [[a, end, left], [start, b, right]] + [list(r) for r in rows[i + 1:]]


def merge(rows, i, fits=None):
    """第 i 句和下一句合成一句（時間從這句開頭到下一句結尾）。一行放不下就拒絕。"""
    a, _, text = row_at(rows, i, need_next=True)
    _, b, after = rows[i + 1]
    whole = joined(text, after)
    if fits and not fits(whole):
        raise ValueError('合起來一行放不下')
    return [list(r) for r in rows[:i]] + [[a, b, whole]] + [list(r) for r in rows[i + 2:]]


def move_word(rows, i, way, starts=None, fits=None, times=None):
    """way='down'：第 i 句最後一個詞挪到下一句開頭；way='up'：下一句第一個詞挪到第 i 句結尾。
    starts(text)＝每個詞的起始位置；沒給就一次挪一個字。"""
    a, b, text = row_at(rows, i, need_next=True)
    a2, b2, after = rows[i + 1]
    if way == 'down':
        spots = sorted(k for k in (starts(text) if starts else range(len(text))) if 0 < k < len(text))
        if not spots:
            raise ValueError('這一句只剩一個詞，要整句過去請用「合併」')
        k = spots[-1]
        left, moved = text[:k].strip(), text[k:].strip()
        right = joined(moved, after)
        if not left or not moved:
            raise ValueError('這一句只剩一個詞，要整句過去請用「合併」')
        if b - a < MIN * 2:
            raise ValueError('這一句太短，挪不了')
        end, start = edges(a, b, text, k, times)
        new = [[a, end, left], [start, b2, right]]
        grown = right
    elif way == 'up':
        spots = sorted(k for k in (starts(after) if starts else range(len(after))) if 0 < k < len(after))
        if not spots:
            raise ValueError('下一句只剩一個詞，要整句過來請用「合併」')
        k = spots[0]
        moved, right = after[:k].strip(), after[k:].strip()
        left = joined(text, moved)
        if not moved or not right:
            raise ValueError('下一句只剩一個詞，要整句過來請用「合併」')
        if b2 - a2 < MIN * 2:
            raise ValueError('下一句太短，挪不了')
        end, start = edges(a2, b2, after, k, times)
        new = [[a, end, left], [start, b2, right]]
        grown = left
    else:
        raise ValueError('不知道要往哪邊挪')
    if fits and not fits(grown):
        raise ValueError('挪過去之後那一句一行放不下')
    return [list(r) for r in rows[:i]] + new + [list(r) for r in rows[i + 2:]]


SKIP = ' 　。，、；：？！,.;:?!'


def loose_spans(window, letters, a, b):
    """這句的字被手改過、在逐詞稿裡原樣找不到：沒改到的字照順序對回逐詞稿，用它實際講的時間；
    改過的那幾個字，平均分在前後對得上的字中間（逐詞稿在那中間講的原字的時間；中間沒有字就是那個空隙）。
    對得上的字不到一半（整句重寫）回傳 None。window＝[[字, 開始講的格, 講完的格]]，letters＝這句不含標點空白的字。
    回傳的時間照字的順序不會往回走。"""
    said = ''.join(c[0] for c in window)
    blocks = difflib.SequenceMatcher(None, said, letters, autojunk=False).get_matching_blocks()
    pair = {j + n: i + n for i, j, size in blocks for n in range(size)}          # 句子第幾個字 → 逐詞稿第幾個字
    if not pair or len(pair) * 2 < len(letters):
        return None
    spans, k = [None] * len(letters), 0
    while k < len(letters):
        if k in pair:
            spans[k] = [window[pair[k]][1], window[pair[k]][2]]
            k += 1
            continue
        end = k
        while end < len(letters) and end not in pair:
            end += 1
        left = pair[k - 1] if k else -1                                           # 這幾個改過的字，前後對得上的字在逐詞稿的位置
        right = pair[end] if end < len(letters) else len(window)
        between = window[left + 1:right]
        lo = between[0][1] if between else (window[left][2] if left >= 0 else a)
        hi = between[-1][2] if between else (window[right][1] if right < len(window) else b)
        hi = max(hi, lo)
        for n in range(end - k):
            spans[k + n] = [round(lo + (hi - lo) * n / (end - k)), round(lo + (hi - lo) * (n + 1) / (end - k))]
        k = end
    return spans


def char_clock(chars, fps=30, hold=0, loose=False):
    """用逐詞稿做出 times(a, b, text)：這句的字（不看標點和空白）在那段時間裡原樣找得到，就回傳每個字的
    [開始講的格, 講完的格＋hold]；找不到（字被改過）回傳 None。chars＝captions.characters(segments)：[(字, 起秒, 迄秒, …)]。
    loose＝True（只給「剪到只剩一部分的字幕顯示哪幾個字」用）：原樣找不到時，沒改到的字照樣對回逐詞稿（loose_spans），
    對得上的不到一半才回傳 None。分行、挪詞不開這個：那邊字被改過就照比例分，挪過去再挪回來才會是原樣。"""
    def times(a, b, text):
        window = []                                             # 這段時間裡的字：[字, 開始講的格, 講完的格]；後面的標點算在前一個字裡
        for c in chars:
            if not a - 1 <= c[1] * fps < b:
                continue
            if c[0] not in SKIP:
                window.append([c[0], round(c[1] * fps), math.ceil(c[2] * fps - 1e-6)])
            elif window:
                window[-1][2] = max(window[-1][2], math.ceil(c[2] * fps - 1e-6))
        bare = [k for k, c in enumerate(text) if c not in SKIP]
        if not bare:
            return None
        at = ''.join(c[0] for c in window).find(''.join(text[k] for k in bare))
        found = window[at:at + len(bare)] if at >= 0 else None
        spans = [[first, last + hold] for _, first, last in found] if found else None
        if spans is None and loose:
            spans = loose_spans(window, ''.join(text[k] for k in bare), a, b)
            spans = spans and [[first, last + hold] for first, last in spans]
        if spans is None:
            return None
        out = []
        for k in range(len(text)):                              # 句子裡的標點和空白：開始算後面那個字的，結束算前面那個字的
            after, before = bisect.bisect_left(bare, k), bisect.bisect_right(bare, k) - 1
            out.append([spans[min(after, len(spans) - 1)][0], spans[max(before, 0)][1]])
        return out
    return times


HEARD = 6                                                      # 一個字只要還有這麼多格（0.2 秒）留在成片上，就當作聽得到


def tighten(segments, quiet, fps):
    """聽寫常把詞的開頭或結尾拉進旁邊的停頓；照真的有聲音的地方收緊，字的時間才準。quiet＝[[起格, 迄格]] 空白段。"""
    out = []
    for segment in segments:
        words = []
        for start, end, word in segment.get('words') or []:
            a, b = start * fps, end * fps
            for lo, hi in quiet:
                if hi <= a or lo >= b:
                    continue
                if lo - a <= HEARD and b - hi >= 2:                # 停頓在前面：從有聲音的地方開始算
                    a = hi
                elif b - hi <= HEARD and lo - a >= 2:              # 停頓在後面
                    b = lo
            words.append([a / fps, b / fps, word])
        out.append(dict(segment, words=words))
    return out


def heard_at(span, middle, pieces):
    """這個字算在第幾格：平常是中點。中點剛好在剪掉的空白裡、但字還有一截留著，就算在留最多的那一截（聽寫常把停頓算進字裡）。"""
    if any(lo <= middle < hi for lo, hi in pieces):
        return middle
    size, lo, hi = max(((min(span[1], hi) - max(span[0], lo), max(span[0], lo), min(span[1], hi)) for lo, hi in pieces), default=(0, 0, 0))
    return (lo + hi) / 2 if size >= HEARD else middle


def kept_chars(a, b, text, lo, hi, times=None, pieces=()):
    """這一句（來源第 a～b 格）被剪到只剩 lo～hi 格時，哪幾個字還講得到：回傳和 text 一樣長的 [True／False]。
    有逐詞稿而且 times 對得上（字沒改過，或只改了幾個字、其餘對得回逐詞稿）：照每個字實際講的時間的中點；不然照字數平均分。
    英數連在一起的算一個詞，整個留或整個不留（不會剩半個英文字）。
    pieces＝這支影片留在成片上的每一段 [(起格, 迄格)]：剪空白時字不會跟著空白不見。"""
    if lo <= a and hi >= b:
        return [True] * len(text)
    spans = times(a, b, text) if times else None
    count = max(len(text), 1)
    middle = [(s[0] + s[1]) / 2 for s in spans] if spans else [a + (b - a) * (k + 0.5) / count for k in range(len(text))]
    middle = [min(max(m, a), b - 0.5) for m in middle]         # 字幕的邊被拖過、字講的時間落在外面：算在最近的那一頭，字不會憑空消失
    keep = [lo <= (heard_at(spans[k], m, pieces) if spans and pieces else m) < hi for k, m in enumerate(middle)]
    k = 0
    while k < len(text):                                       # 英數詞：看中間那個字母
        if text[k].isascii() and text[k].isalnum():
            end = k
            while end < len(text) and text[end].isascii() and text[end].isalnum():
                end += 1
            half = (k + end - 1) // 2
            whole = lo <= heard_at([spans[k][0], spans[end - 1][1]], middle[half], pieces) < hi if spans and pieces else keep[half]
            keep[k:end] = [whole] * (end - k)
            k = end
        else:
            k += 1
    return keep


def shown(text, keep):
    """照 kept_chars 的結果留下來的字；全部都在就原樣（空白也不動）。"""
    if all(keep):
        return text
    keep = [k or (c == ' ' and 0 < n < len(text) - 1 and keep[n - 1] and keep[n + 1]) for n, (c, k) in enumerate(zip(text, keep))]    # 前後的字都在，中間的空格就在
    return ' '.join(''.join(c for c, k in zip(text, keep) if k).split()) if ' ' in text else ''.join(c for c, k in zip(text, keep) if k)


def apply(rows, op, i, at=None, starts=None, fits=None, times=None):
    """頁面送來的動作：split／merge／down／up。"""
    if op == 'split':
        return split(rows, i, at, starts, times)
    if op == 'merge':
        return merge(rows, i, fits)
    if op in ('down', 'up'):
        return move_word(rows, i, op, starts, fits, times)
    raise ValueError(f'沒有這個動作：{op}')
