"""頁面裡 subRetime（改一句字幕的開頭、結尾）的不變量：把函式從 ui.html 取出來用 node 跑。python3 -B test_subtime.py"""
import json
import random
import re
import subprocess
import unittest
from pathlib import Path

PAGE = (Path(__file__).resolve().parent / 'ui.html').read_text(encoding='utf-8')
SOURCE = re.search(r'function subRetime\(.*?\n}\n', PAGE, re.S).group(0)
ROWS = [[15, 108, '甲'], [150, 204, '乙'], [204, 300, '丙'], [330, 420, '丁']]
LEN = 450


def many(cases):
    """cases＝[(rows, i, side, delta, len)]，一次丟給 node 算。"""
    code = SOURCE + f'\nconsole.log(JSON.stringify({json.dumps(cases)}.map(([rows, i, side, delta, len]) => subRetime(rows, i, side, delta, len))));'
    return json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)


def one(i, side, delta, rows=ROWS, length=LEN):
    return many([(rows, i, side, delta, length)])[0]


class SubRetime(unittest.TestCase):
    def test_the_dragged_edge_follows_and_the_other_edge_stays(self):
        self.assertEqual(one(0, 'r', 12), [15, 120])
        self.assertEqual(one(0, 'r', -30), [15, 78])
        self.assertEqual(one(1, 'l', -20), [130, 204])
        self.assertEqual(one(1, 'l', 20), [170, 204])
        self.assertEqual(one(1, 'l', 0), [150, 204])
        self.assertEqual(one(0, 'r', 4.4), [15, 112])                    # 小數四捨五入成整格

    def test_never_covers_the_neighbours(self):
        self.assertEqual(one(0, 'r', 999), [15, 150])                    # 碰到下一句就停
        self.assertEqual(one(1, 'l', -999), [108, 204])                  # 碰到上一句就停
        self.assertEqual(one(1, 'r', 50), [150, 204])                    # 下一句緊接著：不能再晚
        self.assertEqual(one(2, 'l', -50), [204, 300])

    def test_never_past_the_video(self):
        self.assertEqual(one(0, 'l', -999), [0, 108])
        self.assertEqual(one(3, 'r', 999), [330, 450])

    def test_never_shorter_than_three_frames(self):
        self.assertEqual(one(0, 'r', -999), [15, 18])
        self.assertEqual(one(3, 'l', 999), [417, 420])

    def test_random_drags_keep_the_whole_list_valid(self):
        rng = random.Random(6)
        steps = [(rng.randrange(len(ROWS)), rng.choice('lr'), rng.uniform(-200, 200)) for _ in range(2000)]
        code = SOURCE + f'''
const rows = {json.dumps(ROWS)}, out = [];
for (const [i, side, delta] of {json.dumps(steps)}) {{ const got = subRetime(rows, i, side, delta, {LEN}); out.push(got); rows[i] = [got[0], got[1], rows[i][2]]; }}
console.log(JSON.stringify(out));'''
        run = lambda: json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)
        gots = run()
        rows = [list(r) for r in ROWS]
        for (i, side, delta), got in zip(steps, gots):                   # 一步一步拖：每一步都拿上一步的結果
            before = [list(r) for r in rows]
            rows[i] = [got[0], got[1], rows[i][2]]
            last = 0
            for a, b, _ in rows:
                self.assertTrue(last <= a and b - a >= 3 and b <= LEN, (before, i, side, delta, rows))
                last = b
            self.assertEqual(got[1] if side == 'l' else got[0], before[i][1] if side == 'l' else before[i][0])       # 沒拖的那一邊不動
            want = before[i][0 if side == 'l' else 1] + round(delta)
            self.assertTrue(abs(got[0 if side == 'l' else 1] - want) <= abs(round(delta)) + 1)                         # 不會跑得比手拖的還遠
        self.assertEqual(run(), gots)                                    # 同輸入同輸出

    def test_a_line_that_is_already_too_short_stays_in_order(self):
        short = [[0, 30, '甲'], [30, 31, '乙'], [31, 60, '丙']]            # 只有 1 格、兩邊都被夾住：不會變成重疊
        for side in 'lr':
            for delta in (-50, -1, 0, 1, 50):
                a, b = one(1, side, delta, short, 60)
                self.assertTrue(30 <= a < b <= 31, (side, delta, a, b))


if __name__ == '__main__':
    unittest.main()
