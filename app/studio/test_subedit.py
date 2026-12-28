#!/usr/bin/env python3
"""字幕細修（分行、合行、挪詞）的不變量（純函式，不讀專案、不出片）。"""
import copy
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import subedit as s

ROWS = [[15, 108, '大家好今天要講剪片'], [150, 204, '第一步驟是匯入'], [240, 300, '然後按聽寫'], [330, 420, 'open the app'], [420, 480, 'and export']]
VOCAB = ['大家好', '今天', '要講', '剪片', '第一', '步驟', '匯入', '然後', '聽寫']


def starts(text):
    """測試用的斷詞：詞表裡的詞整個算一個詞，英文照空白分，其他一個字一個詞。"""
    out, k = set(), 0
    while k < len(text):
        if text[k] == ' ':
            k += 1
            continue
        out.add(k)
        word = next((w for w in VOCAB if text.startswith(w, k)), None)
        if word:
            k += len(word)
        elif text[k].isascii():
            while k < len(text) and text[k] != ' ':
                k += 1
        else:
            k += 1
    return out


def fits(text):
    return len(text) <= 18


def ordered(rows, length=600):
    last = 0
    for a, b, text in rows:
        if not (last <= a and b - a >= s.MIN and b <= length and text.strip()):
            return False
        last = b
    return True


