"""長片聽寫的不變量：一塊一塊聽、停下來接著聽、分批接上字幕、使用者改過的字不動。python3 -B test_longlisten.py"""
import json
import random
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import captions
import core
import live
import server
import typeset

PAGE = (Path(__file__).resolve().parent / 'ui.html').read_text(encoding='utf-8')


def talk(seconds, seed=1):
    """假的講話：一句接一句，句長 1～6 秒。"""
    rng, at, out = random.Random(seed), 0.3, []
    while at < seconds - 1:
        end = min(at + rng.uniform(1, 6), seconds - 0.2)
        out.append((round(at, 2), round(end, 2), f'第{len(out)}句'))
        at = end + rng.uniform(0.05, 0.8)
    return out


def hear(rows):
    """像真的模型：只給它一段聲音，跨過邊界的句子會被切斷。"""
    def transcribe(at, size):
        for a, b, text in rows:
            lo, hi = max(a, at), min(b, at + size)
            if hi - lo > 0.1:
                yield {'s': lo - at, 'e': hi - at, 'text': text, 'words': [[lo - at, hi - at, text]]}
    return transcribe


class Pieces(unittest.TestCase):
    def test_every_sentence_comes_once_whole_and_in_order(self):
        for seed in range(20):
            rows = talk(400, seed)
            got = [one for one, _ in captions.pieces(hear(rows), 400, piece=60) if one]
            self.assertEqual([g['text'] for g in got], [r[2] for r in rows])
            for g, r in zip(got, rows):
                self.assertAlmostEqual(g['s'], r[0], delta=0.02)
                self.assertAlmostEqual(g['e'], r[1], delta=0.02)
                self.assertAlmostEqual(g['words'][0][0], r[0], delta=0.02)

    def test_stopping_anywhere_and_going_on_loses_nothing(self):
        rows = talk(300, 3)
        for stop in range(1, 60, 7):
            first, upto = [], 0.0
            for one, at in captions.pieces(hear(rows), 300, piece=60):
                upto = one['e'] if one else at
                first += [one] if one else []
                if len(first) == stop:
                    break
            rest = [one for one, _ in captions.pieces(hear(rows), 300, start=upto, piece=60) if one]
            self.assertEqual([g['text'] for g in first + rest], [r[2] for r in rows])

    def test_silence_and_one_endless_sentence_both_finish(self):
        self.assertEqual([one for one, _ in captions.pieces(lambda a, n: iter(()), 200, piece=60) if one], [])
        self.assertLess(len(list(captions.pieces(hear([(0, 200, '一直講')]), 200, piece=60))), 12)


class Joining(unittest.TestCase):
    def test_page_and_server_join_the_same_way(self):
        rng, cases = random.Random(5), []
        for _ in range(40):
            rows = [[i * 30, i * 30 + 28, f'甲{i}'] for i in range(rng.randint(0, 4))]
            start = (rows[-1][1] if rows else 0) + rng.randint(-29, 9)
            cases.append([rows, [[max(start, 0) + i * 20, max(start, 0) + i * 20 + rng.randint(1, 20), f'乙{i}'] for i in range(rng.randint(0, 3))]])
        source = re.search(r'^function joinCaptions\(.*?^}', PAGE, re.S | re.M).group(0)
        code = source + f'\nconsole.log(JSON.stringify({json.dumps(cases)}.map(([a, b]) => joinCaptions(a, b))));'
        got = json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)
        self.assertEqual(got, [core.join_captions(a, b) for a, b in cases])
        for rows in got:
            self.assertTrue(all(a[1] <= b[0] for a, b in zip(rows, rows[1:])))
            self.assertTrue(all(r[1] > r[0] for r in rows))

    def test_words_changed_while_more_arrives_are_both_kept(self):
        base = [[0, 30, '甲'], [30, 60, '乙']]
        heard = base + [[60, 90, '丙']]
        edited = [[0, 30, '改過'], [30, 60, '乙']]
        for mine, theirs in ((edited, heard), (heard, edited)):
            self.assertEqual(core.merge(base, mine, theirs), edited + [[60, 90, '丙']])


