"""挑精華：從聽寫過的影片裡挑幾段「從一句話的開頭到一句話的結尾」的片段，給人挑。純函式，不讀檔、不改任何東西。

只看量得到的東西，不懂內容，所以只是建議：
  講話密不密（每秒幾個字，跟整支的平均比）、開頭那句像不像鉤子（問句、有數字、對著「你」講）、
  開頭像不像新的話題（「有人問」「前兩天」「你知道」…加分；「然後」「他」「這樣」…要靠前文才聽得懂，扣分）、
  前後用的字換了多少（換話題的地方用的字會變：頭尾落在那裡加分，一段中間跨過去扣分）、
  結尾有沒有講完（句尾標點或後面停頓加分；停在「他說」「為什麼」這種半路上扣分）、中間空白多不多、長度離想要的差多少。
粗話：有粗話的一段排在所有乾淨的後面，乾淨的不夠才會出現，並且標出是哪幾個字。聽寫聽錯的抓不到。
規則：一段從句子的第一個詞開始、到句子的最後一個詞結束，前後各多留一點點（最多 PAD 秒、不超過跟鄰詞間隔的一半），所以不會切在詞中間；
  一口氣講超過 BREATH 秒都沒停的，照聽寫分的段再切小，不然整段只能從半路開始；
  長度在想要的 LOW～HIGH 倍之間；挑出來的幾段互不重疊；分數一樣時取比較前面的。
不變量（test_highlights.py）：每段的頭尾都是句子的頭尾、不咬到前後的詞；長度在範圍內；互不重疊；不超過要的段數；
  還有乾淨的可以挑就不會挑有粗話的；同輸入同輸出、不改傳進來的東西；講話總長不夠就回空清單。
"""
import collections
import math
import re

import roughcut

PAD = 0.15
LOW, HIGH = 0.6, 1.15
PAUSE = 0.5
OPEN = 14                      # 開頭只看前幾個字：講得快的人一「句」可以長到半分鐘，整句拿來看，每一段都會有問句、有數字
BREATH = 8.0                   # 一口氣講超過這麼久都沒停：照聽寫分的段再切小
VIEW = 45.0                    # 比前後各幾秒用的字
NEAR = 4.0                     # 換話題的位置只抓得到大概：差這幾秒以內都算
ASK = ('？', '?', '嗎', '呢', '怎麼', '為什麼', '如何', '什麼', '哪', '是不是')
DIGITS = set('0123456789零一二三四五六七八九十百千萬億兩')
FILL = re.compile(r'^(?:[啊欸誒嗯呃喔哦哇好]|ok|okay|well|so)[\s，,、]*', re.I)
FRESH = re.compile(r'(?:有|很多|好多|常常有)(?:人|網友|朋友|觀眾|客人|粉絲)|前[幾兩]天|昨天|上(?:個|禮拜|週|次)|有一?次|以前|之前我?還?[遇有]|最近|今天'
                   r'|大家|你們?(?:知道|有沒有|覺得)|我?跟(?:你們?|大家)(?:分享|[講說]一)|分享一|如何|怎麼|為什麼(?=.)(?!因為)|請問|接下來|第[一1]|(?:what|how|why|have you|did you|imagine|today|let me|first)\b', re.I)
ASKED = re.compile(r'(?:有|很多|好多)(?:人|網友|朋友|觀眾|客人|粉絲)|前[幾兩]天|昨天|請問|接下來|我?跟(?:你們?|大家)(?:分享|[講說]一)')      # 一段中間出現這種開頭＝講到別的事了
LEAN = re.compile(r'然後|所以|但|而且|還有|接著|因[為此]|不過|另外|那|可是|再來|對|不是|沒有|就|也|甚至|或者|結果|反正|而是|只是|至少|不然|要不然|後來|第[二三四五2-5]|才|都|最後|真的'
                  r'|為什麼|.{0,4}(?:這樣|那樣|這種|那種|這個|那個|這件|那件|剛剛|它|他|她)|(?:and|but|because|then|that|it|he|she|they)\b', re.I)
HANG = re.compile(r'(?:講到這個|[問跟]我講?說.{0,6}|(?:東西|意思|解讀|覺得)是這樣|[說講問那跟把被是在嗎呢?？]|因為|所以|然後|但是|可是|結果|為什麼|什麼|第.個|如果|而且|或者|還有|的時候|的話|\b(?:and|but|because|so|the|a|to|of))$', re.I)
RUDE = re.compile(r'他[媽妈](?![媽妈咪說叫問跟])的?|(?<![我們大姑阿舅乾奶媽妈])[媽妈]的(?!咪)|你[媽妈]的|幹[你您拎恁他譙]|操你|肏'
                  r'|(?<![能樹主骨才精公枝軀單苦實若相大])幹(?![嘛麻麼什啥部活線練事勁道員校掉得完架細])'
                  r'|靠[北腰邀夭么杯妖]|哭[夭爸]|[機雞][掰歪]|雞巴|[三殺啥]小(?![時孩朋])|龜兒子|王八蛋|混蛋|懶叫|婊子|賤人|狗娘養|去死'
                  r'|fuck\w*|\b(?:bull)?shit\w*|\bbitch\w*|\basshole\w*', re.I)


