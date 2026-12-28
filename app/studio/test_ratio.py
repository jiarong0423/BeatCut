"""每種比例、自訂尺寸都要能用：直式影片出方形、橫式不留黑邊；頭頂不拉出頭髮；標題整組置中；字幕不切開詞。python3 -B test_ratio.py"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import board
import core
import fx
import layouts
import live
import mcp_server
import reframe
import segments
import sound

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'cover'))
import cover_gate as gate  # noqa: E402

WIDE = [1920, 1080]


def project(case, sizes, ratio, fill='auto', theme='', blank='s01'):
    it = core.Project.__new__(core.Project)
    it.job, it.footage_cache = {'blank': blank}, {}
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    it.asset_path = lambda name: Path(folder.name) / name
    for name in sizes:
        it.asset_path(name).write_bytes(b'x')
    for target, fake in (('shown_size', lambda path: sizes[Path(path).name]), ('duration', lambda path: 2.0)):
        patch = mock.patch.object(core, target, side_effect=fake)
        patch.start()
        case.addCleanup(patch.stop)
    return it, {'footage': list(sizes), 'output': {'ratio': ratio, 'fill': fill, 'theme': theme}, 'freeze': []}


class Placing(unittest.TestCase):
    TALL, FLAT = {'t.mp4': (1080, 1920)}, {'w.mp4': (1920, 1080)}

    def test_which_canvas_and_which_way_to_fit(self):
        both = {**self.TALL, **self.FLAT}
        side = round((1 - 1080 * 9 / 16 / 1920) / 2, 4)
        for sizes, ratio, fill, canvas, fits in (
                (self.TALL, '1:1', 'auto', [1080, 1080], [{}]), (self.TALL, '4:5', 'auto', [1080, 1350], [{}]),
                (self.TALL, '1:1', 'blur', [1080, 1080], [{'fit': 'blur'}]), (self.TALL, '4:5', 'black', [1080, 1350], [{'fit': 'black'}]),
                (self.TALL, '1:1', 'crop', [1080, 1080], [{'fit': 'crop'}]), (self.TALL, '9:16', 'crop', [1080, 1920], [{}]),
                (self.TALL, '16:9', 'auto', WIDE, [{'fit': 'blur', 'bars': side}]), (self.TALL, '1:1', 'window', WIDE, [{'fit': 'blur', 'bars': side}]),
                (self.FLAT, '1:1', 'blur', WIDE, [{}]), (self.FLAT, '9:16', 'auto', WIDE, [{}]),
                (both, '9:16', 'auto', WIDE, [{'fit': 'blur', 'bars': side}, {}]), (both, '1:1', 'black', WIDE, [{'fit': 'black', 'bars': side}, {}])):
            it, state = project(self, sizes, ratio, fill)
            self.assertEqual(it.canvas(state), canvas, (sizes, ratio, fill))
            rows = it.footage(state)
            self.assertEqual([{k: r[k] for k in ('fit', 'bars') if k in r} for r in rows], fits, (sizes, ratio, fill))
            units = [u for u in it.units([{'id': 's01', 'frame0': 0, 'frames': 30}], rows) if u.get('footage')]
            self.assertEqual([{k: u[k] for k in ('fit', 'bars') if k in u} for u in units], fits)

    def test_a_changed_fit_is_a_different_clip(self):
        with tempfile.TemporaryDirectory() as folder:
            film = Path(folder) / 'a.mp4'
            film.write_bytes(b'x')
            unit = {'u': 'v:a.mp4', 'footage': 'a.mp4', 'path': str(film), 'len': 30}
            keys = {segments.clean_keys([dict(unit, **more)], [], {}, [])['v:a.mp4'] for more in ({}, {'fit': 'blur'}, {'fit': 'black'}, {'fit': 'crop'})}
            self.assertEqual(len(keys), 4)
            self.assertEqual(segments.clean_keys([dict(unit, fit='')], [], {}, []), segments.clean_keys([unit], [], {}, []))     # 照預設放的，舊的分段檔照用

    def test_no_black_beside_a_tall_film_unless_asked(self):
        with tempfile.TemporaryDirectory() as folder:
            film, out = Path(folder) / 'film.mp4', Path(folder) / 'out.mp4'
            segments.assemble.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=red:s=360x640:r=30:d=1', '-pix_fmt', 'yuv420p', str(film)])
            self.addCleanup(segments.use_canvas, segments.WIDE)
            for canvas, fit, dark in ((WIDE, 'blur', False), (WIDE, 'black', True), ((1080, 1080), '', False), ((1080, 1080), 'crop', False),
                                      ((1080, 1080), 'blur', False), ((1080, 1080), 'black', True)):
                segments.use_canvas(tuple(canvas))
                segments.aim.cache_clear()
                with mock.patch.object(fx, 'faces_at', return_value=()):
                    segments.draw_footage({'path': str(film), 'len': 4, 'fit': fit}, out)
                got = next(fx.read_frames(out, 1))
                self.assertEqual(got.shape[:2], (canvas[1], canvas[0]))
                self.assertGreater(got[canvas[1] // 2, canvas[0] // 2, 0], 200)
                self.assertEqual(got[canvas[1] // 2, 20, 0] < 40, dark, (canvas, fit))

    def test_a_tall_film_cut_to_a_square_keeps_the_whole_face_in_the_upper_half(self):
        with tempfile.TemporaryDirectory() as folder:
            film = Path(folder) / 'f.mp4'
            film.write_bytes(b'x')
            for top in (20, 100, 250, 400, 520):                                      # 640 高的縮圖上，臉在各種高度
                segments.aim.cache_clear()
                face = (130, top, 230, top + 100)
                with mock.patch.object(core, 'shown_size', return_value=(1080, 1920)), mock.patch.object(core, 'duration', return_value=8.0), \
                        mock.patch.object(fx, 'faces_at', return_value=(face,)):
                    x, y = segments.aim(str(film), 1, (1080, 1080))
                half = 1080 / 1920 / 2
                a, b = (top / 640 - (y - half)) / (2 * half), ((top + 100) / 640 - (y - half)) / (2 * half)
                self.assertTrue(-1e-6 <= a and b <= 1 + 1e-6, (top, a, b))
                self.assertTrue(half - 1e-6 <= y <= 1 - half + 1e-6 and x == 0.5)
                if 100 <= top <= 400:
                    self.assertLess((a + b) / 2, 0.5)

    def test_the_layout_plan_tells_where_the_film_is_and_the_cut_stays_on_it(self):
        it, state = project(self, {'t.mp4': (1080, 1920), 'w.mp4': (1920, 1080)}, '9:16')
        units = it.units([{'id': 's01', 'frame0': 0, 'frames': 30}], it.footage(state))
        state.update(backdrop=[], burn=False, substyle=None)
        clips = [['v:t.mp4', 0, 30, 1.0], ['v:w.mp4', 0, 30, 1.0]]
        plan, _ = layouts.plan(state, [], units, clips, {}, [], 0.5, [], [], [], set())
        self.assertEqual([len(s) for s in plan['segments']], [4, 3])
        face = {'who': 'face', 'range': None, 'samples': [(0, (1000.0, 500.0, 200.0))], 'bars': 0}
        frame = np.full((1080, 1920, 3), (0, 0, 255), np.uint8)                       # 補的底＝藍，影片＝紅
        left = round(plan['segments'][0][3]['bars'] * 1920)
        frame[:, left:1920 - left] = (255, 0, 0)
        close = dict(face, samples=[(0, (960.0, 330.0, 200.0))])                      # 頭頂很近：橫的會縮小補頭頂，直的不行（兩邊會露底）
        composer = reframe.Composer(dict(plan, ratio='9:16', height=720), (1920, 1080), 60, plan['segments'], [close, close])
        self.assertEqual(list(composer.scales), [1])
        self.assertLess(composer.scales[1], 1)
        self.assertGreater(composer.under(5, frame)[:, 4:-4, 0].min(), 200)
        for ratio, fill in (('9:16', 'auto'), ('9:16', 'blur'), ('4:5', 'auto'), ('1:1', 'blur')):
            composer = reframe.Composer(dict(plan, ratio=ratio, fill=fill, height=720), (1920, 1080), 60, plan['segments'], [face, face])
            got = composer.under(5, frame)
            red = np.flatnonzero(got[got.shape[0] // 2, :, 0] > 200)
            self.assertLessEqual(abs(red[0] - (got.shape[1] - 1 - red[-1])), 3, (ratio, fill))      # 影片在正中間，沒有裁到一邊的底
            self.assertGreaterEqual(len(red), min(got.shape[1], round(got.shape[0] * 9 / 16)) - 4, (ratio, fill))      # 滿高，沒有被縮小

    def test_live_preview_reopens_the_film_when_the_fit_changes(self):
        films = {}
        reel = live.Reel.__new__(live.Reel)
        reel.films, reel.canvas = live.OrderedDict(films), (1080, 1080)
        made = []
        with mock.patch.object(live, 'Film', side_effect=lambda path, size, fit: made.append(fit) or mock.Mock()), \
                mock.patch.object(core, 'shown_size', return_value=(1080, 1920)), mock.patch.object(segments, 'aim', return_value=None):
            for fit in ('blur', 'black', 'blur'):
                reel.film({'path': __file__, 'made': False, 'fit': fit}, (540, 540))
        self.assertEqual((len(made), made[0] != made[1]), (2, True))


class AnySize(unittest.TestCase):
    SIZES = [(1200, 628), (1080, 1440), (1440, 1080), (2520, 1080), (628, 1200), (1080, 2700), (1200, 1200), (1600, 900), (820, 1000), (3840, 1646), (360, 360)]

    def test_the_film_is_exactly_the_size_asked_for(self):
        for size in self.SIZES:
            out = sound.clean_output(sound.from_size(*size))
            self.assertEqual(sound.frame_size(out), size)
            self.assertEqual(sound.clean_output(out), out)
        self.assertEqual(sound.from_size(1080, 1920), {'ratio': '9:16', 'height': 1080})
        self.assertEqual(sound.from_size(1201, 629), sound.from_size(1200, 628))              # 奇數少一像素
        self.assertEqual(sound.clean_output(sound.from_size(1920, 1080)), {})
        for bad in ((100, 100), (4000, 2000), (2000, 500), (0, 0), (-1080, 1080), (1080.5, 1080), (True, 1080)):
            with self.assertRaises(ValueError):
                sound.from_size(*bad)
        for bad in ({'ratio': '1:0'}, {'ratio': ''}, {'ratio': None}, {'ratio': '21:9', 'height': 2160}, {'height': '1080'}, {'height': True}):
            with self.assertRaises(ValueError):
                sound.clean_output(bad)

    def test_the_page_counts_sizes_like_the_server(self):
        page = Path(core.__file__).with_name('ui.html').read_text(encoding='utf-8')
        code = '\n'.join([re.search(r"const RATIOS = .*?;", page).group(0), *(re.search(rf'function {name}\(.*?\n}}\n', page, re.S).group(0) for name in ('sizeOf', 'sizeToOutput'))])
        asked = [*self.SIZES, (1201, 629), (1080, 1920), (100, 100), (4000, 2000), (2000, 500), (0, 0)]
        code += f'\nconsole.log(JSON.stringify({{ ratios: RATIOS, got: {json.dumps(asked)}.map(([w, h]) => {{ const o = sizeToOutput(w, h); return o.error ? null : [o, sizeOf(o)]; }}) }}));'
        res = json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)
        self.assertEqual(res['ratios'], list(sound.RATIOS))
        for size, got in zip(asked, res['got']):
            try:
                want = sound.from_size(*size)
            except ValueError:
                want = None
            self.assertEqual(got, want and [want, list(sound.frame_size(want))], size)

    def test_going_back_to_a_listed_ratio_drops_the_odd_height(self):
        odd = sound.clean_output(sound.from_size(1200, 628))
        self.assertEqual(sound.turned(odd, '9:16')['height'], 1080)
        self.assertEqual(sound.turned({'ratio': '1:1', 'height': 720}, '9:16')['height'], 720)
        state = {'output': odd}
        mcp_server.output_set(None, state, {'ratio': '3:4'})
        self.assertEqual(sound.frame_size(sound.clean_output(state['output'])), (1080, 1440))
        mcp_server.output_set(None, state, {'size': '1200x628', 'fill': 'blur'})
        self.assertEqual((sound.frame_size(state['output']), state['output']['fill']), ((1200, 628), 'blur'))
        with self.assertRaises(ValueError):
            mcp_server.output_set(None, state, {'size': '大一點'})

    def test_each_size_keeps_its_own_file(self):
        names = [core.format_key(sound.clean_output(sound.from_size(*size))) for size in self.SIZES] + ['16x9', '9x16', '16x9_720p']
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(names[:2], ['1200x628', '3x4'])

    def test_a_film_wider_than_the_screen_uses_its_own_canvas(self):
        for sizes, ratio, fill, canvas, fits in (
                ({'w.mp4': (1920, 1080)}, '7:3', 'auto', [2520, 1080], [{}]), ({'t.mp4': (1080, 1920)}, '7:3', 'auto', [2520, 1080], [{'fit': 'blur'}]),
                ({'t.mp4': (1080, 1920)}, '4:3', 'auto', [1440, 1080], [{'fit': 'blur'}]), ({'t.mp4': (1080, 1920)}, '4:3', 'crop', [1440, 1080], [{'fit': 'crop'}]),
                ({'c.mp4': (2520, 1080)}, '2:1', 'auto', [2160, 1080], [{}]), ({'w.mp4': (1920, 1080)}, '3:4', 'auto', WIDE, [{}]), ({'t.mp4': (1080, 1920)}, '3:4', 'auto', [1080, 1440], [{}])):
            it, state = project(self, sizes, ratio, fill)
            self.assertEqual(it.canvas(state), canvas, (sizes, ratio, fill))
            self.assertEqual([{k: r[k] for k in ('fit', 'bars') if k in r} for r in it.footage(state)], fits, (sizes, ratio, fill))

    def test_a_wide_picture_in_a_wider_film_is_never_cut(self):
        frame = np.full((1080, 1920, 3), 255, np.uint8)
        frame[:60] = frame[-60:] = (255, 0, 0)                                        # 上下的紅邊要看得到
        for fill, whole in (('auto', True), ('black', True), ('blur', True), ('crop', False)):
            composer = reframe.Composer({'ratio': '7:3', 'height': 720, 'fill': fill}, (1920, 1080), 30, [[0, 30, 'card']], [{'who': None, 'range': None, 'samples': []}])
            got = composer.under(3, frame)
            self.assertEqual(got.shape, (720, 1680, 3))
            self.assertEqual(got[4, 840, 1] < 60 and got[-5, 840, 1] < 60, whole, fill)

    def test_a_slightly_wider_size_is_cut_from_below_not_from_the_head(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        frame[:8] = 255                                              # 頭頂就在畫面最上緣
        nobody = [{'who': None, 'range': None, 'samples': []}]
        for kind, kept in (('video', True), ('card', False)):       # 圖卡沒有頭的問題：照舊切正中間
            composer = reframe.Composer({'ratio': '1200:628', 'height': 628, 'fill': 'auto'}, (1280, 720), 30, [[0, 30, kind]], nobody)
            self.assertEqual(composer.under(3, frame)[:4].mean() > 200, kept, kind)

    def test_captions_and_panels_stay_inside_every_size(self):
        for size in self.SIZES:
            layout = reframe.Layout(*size)
            x, y, w, h = layout.card
            self.assertTrue(x >= 0 and y >= 0 and x + w <= size[0] and y + h <= size[1], (size, layout.card))
            a, b, c, d = layout.panel
            self.assertTrue(0 <= a < c <= size[0] and 0 <= b < d <= size[1], (size, layout.panel))
            layer = np.asarray(reframe.caption_layer(layout, '第二句稍微長一點看會不會出框', 'plain', (255, 206, 72), None))[..., 3]
            rows, cols = np.flatnonzero(layer.max(axis=1) > 128), np.flatnonzero(layer.max(axis=0) > 128)
            self.assertEqual(layer.shape, size[::-1])
            self.assertTrue(rows[0] > 0 and rows[-1] < size[1] - 1 and cols[0] > 0 and cols[-1] < size[0] - 1, size)

    def test_boards_make_cards_for_the_new_sizes(self):
        self.assertEqual([bool(board.why_plain({'note': '說明｜重點'}, r)) for r in ('3:4', '300:157', '9:10')], [False, False, True])


class HeadRoom(unittest.TestCase):
    def test_the_space_above_is_real_background_and_never_hair(self):
        rng = np.random.default_rng(5)
        source = np.zeros((1080, 1920, 3), np.uint8)
        source[:] = np.repeat(rng.integers(90, 220, (1, 48, 3)), 40, axis=1)            # 一條一條的背景
        source[130:, 800:1120] = (10, 10, 10)                                           # 人：頭頂在 12%
        out = reframe.framed(source, 1080, 1920, 960.0, 0.84, 0.12)
        top = 1920 - round(1920 * 0.84)
        self.assertEqual(out.shape, (1920, 1080, 3))
        self.assertGreater(int(out[:top].min()), 60)                                    # 上面補的地方沒有黑（頭髮）
        self.assertLess(np.abs(out[top - 1].astype(int) - out[top].astype(int)).mean(), 4)      # 接縫兩邊一樣
        self.assertLess(np.abs(np.diff(out[0].astype(int), axis=0)).max(), np.abs(np.diff(out[top - 1].astype(int), axis=0)).max())      # 越上面越模糊

    def test_no_growing_when_the_head_is_cut_for_a_while(self):
        face = lambda cy: (960.0, float(cy), 200.0)
        segs = [[0, 100, 'video'], [100, 200, 'video']]
        route = lambda ys: {'who': 'face', 'range': None, 'samples': [(i * 5, face(y)) for i, y in enumerate(ys)]}
        fine = route([330] * 20)
        plan = {'ratio': '9:16', 'height': 720}
        scales = lambda *routes: list(reframe.Composer(plan, (1920, 1080), 200, segs, list(routes)).scales.values())
        self.assertTrue(all(s < 1 for s in scales(fine, fine)))
        self.assertTrue(all(s < 1 for s in scales(fine, route([330] * 19 + [150]))))      # 只有一次偵測飄掉：照補
        self.assertEqual(scales(fine, route([330] * 14 + [150] * 6)), [1.0, 1.0])         # 頭頂被切掉一陣子：整串都不補，大小一致


class Lines(unittest.TestCase):
    def test_words_come_from_the_system_on_every_computer(self):
        """三種系統都要真的會斷詞，不是退回逐字切。"""
        import captions
        for text, whole in (('你們到底有沒有聽到我剛剛講的話', '有沒有'), ('整個台灣一年要花掉多少錢', '台灣'), ('零件價格公開之後', '價格')):
            starts, at = captions.zh_words.word_starts(text), text.index(whole)
            self.assertIn(at, starts)
            self.assertFalse(set(range(at + 1, at + len(whole))) & set(starts), (text, starts))

    def test_words_stay_whole_and_nothing_is_lost(self):
        for text in ('第二句稍微長一點看會不會出框', '你們到底有沒有聽到我剛剛講的話', '這台車大概還可以再開個十年左右吧', '零件價格公開之後就一直被罵到現在'):
            for size in (60, 80):
                for limit in (640, 760, 900):
                    rows = reframe.wrap(text, 'noto', size, limit)
                    if not rows:
                        continue
                    self.assertEqual(''.join(rows), text)
                    self.assertTrue(all(reframe.text_width(r, 'noto', size) <= limit for r in rows))
                    if len(rows) == 2:
                        self.assertNotIn(rows[1][0], reframe.NO_HEAD)
                        for whole in ('會不會', '有沒有'):
                            self.assertEqual(whole in text, any(whole in r for r in rows), rows)
        self.assertEqual(reframe.wrap('第二句稍微長一點看會不會出框', 'noto', 80, 900), ['第二句稍微長一點', '看會不會出框'])
        self.assertIn(4, reframe.good_cuts('他說的話一點都不對'))
        limit = reframe.text_width('整個台灣一年要花掉100億', 'noto', 60)
        self.assertTrue(any('100億' in r for r in reframe.wrap('整個台灣一年要花掉100億台幣', 'noto', 60, limit)))
        with mock.patch('captions.boundaries', side_effect=lambda text: set(range(len(text)))):      # 沒有斷詞器的電腦也能分
            reframe.good_cuts.cache_clear()
            self.assertEqual(''.join(reframe.wrap('第二句稍微長一點看會不會出框', 'noto', 80, 900)), '第二句稍微長一點看會不會出框')
        reframe.good_cuts.cache_clear()


class Titles(unittest.TestCase):
    LOW = 0.66

    def scene(self, faces, tall=0.06, ys=(0.10, 0.17), extra=(), person=None):
        items = [{'id': f'text{n}', 'kind': 'text', 't0': 0, 't1': 4, 'box': [0.25, y - tall / 2, 0.75, y + tall / 2], 'low': self.LOW} for n, y in enumerate(ys)]
        items.append({'id': 'caption0', 'kind': 'caption', 't0': 0, 't1': 4, 'box': [0.1, 0.70, 0.9, 0.80], 'slots': [0.75, 0.18]})
        return {'items': items + list(extra), 'protect': [{'t': float(t), 'faces': [f] if f else [], 'person': person} for t, f in enumerate(faces)]}

    def both(self, report):
        a, b = report['boxes']['text0'], report['boxes']['text1']
        self.assertEqual(report['verdict'], 'PASS', report['after'])
        self.assertLess((a[1] + a[3]) / 2, (b[1] + b[3]) / 2)                             # 第一行還在第二行上面
        self.assertAlmostEqual((a[0] + a[2]) / 2, (b[0] + b[2]) / 2, places=3)            # 左右對齊
        self.assertLessEqual(a[3], b[1] + 0.011)                                         # 不疊在一起
        self.assertAlmostEqual((a[3] - a[1]) / (b[3] - b[1]), 1.0, places=2)              # 一起縮放
        return a, b

    def test_two_lines_move_together_and_stay_in_the_middle(self):
        a, b = self.both(gate.run(self.scene([[0.4, 0.05, 0.6, 0.25]] * 4), fix=True))
        self.assertAlmostEqual((a[0] + a[2]) / 2, 0.5, places=3)
        self.assertLessEqual(b[3], self.LOW + 1e-3)                                      # 在字幕上面，不會跑到字幕下面
        self.assertGreater(a[1], 0.27)

    def test_lines_that_overlap_in_a_shorter_picture_are_spread(self):
        self.both(gate.run(self.scene([None] * 4, tall=0.11), fix=True))

    def test_nothing_in_the_way_nothing_moves(self):
        self.assertEqual(gate.run(self.scene([[0.4, 0.3, 0.6, 0.5]] * 4), fix=True)['moves'], [])

    def test_when_the_middle_is_taken_the_pair_goes_aside_together(self):
        scene = self.scene([[0.42, 0.05, 0.58, 0.30], [0.42, 0.25, 0.58, 0.50], [0.42, 0.45, 0.58, 0.68], [0.42, 0.45, 0.58, 0.68]])
        for item in scene['items'][:2]:
            item['box'][0], item['box'][2] = 0.38, 0.62
        a, _ = self.both(gate.run(scene, fix=True))
        self.assertGreater(abs((a[0] + a[2]) / 2 - 0.5), 0.1)

    def test_only_the_spot_right_above_the_captions_is_judged_like_a_caption(self):
        mask = ['0' * 9 + '1' * 18 + '0' * 9 if 20 <= r < 52 else '0' * 36 for r in range(gate.ROWS)]
        limit = lambda box, **more: [b['limit'] for b in gate.run({'items': [{'id': 'a', 'kind': 'text', 't0': 0, 't1': 1, 'box': box, **more}],
                                                                  'protect': [{'t': 0.0, 'faces': [], 'person': mask}]})['after'] if b['rule'] == 'person']
        self.assertEqual(limit([0.25, 0.54, 0.75, 0.66], low=self.LOW), [])              # 字幕正上方、置中：照字幕的標準
        self.assertEqual(limit([0.25, 0.54, 0.75, 0.66]), [0.12])                         # 不是標題：照舊
        self.assertEqual(limit([0.25, 0.38, 0.75, 0.50], low=self.LOW), [0.12])           # 放在胸口：照舊
        self.assertEqual(limit([0.20, 0.54, 0.70, 0.66], low=self.LOW), [0.12])           # 不置中：照舊
        face = gate.run({'items': [{'id': 'a', 'kind': 'text', 't0': 0, 't1': 1, 'box': [0.25, 0.54, 0.75, 0.66], 'low': self.LOW}],
                         'protect': [{'t': 0.0, 'faces': [[0.4, 0.45, 0.6, 0.57]], 'person': None}]})
        self.assertEqual([b['rule'] for b in face['after']], ['face'])                    # 臉還是一點都不能蓋


if __name__ == '__main__':
    unittest.main()
