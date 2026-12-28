"""詞庫：聽寫常寫錯的專有名詞（人名、品牌、術語），存一次，之後每支片的字幕照著換。純函式，不讀檔、不改任何東西。

詞庫＝[[聽寫出來的寫法, 正確的寫法]]。文字格式一行一組：「克勞德=Claude」。
規則：長的先比（「克勞德扣」先於「克勞德」）；一個位置只換一次，換完的字不會再被別組換（不會連鎖）；英文不分大小寫；
換完一行放不下的那一句不換，回報句數。
不變量（test_glossary.py）：沒對到的句子原樣；時間不動、句數不變；套兩次和套一次一樣（正確寫法裡含聽寫寫法也一樣：「話=話語」不會變「話語語」）；
  同輸入同輸出、不改傳進來的東西；格式不對的行會說第幾行。
"""
import re

MAX_PAIRS, MAX_WORD = 500, 40


def parse(text):
    """文字 → [[聽寫寫法, 正確寫法]]。空行跳過；格式不對就說第幾行。同一個聽寫寫法後面的蓋掉前面的。"""
    pairs = {}
    for number, line in enumerate(str(text or '').splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        heard, mark, right = line.replace('＝', '=').partition('=')
        heard, right = heard.strip(), right.strip()
        if not mark or not heard or not right:
            raise ValueError(f'詞庫第 {number} 行要寫成「聽寫出來的=正確的」')
        if len(heard) > MAX_WORD or len(right) > MAX_WORD:
            raise ValueError(f'詞庫第 {number} 行太長（一個詞最多 {MAX_WORD} 個字）')
        pairs[heard.lower()] = [heard, right]
    if len(pairs) > MAX_PAIRS:
        raise ValueError(f'詞庫最多 {MAX_PAIRS} 組')
    return list(pairs.values())


def to_text(pairs):
    return ''.join(f'{heard}={right}\n' for heard, right in pairs)


def clean(pairs):
    """檢查存檔讀回來的詞庫；壞掉的列跳過。"""
    out = []
    for row in pairs if isinstance(pairs, list) else []:
        if isinstance(row, (list, tuple)) and len(row) == 2 and all(isinstance(v, str) and 0 < len(v.strip()) <= MAX_WORD for v in row):
            out.append([row[0].strip(), row[1].strip()])
    return out[:MAX_PAIRS]


def fix(text, pairs):
    """一句字照詞庫換：回傳 (新的字, 換了幾處)。"""
    if not pairs:
        return text, 0
    table = {heard.lower(): right for heard, right in pairs}
    pattern = re.compile('|'.join(re.escape(h) for h in sorted(table, key=len, reverse=True)), re.IGNORECASE)
    count = 0

    def swap(found):
        nonlocal count
        heard, right = found.group(0), table[found.group(0).lower()]
        if heard == right:
            return right
        low, spot = right.lower(), -1
        while (spot := low.find(heard.lower(), spot + 1)) >= 0:      # 這個位置已經是正確寫法的一部分（「話」在「話語」裡）：不再換
            if text[max(0, found.start() - spot):found.start() - spot + len(right)] == right and found.start() >= spot:
                return heard
        count += 1
        return right
    return pattern.sub(swap, text), count


def apply(rows, pairs, fits=None):
    """字幕 [[起格, 迄格, 字]] 照詞庫換。回傳 {'rows': 新的字幕, 'changed': 換了幾句, 'swaps': 換了幾處, 'skipped': 換完放不下所以沒換的句數}。"""
    out, changed, swaps, skipped = [], 0, 0, 0
    for start, end, text in rows:
        new, count = fix(text, pairs)
        if count and fits and not fits(new):
            skipped += 1
            new, count = text, 0
        out.append([start, end, new])
        changed += 1 if count else 0
        swaps += count
    return {'rows': out, 'changed': changed, 'swaps': swaps, 'skipped': skipped}
