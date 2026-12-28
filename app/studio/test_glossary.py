#!/usr/bin/env python3
"""詞庫的不變量（純函式，不讀專案、不出片）。"""
import copy
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import glossary as g

PAIRS = [['克勞德', 'Claude'], ['克勞德扣', 'Claude Code'], ['剪印', '剪映'], ['open ai', 'OpenAI']]
ROWS = [[0, 30, '今天用克勞德扣剪片'], [40, 70, '克勞德很好用'], [80, 110, '沒有要換的字'], [120, 150, '剪印和 Open AI 也提一下']]


class Invariants(unittest.TestCase):
    def test_longer_words_win_and_each_spot_is_swapped_once(self):
        got = g.apply(ROWS, PAIRS)
        self.assertEqual([r[2] for r in got['rows']], ['今天用Claude Code剪片', 'Claude很好用', '沒有要換的字', '剪映和 OpenAI 也提一下'])
        self.assertEqual((got['changed'], got['swaps'], got['skipped']), (3, 4, 0))
        self.assertEqual([r[:2] for r in got['rows']], [r[:2] for r in ROWS])                 # 時間不動、句數不變
        chain = g.fix('甲', [['甲', '乙'], ['乙', '丙']])                                       # 換完的字不再被別組換
        self.assertEqual(chain, ('乙', 1))
        self.assertEqual(g.fix('Claude 已經是對的', [['claude', 'Claude']]), ('Claude 已經是對的', 0))   # 本來就對：不算換
        self.assertEqual(g.fix('a.b 和 axb', [['a.b', '點']]), ('點 和 axb', 1))                # 符號照字面比，不當萬用字元

    def test_twice_is_the_same_as_once(self):
        once = g.apply(ROWS, PAIRS)
        twice = g.apply(once['rows'], PAIRS)
        self.assertEqual(twice['rows'], once['rows'])
        self.assertEqual((twice['changed'], twice['swaps']), (0, 0))
        grow = [['話', '話語'], ['ai', 'OpenAI'], ['克', '克勞德克']]                           # 正確寫法裡含聽寫寫法：不會越換越長
        for text in ('聽見的話', '話', '用 ai 和 AI', '話話', '克克', '對話語的話'):
            once, n = g.fix(text, grow)
            self.assertEqual(g.fix(once, grow), (once, 0), text)
            self.assertGreater(n, 0, text)
        self.assertEqual(g.fix('聽見的話', grow)[0], '聽見的話語')
        self.assertEqual(g.fix('對話語的話', grow), ('對話語的話語', 1))

    def test_a_line_that_would_not_fit_is_left_alone_and_counted(self):
        got = g.apply(ROWS, PAIRS, fits=lambda text: len(text) <= 15)
        self.assertEqual(got['rows'][0], ROWS[0])                                             # 換了會太長：不換
        self.assertEqual((got['changed'], got['skipped']), (2, 1))
        self.assertEqual(got['rows'][1][2], 'Claude很好用')

    def test_text_form_round_trips_and_bad_lines_are_named(self):
        text = '克勞德=Claude\n\n  克勞德扣 ＝ Claude Code \n剪印=剪映\nopen ai=OpenAI\n'
        self.assertEqual(g.parse(text), PAIRS)
        self.assertEqual(g.parse(g.to_text(PAIRS)), PAIRS)
        self.assertEqual(g.parse('甲=乙\n甲=丙'), [['甲', '丙']])                                # 同一個寫法後面的蓋掉前面的
        self.assertEqual(g.parse(''), [])
        for bad, line in (('甲=乙\n沒有等號', 2), ('=乙', 1), ('甲=', 1), ('字' * 41 + '=乙', 1)):
            with self.assertRaises(ValueError) as error:
                g.parse(bad)
            self.assertIn(f'第 {line} 行', str(error.exception))
        self.assertEqual(g.clean([['甲', '乙'], ['', '乙'], ['甲'], None, [1, 2], ['丙 ', ' 丁']]), [['甲', '乙'], ['丙', '丁']])
        self.assertEqual(g.clean('壞掉'), [])

    def test_random_lines_keep_every_invariant(self):
        rng = random.Random(9)
        words = ['克勞德', '克勞德扣', '剪印', 'open ai', '沒事', '今天', '用', ' ', 'AI']
        for _ in range(300):
            rows = [[k * 40, k * 40 + 30, ''.join(rng.choice(words) for _ in range(rng.randint(1, 6)))] for k in range(rng.randint(0, 6))]
            frozen = copy.deepcopy((rows, PAIRS))
            got = g.apply(rows, PAIRS)
            self.assertEqual((rows, PAIRS), frozen)                                            # 不改傳進來的
            self.assertEqual(got, g.apply(rows, PAIRS))                                        # 同輸入同輸出
            self.assertEqual([r[:2] for r in got['rows']], [r[:2] for r in rows])
            for before, after in zip(rows, got['rows']):
                if not any(h.lower() in before[2].lower() for h, _ in PAIRS):
                    self.assertEqual(after, before)                                            # 沒對到的句子原樣
                self.assertNotIn('克勞德', after[2])
                self.assertNotIn('剪印', after[2])
            self.assertEqual(g.apply(got['rows'], PAIRS)['rows'], got['rows'])


if __name__ == '__main__':
    unittest.main(verbosity=1)
