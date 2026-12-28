"""頁面裡 beatTrim（切點對拍）的不變量：把函式從 ui.html 取出來用 node 跑。python3 -B test_beatcut.py"""
import json
import re
import subprocess
import unittest
from pathlib import Path

PAGE = (Path(__file__).resolve().parent / 'ui.html').read_text(encoding='utf-8')
SOURCE = re.search(r'function beatTrim\(.*?\n}\n', PAGE, re.S).group(0)


def trim(frames, locked, beats, tol=12, least=15):
    code = SOURCE + f'\nconsole.log(JSON.stringify(beatTrim({json.dumps(frames)}, {json.dumps(locked)}, {json.dumps(beats)}, {tol}, {least})));'
    return json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)


class BeatTrim(unittest.TestCase):
    def test_cuts_land_on_the_beat_before_them(self):
        got = trim([65, 70, 58, 90], [False] * 4, list(range(0, 400, 30)))
        self.assertEqual(got, [60, 60, 58, 90])                     # 65→60、接著 130→120；178 離 150 太遠（28 格）不動；最後一段不動
        ends = [sum(got[:i + 1]) for i in range(len(got) - 1)]
        self.assertEqual([e % 30 for e in ends[:2]], [0, 0])

    def test_only_shorter_never_too_short_and_locked_untouched(self):
        frames, beats = [40, 33, 61, 22, 75], [10, 38, 70, 131, 150]
        got = trim(frames, [False, True, False, False, False], beats)
        self.assertTrue(all(g <= f for g, f in zip(got, frames)))
        self.assertTrue(all(g == f or g >= 15 for g, f in zip(got, frames)))
        self.assertEqual(got[1], 33)                                 # 圖卡那段不動
        self.assertEqual(got[-1], 75)
        at = 0
        for g, f in zip(got, frames):
            at += g
            if g != f:
                self.assertIn(at, beats)                             # 動過的切點一定剛好在拍點上

    def test_no_beats_or_far_beats_change_nothing(self):
        self.assertEqual(trim([50, 60, 70], [False] * 3, []), [50, 60, 70])
        self.assertEqual(trim([50, 60, 70], [False] * 3, [20, 80]), [50, 60, 70])
        self.assertEqual(trim([50, 60, 70], [False] * 3, [50, 110]), [50, 60, 70])   # 本來就在拍點上
        self.assertEqual(trim([20, 60], [False] * 2, [10]), [20, 60])               # 收了會短於下限：不動
        self.assertEqual(trim([], [], [30]), [])


if __name__ == '__main__':
    unittest.main()