def opening(words, first, last):
    """一句話最前面的幾個字（到 OPEN 個字為止，不切斷詞）。"""
    out = ''
    for w in words[first:last + 1]:
        if out and len(out) + len(w['raw'].strip()) > OPEN:
            break
        out += w['raw'].strip()
    return out


def sentences(words):
    """roughcut 的句子；一口氣講太久都沒停的，照聽寫分的段再切小。"""
    out = []
    for first, last in roughcut.sentences(words):
        if words[last]['e'] - words[first]['s'] > BREATH:
            for i in range(first, last):
                if words[i + 1]['seg'] != words[i]['seg']:
                    out.append((first, i))
                    first = i + 1
        out.append((first, last))
    return out


def rude(words):
    """{詞的編號: 粗話}：粗話常被聽寫拆成兩三個詞，所以接起來找，再記在它碰到的第一個詞上。"""
    text, owner = '', []
    for i, w in enumerate(words):
        text += w['raw']
        owner += [i] * len(w['raw'])
    return {owner[m.start()]: m.group().strip() for m in RUDE.finditer(text)}


def lines(words):
    """詞 → 句：{first, last, s, e, text, open（最前面幾個字）, chars, before（前面停多久）, after（後面停多久）, done（有句尾標點）,
    fresh（像新的話題）, asked（像換了一件事）, lean（要靠前文）, hang（停在半路）, rude（粗話）}。"""
    out, bad = [], rude(words)
    for first, last in sentences(words):
        text = ''.join(w['raw'] for w in words[first:last + 1]).strip()
        head, plain = opening(words, first, last), text.rstrip(roughcut.STRIP.replace('?', '').replace('？', ''))
        start = FILL.sub('', head)
        fresh = bool(FRESH.match(start))
        out.append({'first': first, 'last': last, 's': words[first]['s'], 'e': words[last]['e'], 'text': text, 'open': head,
                    'chars': sum(len(w['text']) for w in words[first:last + 1]),
                    'before': roughcut.gaps(words, first)[0], 'after': roughcut.gaps(words, last)[1], 'done': words[last]['end'],
                    'fresh': fresh, 'asked': bool(ASKED.match(start)), 'lean': not fresh and bool(LEAN.match(start)), 'hang': bool(HANG.search(plain)),
                    'rude': [bad[i] for i in range(first, last + 1) if i in bad]})
    return out


