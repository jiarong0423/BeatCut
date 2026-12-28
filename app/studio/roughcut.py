"""依逐詞稿找出可以剪掉的贅字、口吃、重講的句子。純函式：只讀聽寫結果，不碰影片，不改任何檔。

輸入＝captions.listen 存的 segments（每個詞有起訖秒）。輸出＝要剪掉的區間（原片的格數）與原因，頁面照它切。
規則（寧可少剪，不確定就不剪）：
  感嘆贅字  整個詞就是「嗯、呃、欸…」或 um／uh：一律剪。
  口頭禪    「那個、就是、然後…」前後都有停頓（各 ≥ ISOLATED 秒）才剪；夾在句子中間連著講的不剪（可能是真的在指東西）。
  口吃      同一個詞連講兩次以上（兩個字以上的詞，或單字之間有停頓）：留最後一次。疊字詞（謝謝、常常）是一個詞，不會被當口吃。
  重講      一句話和後面兩句內的某一句很像（相似度 ≥ SAME），或是後面那句的開頭（講到一半重來）：剪前面的，留最後一次。
每個要剪的區間兩端各留 PAD 秒，免得吃到前後的字；剪完相鄰的區間併起來。
不變量（test_roughcut.py）：區間在片長內、排好、不重疊；沒被判定的詞一格都不會被剪到；重講永遠留最後一次；
  同輸入同輸出；沒有逐詞時間的段落不剪。
"""
import difflib
import math
import re

INTERJECTIONS = {'嗯', '呃', '痾', '欸', '誒', '唉', '噢', '喔', '哦', '啊', '蛤', '嗯嗯', '呃呃', 'um', 'uh', 'er', 'erm', 'hmm', 'mm', 'uhh', 'umm'}
PHRASES = {'那個', '就是', '然後', '這個', '就是說', '怎麼說', '對', '對對', '對對對', '所以說', 'like', 'you know', 'i mean'}
ISOLATED = 0.15         # 口頭禪前後各停這麼久才算贅字
STUTTER_GAP = 0.15      # 單字重複：中間停這麼久才算口吃
SENTENCE_GAP = 0.5      # 停這麼久算一句結束
SAME = 0.78             # 兩句相似度到這裡算重講
FALSE_START = 0.8       # 前一句有這麼多比例是後一句的開頭＝講到一半重來
MIN_TAKE = 3            # 少於幾個字的句子不比（太短容易誤判）
LOOK_AHEAD = 2          # 重講往後看幾句
PAD = 0.04              # 剪的時候兩端各留幾秒
ENDS = '。！？!?；;'
STRIP = ' \t\r\n，,。.！!？?、；;：:「」『』（）()《》〈〉…—-~～"\'“”‘’'


def norm(word):
    return word.strip(STRIP).lower()


def words_of(segments):
    """逐詞清單：{i, text, raw, s, e, seg, end（這個詞後面是不是句尾標點）}。沒有逐詞時間的段落不收（不剪）。"""
    out = []
    for n, segment in enumerate(segments or ()):
        for start, end, raw in segment.get('words') or ():
            text = norm(raw)
            if not text or end <= start:
                continue
            out.append({'i': len(out), 'text': text, 'raw': raw, 's': float(start), 'e': float(end), 'seg': n,
                        'end': raw.strip()[-1:] in ENDS})
    return out


def gaps(words, i):
    """第 i 個詞前、後各停了多久（句首句尾算很久）。"""
    before = words[i]['s'] - words[i - 1]['e'] if i > 0 else 9.0
    after = words[i + 1]['s'] - words[i]['e'] if i + 1 < len(words) else 9.0
    return before, after


def fillers(words):
    """回傳 {詞的編號: 原因}。"""
    out = {}
    for i, w in enumerate(words):
        if w['text'] in INTERJECTIONS:
            out[i] = '贅字'
        elif w['text'] in PHRASES:
            before, after = gaps(words, i)
            if before >= ISOLATED and after >= ISOLATED:
                out[i] = '口頭禪'
    i = 0
    while i < len(words) - 1:                                   # 口吃：同一個詞連講，留最後一次
        j = i
        while (j + 1 < len(words) and words[j + 1]['text'] == words[i]['text'] and j + 1 not in out and j not in out
               and (len(words[i]['text']) >= 2 or words[j + 1]['s'] - words[j]['e'] >= STUTTER_GAP)
               and not re.fullmatch(r'[0-9０-９零一二三四五六七八九十百千萬億兩]+', words[i]['text'])):      # 數字連著講不是口吃
            j += 1
        for k in range(i, j):
            out[k] = '口吃'
        i = j + 1
    return out


