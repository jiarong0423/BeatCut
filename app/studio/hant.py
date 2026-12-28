"""聽寫出來是簡體時，換成台灣用的繁體。換字用 OpenCC（加裝自動上字幕時一起裝）；沒裝就照原樣，不擋人。
本來就是繁體的不碰：「皇后」「公里」這種字兩邊都有，硬換會換錯。"""
FIXES = (('幹淨', '乾淨'), ('臺', '台'))                                         # OpenCC 沒照顧到的，和台灣平常的寫法


def simplified(text):
    """有沒有只有簡體才用的字：簡體字集有、繁體字集沒有。"""
    def fits(char, name):
        try:
            return bool(char.encode(name))
        except UnicodeEncodeError:
            return False
    return any('\u4e00' <= c <= '\u9fff' and fits(c, 'gb2312') and not fits(c, 'big5') for c in text)


def converter():
    """回一個換字的函式；沒裝 OpenCC 就回 None。"""
    try:
        import opencc
    except ImportError:
        return None
    change = opencc.OpenCC('s2tw').convert

    def convert(text):
        out = change(text)
        for old, new in FIXES:
            out = out.replace(old, new)
        return out if len(out) == len(text) else ''.join(change(c)[:1] or c for c in text)          # 字數要一樣，時間才對得上
    return convert


class Taiwan:
    """一句一句換。一支影片裡出現過只有簡體才有的字，之後就都當簡體（「以后」這種單看分不出來）。"""

    def __init__(self, convert=None):
        self.convert, self.seen = convert or converter(), False

    def __call__(self, segment):
        self.seen = self.seen or simplified(segment['text'])
        if not self.seen or not self.convert:
            return segment
        words = segment.get('words') or []
        whole, at, out = self.convert(''.join(w[2] for w in words)), 0, []       # 整句一起換，才看得出是哪個詞
        for start, end, word in words:
            out.append([start, end, whole[at:at + len(word)]])
            at += len(word)
        return {**segment, 'text': self.convert(segment['text']), 'words': out}