def turns(rows):
    """每一句開頭的地方像不像換了話題（0～1，越大越像）：比前後各 VIEW 秒用的字（兩個字一組，到處都有的字不算數），
    比左右鄰近的地方更不像，就是換了。講話總長不到 VIEW 的三倍看不出來，全部給 0。"""
    n = len(rows)
    if n < 3 or rows[-1]['e'] - rows[0]['s'] < 3 * VIEW:
        return [0.0] * n
    bags, blocks = [], collections.defaultdict(set)
    for r in rows:
        text = ''.join(ch for ch in r['text'].lower() if ch not in roughcut.STRIP)
        bags.append(collections.Counter(text[k:k + 2] for k in range(len(text) - 1)))
        blocks[int(r['s'] // 20)] |= set(bags[-1])
    seen = collections.Counter(g for block in blocks.values() for g in block)
    weight = {g: math.log(len(blocks) / c) ** 2 for g, c in seen.items()}

    def size(bag):
        return math.sqrt(sum(v * v * weight[g] for g, v in bag.items()))

    same = [1.0] * n
    for i in range(1, n):
        left, right = collections.Counter(), collections.Counter()
        k = i - 1
        while k >= 0 and rows[i]['s'] - rows[k]['s'] <= VIEW:
            left.update(bags[k])
            k -= 1
        k = i
        while k < n and rows[k]['e'] - rows[i]['s'] <= VIEW:
            right.update(bags[k])
            k += 1
        whole = size(left) * size(right)
        same[i] = sum(v * right[g] * weight[g] for g, v in left.items() if g in right) / whole if whole else 1.0
    drop = [0.0] * n
    for i in range(1, n):
        before = max(same[k] for k in range(1, i + 1) if rows[i]['s'] - rows[k]['s'] <= VIEW)
        after = max(same[k] for k in range(i, n) if rows[k]['s'] - rows[i]['s'] <= VIEW)
        drop[i] = before + after - 2 * same[i]
    top = max(drop)
    return [d / top for d in drop] if top > 0 else drop


def judge(rows, i, j, want, typical, turn):
    """第 i～j 句這一段的分數和白話理由。turn＝turns(rows)。"""
    head, tail = rows[i], rows[j]
    dur = tail['e'] - head['s']
    chars = sum(r['chars'] for r in rows[i:j + 1])
    speech = sum(r['e'] - r['s'] for r in rows[i:j + 1])
    dense = min(1.0, (chars / dur) / (1.25 * typical)) if typical > 0 else 0.0
    score, why = 0.3 * dense, []
    if dense >= 0.8:
        why.append('講得密')
    if any(mark in head['open'] for mark in ASK):
        score += 0.15
        why.append('開頭是問句')
    if DIGITS & set(head['open']):
        score += 0.05
        why.append('開頭有數字')
    if '你' in head['open']:
        score += 0.05
        why.append('對著觀眾講')
    if head['fresh']:
        score += 0.2
        why.append('開頭像新的話題')
    if head['lean']:
        score -= 0.3
        why.append('開頭要靠前文才聽得懂（扣分）')
    if head['before'] >= PAUSE:
        score += 0.05
        why.append('開頭前有停頓')
    if tail['hang']:
        score -= 0.25
        why.append('結尾停在半路（扣分）')
    elif j + 1 < len(rows) and rows[j + 1]['lean'] and not tail['done']:
        score -= 0.1
        why.append('後面還接著講同一件事（扣分）')
    elif tail['done'] or tail['after'] >= PAUSE:
        score += 0.15
        why.append('結尾講完了' if tail['done'] else '結尾有停頓')

    def near(at):
        return max((turn[k] for k in range(len(rows)) if abs(rows[k]['s'] - at) <= NEAR), default=0.0)

    inside = max((turn[k] for k in range(i + 1, j + 1) if head['s'] + NEAR < rows[k]['s'] < tail['e'] - NEAR), default=0.0)
    if any(r['asked'] for r in rows[i + 1:j + 1]):
        inside = max(inside, 0.8)
    score += 0.2 * near(head['s']) + 0.15 * near(tail['e']) - 0.25 * inside
    if inside >= 0.6:
        why.append('中間可能換了話題（扣分）')
    quiet = max(0.0, 1 - speech / dur)
    score -= 0.3 * quiet
    if quiet >= 0.3:
        why.append('中間空白多（扣分）')
    score += 0.1 * max(0.0, 1 - abs(dur - want) / want)
    words = [w for r in rows[i:j + 1] for w in r['rude']]
    if words:
        why.append(f'有粗話 {len(words)} 處：' + '、'.join(dict.fromkeys(words)))
    return round(score, 4), why, len(words)


def pick(words, want=30.0, count=3):
    """words＝roughcut.words_of 的逐詞清單。回傳 [{first, last, s, e, seconds, score, why, rude（粗話幾處）, text（開頭）, tail（結尾）, full（整段的字）}]，
    乾淨的在前，再照分數高低。"""
    rows = lines(words)
    spoken = sum(r['e'] - r['s'] for r in rows)
    if not rows or spoken <= 0 or rows[-1]['e'] - rows[0]['s'] < LOW * want:
        return []
    typical, turn = sum(r['chars'] for r in rows) / spoken, turns(rows)
    found = []
    for i in range(len(rows)):
        for j in range(i, len(rows)):
            dur = rows[j]['e'] - rows[i]['s']
            if dur > HIGH * want:
                break
            if dur >= LOW * want:
                score, why, dirty = judge(rows, i, j, want, typical, turn)
                found.append((dirty > 0, -score, i, j, why, dirty))
    out, taken = [], []
    for _, negative, i, j, why, dirty in sorted(found, key=lambda f: f[:4]):
        if len(out) >= count:
            break
        if any(i <= b and a <= j for a, b in taken):
            continue
        taken.append((i, j))
        start = max(0.0, rows[i]['s'] - min(PAD, rows[i]['before'] / 2))
        end = rows[j]['e'] + min(PAD, rows[j]['after'] / 2)
        full = ''.join(w['raw'] for w in words[rows[i]['first']:rows[j]['last'] + 1]).strip()
        out.append({'first': rows[i]['first'], 'last': rows[j]['last'], 's': round(start, 3), 'e': round(end, 3), 'seconds': round(end - start, 1),
                    'score': -negative, 'why': why, 'rude': dirty, 'text': full[:24], 'tail': full[-24:], 'full': full})
    return out
