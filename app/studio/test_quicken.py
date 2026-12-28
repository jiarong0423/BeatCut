#!/usr/bin/env python3
"""「空白改快轉」的不變量：頁面裡的純函式 quicken 從 ui.html 取出來用 node 跑（不開瀏覽器、不出片）。"""
import json
import random
import re
import subprocess
import unittest
from pathlib import Path

PAGE = (Path(__file__).resolve().parent / 'ui.html').read_text(encoding='utf-8')
SOURCE = re.search(r'function quicken\(.*?\n}\n', PAGE, re.S).group(0)


def run(cases):
    code = SOURCE + f'\nconsole.log(JSON.stringify({json.dumps(cases)}.map(([c, r, f]) => quicken(c, r, f))));'
    return json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)


def clip(a, b, speed=1):
    return {'u': 'v:x.mp4', 'a': a, 'b': b, 'speed': speed, 'tag': 'kept'}


class Invariants(unittest.TestCase):
    def test_quiet_parts_become_fast_and_no_frame_is_lost(self):
        got, = run([[clip(0, 300), [[60, 120], [200, 240]], 2]])
        self.assertEqual([(p['a'], p['b'], p['speed']) for p in got], [(0, 60, 1), (60, 120, 2), (120, 200, 1), (200, 240, 2), (240, 300, 1)])
        self.assertTrue(all(p['u'] == 'v:x.mp4' and p['tag'] == 'kept' for p in got))         # 其他欄位原樣帶著

    def test_edges_and_tiny_leftovers(self):
        head, tail, tiny, none, quick, slow = run([
            [clip(0, 100), [[0, 40]], 2], [clip(0, 100), [[70, 100]], 2], [clip(0, 100), [[2, 40], [42, 99]], 2],
            [clip(0, 100), [[50, 52]], 2], [clip(0, 100, 2), [[10, 60]], 2], [clip(0, 100, 0.5), [[10, 60]], 2]])
        self.assertEqual([(p['a'], p['b'], p['speed']) for p in head], [(0, 40, 2), (40, 100, 1)])
        self.assertEqual([(p['a'], p['b'], p['speed']) for p in tail], [(0, 70, 1), (70, 100, 2)])
        self.assertEqual([(p['a'], p['b'], p['speed']) for p in tiny], [(0, 40, 2), (40, 100, 2)])   # 不到 3 格的零頭併進快轉段
        self.assertEqual(none, [clip(0, 100)])                                                # 不到 3 格的空白不動
        self.assertEqual(quick, [clip(0, 100, 2)])                                            # 本來就 2 倍速：不動
        self.assertEqual([(p['a'], p['b'], p['speed']) for p in slow], [(0, 10, 0.5), (10, 60, 2), (60, 100, 0.5)])

    def test_random_clips_keep_every_invariant(self):
        rng = random.Random(15)
        cases = []
        for _ in range(400):
            a = rng.randint(0, 500)
            b = a + rng.randint(3, 600)
            ranges, at = [], a - rng.randint(0, 20)
            while at < b + 10 and rng.random() < 0.8:
                lo = at + rng.randint(0, 120)
                hi = lo + rng.randint(1, 150)
                ranges.append([lo, hi])
                at = hi
            cases.append([clip(a, b, rng.choice([0.5, 1, 1.5, 2])), ranges, 2])
        again = []
        for (c, ranges, _), got in zip(cases, run(cases)):
            self.assertEqual((got[0]['a'], got[-1]['b']), (c['a'], c['b']))                   # 頭尾不動
            for left, right in zip(got, got[1:]):
                self.assertEqual(left['b'], right['a'])                                       # 接得起來，一格不少
            self.assertTrue(all(p['b'] - p['a'] >= 3 for p in got))
            self.assertTrue(all(p['speed'] in (c['speed'], 2) for p in got))
            if c['speed'] == 2:
                self.assertEqual(got, [c])
            out = sum((p['b'] - p['a']) / p['speed'] for p in got)
            self.assertLessEqual(out, (c['b'] - c['a']) / c['speed'] + 1e-9)                  # 只會變短
            for p in got:                                                                     # 沒被改快的段裡，沒有 3 格以上的空白
                if p['speed'] != 2:
                    self.assertTrue(all(min(hi, p['b']) - max(lo, p['a']) < 3 for lo, hi in ranges))
                again.append([p, [[max(lo, p['a']), min(hi, p['b'])] for lo, hi in ranges], 2])
        for (p, _, _), got in zip(again, run(again)):
            self.assertEqual(got, [p])                                                        # 再按一次：什麼都不變


class RatioQueue(unittest.TestCase):
    """一次出多種比例的順序：頁面裡的純函式 ratioQueue。"""

    def test_current_ratio_goes_first_and_unknown_or_repeated_ones_are_dropped(self):
        source = re.search(r'function ratioQueue\(.*?\n}\n', PAGE, re.S).group(0)
        cases = [['9:16', ['16:9', '9:16', '1:1']], ['16:9', ['4:5', '9:16']], ['1:1', []], ['4:5', ['4:5', '4:5', '7:3', '16:9']], ['9:16', ['1:1']], ['custom', ['3:4', 'custom', '16:9']]]
        code = source + f'\nconsole.log(JSON.stringify({json.dumps(cases)}.map(([now, want]) => ratioQueue(now, want))));'
        got = json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)
        self.assertEqual(got, [['9:16', '16:9', '1:1'], ['9:16', '4:5'], [], ['4:5', '16:9'], ['1:1'], ['custom', '16:9', '3:4']])


if __name__ == '__main__':
    unittest.main(verbosity=1)
