"""roughcut 的不變量：只比數字與字。python3 -B test_roughcut.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roughcut as r  # noqa: E402

FPS = 30


def seg(*words):
    """words＝(字, 起, 迄)…；回傳一個段落。"""
    return {'s': words[0][1], 'e': words[-1][2], 'text': ''.join(w[0] for w in words), 'words': [[s, e, t] for t, s, e in words]}


def talk(text, start, step=0.2, gap=0.0):
    """每個字一個詞、連著講。"""
    return [(c, round(start + i * (step + gap), 3), round(start + i * (step + gap) + step, 3)) for i, c in enumerate(text)]


def kept_frames(words, cuts):
    """每個詞有幾格被剪到。"""
    out = {}
    for w in words:
        a, b = w['s'] * FPS, w['e'] * FPS
        out[w['i']] = sum(max(0, min(b, c1) - max(a, c0)) for c0, c1, _, _ in cuts)
    return out


class Fillers(unittest.TestCase):
    def test_interjection_is_cut_and_neighbours_are_untouched(self):
        s = [seg(*talk('今天', 0.5), ('嗯', 1.2, 1.5), *talk('我們來看', 1.8))]
        got = r.plan(s, 300, FPS)
        self.assertEqual([c[2:] for c in got['cuts']], [['贅字', '嗯']])
        words = r.words_of(s)
        hit = kept_frames(words, got['cuts'])
        self.assertGreater(hit[2], 0.25 * FPS)                       # 「嗯」幾乎整個剪掉
        self.assertTrue(all(v == 0 for i, v in hit.items() if i != 2))   # 其他字一格都沒被吃

    def test_phrase_is_cut_only_when_isolated_by_pauses(self):
        joined = [seg(*talk('我要', 0.5), ('那個', 0.9, 1.2), *talk('杯子', 1.2))]          # 連著講：在指東西
        alone = [seg(*talk('我要', 0.5), ('那個', 1.2, 1.5), *talk('杯子', 1.9))]           # 前後都停：口頭禪
        self.assertEqual(r.plan(joined, 300, FPS)['cuts'], [])
        self.assertEqual([c[2:] for c in r.plan(alone, 300, FPS)['cuts']], [['口頭禪', '那個']])

    def test_stutter_keeps_the_last_one_and_reduplication_is_safe(self):
        s = [seg(('我們', 0.5, 0.8), ('我們', 0.85, 1.1), ('我們', 1.15, 1.4), ('開始', 1.4, 1.8))]
        got = r.plan(s, 300, FPS)
        self.assertEqual([c[2:] for c in got['cuts']], [['口吃', '我們我們']])
        self.assertEqual(kept_frames(r.words_of(s), got['cuts'])[2], 0)  # 最後一次留著
        thanks = [seg(('謝謝', 0.5, 0.9), ('大家', 0.9, 1.3))]             # 疊字詞是一個詞
        self.assertEqual(r.plan(thanks, 300, FPS)['cuts'], [])
        fast = [seg(('看', 0.5, 0.7), ('看', 0.7, 0.9), ('吧', 0.9, 1.1))]  # 單字連著講（看看）不算口吃
        self.assertEqual(r.plan(fast, 300, FPS)['cuts'], [])
        slow = [seg(('我', 0.5, 0.7), ('我', 1.0, 1.2), ('覺得', 1.2, 1.6))]  # 單字中間有停頓才算
        self.assertEqual([c[2:] for c in r.plan(slow, 300, FPS)['cuts']], [['口吃', '我']])
        numbers = [seg(('一', 0.5, 0.7), ('一', 1.0, 1.2), ('零', 1.2, 1.5))]
        self.assertEqual(r.plan(numbers, 300, FPS)['cuts'], [])


class Retakes(unittest.TestCase):
    def test_similar_sentence_keeps_the_last_take(self):
        s = [seg(*talk('今天要講三個重點', 0.5)), seg(*talk('今天要講三個重點', 3.0)), seg(*talk('第一個是節奏', 6.0))]
        got = r.plan(s, 600, FPS)
        self.assertEqual([c[2] for c in got['cuts']], ['重講'])
        words = r.words_of(s)
        hit = kept_frames(words, got['cuts'])
        self.assertTrue(all(hit[i] > 0 for i in range(8)))               # 第一次整句剪掉
        self.assertTrue(all(hit[i] == 0 for i in range(8, len(words))))  # 第二次與後面一格都沒動

    def test_false_start_is_cut(self):
        s = [seg(*talk('我們公司的', 0.5)), seg(*talk('我們公司的產品有三種', 2.5))]
        got = r.plan(s, 600, FPS)
        self.assertEqual([c[2] for c in got['cuts']], ['講一半重來'])
        self.assertEqual(got['cuts'][0][3], '我們公司的')

    def test_different_or_short_sentences_are_kept(self):
        s = [seg(*talk('第一個是節奏', 0.5)), seg(*talk('第二個是畫面', 2.5)), seg(*talk('好', 4.5)), seg(*talk('好', 5.5))]
        self.assertEqual(r.plan(s, 600, FPS, kinds=('retake',))['cuts'], [])

    def test_three_takes_keep_only_the_last(self):
        s = [seg(*talk('歡迎回到我的頻道', 0.5)), seg(*talk('歡迎回到我的頻道', 3.0)), seg(*talk('歡迎回到我的頻道', 5.5))]
        got = r.plan(s, 600, FPS)
        hit = kept_frames(r.words_of(s), got['cuts'])
        self.assertTrue(all(hit[i] > 0 for i in range(16)))
        self.assertTrue(all(hit[i] == 0 for i in range(16, 24)))


class Shape(unittest.TestCase):
    def test_cuts_are_sorted_disjoint_inside_the_film_and_deterministic(self):
        s = [seg(('嗯', 0.1, 0.4), *talk('今天要講三個重點', 0.5)), seg(('呃', 2.4, 2.7), ('嗯', 2.7, 2.95), *talk('今天要講三個重點', 3.0)),
             seg(*talk('謝謝', 6.0), ('啊', 6.5, 6.9))]
        got = r.plan(s, 200, FPS)
        self.assertEqual(got, r.plan(s, 200, FPS))
        cuts = got['cuts']
        self.assertTrue(all(0 <= a < b <= 200 and b - a >= 3 for a, b, _, _ in cuts))
        self.assertTrue(all(p[1] < q[0] for p, q in zip(cuts, cuts[1:])))
        self.assertAlmostEqual(got['removed_seconds'], sum(b - a for a, b, _, _ in cuts) / FPS, 2)
        kept = [w for w in r.words_of(s) if w['text'] not in r.INTERJECTIONS and w['i'] > 8]
        hit = kept_frames(r.words_of(s), cuts)
        self.assertTrue(all(hit[w['i']] == 0 for w in kept))

    def test_kinds_switch_and_empty_inputs(self):
        s = [seg(('嗯', 0.1, 0.4), *talk('今天要講三個重點', 0.5)), seg(*talk('今天要講三個重點', 3.0))]
        self.assertEqual([c[2] for c in r.plan(s, 300, FPS, kinds=('filler',))['cuts']], ['贅字'])
        self.assertEqual([c[2] for c in r.plan(s, 300, FPS, kinds=('retake',))['cuts']], ['重講'])
        self.assertEqual(r.plan([], 300, FPS)['cuts'], [])
        self.assertEqual(r.plan([{'s': 0, 'e': 2, 'text': '嗯 沒有逐詞時間'}], 300, FPS)['cuts'], [])     # 沒有逐詞時間不剪


if __name__ == '__main__':
    unittest.main()
