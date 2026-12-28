"""motion2d 的不變量：不看圖，只比數字。python3 -B test_motion2d.py"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import layouts  # noqa: E402
import motion2d as m  # noqa: E402
import reframe  # noqa: E402


def picture(w=40, h=20, alpha=255):
    rgba = np.random.default_rng(3).integers(0, 255, (h, w, 4), dtype=np.uint8)
    rgba[..., 3] = alpha
    return rgba


class Curves(unittest.TestCase):
    def test_every_ease_starts_at_0_and_ends_at_1(self):
        for name in m.EASES:
            self.assertAlmostEqual(m.ease(name, 0), 0, 6, name)
            self.assertAlmostEqual(m.ease(name, 1), 1, 6, name)
            self.assertEqual(m.ease(name, -3), m.ease(name, 0))
            self.assertEqual(m.ease(name, 9), m.ease(name, 1))
        for name in ('linear', 'in', 'out', 'inout'):                      # 這四個不回頭
            seen = [m.ease(name, i / 50) for i in range(51)]
            self.assertTrue(all(b >= a for a, b in zip(seen, seen[1:])), name)

    def test_keys_hit_their_values_and_hold_outside(self):
        keys = [{'t': 0.2, 'x': 0.1}, {'t': 0.6, 'x': 0.5, 'ease': 'inout'}, {'t': 0.9, 'scale': 0.4}]
        self.assertEqual(m.value_at(keys, 'x', 0.0, None), 0.1)            # 第一格之前維持
        self.assertEqual(m.value_at(keys, 'x', 0.2, None), 0.1)
        self.assertAlmostEqual(m.value_at(keys, 'x', 0.4, None), 0.3, 6)   # inout 的中點剛好一半
        self.assertEqual(m.value_at(keys, 'x', 0.6, None), 0.5)
        self.assertEqual(m.value_at(keys, 'x', 1.0, None), 0.5)            # 最後一格之後維持
        self.assertEqual(m.value_at(keys, 'scale', 0.3, 7), 0.4)           # 只有一格寫＝整段那個值
        self.assertEqual(m.value_at(keys, 'rotate', 0.3, 7), 7)            # 沒人寫＝預設
        self.assertIsNone(m.value_at(None, 'x', 0.3, None))

    def test_animation_is_identity_once_it_arrives(self):
        still = {'dx': 0.0, 'dy': 0.0, 'scale': 1.0, 'opacity': 1.0, 'rotate': 0.0}
        for kind in m.ANIMS:
            self.assertEqual(m.anim(kind, 1.0), still, kind)
            self.assertEqual(m.anim(kind, 3.0), still, kind)
            start = m.anim(kind, 0.0)
            self.assertNotEqual(start, still, kind)
            self.assertLessEqual(start['opacity'], 0.01, kind)             # 一開始都是看不見的，不會突然跳出來
        self.assertEqual(m.anim(None, 0.0), still)

    def test_state_rests_in_the_middle_and_moves_at_both_ends(self):
        item = {'anim_in': 'slide_left', 'anim_out': 'zoom', 'anim_dur': 0.5, 'rotate': 15}
        mid = m.state(item, 2.0, 4.0)
        self.assertEqual((mid['dx'], mid['dy'], mid['zoom'], mid['opacity'], mid['rotate']), (0.0, 0.0, 1.0, 1.0, 15.0))
        self.assertLess(m.state(item, 0.0, 4.0)['dx'], -0.2)
        self.assertLess(m.state(item, 4.0, 4.0)['zoom'], 0.6)
        short = m.state({'anim_in': 'fade', 'anim_out': 'fade', 'anim_dur': 2.0}, 0.5, 1.0)     # 素材比進出場短：各佔一半
        self.assertEqual(short['opacity'], 1.0)
        plain = m.state({}, 1.0, 3.0)
        self.assertEqual((plain['x'], plain['y'], plain['scale'], plain['rotate'], plain['opacity']), (None, None, None, 0.0, 1.0))


class Moves(unittest.TestCase):
    """一直動的動法。"""
    def test_every_move_starts_still_keeps_going_and_stays_in_its_room(self):
        still = m.state({}, 0, 4)
        for kind in m.MOVES:
            for power in (0.2, 1.0, 2.0):
                item = {'move': kind, 'move_power': power}
                first = m.state(item, 0, 4)
                self.assertEqual((first['mx'], first['my'], first['zoom'], first['opacity'], first['rotate']), (still['mx'], still['my'], 1.0, 1.0, 0.0), kind)
                seen = {(round(s['mx'], 5), round(s['my'], 5), round(s['zoom'], 5), round(s['rotate'], 4), s['opacity']) for s in (m.state(item, n / 30, 100) for n in range(600, 660))}
                self.assertGreater(len(seen), 1, kind)                       # 二十秒後還在動
                size = (300, 120)
                left, top, wide, high = m.room(item, size)
                for n in range(180):
                    _, _, x, y, pw, ph = m.geometry({}, m.state(item, n / 30, 1e6), size, (0, 0), (1080, 1920))
                    self.assertGreaterEqual(x, left * size[0] - 1.01, kind)
                    self.assertGreaterEqual(y, top * size[1] - 1.01, kind)
                    self.assertLessEqual(x + pw, (left + wide) * size[0] + 1.01, kind)
                    self.assertLessEqual(y + ph, (top + high) * size[1] + 1.01, kind)
        self.assertEqual(m.room({'anim_in': 'fade'}, (10, 10)), (0.0, 0.0, 1.0, 1.0))
        self.assertTrue(m.in_place({'move': 'beat', 'anim_in': 'pop'}))
        self.assertFalse(m.in_place({'move': 'beat', 'anim_out': 'slide_up'}))

    def test_moves_are_checked(self):
        self.assertEqual(m.clean({'move': 'beat', 'move_power': 1}, core.number), {'move': 'beat'})
        self.assertEqual(m.clean({'move': 'turn', 'move_power': 0.5}, core.number), {'move': 'turn', 'move_power': 0.5})
        for bad in ({'move': 'teleport'}, {'move': 'beat', 'move_power': 9}):
            with self.assertRaises(ValueError, msg=bad):
                m.clean(bad, core.number)


class Pixels(unittest.TestCase):
    def test_blend_formulas(self):
        base = np.random.default_rng(1).integers(0, 255, (8, 8, 3), dtype=np.uint8)
        top = np.random.default_rng(2).integers(0, 255, (8, 8, 3), dtype=np.uint8)
        one, zero = np.ones((8, 8), np.float32), np.zeros((8, 8), np.float32)
        white, black = np.full_like(base, 255), np.zeros_like(base)
        for mode in m.BLENDS:
            self.assertTrue((m.blend(base, top, zero, mode) == base).all(), mode)           # 透明＝底不變
            self.assertEqual(m.blend(base, top, one, mode).tolist(), m.blend(base, top, one, mode).tolist())
        self.assertTrue((m.blend(base, top, one, 'normal') == top).all())
        self.assertTrue((m.blend(base, white, one, 'multiply') == base).all())                # 乘白＝不變
        self.assertTrue((m.blend(base, black, one, 'multiply') == 0).all())
        self.assertTrue((m.blend(base, black, one, 'screen') == base).all())                  # 濾色黑＝不變
        self.assertTrue((m.blend(base, white, one, 'screen') == 255).all())
        self.assertTrue((m.blend(base, black, one, 'add') == base).all())
        self.assertTrue((m.blend(base, top, one, 'darken') == np.minimum(base, top)).all())
        self.assertTrue((m.blend(base, top, one, 'lighten') == np.maximum(base, top)).all())
        self.assertTrue((m.blend(base, base, one, 'difference') == 0).all())
        self.assertTrue((m.blend(base, top, one, 'screen') >= np.maximum(base, top) - 1).all())   # 濾色只會變亮
        self.assertTrue((m.blend(base, top, one, 'multiply') <= np.minimum(base, top) + 1).all())  # 疊底只會變暗

    def test_turn_and_flip(self):
        p = picture()
        self.assertIs(m.turned(p, 0), p)
        self.assertIs(m.turned(p, 360), p)
        self.assertTrue((m.turned(p, 0, 'h') == p[:, ::-1]).all())
        self.assertTrue((m.turned(p, 0, 'v') == p[::-1]).all())
        quarter = m.turned(p, 90)
        self.assertEqual(quarter.shape[:2], (40, 20))                       # 轉 90 度：寬高對調
        self.assertTrue((quarter[..., 3] == 255).all())
        tilted = m.turned(p, 30)
        self.assertGreater(tilted.shape[0], 20)
        self.assertGreater(tilted.shape[1], 40)
        self.assertEqual(tuple(tilted[0, 0]), (0, 0, 0, 0))                 # 轉出來的角落是透明的
        self.assertAlmostEqual(float(tilted[..., 3].sum()) / 255, 40 * 20, delta=40 * 20 * 0.06)   # 面積不變

    def test_shadow(self):
        p = picture()
        same, pad = m.shadowed(p, 0, 4)
        self.assertIs(same, p)
        self.assertEqual(pad, 0)
        big, pad = m.shadowed(p, 0.8, 4)
        self.assertGreater(pad, 0)
        self.assertEqual(big.shape[:2], (20 + pad * 2, 40 + pad * 2))
        self.assertTrue((big[pad:pad + 20, pad:pad + 40, 3] == 255).all())  # 素材本身還是不透明
        self.assertTrue((np.abs(big[pad:pad + 20, pad:pad + 40, :3].astype(int) - p[..., :3]) <= 1).all())
        self.assertGreater(int(big[pad + 22, pad + 20, 3]), 0)              # 右下方有影子
        self.assertGreater(int(big[pad + 22, pad + 20, 3]), int(big[pad - 3, pad + 20, 3]))   # 影子偏右下
        self.assertFalse(big[pad + 22, pad + 20, :3].any())                 # 影子是黑的

    def test_paste_clips_and_matches_the_old_integer_math(self):
        p = picture(alpha=180)
        canvas = np.full((60, 80, 3), 50, np.uint8)
        before = canvas.copy()
        for x, y in ((-200, 0), (0, -200), (500, 0), (0, 500)):             # 整個在畫面外＝不變
            m.paste(canvas, p, x, y)
            self.assertTrue((canvas == before).all())
        m.paste(canvas, p, 10, 5)
        alpha = p[..., 3:4].astype(np.uint16)
        want = ((before[5:25, 10:50].astype(np.uint16) * (255 - alpha) + p[..., :3].astype(np.uint16) * alpha + 127) // 255).astype(np.uint8)
        self.assertTrue((canvas[5:25, 10:50] == want).all())                # 和 Overlay.put 原本的算法逐位元一樣
        self.assertTrue((canvas[30:] == 50).all())
        half = before.copy()
        m.paste(half, p, 70, 50)                                            # 只有左上角一塊在畫面裡
        self.assertFalse((half[50:, 70:] == 50).all())
        self.assertTrue((half[:50] == 50).all())
        frozen = picture()
        frozen.setflags(write=False)
        m.paste(before.copy(), frozen, 3, 3, 'screen', 0.5)                 # 不改傳進來的素材


class Wiring(unittest.TestCase):
    def layout(self):
        return type('L', (), {'w': 200, 'h': 120, 'u': 0.1})()

    def overlay(self, **extra):
        item = dict({'path': 'x.png', 'kind': 'image', 'at': 0, 'dur': 2, 'mode': 'corner'}, **extra)
        over = reframe.Overlay(item, self.layout())
        over.picture = np.full((30, 50, 4), 255, np.uint8)
        over.size, over.at, over.process = (50, 30), (140, 10), object()
        return over

    def test_plain_overlay_is_untouched_by_this_module(self):
        self.assertFalse(m.uses({'mode': 'corner', 'opacity': 0.5, 'scale': 0.3}))
        a, b = np.full((120, 200, 3), 20, np.uint8), np.full((120, 200, 3), 20, np.uint8)
        self.overlay().put(a, 10)
        m.paste(b, np.full((30, 50, 4), 255, np.uint8), 140, 10)
        self.assertTrue((a == b).all())

    def test_keys_move_the_window_from_start_to_end(self):
        over = self.overlay(keys=[{'t': 0, 'x': 0.0, 'y': 0.0}, {'t': 1, 'x': 0.5, 'y': 0.5}])
        first, last = np.zeros((120, 200, 3), np.uint8), np.zeros((120, 200, 3), np.uint8)
        over.put(first, 0)
        over.put(last, 59)
        self.assertTrue((first[0:30, 0:50] == 255).all())
        self.assertFalse(first[40:, 60:].any())
        ys, xs = np.nonzero(last[..., 0])
        self.assertGreater(xs.min(), 90)                                    # 走到右下去了
        self.assertGreater(ys.min(), 50)
        self.assertEqual(int((last[..., 0] == 255).sum()), 50 * 30)         # 大小沒變

    def test_fade_in_starts_invisible_and_ends_solid(self):
        over = self.overlay(anim_in='fade', anim_dur=0.5)
        start, later = np.zeros((120, 200, 3), np.uint8), np.zeros((120, 200, 3), np.uint8)
        over.put(start, 0)
        over.put(later, 30)
        self.assertFalse(start.any())
        self.assertTrue((later[10:40, 140:190] == 255).all())

    def test_slide_out_leaves_the_frame_without_crashing(self):
        over = self.overlay(anim_out='slide_right', anim_dur=0.5, rotate=20, shadow=0.6, blend='screen')
        for n in range(0, 60, 7):
            canvas = np.full((120, 200, 3), 30, np.uint8)
            over.put(canvas, n)
            self.assertEqual(canvas.shape, (120, 200, 3))
            self.assertTrue((canvas >= 30).all())                           # 濾色只會變亮，陰影在濾色下不變暗

    def test_real_picture_file_through_ffmpeg_and_back(self):
        """真的檔案：ffmpeg 解素材 → 逐格貼 → ffmpeg 編成影片 → 讀回格數。"""
        import json
        import subprocess
        import tempfile
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'card.png'
            Image.fromarray(np.full((90, 160, 3), (240, 200, 40), np.uint8)).save(src)
            layout = type('L', (), {'w': 320, 'h': 180, 'u': 0.2, 'tall': False, 'steps_y': 0})()
            item = {'path': str(src), 'kind': 'image', 'at': 0, 'dur': 1, 'mode': 'corner', 'x': 0.1, 'y': 0.1, 'scale': 0.3,
                    'rotate': 10, 'shadow': 0.5, 'anim_in': 'pop', 'anim_out': 'slide_down', 'anim_dur': 0.3,
                    'keys': [{'t': 0, 'x': 0.1, 'y': 0.1, 'scale': 0.3}, {'t': 1, 'x': 0.5, 'y': 0.4, 'scale': 0.4, 'ease': 'inout'}]}
            over = reframe.Overlay(item, layout)
            out = Path(tmp) / 'out.mp4'
            enc = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '320x180', '-r', '30',
                                    '-i', '-', '-pix_fmt', 'yuv420p', str(out)], stdin=subprocess.PIPE)
            changed = []
            for n in range(30):
                canvas = np.full((180, 320, 3), 25, np.uint8)
                over.put(canvas, n)
                changed.append(int(np.abs(canvas.astype(int) - 25).sum()))
                enc.stdin.write(canvas.tobytes())
            over.close()
            enc.stdin.close()
            self.assertEqual(enc.wait(), 0)
            got = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-count_frames', '-select_streams', 'v:0', '-show_entries',
                                             'stream=nb_read_frames', '-of', 'json', str(out)], capture_output=True, check=True).stdout)
            self.assertEqual(int(got['streams'][0]['nb_read_frames']), 30)
            self.assertEqual(changed[0], 0)                                 # 進場第一格看不見
            self.assertGreater(changed[15], 96 * 54 * 100)                  # 中間看得到
            self.assertLess(changed[29], changed[15])                       # 出場在淡掉

    def test_validation_and_layout_choice(self):
        number = core.number
        self.assertEqual(m.clean({'rotate': 0, 'shadow': 0, 'blend': 'normal', 'anim_dur': 0.3}, number), {})
        got = m.clean({'rotate': 12.34, 'flip': 'h', 'shadow': 0.5, 'blend': 'screen', 'anim_in': 'pop', 'anim_dur': 0.3,
                       'keys': [{'t': 1, 'x': 0.5}, {'t': 0, 'x': 0.1, 'ease': 'linear'}]}, number)
        self.assertEqual(got['keys'], [{'t': 0.0, 'x': 0.1}, {'t': 1.0, 'x': 0.5}])               # 照時間排好、預設值不存
        self.assertEqual((got['rotate'], got['flip'], got['shadow'], got['blend'], got['anim_in'], got['anim_dur']),
                         (12.3, 'h', 0.5, 'screen', 'pop', 0.3))
        for bad in ({'rotate': 999}, {'flip': 'x'}, {'shadow': 3}, {'blend': 'magic'}, {'anim_in': 'teleport'},
                    {'keys': [{'t': 0, 'x': 0}]}, {'keys': [{'t': 0, 'x': 0}, {'t': 0, 'x': 1}]}, {'keys': [{'t': 0}, {'t': 1, 'x': 1}]},
                    {'keys': [{'t': 0, 'x': 0}, {'t': 1, 'x': 1, 'ease': 'wobble'}]}, {'keys': 'no'}):
            with self.assertRaises(ValueError, msg=bad):
                m.clean(bad, number)
        self.assertTrue(layouts.reshaping({'output': {}, 'overlays': [{'mode': 'corner', 'shadow': 0.5}]}))
        self.assertEqual(layouts.reshaping({'output': {}, 'overlays': [{'mode': 'corner'}]}), layouts.reshaping({'output': {}, 'overlays': []}))


if __name__ == '__main__':
    unittest.main()