class Working(unittest.TestCase):
    def test_hearing_again_does_not_touch_the_old_one_until_done(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'a.json'
            self.assertEqual(captions.working(out), out)                                   # 第一次
            out.write_text(json.dumps({'done': False, 'size': 9, 'model': 'm', 'upto': 5}))
            self.assertEqual(captions.working(out), out)                                   # 接著聽
            self.assertTrue(captions.unfinished(out, 9, 'm'))
            self.assertIsNone(captions.unfinished(out, 8, 'm'))                            # 影片換過
            self.assertIsNone(captions.unfinished(out, 9, 'other'))                        # 換了模型
            for done in ({'done': True}, {}):                                              # 聽完的（含舊檔）要重聽
                out.write_text(json.dumps({**done, 'size': 9}))
                self.assertNotEqual(captions.working(out), out)
                self.assertIsNone(captions.unfinished(out, 9))


class Queue(unittest.TestCase):
    def test_stop_ends_the_running_one_or_drops_the_waiting_one(self):
        render = server.Render.__new__(server.Render)
        render.lock, render.pending, render.halt = mock.MagicMock(), 'a.mp4', ''
        render.status, render.process = {}, mock.Mock()
        with mock.patch.object(server.machine, 'stop') as stop:
            render.stop_listening()
            self.assertIsNone(render.pending)
            stop.assert_not_called()
            render.status = {'listening': 'a.mp4'}
            render.stop_listening()
            stop.assert_called_once()
        self.assertEqual(render.halt, 'stop')
        render.status = {}
        with self.assertRaises(ValueError):
            render.stop_listening()


class Jumps(unittest.TestCase):
    def test_far_apart_frames_are_read_separately(self):
        self.assertEqual(live.runs({900, 5, 0, 10, 905}, 300), [[0, 5, 10], [900, 905]])
        self.assertEqual(live.runs([], 300), [])


class TwoLineTitles(unittest.TestCase):
    def test_a_line_break_makes_two_centred_lines(self):
        for style in ('gold_box', 'white_edge'):
            one, two = typeset.rows('換零件', style, size=80), typeset.rows('換零件\n正廠還是副廠', style, size=80)
            self.assertTrue((one == typeset.render('換零件', style, size=80)).all())          # 一行的和以前一模一樣
            self.assertEqual(two.shape[1], typeset.render('正廠還是副廠', style, size=80).shape[1])
            seen = (two[..., 3] > 128).any(axis=1)
            self.assertGreater(seen.sum(), 1.6 * (one[..., 3] > 128).any(axis=1).sum())       # 兩行都在
            top = (two[:40, :, 3] > 128).any(axis=0).nonzero()[0]
            if len(top):
                self.assertAlmostEqual((top[0] + top[-1]) / 2, two.shape[1] / 2, delta=12)

    def test_the_gate_measures_what_is_drawn(self):
        import places  # noqa: F401  帶出 cover_gate 的路徑
        import cover_gate
        boxed = {key for key, row in typeset.STYLES.items() if 'box' in row[1]}
        for style in ('gold_box', 'white_edge', 'red_tag', 'gold_edge'):
            look = {'text': '零件壞了要換\n正廠還是副廠', 'style': style}.__getitem__
            drawn = typeset.rows(look('text'), style, size=100)[..., 3] > 128
            wide, high = cover_gate.text_block(look, 100)
            self.assertAlmostEqual(high, np.ptp(drawn.any(axis=1).nonzero()[0]), delta=45)
            self.assertEqual(wide, 600)
            self.assertEqual(high > 260, style in boxed)

    def test_the_box_keeps_at_most_two_lines(self):
        source = re.search(r'^const titleLines = .*?; };', PAGE, re.M).group(0)
        code = source + "console.log(JSON.stringify([titleLines('a\\n\\n b ', 2), titleLines('a\\nb\\nc', 2), titleLines('a\\nb', 1), titleLines(' a ', 2)]));"
        got = json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)
        self.assertEqual(got, ['a\nb', 'a\nb c', 'a b', 'a'])


class Lanes(unittest.TestCase):
    def test_the_broll_lane_is_always_there(self):
        source = re.search(r'^const lanesOf = .*?;', PAGE, re.M).group(0) + re.search(r'^const laneName = .*?;', PAGE, re.M).group(0)
        code = source + 'console.log(JSON.stringify([lanesOf([]), lanesOf([1]), lanesOf([1, 4]), laneName(1), laneName(2)]));'
        got = json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)
        self.assertEqual(got, [2, 2, 4, 'B-roll', '上層 2'])


if __name__ == '__main__':
    unittest.main()
