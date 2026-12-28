"""介面換語言：一張對照表 i18n/en.json（中文原文 → 英文），程式、存檔、判斷一律照中文原文走，只在送到畫面前換字。

頁面（page）：只換 ui.html 裡的字串和看得到的字，不動程式。資料（reply）：只換要給人看的欄位，檔名、專案名、逐字稿、字幕不動。
對照表的 {} 是會變的地方（例如「{} 不是圖」），英文照順序放回去；表裡沒有的照原文顯示，測試會擋下漏掉的。"""
import functools
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
HAN = re.compile('[\u3400-\u9fff]')
CJK = re.compile('[\u3000-\u303f\u3400-\u9fff\uff01-\uff5e]')
SHOWN = {'label', 'group', 'use', 'when', 'why', 'against', 'missing', 'note', 'notes', 'say', 'stage', 'message', 'error', 'fix', 'basis',
         'confidence', 'tags', 'skipped', 'done', 'warnings', 'plugin_errors', 'hint', 'trimmed', 'issues', 'detail'}
FIELDS = {'confidence': {'高': 'high'}}         # 同一個字在這個欄位要換別的說法


@functools.lru_cache(4)
def table(lang):
    path = HERE / 'i18n' / f'{lang}.json'
    return json.loads(path.read_text(encoding='utf-8')) if lang != 'zh' else {}


def choose(cookie, accept):
    """自己選過的先用（cookie）；沒選過就看瀏覽器：第一順位不是中文才給英文。不是瀏覽器（沒有這兩個標頭）一律中文。"""
    picked = re.search(r'(?:^|;\s*)lang=(zh|en)(?:;|$)', cookie or '')
    if picked:
        return picked[1]
    first = (accept or 'zh').split(',')[0].strip().lower()
    return 'zh' if first.startswith('zh') or first in ('', '*') else 'en'


# ── 一句話 ──────────────────────────────────────────
@functools.lru_cache(4)
def patterns(lang):
    """有 {} 的句子，字多的先比對。原文本來就有大括號的（{欄位: 值}）不算。"""
    rows = [(k, v) for k, v in table(lang).items() if '{}' in k] + [(k + '{}', v + '{}') for k, v in table(lang).items() if k.endswith('：') and HAN.search(k) and '{' not in k]
    rows.sort(key=lambda row: -len(row[0].replace('{}', '')))
    return [(re.compile('(.*?)'.join(re.escape(part) for part in k.split('{}')), re.S), v) for k, v in rows]


@functools.lru_cache(8192)
def text(lang, words, deep=0):
    known = table(lang)
    if not HAN.search(words) or words in known:
        return known.get(words, words)
    for shape, english in patterns(lang) if deep < 4 else ():
        found = shape.fullmatch(words)
        if found:
            slots = [text(lang, slot, deep + 1) for slot in found.groups()]
            for slot in slots:
                english = english.replace('{}', slot.replace('{}', '{\0}'), 1)
            return english.replace('{\0}', '{}')
    for mark in '；', '、', '＋':                          # 幾句串在一起的，一句一句換
        if mark in words:
            return known.get(mark, mark).join(text(lang, part, deep + 1) for part in words.split(mark))
    return words


# ── 資料 ──────────────────────────────────────────
def deep(lang, value, field=None):
    if isinstance(value, str):
        return FIELDS.get(field, {}).get(value) or text(lang, value)
    if isinstance(value, list):
        return [deep(lang, v, field) for v in value]
    if isinstance(value, dict):
        return {k: deep(lang, v, field) for k, v in value.items()}
    return value


def shown(lang, value):
    """一般回覆：只換 SHOWN 裡的欄位。"""
    if isinstance(value, dict):
        return {k: deep(lang, v, k) if k in SHOWN and not (k == 'say' and isinstance(v, str)) else shown(lang, v) for k, v in value.items()}
    return [shown(lang, v) for v in value] if isinstance(value, list) else value


def named(lang, row):
    """素材卡、音效自己有英文名的用它，沒有才查表。"""
    out = shown(lang, row)
    out['name'] = row.get('en') or text(lang, row['name'])
    if 'more' in row:                                  # 音效滑過去的說明：英文名和用途，中文的部分拿掉
        out['more'] = ' '.join(w for w in row['more'].split() if not HAN.search(w))
    if 'words' in row:                                 # 搜尋用的字：英文的用途和分類也找得到
        out['words'] = f"{row['words']} {out.get('use', '')} {out.get('group', '')}".lower()
    return out


def pairs(lang, rows):
    return [[row[0], text(lang, row[1]), *row[2:]] for row in rows]


def effect(lang, row):
    out = named(lang, row)
    out['also'] = pairs(lang, row.get('also', []))
    out['presets'] = [[text(lang, p[0]), *p[1:]] for p in row.get('presets', [])]
    out['fields'] = []
    for f in row.get('fields', []):
        f = dict(f, label=text(lang, f['label']))
        if 'options' in f:
            f['options'] = pairs(lang, f['options'])
        if f['type'] == 'text' and HAN.search(str(f['default'])):
            f['starter'] = text(lang, f['default'])        # 剛放上去時寫在畫面上的字；預設值本身不動，存檔才對得起來
        out['fields'].append(f)
    return out


def ready_made(lang, row):
    if row.get('mine'):
        return dict(row, group=text(lang, row['group']))
    out = named(lang, row)
    out['items'] = [dict(i, text=text(lang, i['text'])) if 'text' in i else i for i in row['items']]
    return out


