#!/usr/bin/env python3
"""刪字等於剪片的不變量（純函式，不讀專案、不出片）。"""
import copy
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cutlist
import roughcut
import textcut as t

FPS = 30
UNITS = [{'u': 'v:a.mp4', 'len': 900, 'card': False, 'footage': 'a.mp4'}, {'u': 'v:b.mp4', 'len': 600, 'card': False, 'footage': 'b.mp4'}]
WHOLE = [('v:a.mp4', 0, 900, 1.0), ('v:b.mp4', 0, 600, 1.0)]
SEGMENTS = [{'words': [[0.50, 0.90, '大家'], [0.90, 1.30, '好'], [1.60, 1.90, '嗯'], [2.20, 2.60, '今天'], [2.60, 3.10, '要講'],
                       [3.10, 3.60, '剪片。'], [5.00, 5.40, '第一'], [5.40, 5.80, '步驟'], [5.80, 6.30, '是'], [6.30, 6.80, '匯入。'],
                       [8.00, 8.40, '第一'], [8.40, 8.80, '步驟'], [8.80, 9.30, '是'], [9.30, 9.90, '匯入素材。'],
                       [12.0, 12.5, '然後'], [12.5, 13.0, '按'], [13.0, 13.6, '聽寫。']]}]
WORDS = roughcut.words_of(SEGMENTS)
N = len(WORDS)


def joined(clips):
    out = []
    for name, a, b, speed in clips:
        if out and out[-1][0] == name and out[-1][2] == a and out[-1][3] == speed:
            out[-1] = (name, out[-1][1], b, speed)
        else:
            out.append((name, a, b, speed))
    return out


def look(clips, rows=None):
    rows = cutlist.listing(clips, UNITS)['rows'] if rows is None else rows
    return t.view(clips, UNITS, {'v:a.mp4': WORDS}, rows, FPS)[0]


def states(clips):
    return ['kept' if w['s'] is not None else 'cut' if w['cut'] else 'lost' for w in look(clips)['words']]