class Invariants(unittest.TestCase):
    def check(self, before, after, i, pair=2):
        """共同的不變量：照順序不重疊、字一個不多一個不少、其他句原樣、被動到的那幾句起訖不變。"""
        self.assertTrue(ordered(after), after)
        self.assertEqual(s.letters(after), s.letters(before))
        grew = len(after) - len(before)
        self.assertEqual(after[:i], before[:i])
        self.assertEqual(after[i + pair + grew:], before[i + pair:])
        self.assertEqual(after[i][0], before[i][0])
        self.assertEqual(after[i + pair + grew - 1][1], before[i + pair - 1][1])

    def test_split_at_the_cursor(self):
        got = s.split(ROWS, 0, 3)
        self.assertEqual(got[:2], [[15, 46, '大家好'], [46, 108, '今天要講剪片']])                # 時間照字數比例：3/9
        self.check(ROWS, got, 0, pair=1)
        self.assertEqual(len(got), len(ROWS) + 1)

    def test_split_without_a_cursor_picks_the_word_edge_nearest_the_middle(self):
        self.assertEqual([r[2] for r in s.split(ROWS, 0, None, starts)[:2]], ['大家好今天', '要講剪片'])
        self.assertEqual([r[2] for r in s.split(ROWS, 3, None, starts)[3:5]], ['open', 'the app'])   # 英文切在空白，不留頭尾空白
        self.assertEqual([r[2] for r in s.split(ROWS, 2, None)[2:4]], ['然後', '按聽寫'])            # 沒有斷詞：切正中間

    def test_split_uses_the_spoken_time_when_the_words_still_match(self):
        chars = [(c, 0.5 + 0.3 * k, 0.8 + 0.3 * k, k == 0) for k, c in enumerate('大家好今天要講剪片。')]
        got = s.split(ROWS, 0, 3, times=s.char_clock(chars, 30))
        self.assertEqual(got[0][1], round((0.5 + 0.3 * 3) * 30))                                   # 「今」開始講的那一格
        self.assertEqual(got[1][0], got[0][1])                                                      # 中間沒停頓：接在同一格
        edited = [[15, 108, '大家好今天要講影片']] + ROWS[1:]                                       # 字被改過：對不上，退回照比例
        self.assertEqual(s.split(edited, 0, 3, times=s.char_clock(chars, 30))[0][1], 46)
        comma = [[15, 108, '大家好，今天要講剪片']] + ROWS[1:]                                      # 自己加的標點不影響對時間
        self.assertEqual(s.split(comma, 0, 4, times=s.char_clock(chars, 30))[:2], [[15, 42, '大家好，'], [42, 108, '今天要講剪片']])

    def test_a_pause_between_sentences_is_not_covered_and_a_round_trip_is_exact(self):
        said = [('第一', 5.0), ('步驟', 5.4), ('是', 5.8), ('匯入', 6.0), ('。', 6.4), ('然後', 8.0), ('按', 8.4), ('聽寫', 8.6), ('。', 9.0)]
        chars = [(c, t + 0.2 * k, t + 0.2 * (k + 1), False) for word, t in said for k, c in enumerate(word)]
        clock = s.char_clock(chars, 30, hold=12)
        rows = [[150, 210, '第一步驟是匯入'], [240, 282, '然後按聽寫']]                              # 兩句中間停了 1 秒多；句號的時間算在「入」
        down = s.move_word(rows, 0, 'down', starts, fits, clock)
        self.assertEqual(down, [[150, 180, '第一步驟是'], [180, 282, '匯入然後按聽寫']])
        self.assertEqual(s.move_word(down, 0, 'up', starts, fits, clock), rows)                     # 挪回來：停頓還是空著，時間和原本一樣
        up = s.move_word(rows, 0, 'up', starts, fits, clock)
        self.assertEqual(up, [[150, 252, '第一步驟是匯入然後'], [252, 282, '按聽寫']])
        self.assertEqual(s.move_word(up, 0, 'down', starts, fits, clock), rows)
        whole = s.merge(rows, 0, fits)
        self.assertEqual(s.split(whole, 0, 7, starts, clock), rows)                                 # 合併再照原來的地方分開＝原樣

    def test_merge_joins_two_lines_and_keeps_the_outer_times(self):
        got = s.merge(ROWS, 1, fits)
        self.assertEqual(got[1], [150, 300, '第一步驟是匯入然後按聽寫'])
        self.check(ROWS, got, 1)
        self.assertEqual(s.merge(ROWS, 3)[3], [330, 480, 'open the app and export'])               # 英文中間補空白
        with self.assertRaises(ValueError):
            s.merge(ROWS, 3, fits)                                                                  # 23 個字元：放不下
        with self.assertRaises(ValueError):
            s.merge(ROWS, 4, fits)                                                                  # 最後一句

    def test_split_then_merge_is_where_we_started(self):
        rng = random.Random(4)
        for _ in range(200):
            i = rng.randrange(len(ROWS))
            at = rng.randrange(1, len(ROWS[i][2]))
            try:
                cut = s.split(ROWS, i, at)
            except ValueError:
                continue
            self.check(ROWS, cut, i, pair=1)
            back = s.merge(cut, i)
            self.assertEqual([[a, b, ''.join(t.split())] for a, b, t in back], [[a, b, ''.join(t.split())] for a, b, t in ROWS])

    def test_last_word_moves_down_and_first_word_moves_up(self):
        down = s.move_word(ROWS, 1, 'down', starts, fits)
        self.assertEqual([r[2] for r in down[1:3]], ['第一步驟是', '匯入然後按聽寫'])
        self.assertEqual((down[1][0], down[2][1], down[1][1], down[2][0]), (150, 300, down[1][1], down[1][1]))   # 接在同一格
        self.assertTrue(150 < down[1][1] < 204)
        self.check(ROWS, down, 1)
        up = s.move_word(ROWS, 1, 'up', starts, fits)
        self.assertEqual([r[2] for r in up[1:3]], ['第一步驟是匯入然後', '按聽寫'])
        self.assertTrue(240 < up[1][1] == up[2][0] < 300)
        self.check(ROWS, up, 1)
        back = s.move_word(down, 1, 'up', starts, fits)                                             # 挪下去再挪回來：字回到原位
        self.assertEqual([r[2] for r in back], [r[2] for r in ROWS])

    def test_moving_a_word_is_refused_when_it_cannot_work(self):
        one = [[0, 60, '好'], [60, 120, '今天要講']]
        with self.assertRaises(ValueError):
            s.move_word(one, 0, 'down', starts, fits)                                               # 只剩一個詞
        with self.assertRaises(ValueError):
            s.move_word([[0, 60, '今天要講'], [60, 120, '好']], 0, 'up', starts, fits)
        with self.assertRaises(ValueError):
            s.move_word(ROWS, 4, 'down', starts, fits)                                              # 最後一句沒有下一句
        with self.assertRaises(ValueError):
            s.move_word(ROWS, 0, 'sideways', starts, fits)
        long = [[0, 60, '這一句本來就已經很長很長很長很長了喔'], [60, 120, '再加兩個字']]
        with self.assertRaises(ValueError):
            s.move_word(long, 0, 'up', starts, fits)                                                # 挪過來放不下
        with self.assertRaises(ValueError):
            s.move_word([[0, 5, '今天要講'], [60, 120, '剪片']], 0, 'down', starts, fits)             # 太短

    def test_split_is_refused_when_it_cannot_work(self):
        for i, at in [(0, 0), (0, 9), (0, -1), (0, True), (0, '3'), (9, 1), (-1, 1)]:
            with self.assertRaises(ValueError):
                s.split(ROWS, i, at)
        with self.assertRaises(ValueError):
            s.split([[0, 60, '好']], 0)
        with self.assertRaises(ValueError):
            s.split([[0, 5, '今天要講']], 0, 2)                                                      # 5 格分不成兩句
        with self.assertRaises(ValueError):
            s.split([[0, 60, '今天 ']], 0, 2)                                                        # 切完一邊是空的
        with self.assertRaises(ValueError):
            s.apply(ROWS, 'explode', 0)

    def test_random_edits_keep_every_invariant(self):
        rng = random.Random(8)
        rows = copy.deepcopy(ROWS)
        for _ in range(600):
            i = rng.randrange(len(rows))
            op = rng.choice(['split', 'merge', 'down', 'up'])
            before = copy.deepcopy(rows)
            try:
                after = s.apply(rows, op, i, None if rng.random() < 0.5 or op != 'split' else rng.randrange(0, len(rows[i][2]) + 1), starts, fits)
            except ValueError:
                self.assertEqual(rows, before)
                continue
            self.assertEqual(rows, before)                                                          # 不改傳進來的
            self.assertTrue(ordered(after), (op, i, after))
            self.assertEqual(s.letters(after), s.letters(before))
            self.assertEqual((after[0][0], after[-1][1]), (before[0][0], before[-1][1]))
            self.assertTrue(all(fits(r[2]) for r in after) or not all(fits(r[2]) for r in before))
            self.assertEqual(s.apply(rows, op, i, None, starts, fits) if op != 'split' else after, after)   # 同輸入同輸出
            rows = after