def project(lang, got):
    kit = got['kit']
    shots = [dict(x, tag=text(lang, '重點')) if x.get('tag') == '重點' else x for x in got.get('shots', [])]      # 空白片的預設標籤；自己打的不換
    return dict(got, shots=shots, effects=[effect(lang, e) for e in got['effects']], templates=[ready_made(lang, t) for t in got['templates']],
                adjustments=[named(lang, a) for a in got['adjustments']], motions=[dict(m, name=text(lang, m['name'])) for m in got['motions']],
                asr=shown(lang, got['asr']), dubs=shown(lang, got['dubs']), voices=pairs(lang, got['voices']), fonts=pairs(lang, got['fonts']), substyles=pairs(lang, got['substyles']),
                plugin_errors=deep(lang, got['plugin_errors']),
                kit=dict(kit, sounds=[named(lang, s) for s in kit['sounds']], categories=pairs(lang, kit['categories']),
                         moments=[[text(lang, m[0]), *m[1:]] for m in kit['moments']]))


def reply(lang, path, got):
    if lang == 'zh' or not isinstance(got, dict) or path == '/api/state':
        return got
    if path == '/api/project' and 'effects' in got:
        return project(lang, got)
    if path == '/api/library' and 'sources' in got:
        return {'sources': [dict(s, name=text(lang, s['name']), items=s['items'] if s['key'] == 'mine' else [named(lang, i) for i in s['items']]) for s in got['sources']]}
    out = shown(lang, got)
    if path == '/api/checkup':
        out['rows'] = [named(lang, r) for r in got['rows']]
    if path == '/api/roughcut':                         # [起, 迄, 原因, 字]
        out['cuts'] = [[*c[:2], text(lang, c[2]), *c[3:]] for c in got.get('cuts', [])]
    if path == '/api/route':
        out['ranked'] = [named(lang, r) for r in got.get('ranked', [])]
    if path == '/api/density':
        out['notes'] = [dict(n, text=text(lang, n['text'])) if isinstance(n, dict) else text(lang, n) for n in got.get('notes', [])]
    return out


# ── 頁面 ──────────────────────────────────────────
def literals(js):
    """JS 裡每一段字串的位置 [(起, 迄, 引號)]，樣板字串只算 ${} 外面的字；註解和正規表示式跳過。"""
    out, n, size = [], 0, len(js)
    stack, depth = [], 0                              # 樣板字串裡的 ${ … }：記住外面那層大括號數
    regex = re.compile(r'/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*')
    before = re.compile(r'(?:[(,=:\[!&|?{};\n>]|\breturn)\s*$')

    def template(n):
        start = n
        while js[n] != '`':
            if js[n] == '\\':
                n += 2
            elif js.startswith('${', n):
                out.append((start, n, '`'))
                return n + 2, True
            else:
                n += 1
        out.append((start, n, '`'))
        return n + 1, False
    while n < size:
        c = js[n]
        if js.startswith('//', n):
            n = js.find('\n', n) if '\n' in js[n:] else size
        elif js.startswith('/*', n):
            n = js.index('*/', n) + 2
        elif c in '\'"':
            end = n + 1
            while js[end] != c:
                end += 2 if js[end] == '\\' else 1
            out.append((n + 1, end, c))
            n = end + 1
        elif c == '`':
            n, inside = template(n + 1)
            if inside:
                stack.append(depth)
                depth = 0
        elif c == '}' and stack and depth == 0:
            depth = stack.pop()
            n, inside = template(n + 1)
            if inside:
                stack.append(depth)
                depth = 0
        elif c == '/' and before.search(js[max(0, n - 12):n]) and regex.match(js, n):
            n = regex.match(js, n).end()
        else:
            depth += (c == '{') - (c == '}')
            n += 1
    return out


HTML_WORDS = re.compile(r'>([^<>]+)<|\b(?:title|placeholder|aria-label|data-tip|alt)="([^"]+)"')


def spots(page):
    """頁面上看得到的每一段字：[(起, 迄, 引號或 '' 或 '"')]，照位置排。"""
    cut = page.index('<script>') + 8
    end = page.index('</script>', cut)
    style = [m.span() for m in re.finditer(r'<style>.*?</style>|<!--.*?-->', page[:cut], re.S)]
    out = []
    for found in HTML_WORDS.finditer(page, 0, cut):
        group = 1 if found[1] is not None else 2
        if not any(a <= found.start() < b for a, b in style):
            out.append((*found.span(group), '' if group == 1 else '"'))
    return out + [(cut + a, cut + b, q) for a, b, q in literals(page[cut:end])]


def page(lang, source):
    if lang == 'zh':
        return source
    known, out, last = table(lang), [], 0
    for a, b, quote in spots(source):
        words = source[a:b]
        core = words if quote else words.strip()
        if core in known and CJK.search(core):
            english = known[core]
            if quote in ("'", '`'):
                english = english.replace(quote, '\\' + quote)
            elif quote == '"':
                english = english.replace('"', '&quot;' if a < source.index('<script>') else '\\"')
            out += [source[last:a], words.replace(core, english, 1)]
            last = b
    return ''.join(out + [source[last:]]).replace('<html lang="zh-Hant"', f'<html lang="{lang}"', 1)


def missing(lang, source):
    """頁面上還沒有英文的字（測試用）。"""
    known = table(lang)
    return sorted({source[a:b] if q else source[a:b].strip() for a, b, q in spots(source)
                   if HAN.search(source[a:b]) and (source[a:b] if q else source[a:b].strip()) not in known})