class Invariants(unittest.TestCase):
    def test_untouched_film_keeps_every_word_in_order(self):
        got = look(WHOLE)
        self.assertEqual((got['kept'], got['gone'], got['name']), (N, 0, 'a.mp4'))
        self.assertEqual([w['t'] for w in got['words']], [w['raw'] for w in WORDS])
        self.assertEqual([w['s'] for w in got['words']], [round(w['s'], 3) for w in WORDS])     # 沒剪過：成片時間＝原片時間
        self.assertTrue(all(w['d'] > 0 and w['cut'] is None for w in got['words']))
        self.assertEqual([w['i'] for w in got['words'] if w['end']], [5, 9, 13, 16])            # 句尾
        self.assertEqual({w['t']: w['hint'] for w in got['words'] if w['hint']},
                         {'嗯': '贅字', '第一': '重講', '步驟': '重講', '是': '重講', '匯入。': '重講'})
        self.assertEqual(t.view(WHOLE, UNITS, {}, []), [])                                       # 沒聽寫：沒有逐詞稿

    def test_every_range_of_words_ends_up_cut_and_nothing_else_changes(self):
        for first in range(N):
            for last in range(first, N):
                after, (f0, f1) = t.cut_words(WHOLE, UNITS, 'v:a.mp4', WORDS, first, last, FPS)
                self.assertGreaterEqual(f1 - f0, t.MIN_CLIP)
                self.assertTrue(0 <= f0 < f1 <= 900)
                want = ['cut' if first <= i <= last else 'kept' for i in range(N)]
                self.assertEqual(states(after), want, (first, last))
                self.assertEqual([c for c in after if c[0] != 'v:a.mp4'], [('v:b.mp4', 0, 600, 1.0)])   # 別支影片不動
                for i, w in enumerate(WORDS):                         # 留下來的字一格都沒被吃
                    if not first <= i <= last:
                        self.assertFalse(w['s'] * FPS < f1 and f0 < w['e'] * FPS, (first, last, i))

    def test_cut_then_restore_gives_the_same_film_back(self):
        rng = random.Random(3)
        for _ in range(200):
            first = rng.randrange(N)
            last = rng.randrange(first, N)
            after, _ = t.cut_words(WHOLE, UNITS, 'v:a.mp4', WORDS, first, last, FPS)
            now = after
            for row in cutlist.listing(after, UNITS)['rows']:
                now = cutlist.restore(now, UNITS, row['unit'], row['a'], row['b'])
            self.assertEqual(joined(now), WHOLE)

    def test_cut_words_point_at_the_cut_that_brings_them_back(self):
        after, (f0, f1) = t.cut_words(WHOLE, UNITS, 'v:a.mp4', WORDS, 6, 9, FPS)                # 第一次的「第一步驟是匯入。」
        got = look(after)
        gone = [w for w in got['words'] if w['s'] is None]
        self.assertEqual([w['t'] for w in gone], ['第一', '步驟', '是', '匯入。'])
        self.assertEqual({tuple(w['cut']) for w in gone}, {(f0, f1)})
        back = cutlist.restore(after, UNITS, 'v:a.mp4', *gone[0]['cut'])
        self.assertEqual(joined(back), WHOLE)
        self.assertEqual((got['kept'], got['gone']), (N - 4, 4))

    def test_words_after_a_cut_move_earlier_by_exactly_the_cut(self):
        before = look(WHOLE)['words']
        after_clips, (f0, f1) = t.cut_words(WHOLE, UNITS, 'v:a.mp4', WORDS, 2, 2, FPS)           # 剪掉「嗯」
        after = look(after_clips)['words']
        for old, new in zip(before, after):
            if new['s'] is None:
                continue
            shift = (f1 - f0) / FPS if old['a'] >= f1 else 0
            self.assertAlmostEqual(new['s'], old['s'] - shift, places=2)

    def test_speed_and_order_change_where_a_word_lands(self):
        clips = [('v:b.mp4', 0, 600, 1.0), ('v:a.mp4', 0, 300, 2.0), ('v:a.mp4', 300, 900, 1.0)]
        got = look(clips)['words']
        self.assertEqual(got[0]['s'], round(20 + 0.5 / 2, 3))                                    # b 20 秒之後，兩倍速
        self.assertEqual(got[0]['d'], round(0.4 / 2, 3))
        self.assertEqual(got[-1]['s'], round(20 + 5 + (13.0 - 10.0), 3))                         # 第二段原速
        self.assertEqual(states(clips), ['kept'] * N)

    def test_carve_keeps_everything_else_as_it_was(self):
        rng = random.Random(9)
        for _ in range(300):
            marks = sorted(rng.sample(range(3, 897, 3), rng.randint(1, 8)))
            edges = [0] + marks + [900]
            clips = [('v:a.mp4', a, b, rng.choice([1.0, 0.5, 2.0])) for a, b in zip(edges, edges[1:]) if rng.random() < 0.7]
            clips = clips + [('v:b.mp4', 0, 600, 1.0)]
            rng.shuffle(clips)
            f0 = rng.randrange(0, 890)
            f1 = rng.randrange(f0 + 3, 901)
            kept = copy.deepcopy(clips)
            after = t.carve(clips, 'v:a.mp4', f0, f1)
            self.assertEqual(clips, kept)                                                         # 不改傳進來的
            self.assertFalse(any(n == 'v:a.mp4' and a < f1 and f0 < b for n, a, b, _ in after))   # 那一段真的沒了
            self.assertTrue(all(b - a >= t.MIN_CLIP for _, a, b, _ in after))
            outside = [c for c in clips if c[0] != 'v:a.mp4' or c[2] <= f0 or c[1] >= f1]
            self.assertEqual([c for c in after if c in outside], outside)                         # 沒碰到的片段原樣、原順序
            for n, a, b, speed in after:                                                          # 剩下的都來自原本的片段、速度不變
                self.assertTrue(any(n == m and x <= a and b <= y and speed == v for m, x, y, v in clips))

    def test_deleting_everything_is_refused(self):
        only = [('v:a.mp4', 15, 40, 1.0)]
        with self.assertRaises(ValueError):
            t.carve(only, 'v:a.mp4', 0, 900)
        with self.assertRaises(ValueError):
            t.cut_words(only, UNITS, 'v:a.mp4', WORDS, 0, 1, FPS)                                 # 「大家好」就是全部了
        after, _ = t.cut_words(WHOLE, UNITS, 'v:a.mp4', WORDS, 0, N - 1, FPS)                     # 整份逐詞稿刪光：片頭片尾沒字的還在
        self.assertTrue(any(n == 'v:a.mp4' for n, *_ in after))

    def test_bad_requests_are_refused(self):
        for first, last in [(-1, 2), (3, 2), (0, N), (True, 2), ('0', 2), (None, None)]:
            with self.assertRaises(ValueError):
                t.cut_words(WHOLE, UNITS, 'v:a.mp4', WORDS, first, last, FPS)
        with self.assertRaises(ValueError):
            t.cut_words(WHOLE, UNITS, 'v:nope.mp4', WORDS, 0, 1, FPS)
        once, _ = t.cut_words(WHOLE, UNITS, 'v:a.mp4', WORDS, 2, 2, FPS)
        with self.assertRaises(ValueError):
            t.cut_words(once, UNITS, 'v:a.mp4', WORDS, 2, 2, FPS)                                 # 已經剪掉了

    def test_a_deleted_sentence_leaves_a_breath_but_a_filler_is_joined_tight(self):
        f0, f1 = t.word_range(WORDS, 6, 9, FPS, 900)                                              # 整句「第一步驟是匯入。」
        left = (f0 / FPS - WORDS[5]['e']) + (WORDS[10]['s'] - f1 / FPS)                           # 前後兩句之間剩多久
        self.assertTrue(t.BREATH - 1e-6 <= left <= t.BREATH + 2 / FPS, left)
        self.assertEqual(t.word_range(WORDS, 2, 2, FPS, 900), roughcut.span(WORDS, 2, 2, FPS, 900))   # 句子中間的「嗯」：跟剪贅字一樣
        f0, f1 = t.word_range(WORDS, 6, 6, FPS, 900)                                              # 只刪句首的「第一」：後面緊接著字，一口氣全留在前面
        self.assertEqual(f1, round(WORDS[7]['s'] * FPS))
        self.assertTrue(t.BREATH - 1e-6 <= f0 / FPS - WORDS[5]['e'] <= t.BREATH + 1 / FPS)
        tight = roughcut.words_of([{'words': [[1.0, 1.5, '好。'], [1.55, 2.0, '刪我。'], [2.05, 2.5, '再來']]}])
        f0, f1 = t.word_range(tight, 1, 1, FPS, 900)                                              # 原本的停頓比一口氣短：停頓全留
        self.assertEqual((f0, f1), (47, 60))                                                      # 只剪「刪我。」本身

    def test_a_very_short_word_still_gets_a_cut_of_three_frames(self):
        tight = roughcut.words_of([{'words': [[1.00, 1.50, '這'], [1.50, 1.55, '是'], [1.55, 2.00, '短']]}])
        f0, f1 = t.word_range(tight, 1, 1, FPS, 900)
        self.assertEqual(f1 - f0, t.MIN_CLIP)
        self.assertTrue(f0 <= 1.525 * FPS <= f1)
        f0, f1 = t.word_range(roughcut.words_of([{'words': [[29.95, 29.99, '尾']]}]), 0, 0, FPS, 900)
        self.assertEqual((f0, f1), (897, 900))                                                    # 貼著片尾也不超出去

    def test_same_input_same_output(self):
        clips, _ = t.cut_words(WHOLE, UNITS, 'v:a.mp4', WORDS, 4, 7, FPS)
        rows = cutlist.listing(clips, UNITS)['rows']
        args = (clips, UNITS, {'v:a.mp4': WORDS}, rows, FPS)
        kept = copy.deepcopy(args)
        self.assertEqual(t.view(*args), t.view(*args))
        self.assertEqual(args, kept)


if __name__ == '__main__':
    unittest.main(verbosity=1)
