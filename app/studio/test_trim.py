"""頁面裡 edgeTrim（主軌拖邊修剪）的不變量：把函式從 ui.html 取出來用 node 跑。python3 -B test_trim.py"""
import json
import random
import re
import subprocess
import unittest
from pathlib import Path

PAGE = (Path(__file__).resolve().parent / 'ui.html').read_text(encoding='utf-8')
SOURCE = re.search(r'function edgeTrim\(.*?\n}\n', PAGE, re.S).group(0)


def trim_many(cases):
    """cases＝[(a, b, side, delta, others, len)]，一次丟給 node 算。"""
    code = SOURCE + f'\nconsole.log(JSON.stringify({json.dumps(cases)}.map(([a, b, side, delta, others, len]) => edgeTrim({{a, b}}, side, delta, others, len))));'
    return json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)


def trim(a, b, side, delta, others=(), length=720):
    return trim_many([(a, b, side, delta, [list(o) for o in others], length)])[0]


class EdgeTrim(unittest.TestCase):
    def test_right_edge_follows_the_drag(self):
        self.assertEqual(trim(100, 200, 'r', -30), [100, 170])
        self.assertEqual(trim(100, 200, 'r', 45), [100, 245])
        self.assertEqual(trim(100, 200, 'r', 0), [100, 200])

    def test_left_edge_follows_the_drag_and_the_other_edge_stays(self):
        self.assertEqual(trim(100, 200, 'l', 30), [130, 200])
        self.assertEqual(trim(100, 200, 'l', -40), [60, 200])

    def test_never_shorter_than_three_frames(self):
        self.assertEqual(trim(100, 200, 'r', -500), [100, 103])
        self.assertEqual(trim(100, 200, 'l', 500), [197, 200])

    def test_never_past_the_source(self):
        self.assertEqual(trim(100, 200, 'r', 9999, length=720), [100, 720])
        self.assertEqual(trim(100, 200, 'l', -9999), [0, 200])

    def test_never_eats_another_piece_of_the_same_source(self):
        others = [(0, 80), (260, 400)]
        self.assertEqual(trim(100, 200, 'l', -9999, others), [80, 200])
        self.assertEqual(trim(100, 200, 'r', 9999, others), [100, 260])
        self.assertEqual(trim(100, 200, 'r', 9999, [(200, 300)]), [100, 200])        # 緊鄰的下一段：不能往右拉

    def test_fractional_drag_is_rounded_to_whole_frames(self):
        self.assertEqual(trim(100, 200, 'r', 10.4), [100, 210])
        self.assertEqual(trim(100, 200, 'l', -10.6), [89, 200])

    def test_random_drags_keep_every_invariant(self):
        rng = random.Random(5)
        cases = []
        for _ in range(300):
            length = rng.randint(60, 2000)
            a = rng.randint(0, length - 10)
            b = rng.randint(a + 3, length)
            others = []
            if a > 6 and rng.random() < 0.6:
                x = rng.randint(0, a - 3); others.append([x, rng.randint(x + 3, a)])
            if b < length - 6 and rng.random() < 0.6:
                x = rng.randint(b, length - 3); others.append([x, rng.randint(x + 3, length)])
            cases.append((a, b, rng.choice('lr'), rng.uniform(-2500, 2500), others, length))
        for (a, b, side, delta, others, length), (na, nb) in zip(cases, trim_many(cases)):
            self.assertTrue(0 <= na and nb <= length and nb - na >= 3, (a, b, side, delta, na, nb))
            self.assertTrue(isinstance(na, int) and isinstance(nb, int))
            self.assertEqual((na, nb)[side == 'l'], (a, b)[side == 'l'])               # 另一邊不動
            self.assertTrue(all(nb <= x or y <= na for x, y in others), (a, b, side, others, na, nb))   # 不和同素材的其他段重疊
            moved = (na - a) if side == 'l' else (nb - b)
            self.assertTrue(moved == 0 or (moved > 0) == (delta > 0))                    # 只會往拖的方向動
            self.assertLessEqual(abs(moved), abs(round(delta)) + 1)                      # 不會比拖的多


if __name__ == '__main__':
    unittest.main()