class CutLines(unittest.TestCase):
    """一句字幕被剪到只剩一部分：只顯示還講得到的字。"""

    def clock(self, a, b, text):                       # 每個字 10 格，照順序排
        return [[a + 10 * k, a + 10 * k + 10] for k in range(len(text))]

    def test_whole_line_is_untouched(self):
        self.assertEqual(s.kept_chars(0, 80, 'ABCD EFGH', 0, 80), [True] * 9)
        self.assertEqual(s.shown('用 app 剪', [True] * 6), '用 app 剪')

    def test_cut_at_a_word_edge_drops_exactly_those_words(self):
        text = '的開始就居家令開始之後'
        keep = s.kept_chars(0, 110, text, 0, 60, self.clock)
        self.assertEqual(s.shown(text, keep), '的開始就居家')
        self.assertEqual(s.shown(text, s.kept_chars(0, 110, text, 60, 110, self.clock)), '令開始之後')

    def test_every_letter_lands_in_exactly_one_piece(self):
        rng = random.Random(7)
        for _ in range(300):
            text = ''.join(rng.choice('甲乙丙丁戊己庚辛壬癸 ab12') for _ in range(rng.randint(1, 24))).strip() or '甲'
            a = rng.randint(0, 50)
            b = a + rng.randint(len(text), 300)
            cuts = sorted({a, b, *(rng.randint(a, b) for _ in range(rng.randint(0, 4)))})
            times = self.clock if rng.random() < 0.5 else None
            pieces = [s.kept_chars(a, b, text, lo, hi, times) for lo, hi in zip(cuts, cuts[1:])]
            for k, char in enumerate(text):
                self.assertEqual(sum(p[k] for p in pieces), 1, (text, cuts, k))          # 不多不少
            merged = [any(p[k] for p in pieces) for k in range(len(text))]
            self.assertEqual(s.shown(text, merged), text)                               # 接回去＝原樣

    def test_trimming_a_pause_never_drops_a_spoken_word(self):
        """直播片找到的：聽寫把停頓算進「100」（中間停兩秒才講完），剪掉停頓後字幕變成「一年要 億台幣」。"""
        text, spans = '要100億', [[0, 10], [10, 35], [35, 60], [60, 85], [85, 95]]
        times, pieces = (lambda a, b, line: spans), [(0, 14), (68, 95)]
        keeps = [s.kept_chars(0, 95, text, lo, hi, times, pieces) for lo, hi in pieces]
        self.assertEqual([s.shown(text, k) for k in keeps], ['要', '100億'])
        self.assertEqual([s.shown(text, s.kept_chars(0, 95, text, lo, hi, times)) for lo, hi in pieces], ['要', '億'])   # 修之前
        text, spans = '創業成功', [[0, 19], [19, 24], [24, 31], [31, 42]]
        self.assertEqual(s.shown(text, s.kept_chars(0, 42, text, 11, 42, times, [(11, 42)])), '創業成功')
        self.assertEqual(s.shown(text, s.kept_chars(0, 42, text, 16, 42, times, [(16, 42)])), '業成功')             # 只剩 3 格：真的剪掉了
        self.assertEqual(s.shown('甲乙 丙丁', [True, True, False, True, True]), '甲乙 丙丁')
        rng = random.Random(3)
        for _ in range(300):                                                            # 一個字最多出現在一段
            text = ''.join(rng.choice('甲乙丙丁戊己 ab12') for _ in range(rng.randint(1, 20))).strip() or '甲'
            cuts = sorted(rng.sample(range(0, 10 * len(text) + 20), 6))
            pieces = list(zip(cuts[::2], cuts[1::2]))
            keeps = [s.kept_chars(0, 10 * len(text), text, lo, hi, self.clock, pieces) for lo, hi in pieces]
            whole = [k for k in keeps if all(k)]
            if not whole:
                self.assertTrue(all(sum(k[n] for k in keeps) <= 1 for n in range(len(text))), (text, pieces))

    def test_word_times_are_pulled_out_of_the_pause(self):
        words = [[5.0, 5.6, '可是'], [5.6, 6.5, '在'], [8.0, 10.0, '一百'], [12.0, 12.4, '嗯']]
        quiet = [[150, 162], [183, 200], [260, 290], [350, 380]]
        out = s.tighten([{'s': 5, 'e': 13, 'text': '', 'words': words}], quiet, 30)[0]['words']
        self.assertEqual([[round(a * 30), round(b * 30)] for a, b, _ in out], [[162, 168], [168, 183], [240, 300], [360, 372]])
        self.assertEqual(words[0], [5.0, 5.6, '可是'])                                  # 原本的逐詞稿不動

    def test_english_words_are_never_split(self):
        text = 'open the app now'
        for lo in range(0, 160, 7):
            piece = s.shown(text, s.kept_chars(0, 160, text, lo, 160))
            self.assertTrue(set(piece.split()) <= set(text.split()), piece)

    def test_edited_text_falls_back_to_even_spacing(self):
        keep = s.kept_chars(0, 100, '甲乙丙丁戊己庚辛壬癸', 0, 40, lambda a, b, text: None)
        self.assertEqual(s.shown('甲乙丙丁戊己庚辛壬癸', keep), '甲乙丙丁')

    SAID = [('那', 52.48, 52.84), ('你', 52.84, 53.0), ('永', 53.0, 53.2), ('遠', 53.2, 53.32), ('都', 53.32, 53.5), ('沒有', 53.5, 53.8),
            ('真', 53.8, 54.44), ('正', 54.44, 54.58), ('的', 54.58, 54.7), ('逃', 54.7, 54.9), ('出去', 54.9, 55.24)]

    def said_chars(self):                              # 和 captions.characters 一樣：一個詞裡的字平均分時間
        return [(c, a + (b - a) * k / len(word), a + (b - a) * (k + 1) / len(word), False) for word, a, b in self.SAID for k, c in enumerate(word)]

    def test_a_hand_edited_line_still_keeps_every_word_that_is_spoken(self):
        """真影片找到的：逐詞稿聽成「逃」、字幕手改成「踏」，剪掉「真正的逃」（1614～1647 格）後，還講得到的「有」不能跟著不見。"""
        text, strict, loose = '那你永遠都沒有真正的踏出去', s.char_clock(self.said_chars(), 30), s.char_clock(self.said_chars(), 30, loose=True)
        self.assertIsNone(strict(1575, 1658, text))                                    # 分行、挪詞用的那一種：照舊對不上
        spans = loose(1575, 1658, text)
        self.assertEqual(spans[10], [round(54.7 * 30), 1647])                           # 「踏」用「逃」講的時間
        self.assertEqual(spans[:10] + spans[11:], strict(1575, 1658, text.replace('踏', '逃'))[:10] + strict(1575, 1658, text.replace('踏', '逃'))[11:])
        before = s.shown(text, s.kept_chars(1575, 1658, text, 1575, 1614, loose))
        after = s.shown(text, s.kept_chars(1575, 1658, text, 1647, 1658, loose))
        self.assertEqual([before, after], ['那你永遠都沒有', '出去'])
        self.assertEqual(s.shown(text, s.kept_chars(1575, 1658, text, 1575, 1614, strict)), '那你永遠都沒')   # 修之前：少一個「有」

    def test_edited_letters_sit_between_their_unedited_neighbours(self):
        loose = s.char_clock(self.said_chars(), 30, loose=True)
        exact = dict(zip('那你永遠都沒有真正的逃出去', loose(1575, 1658, '那你永遠都沒有真正的逃出去')))
        for text in ('那你永遠都沒有真正的踏了出去',          # 改一個字、多一個字
                     '那你永遠都沒真正的逃出去',              # 少一個字
                     '你就永遠都沒有真的的逃出去啊',          # 開頭、中間、結尾都改
                     '那你永遠都沒有，真正的踏出去！'):       # 自己加的標點
            spans = loose(1575, 1658, text)
            self.assertEqual(len(spans), len(text))
            bare = [k for k, c in enumerate(text) if c not in s.SKIP]
            starts = [spans[k][0] for k in bare]
            self.assertEqual(starts, sorted(starts), text)                              # 時間照字的順序，不往回走
            self.assertTrue(all(a <= b for a, b in spans), text)
            same = [c for c in text if c in exact and text.count(c) == 1]
            self.assertGreaterEqual(len(same), len(bare) - 4, text)
            for c in same:
                if c not in '的真':                                                     # 第三句把「真正的」改成「真的的」：這幾個字對到哪一個不一定
                    self.assertEqual(spans[text.index(c)], exact[c], (text, c))         # 沒改到的字：時間和原本一模一樣
            pieces = [s.kept_chars(1575, 1658, text, lo, hi, loose) for lo, hi in ((1575, 1614), (1614, 1647), (1647, 1658))]
            self.assertTrue(all(sum(p[k] for p in pieces) == 1 for k in range(len(text))), text)   # 每個字剛好落在一段

    def test_a_rewritten_line_still_falls_back_to_even_spacing(self):
        loose = s.char_clock(self.said_chars(), 30, loose=True)
        self.assertIsNone(loose(1575, 1658, '完全是另外一句話'))                          # 對得上的不到一半
        self.assertIsNone(loose(1575, 1658, '，！'))
        whole = '那你永遠都沒有真正的逃出去'
        self.assertEqual(loose(1575, 1658, whole), s.char_clock(self.said_chars(), 30)(1575, 1658, whole))   # 沒改過：兩種一樣


if __name__ == '__main__':
    unittest.main(verbosity=1)