def sentences(words):
    """把詞串成句：遇到句尾標點、換段且有停頓、或停頓夠久就斷。回傳 [(第一個詞編號, 最後一個詞編號)]。"""
    out, first = [], 0
    for i, w in enumerate(words):
        last = i + 1 == len(words)
        pause = 0.0 if last else words[i + 1]['s'] - w['e']
        if last or w['end'] or pause >= SENTENCE_GAP:
            out.append((first, i))
            first = i + 1
    return out


def retakes(words, skip=()):
    """回傳 {句子序號: (原因, 留下的那一句序號)}：前面講壞、後面重講的句子。skip＝已經判成贅字的詞，不算進句子的字。"""
    rows = sentences(words)
    texts = [''.join(words[k]['text'] for k in range(a, b + 1) if k not in skip) for a, b in rows]
    out = {}
    for n, text in enumerate(texts):
        if len(text) < MIN_TAKE:
            continue
        for m in range(n + 1, min(n + 1 + LOOK_AHEAD, len(texts))):
            later = texts[m]
            if len(later) < MIN_TAKE:
                continue
            same = difflib.SequenceMatcher(None, text, later, autojunk=False).ratio()
            prefix = 0
            for a, b in zip(text, later):
                if a != b:
                    break
                prefix += 1
            if same >= SAME and len(later) >= len(text) * 0.8:
                out[n] = ('重講', m)
                break
            if prefix >= MIN_TAKE and prefix >= len(text) * FALSE_START and len(later) > len(text):
                out[n] = ('講一半重來', m)
                break
    return out, rows, texts


def merge(ranges):
    out = []
    for a, b, why, text in sorted(ranges):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
            out[-1][2] = out[-1][2] if why in out[-1][2] else out[-1][2] + '＋' + why
            out[-1][3] += text
        else:
            out.append([a, b, why, text])
    return out


def span(words, a, b, fps, frames):
    """把第 a～b 個詞整段剪掉要剪的範圍（格數，往內取整：留下來的詞一格都不吃）。
    連前面的停頓一起剪，只在上一個詞後面、下一個詞前面各留 PAD；開頭的詞貼著片頭就從 0 剪起。"""
    if a == 0:
        start = 0.0 if words[a]['s'] < 0.3 else words[a]['s']
    else:
        start = max(min(words[a - 1]['e'] + PAD, words[a]['s']), words[a - 1]['e'])
    if b + 1 < len(words):
        end = min(max(words[b + 1]['s'] - PAD, words[b]['e']), words[b + 1]['s'])
    else:
        end = words[b]['e']
    f0, f1 = math.ceil(start * fps - 1e-6), math.floor(end * fps + 1e-6)
    return max(f0, 0), min(f1, frames)


def hints(words):
    """每個詞的建議：{詞的編號: 原因}（贅字、口頭禪、口吃，以及整句重講的每個詞）。只是建議，不剪。"""
    marks = fillers(words)
    takes, rows, _ = retakes(words, marks)
    out = dict(marks)
    for n, (why, _keep) in takes.items():
        for k in range(rows[n][0], rows[n][1] + 1):
            out[k] = why
    return out


def plan(segments, frames, fps=30, kinds=('filler', 'retake')):
    """回傳 {'cuts': [[起格, 迄格, 原因, 被剪的字]], 'words': 詞數, 'removed_seconds': 秒}。frames＝這支影片的總格數。"""
    words = words_of(segments)
    marks = fillers(words) if 'filler' in kinds else {}
    spans = []                                                   # (起秒, 迄秒, 原因, 字, 涵蓋的詞編號)
    gone = set()
    if 'retake' in kinds:
        takes, rows, _ = retakes(words, marks)
        for n, (why, _keep) in takes.items():
            a, b = rows[n]
            gone.update(range(a, b + 1))
            spans.append((a, b, why))
    i = 0
    ordered = sorted(k for k in marks if k not in gone)
    while i < len(ordered):                                      # 連著的贅字併成一段
        j = i
        while j + 1 < len(ordered) and ordered[j + 1] == ordered[j] + 1:
            j += 1
        spans.append((ordered[i], ordered[j], marks[ordered[i]]))
        i = j + 1
    ranges = []
    for a, b, why in spans:
        f0, f1 = span(words, a, b, fps, frames)
        if f1 - f0 >= 3:
            ranges.append((f0, f1, why, ''.join(words[k]['raw'].strip() for k in range(a, b + 1))))
    cuts = merge(ranges)
    return {'cuts': cuts, 'words': len(words), 'removed_seconds': round(sum(b - a for a, b, _, _ in cuts) / fps, 2)}
