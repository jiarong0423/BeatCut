#!/usr/bin/env python3
"""安全框的不變量：safezone.py（純函式）＋頁面裡把框擺到試看圖上的 safeRect（從 ui.html 取出來用 node 跑）。"""
import json
import os
import random
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import safezone as z

HERE = Path(__file__).resolve().parent
DATA = HERE / 'safezone.json'
SOURCE = re.search(r'function safeRect\(.*?\n}\n', (HERE / 'ui.html').read_text(encoding='utf-8'), re.S).group(0)


def made(seed, count=600):
    rng = random.Random(seed)
    boxes = []
    for _ in range(count):
        top, left = rng.uniform(0.0, 0.9), rng.uniform(0.0, 0.8)
        boxes.append([round(top, 4), round(min(top + rng.uniform(0.01, 0.08), 1), 4), round(left, 4), round(min(left + rng.uniform(0.05, 0.6), 1), 4)])
    return {'a': {'frames': 10, 'boxes': boxes[:count // 2]}, 'b': {'frames': 10, 'boxes': boxes[count // 2:]}}


def rects(cases):
    code = SOURCE + f'\nconsole.log(JSON.stringify({json.dumps(cases)}.map(([w, h, nw, nh, box]) => safeRect(w, h, nw, nh, box))));'
    return json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)


class Invariants(unittest.TestCase):
    def test_the_box_is_inside_the_frame_and_few_boxes_stick_out_of_each_side(self):
        for seed in range(12):
            boxes = z.flatten(made(seed))
            for rare in (0.005, 0.01, 0.02, 0.05):
                left, top, right, bottom = z.box(boxes, rare)
                self.assertTrue(0 <= left < right <= 1 and 0 <= top < bottom <= 1)
                n = len(boxes)
                self.assertLessEqual(sum(1 for b in boxes if b[0] < top) / n, rare)
                self.assertLessEqual(sum(1 for b in boxes if b[1] > bottom) / n, rare)
                self.assertLessEqual(sum(1 for b in boxes if b[2] < left) / n, rare)
                self.assertLessEqual(sum(1 for b in boxes if b[3] > right) / n, rare)
                self.assertGreaterEqual(z.inside(boxes, [left, top, right, bottom]), 1 - 4 * rare)
                for v in (left, top, right, bottom):
                    self.assertAlmostEqual(v * 100, round(v * 100), places=6)             # 取到 1%

    def test_a_stricter_share_gives_a_bigger_box(self):
        boxes = z.flatten(made(3))
        loose, strict = z.box(boxes, 0.05), z.box(boxes, 0.005)
        self.assertTrue(strict[0] <= loose[0] and strict[1] <= loose[1] and strict[2] >= loose[2] and strict[3] >= loose[3])

    def test_same_input_same_output_and_the_input_is_untouched(self):
        data = made(5)
        before = json.dumps(data)
        self.assertEqual(z.report(data, '9:16'), z.report(data, '9:16'))
        self.assertEqual(json.dumps(data), before)

    def test_no_box_when_there_is_nothing_to_go_on(self):
        for ratio in ('16:9', '1:1', '4:5'):
            got = z.report(made(1), ratio)
            self.assertIsNone(got['box'])
            self.assertIn(ratio, got['note'])
        self.assertIsNone(z.report({}, '9:16')['box'])
        self.assertIsNone(z.report(None, '9:16')['box'])
        self.assertIsNone(z.report(made(1, 50), '9:16')['box'])                                 # 字框太少不算數
        broken = {'a': {'boxes': [[0.5, 0.4, 0.1, 0.2], [0.1, 0.2, 'x', 0.3], [0.1, 0.2], None, [0.1, 1.2, 0.1, 0.2]]}, 'b': None}
        self.assertEqual(z.flatten(broken), [])                                                 # 壞掉的列跳過

    def test_the_measured_file_gives_the_numbers_we_quote(self):
        if not DATA.is_file():
            self.skipTest('沒有量測檔')
        got = z.report(json.loads(DATA.read_text(encoding='utf-8')), '9:16')
        self.assertEqual((got['videos'], got['boxes']), (10, 1013))
        left, top, right, bottom = got['box']
        self.assertTrue(0 <= left <= 0.1 and 0 <= top <= 0.1 and 0.9 <= right <= 1 and 0.75 <= bottom <= 0.95, got['box'])
        self.assertGreaterEqual(got['inside'], 0.96)
        self.assertIn('不是平台公布的數字', got['note'])

    def test_the_overlay_sits_on_the_picture_not_on_the_letterbox(self):
        box = [0.05, 0.02, 0.94, 0.8]
        tall, wide, exact = rects([(800, 450, 1080, 1920, box), (300, 900, 1080, 1920, box), (270, 480, 1080, 1920, box)])
        shown = 450 * 1080 / 1920                                                              # 直式圖放進橫的格子：左右留黑
        self.assertAlmostEqual(tall['left'], (800 - shown) / 2 + shown * 0.05, places=4)
        self.assertAlmostEqual(tall['width'], shown * 0.89, places=4)
        self.assertAlmostEqual(tall['top'], 450 * 0.02, places=4)
        self.assertAlmostEqual(tall['height'], 450 * 0.78, places=4)
        high = 300 * 1920 / 1080                                                               # 格子比圖更瘦：上下留黑
        self.assertAlmostEqual(wide['top'], (900 - high) / 2 + high * 0.02, places=4)
        self.assertAlmostEqual(wide['left'], 300 * 0.05, places=4)
        self.assertEqual({k: round(v, 4) for k, v in exact.items()}, {'left': 13.5, 'top': 9.6, 'width': 240.3, 'height': 374.4})
        rng = random.Random(2)
        cases = [(rng.randint(50, 2000), rng.randint(50, 2000), rng.randint(50, 3000), rng.randint(50, 3000), box) for _ in range(300)]
        for (w, h, nw, nh, _), r in zip(cases, rects(cases)):
            self.assertTrue(-1e-6 <= r['left'] and r['left'] + r['width'] <= w + 1e-6 and -1e-6 <= r['top'] and r['top'] + r['height'] <= h + 1e-6)
            scale = min(w / nw, h / nh)
            self.assertAlmostEqual(r['width'], nw * scale * 0.89, places=4)
            self.assertAlmostEqual(r['height'], nh * scale * 0.78, places=4)
        self.assertIsNone(rects([(0, 100, 1080, 1920, box)])[0])                                # 圖還沒載入：不畫
        self.assertIsNone(rects([(100, 100, 0, 0, box)])[0])


if __name__ == '__main__':
    unittest.main(verbosity=1)
