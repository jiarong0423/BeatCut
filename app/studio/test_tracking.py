"""tracking 的不變量：只比座標。python3 -B test_tracking.py"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import motion2d  # noqa: E402
import reframe  # noqa: E402
import tracking as t  # noqa: E402

W, H = 640, 360


def background():
    rng = np.random.default_rng(5)
    import cv2
    noise = rng.integers(60, 160, (H // 8, W // 8, 3), dtype=np.uint8)
    return cv2.resize(noise, (W, H), interpolation=cv2.INTER_CUBIC)


def thing():
    """一個有花紋的小方塊（40×40）。"""
    patch = np.zeros((40, 40, 3), np.uint8)
    patch[:] = (230, 60, 40)
    patch[8:20, 8:32] = (255, 240, 60)
    patch[24:34, 6:18] = (20, 30, 200)
    patch[26:36, 24:36] = (250, 250, 250)
    return patch


def scene(x, y, bg=None, show=True):
    frame = (background() if bg is None else bg).copy()
    if show:
        frame[y:y + 40, x:x + 40] = thing()
    return frame


class Follow(unittest.TestCase):
    def test_still_picture_does_not_drift(self):
        bg = background()
        first = scene(300, 150, bg)
        f = t.Follower(first, (300, 150, 340, 190))
        for _ in range(20):
            cx, cy, score = f.update(scene(300, 150, bg))
            self.assertLessEqual(abs(cx - 320), 1.5)
            self.assertLessEqual(abs(cy - 170), 1.5)
            self.assertGreater(score, 0.9)
        self.assertEqual(f.lost, 0)

    def test_follows_a_moving_thing(self):
        bg = background()
        f = t.Follower(scene(60, 100, bg), (60, 100, 100, 140))
        worst = 0.0
        for i in range(1, 60):
            x, y = 60 + i * 8, 100 + int(60 * np.sin(i / 9))          # 每格往右 8 像素、上下擺
            cx, cy, _ = f.update(scene(x, y, bg))
            worst = max(worst, abs(cx - (x + 20)), abs(cy - (y + 20)))
        self.assertLessEqual(worst, 4.0)
        self.assertEqual(f.lost, 0)

    def test_holds_position_when_the_thing_is_gone_and_stays_inside(self):
        bg = background()
        f = t.Follower(scene(500, 200, bg), (500, 200, 540, 240))
        f.update(scene(508, 200, bg))
        last = f.update(scene(516, 200, bg))[:2]
        for _ in range(10):
            cx, cy, score = f.update(scene(0, 0, bg, show=False))
            self.assertEqual((cx, cy), last)                            # 不見了就停在原地
            self.assertLess(score, t.LOCK)
            self.assertTrue(0 <= cx <= W and 0 <= cy <= H)
        self.assertEqual(f.lost, 10)
        cx, cy, _ = f.update(scene(520, 204, bg))                       # 回來了就接著跟
        self.assertLessEqual(abs(cx - 540), 4)
        self.assertEqual(f.lost, 0)

    def test_same_input_same_output_and_input_untouched(self):
        bg = background()
        frames = [scene(100 + i * 5, 120, bg) for i in range(12)]
        for fr in frames:
            fr.setflags(write=False)

        def run():
            f = t.Follower(frames[0], (100, 120, 140, 160))
            return [f.update(fr) for fr in frames[1:]]
        self.assertEqual(run(), run())
        flat = np.full((H, W, 3), 90, np.uint8)                         # 整片同色：沒東西可認，不當掉
        f = t.Follower(flat, (10, 10, 50, 50))
        self.assertEqual(f.update(flat)[2], 0.0)
        edge = t.Follower(frames[0], (-30, -30, 10, 10))                # 框超出畫面：夾回畫面內
        self.assertTrue(all(v >= 0 for v in edge.update(frames[1])[:2]))

    def test_label_placement(self):
        self.assertEqual(t.place((100, 100), (40, 40), (20, 10)), (90.0, 95.0))
        self.assertEqual(t.place((100, 100), (40, 40), (20, 10), 'above', 5), (90.0, 65))
        self.assertEqual(t.place((100, 100), (40, 40), (20, 10), 'below', 5), (90.0, 125))
        self.assertEqual(t.place((100, 100), (40, 40), (20, 10), 'left', 5), (55, 95.0))
        self.assertEqual(t.place((100, 100), (40, 40), (20, 10), 'right', 5), (125, 95.0))


class InRender(unittest.TestCase):
    def test_overlay_label_rides_above_the_thing(self):
        layout = type('L', (), {'w': W, 'h': H, 'u': H / 1080})()
        item = {'path': 'x.png', 'kind': 'image', 'at': 0, 'dur': 2, 'mode': 'corner',
                'follow': {'x': 80 / W, 'y': 120 / H, 'size': 40 / W, 'at': 'above'}}
        over = reframe.Overlay(item, layout)
        over.picture = np.zeros((16, 48, 4), np.uint8)
        over.picture[...] = (0, 255, 0, 255)                             # 純綠標籤，畫面裡沒有這個顏色
        over.size, over.at, over.process = (48, 16), (0, 0), object()
        bg = background()
        for n in range(0, 50):
            x = 60 + n * 6
            canvas = scene(x, 100, bg)
            base = canvas.copy()
            over.put(canvas, n)
            ys, xs = np.nonzero((canvas == (0, 255, 0)).all(axis=2))
            self.assertEqual(len(xs), 48 * 16, n)                       # 標籤整個在、大小沒變
            self.assertLessEqual(abs(xs.mean() - (x + 20)), 5, n)       # 左右跟著東西
            self.assertLess(ys.max(), 100, n)                           # 在東西上方，不蓋住它
            self.assertTrue((canvas[100:140, x:x + 40] == base[100:140, x:x + 40]).all(), n)

    def test_tilted_label_still_clears_the_thing(self):
        layout = type('L', (), {'w': W, 'h': H, 'u': H / 1080})()
        item = {'path': 'x.png', 'kind': 'image', 'at': 0, 'dur': 1, 'mode': 'corner', 'rotate': 30,
                'follow': {'x': 320 / W, 'y': 200 / H, 'size': 40 / W, 'at': 'above'}}
        over = reframe.Overlay(item, layout)
        over.picture = np.zeros((16, 48, 4), np.uint8)
        over.picture[...] = (0, 255, 0, 255)
        over.size, over.at, over.process = (48, 16), (0, 0), object()
        canvas = scene(300, 180, background())
        over.put(canvas, 0)
        ys, _ = np.nonzero((canvas[..., 1] > 200) & (canvas[..., 0] < 80) & (canvas[..., 2] < 80))
        self.assertGreater(len(ys), 300)
        self.assertLess(ys.max(), 180)                                  # 斜的標籤最低的角也在東西上緣之上

    def test_follow_settings_are_checked(self):
        number = core.number
        self.assertTrue(motion2d.uses({'follow': {'x': 0.5, 'y': 0.5}}))
        self.assertEqual(motion2d.clean({'follow': {'x': 0.5, 'y': 0.4, 'at': 'on'}}, number), {'follow': {'x': 0.5, 'y': 0.4, 'size': 0.12}})
        self.assertEqual(motion2d.clean({'follow': {'x': 0.5, 'y': 0.4, 'size': 0.2, 'at': 'right'}}, number)['follow']['at'], 'right')
        for bad in ({'follow': 3}, {'follow': {'x': 2, 'y': 0}}, {'follow': {'x': 0.5, 'y': 0.5, 'size': 0.9}},
                    {'follow': {'x': 0.5, 'y': 0.5, 'at': 'behind'}}, {'follow': {'y': 0.5}}):
            with self.assertRaises(ValueError, msg=bad):
                motion2d.clean(bad, number)


if __name__ == '__main__':
    unittest.main()
