#!/usr/bin/env python3
"""直橫版型的不變量（不看圖）。跑法：python3 -B test_reframe.py"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import reframe

SRC, CROP = 1920.0, 1080 * 1080 / 1920


class CropPath(unittest.TestCase):
    def check(self, path):
        self.assertTrue((path >= CROP / 2 - 1e-6).all() and (path <= SRC - CROP / 2 + 1e-6).all(), '裁框出了原畫面')

    def test_still_face_never_moves(self):
        jitter = [(f, 960 + (12 if f % 10 else -12)) for f in range(0, 300, 5)]
        path = reframe.crop_path(jitter, 300, SRC, CROP)
        self.check(path)
        self.assertEqual(float(np.ptp(path)), 0.0)

    def test_walking_face_is_followed_smoothly(self):
        samples = [(f, 400 if f < 150 else 1500) for f in range(0, 450, 5)]
        path = reframe.crop_path(samples, 450, SRC, CROP)
        self.check(path)
        step = np.diff(path)
        self.assertLessEqual(float(np.abs(step).max()), CROP * 0.5 / reframe.FPS + 1e-6)
        self.assertLessEqual(float(np.abs(np.diff(step)).max()), CROP * 0.8 / reframe.FPS ** 2 * 2 + 1e-6)
        self.assertLess(abs(path[-1] - 1500), CROP * 0.2, '最後沒跟到臉')

    def test_edge_face_is_clamped_and_no_face_is_none(self):
        self.check(reframe.crop_path([(0, 5.0), (60, 1915.0)], 90, SRC, CROP))
        self.assertIsNone(reframe.crop_path([(0, None), (5, None)], 90, SRC, CROP))

    def test_padded_bars_stay_outside_the_crop(self):
        bright = np.full(1920, 180, np.uint8)
        bright[:264] = bright[-264:] = 3                      # 4:3 補成 16:9
        self.assertEqual(reframe.side_bars(bright), 264)
        path = reframe.crop_path([(0, 300.0), (60, 1700.0)], 90, SRC, 1200, bars=264)
        self.assertTrue((path >= 264 + 600 - 1e-6).all() and (path <= 1920 - 264 - 600 + 1e-6).all(), '裁到黑邊')
        self.assertTrue((reframe.crop_path([(0, 300.0)], 30, SRC, 1500, bars=264) == 960).all(), '放不下時要放正中間')
        bright[:264] = 180                                     # 只有右邊暗＝畫面本來就暗
        self.assertEqual(reframe.side_bars(bright), 0)
        self.assertEqual(reframe.side_bars(np.zeros(1920, np.uint8)), 0)

    def test_main_face_prefers_big_and_near(self):
        boxes = [(100, 100, 200, 220), (900, 100, 1200, 460)]
        self.assertAlmostEqual(reframe.main_face(boxes, None)[0], 1050)
        self.assertIsNone(reframe.main_face([], None))


class Placement(unittest.TestCase):
    def layouts(self):
        for ratio in ('16:9', '9:16', '4:5', '1:1'):
            for height in (1080, 720):
                size = reframe.sound.frame_size({'ratio': ratio, 'height': height})
                yield ratio, reframe.Layout(*size)

    def test_boxes_inside_frame(self):
        for ratio, l in self.layouts():
            x, y, w, h = l.card
            self.assertTrue(0 <= x and x + w <= l.w and 0 <= y and y + h <= l.h, ratio)
            x0, y0, x1, y1 = l.panel
            self.assertTrue(0 <= x0 < x1 <= l.w and 0 <= y0 < y1 <= l.h, ratio)
            cx, cy, r = l.pip
            self.assertTrue(r <= cx <= l.w - r and r <= cy <= l.h - r, ratio)

    def test_vertical_captions_sit_in_band(self):
        for ratio, l in self.layouts():
            if ratio == '9:16':
                self.assertTrue(0.72 <= l.caption_y / l.h <= 0.80)

    def test_long_text_never_leaves_the_frame(self):
        text = '超長標題測試超長標題測試超長標題測試超長標題測試超長標題測試超長標題測試超長標題測試超長標題測試'
        for limit in (300, 900, 1600):
            rows, size = reframe.fit_lines(text, 'noto', 120, limit, 2, 40)
            self.assertLessEqual(len(rows), 2)
            for row in rows:
                self.assertLessEqual(reframe.text_width(row, 'noto', size), limit)

    def test_numbers_and_words_are_not_split(self):
        rows = reframe.wrap('這週多了 6,790 顆星星 open-source-kit', 'noto', 80, 900, 6)
        self.assertTrue(any('6,790' in r for r in rows))
        self.assertTrue(any('open-source-kit' in r for r in rows))

    def test_one_keyword_is_marked(self):
        text = '這週多了 6,790 顆星星'
        self.assertEqual(''.join(text[i] for i in sorted(reframe.gold_of(text, []))), '6,790')
        self.assertEqual(reframe.gold_of(text, ['星星']), {text.find('星星'), text.find('星星') + 1})


class Theme(unittest.TestCase):
    def test_cleaning(self):
        self.assertEqual(reframe.clean_theme({}), {})
        theme = reframe.clean_theme({'name': 'console', 'chapters': [{'at': 9, 'mark': 'NO.4'}, {'at': 2, 'mark': 'NO.5'}]})
        self.assertEqual([c['mark'] for c in theme['chapters']], ['NO.5', 'NO.4'])
        self.assertEqual(theme['accent'], reframe.DEFAULT_ACCENT)
        for bad in ({'name': 'none'}, {'name': 'console', 'accent': 'red'}, {'name': 'console', 'x': 1}):
            self.assertRaises(ValueError, reframe.clean_theme, bad)


class Route(unittest.TestCase):
    """分流：有臉、只有人形、沒有人、圖卡、強制指定。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.source = Path(cls.tmp.name) / 'src.mp4'
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=gray:s=640x360:r=30:d=2', '-c:v', 'libx264',
                        '-pix_fmt', 'yuv420p', str(cls.source)], check=True, timeout=300)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def who(self, face, body, segment=(0, 60, 'video')):
        return reframe.route_segments(self.source, (640, 360), [list(segment)], lambda f: face, lambda f: body)[0]

    def test_routes(self):
        self.assertEqual(self.who([(200.0, 80.0, 300.0, 200.0)], None)['who'], 'face')
        body = self.who([], (270, 130, 370, 360))
        self.assertEqual((body['who'], body['range']), ('body', (270, 130, 370, 360)))
        self.assertEqual(body['samples'][0][1], (320.0, 180.0, 45.0))
        self.assertEqual(self.who([], None)['who'], 'none')
        self.assertEqual(self.who([], None)['samples'], [])
        self.assertEqual(self.who([(10.0, 10.0, 22.0, 24.0)], None)['who'], 'none', '小頭像不算人物')
        self.assertEqual(self.who([(200.0, 80.0, 300.0, 200.0)], None, (0, 60, 'card'))['who'], 'card')
        self.assertEqual(self.who([(200.0, 80.0, 300.0, 200.0)], None, (0, 60, 'video', {'who': 'none'}))['who'], 'none')


class Person(unittest.TestCase):
    """人物範圍、白邊去背、圓框兩款、圖卡讓位。"""

    def test_largest_and_span(self):
        import person
        mask = np.zeros((100, 200), np.uint8)
        mask[20:90, 50:100] = 1
        mask[5:12, 150:158] = 1
        self.assertEqual(person.largest(mask), (50, 20, 100, 90))
        self.assertIsNone(person.largest(np.zeros((100, 200), np.uint8)))
        boxes = [(50, 20, 100, 90)] * 20 + [(0, 0, 200, 100)]
        self.assertEqual(person.span(boxes, (200, 100)), (50, 20, 100, 90))

    def test_sticker_has_white_rim(self):
        import person
        frame = np.full((200, 200, 3), 40, np.uint8)
        matte = np.zeros((200, 200), np.float32)
        matte[60:200, 60:140] = 1.0
        cut = person.sticker(frame, matte, 8)
        self.assertEqual(tuple(cut[120, 100]), (40, 40, 40, 255), '人物本身不變')
        self.assertEqual(tuple(cut[120, 55]), (255, 255, 255, 255), '外面一圈白')
        self.assertEqual(int(cut[120, 40, 3]), 0, '白邊外面透明')
        self.assertEqual(int(cut[199, 100, 3]), 255, '貼齊下緣不缺一條')

    def test_caption_and_card_clear_of_sticker(self):
        import person
        layout = reframe.Layout(1080, 1920)
        canvas = np.zeros((1920, 1080, 3), np.uint8)
        cut = np.full((1080, 1920, 4), 255, np.uint8)
        for box in ((650, 164, 1540, 1080), (0, 0, 1920, 1080), (900, 100, 1100, 1080)):
            placed = person.place_sticker(canvas, cut, box, layout)
            lifted = person.caption_layout(layout, 'sticker')
            caption = reframe.caption_layer(lifted, '三步就能給 AI 用很長的一句話要換行才放得下', None, (72, 214, 232)).getbbox()
            self.assertLessEqual(caption[3], placed[1], '字幕壓到人物')
            self.assertLessEqual(person.card_area(layout, 'sticker')[3], caption[1], '圖卡壓到字幕')
        self.assertIs(person.caption_layout(layout, 'ring'), layout)

    def test_card_stays_clear_of_person(self):
        import person
        import console_cards
        card = {'title': '每個專案講四件事', 'tiles': [{'head': h} for h in ('做什麼', '亮點', '上手', '限制')]}
        for width, height in ((1920, 1080), (1080, 1920)):
            layout = reframe.Layout(width, height)
            for style in (None, 'sticker', 'ring', 'white'):
                area = person.card_area(layout, style)
                layer = console_cards.draw(card, 'tiles', [1.0] * 4, layout, (72, 214, 232), area)
                box = layer.getbbox()
                self.assertGreaterEqual(box[0], area[0] - 2)
                self.assertGreaterEqual(box[1], area[1] - 2)
                self.assertLessEqual(box[2], area[2] + 2)
                self.assertLessEqual(box[3], area[3] + 2)
                if style in ('ring', 'white'):
                    cx, cy, r = layout.pip
                    clear = box[2] <= cx - r or box[1] >= cy + r
                    self.assertTrue(clear, f'{width}x{height} 圖卡壓到圓框')

    def test_unknown_style_rejected(self):
        with self.assertRaises(ValueError):
            reframe.clean_theme({'name': 'console', 'person': 'star'})
        self.assertEqual(reframe.clean_theme({'name': 'console'})['person'], 'ring')

    def test_card_page_with_each_style(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'src.mp4'
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=s=640x360:r=30:d=2', '-c:v', 'libx264',
                            '-pix_fmt', 'yuv420p', str(source)], check=True, timeout=300)

            def matte(frame):
                out = np.zeros(frame.shape[:2], np.float32)
                out[80:360, 250:390] = 1.0
                return out

            for style in ('sticker', 'ring', 'white'):
                out = Path(tmp) / f'{style}.mp4'
                card = {'tag': '並列要點', 'title': '四件事', 'tiles': [{'head': '做什麼'}, {'head': '亮點'}]}
                reframe.compose({'source': str(source), 'out': str(out), 'ratio': '9:16', 'height': 1280,
                                 'theme': {'name': 'console', 'person': style, 'pages': [{'at': 0.5, 'seconds': 1.0, 'card': card}]}},
                                find=lambda f: [(270.0, 90.0, 370.0, 220.0)], find_body=lambda f: (250, 80, 390, 360), matte=matte)
                self.assertEqual(reframe.probe(out)[2], 60)
                report = json.loads(out.with_name(out.stem + '.person.json').read_text(encoding='utf-8'))
                self.assertEqual(report[0]['range'], [250, 80, 390, 360])


class Cards(unittest.TestCase):
    """倉庫裡那 58 張圖卡：兩種比例、有沒有人物，畫出來都在給它的範圍內。"""

    def test_all_cards_inside_area(self):
        import sys
        import person
        import console_cards
        root = Path(__file__).resolve().parent.parent
        sys.path.append(str(root / 'canvas'))
        import rank_cards
        cards = json.loads((root / 'studio/testdata/cards.json').read_text(encoding='utf-8'))
        for width, height in ((1920, 1080), (1080, 1920)):
            layout = reframe.Layout(width, height)
            for style in (None, 'sticker'):
                area = person.card_area(layout, style)
                for name, card in cards.items():
                    shown = [1.0] * len(rank_cards.items_of(card))
                    box = console_cards.draw(card, rank_cards.route(card)['template'], shown, layout, (72, 214, 232), area).getbbox()
                    where = f'{name} {width}x{height} {style}'
                    self.assertIsNotNone(box, where)
                    self.assertTrue(box[0] >= area[0] - 2 and box[1] >= area[1] - 2 and box[2] <= area[2] + 2 and
                                    box[3] <= area[3] + 2, f'{where} 出界 {box} / {area}')


class Render(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.source = Path(cls.tmp.name) / 'src.mp4'
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=30:d=4', '-f', 'lavfi', '-i',
                        'sine=f=440:d=4', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(cls.source)],
                       check=True, timeout=300)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def render(self, ratio, theme):
        out = Path(self.tmp.name) / f'out_{ratio.replace(":", "x")}_{bool(theme)}.mp4'
        reframe.compose({'source': str(self.source), 'out': str(out), 'ratio': ratio, 'height': 720,
                         'segments': [[0, 60, 'video'], [60, 120, 'card']], 'events': [[30, 100, '這週多了 6,790 顆星星', []]],
                         'theme': theme}, find=lambda frame: [(100.0, 80.0, 180.0, 180.0)], find_body=lambda frame: None)
        info = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-count_packets', '-show_entries',
                                          'stream=codec_type,width,height,nb_read_packets', '-of', 'json', str(out)],
                                         capture_output=True, check=True, timeout=300).stdout)['streams']
        video = next(s for s in info if s['codec_type'] == 'video')
        self.assertTrue(any(s['codec_type'] == 'audio' for s in info), '聲音不見了')
        self.assertEqual(int(video['nb_read_packets']), 120)
        return video['width'], video['height']

    def test_people_are_looked_for_once_and_again_only_when_the_film_changes(self):
        import shutil
        source, out = Path(self.tmp.name) / 'once.mp4', Path(self.tmp.name) / 'once_out.mp4'
        shutil.copy(self.source, source)
        plan = {'source': str(source), 'out': str(out), 'ratio': '9:16', 'height': 720, 'segments': [[0, 60, 'video'], [60, 120, 'card']], 'events': []}
        looks = []

        def faces(frame):
            looks.append(1)
            return [(100.0, 80.0, 180.0, 180.0)]
        with mock.patch.object(reframe, 'finders', return_value=(faces, lambda frame: None)):
            reframe.compose(plan)
            alone, whole = len(looks), out.read_bytes()
            reframe.clean(plan, Path(self.tmp.name) / 'once_clean.mp4')
            self.assertEqual(len(looks), alone * 2)
            reframe.compose(plan)
            self.assertEqual((len(looks), out.read_bytes()), (alone * 2, whole))          # 沒重看，成片一個位元都不差
            reframe.clean(plan, Path(self.tmp.name) / 'once_clean.mp4')
            reframe.compose(dict(plan, segments=[[0, 120, 'video']]))                      # 分段變了：要重看
            self.assertGreater(len(looks), alone * 4)

    def test_clean_film_for_cover_gate_has_one_frame_per_fifth_second_and_no_captions(self):
        out = Path(self.tmp.name) / 'clean.mp4'
        plan = {'source': str(self.source), 'out': 'unused', 'ratio': '9:16', 'height': 720,
                'segments': [[0, 120, 'video']], 'events': [[0, 120, '這句字幕不該出現在乾淨小片', []]]}
        reframe.clean(plan, out, find=lambda frame: [(100.0, 80.0, 180.0, 180.0)], find_body=lambda frame: None)
        video = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-count_packets', '-show_entries',
                                           'stream=width,height,nb_read_packets,r_frame_rate', '-of', 'json', str(out)],
                                          capture_output=True, check=True, timeout=300).stdout)['streams'][0]
        self.assertEqual((int(video['nb_read_packets']), video['r_frame_rate'], video['height']), (20, '5/1', reframe.CLEAN_HEIGHT))
        self.assertFalse(out.with_name('clean.tmp.mp4').exists())

    def test_gate_moved_caption_sits_at_its_slot_for_the_whole_line(self):
        route = {'who': 'face', 'range': None, 'samples': [(0, (320.0, 180.0, 130.0))]}
        plan = {'ratio': '9:16', 'height': 1280, 'events': [[0, 30, '第一句', []], [30, 30, '', []], [40, 90, '第二句', []]],
                'caption_y': {'2': 0.18}}                      # 鍵是計畫裡第幾句（空句也算）
        composer = reframe.Composer(plan, (640, 360), 120, [[0, 120, 'video']], [route])
        self.assertEqual(composer.caption_at, {1: 0.18})
        low, high = composer.caption(0).box, composer.caption(1).box
        centre = lambda box: (box[1] + box[3]) / 2 / composer.height
        self.assertAlmostEqual(centre(low), composer.layout.caption_y / composer.height, delta=0.02)
        self.assertAlmostEqual(centre(high), 0.18, delta=0.02)
        self.assertEqual(composer.layout.caption_y / composer.height, reframe.Layout(composer.width, composer.height).caption_y / composer.height)

    def test_vertical_with_theme(self):
        theme = {'name': 'console', 'accent': '#ffbe4c', 'title': '測試大標 Top 5', 'label': 'SYS://TEST', 'tag': 'WEEK 1',
                 'chapters': [{'at': 2, 'mark': 'NO.4', 'name': 'OpenWorker'}],
                 'pages': [{'at': 3, 'seconds': 1, 'title': '標題', 'big': '+6,790', 'note': '說明', 'chips': ['MIT']}]}
        self.assertEqual(self.render('9:16', theme), (720, 1280))

    def compose(self, name, **more):
        out = Path(self.tmp.name) / f'{name}.mp4'
        plan = {'source': str(self.source), 'out': str(out), 'ratio': '9:16', 'height': 1280, **more.pop('plan', {})}
        reframe.compose(plan, find_body=lambda frame: None, **more)
        return out, reframe.grab(out, 45, (720, 1280)).astype(int)

    def test_screen_effects_survive_the_crop(self):
        import fx

        class Nobody(fx.People):
            def faces(self, frame):
                return []
        find = lambda frame: [(280.0, 80.0, 360.0, 180.0)]
        _, bare = self.compose('bare', find=find)
        items = [{'name': 'thin_border', 'f0': 0, 'f1': 120, 'strength': 1.0},
                 {'name': 'sticker_exclaim', 'f0': 0, 'f1': 120, 'strength': 1.0, 'x': 0.88, 'y': 0.2, 'size': 260}]
        _, shown = self.compose('fx', find=find, people=Nobody(), plan={'fx': items})
        changed = np.abs(shown - bare).max(axis=2) > 40
        cols = np.where(changed[640:700].any(axis=0))[0]
        self.assertTrue(len(cols) and cols.min() < 72 and cols.max() > 648, cols)          # 邊框在直式畫面的左右邊
        self.assertGreater(changed[150:370, 540:].mean(), 0.05)                              # 右上的貼紙還在

    def test_framing_looks_at_the_copy_without_mosaic(self):
        clear = Path(self.tmp.name) / 'clear.mp4'
        masked = Path(self.tmp.name) / 'masked.mp4'
        for path, box in ((clear, 'white'), (masked, 'gray')):
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i',
                            f'color=black:s=640x360:r=30:d=2,drawbox=x=460:y=80:w=80:h=100:color={box}:t=fill',
                            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(path)], check=True, timeout=300)

        def find(frame):                                    # 只有沒打碼（白色）的臉認得出來
            ys, xs = np.where(frame.min(axis=2) > 200)
            return [(float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max()))] if len(xs) else []
        for name, detect, who in (('blind', None, 'none'), ('seen', str(clear), 'face')):
            keep = clear.read_bytes()
            out = Path(self.tmp.name) / f'{name}.mp4'
            reframe.compose({'source': str(masked), 'out': str(out), 'ratio': '9:16', 'height': 1280, 'detect': detect},
                            find=find, find_body=lambda frame: None)
            report = json.loads(out.with_name(out.stem + '.person.json').read_text(encoding='utf-8'))
            self.assertEqual(report[0]['who'], who, name)
            clear.write_bytes(keep)                         # 取景用的那份出片後會刪掉

    def test_close_up_leaves_room_above_the_head(self):
        """直式跟臉裁：頭頂太窄就把人縮小貼底，上方補背景。"""
        face = lambda cy, w=400: [(f, (960.0, float(cy), float(w))) for f in range(0, 60, 5)]
        self.assertEqual(reframe.person_scale(face(468), 1080), reframe.ZOOM_MIN)      # 頭頂 10%
        self.assertAlmostEqual(reframe.person_scale(face(554), 1080), 0.75 / (1 - 194 / 1080), places=3)    # 18%
        for roomy_or_cut in (face(700), face(360), []):                                  # 本來就寬／頭被原片切掉／沒臉
            self.assertEqual(reframe.person_scale(roomy_or_cut, 1080), 1.0)
        source = np.full((1080, 1920, 3), (90, 120, 150), np.uint8)
        source[108:, 760:1160] = 255                                                     # 「人」：頭頂在 10%
        out = reframe.framed(source, 1080, 1920, 960.0, reframe.ZOOM_MIN)
        rows = np.where((out[:, 540] > 200).all(axis=1))[0]
        self.assertGreaterEqual(rows.min() / 1920, 0.23)                                 # 頭頂讓出來了
        self.assertEqual(rows.max(), 1919)                                               # 人貼著下緣
        np.testing.assert_allclose(out[:300, 540], [(90, 120, 150)] * 300, atol=2)       # 上面是背景色，不是黑的
        np.testing.assert_array_equal(reframe.framed(source, 1080, 1920, 960.0, 1.0),
                                      reframe.cover(source, 1080, 1920, cx=960.0))

    def test_neighbouring_video_segments_share_one_size(self):
        route = lambda cy: {'who': 'face', 'range': None, 'samples': [(0, (320.0, cy, 130.0))]}
        segments = [[0, 30, 'video'], [30, 60, 'video'], [60, 90, 'card'], [90, 120, 'video']]
        routes = [route(180.0), route(155.0), {'who': 'card', 'range': None, 'samples': []}, route(180.0)]
        plan = {'ratio': '9:16', 'height': 1280}
        scales = reframe.Composer(plan, (640, 360), 120, segments, routes).scales
        self.assertEqual(scales[0], scales[1])
        self.assertLess(scales[0], scales[3])
        for ratio in ('16:9', '1:1'):
            self.assertEqual(reframe.Composer({'ratio': ratio, 'height': 720}, (640, 360), 120, segments, routes).scales, {})

    def test_plain_ratios(self):
        self.assertEqual(self.render('9:16', {}), (720, 1280))
        self.assertEqual(self.render('16:9', {}), (1280, 720))
        self.assertEqual(self.render('4:5', {}), (720, 900))


class SplitAndCutout(unittest.TestCase):
    """上下分版、人物摳圖疊素材：用不變量驗，不看圖（不用去背模型，遮罩自己給）。"""

    def test_split_top_keeps_pixels_and_clears_bottom(self):
        canvas = np.random.default_rng(1).integers(0, 255, (200, 120, 3), dtype=np.uint8)
        out = reframe.split_top(canvas)
        self.assertEqual(out.shape, canvas.shape)
        y0 = int(200 * reframe.SPLIT_TOP)
        self.assertTrue((out[:100] == canvas[y0:y0 + 100]).all())      # 上半是原畫面一條橫帶，沒縮放
        self.assertFalse(out[100:].any())                              # 下半留給素材
        self.assertEqual(reframe.split_top(canvas).tolist(), out.tolist())   # 同輸入同輸出

    def test_split_overlay_sits_in_bottom_half(self):
        layout = type('L', (), {'w': 108, 'h': 192, 'u': 0.1})()
        over = reframe.Overlay({'path': 'x.png', 'kind': 'image', 'at': 0, 'dur': 1, 'mode': 'split'}, layout)
        over.picture = np.full((96, 108, 4), 255, np.uint8)
        over.size, over.at, over.first, over.last, over.process = (108, 96), (0, 96), 0, 30, object()
        canvas = np.full((192, 108, 3), 40, np.uint8)
        over.put(canvas, 3)
        self.assertTrue((canvas[96:] == 255).all())                    # 下半是素材
        self.assertTrue((canvas[:96] == 40).all())                     # 上半是原畫面那條帶（全同色，所以不變）

    def test_cutout_keeps_person_whitens_edge_and_shows_background(self):
        h, w = 160, 120
        person_rgb = np.full((h, w, 3), (200, 30, 30), np.uint8)
        bg = np.full((h, w, 3), (20, 60, 200), np.uint8)
        matte = np.zeros((h, w), np.float32)
        matte[50:110, 40:80] = 1.0
        out = reframe.cutout(person_rgb, bg, matte, 6)
        self.assertTrue((out[60:100, 45:75] == (200, 30, 30)).all())   # 人物內部原樣
        self.assertTrue((out[2:20, 2:20] == (20, 60, 200)).all())      # 遠處是素材
        ring = out[50, 30:38]                                          # 人物左緣外 2~10 像素：白邊
        self.assertTrue((ring.min(axis=1) > 230).any())
        self.assertEqual(out.shape, person_rgb.shape)

    def test_cutout_without_matte_refuses(self):
        layout = type('L', (), {'w': 108, 'h': 192, 'u': 0.1})()
        over = reframe.Overlay({'path': 'x.png', 'kind': 'image', 'at': 0, 'dur': 1, 'mode': 'cutout'}, layout)
        over.picture = np.full((192, 108, 4), 255, np.uint8)
        over.size, over.at, over.first, over.last, over.process = (108, 192), (0, 0), 0, 30, object()
        with self.assertRaises(RuntimeError):
            over.put(np.zeros((192, 108, 3), np.uint8), 3)


class PictureInPicture(unittest.TestCase):
    """畫中畫的外形、白邊、透明度：用不變量驗。"""

    def setUp(self):
        self.pic = np.dstack([np.full((100, 160, 3), (30, 90, 200), np.uint8), np.full((100, 160), 255, np.uint8)])

    def test_default_style_is_untouched(self):
        self.assertIs(reframe.style_picture(self.pic), self.pic)

    def test_circle_clears_corners_keeps_center(self):
        out = reframe.style_picture(self.pic, 'circle')
        self.assertEqual(int(out[0, 0, 3]), 0)
        self.assertEqual(int(out[99, 159, 3]), 0)
        self.assertEqual(int(out[50, 80, 3]), 255)
        self.assertTrue((out[50, 80, :3] == self.pic[50, 80, :3]).all())

    def test_round_only_trims_corners(self):
        out = reframe.style_picture(self.pic, 'round')
        self.assertLess(int(out[0, 0, 3]), 20)
        self.assertEqual(int(out[50, 0, 3]), 255)                     # 邊中間不被削
        self.assertEqual(int(out[0, 80, 3]), 255)

    def test_border_is_white_inside_the_edge_and_center_unchanged(self):
        out = reframe.style_picture(self.pic, 'rect', 4)
        self.assertTrue((out[50, 1, :3] > 230).all())                 # 邊緣是白的
        self.assertTrue((out[50, 80, :3] == self.pic[50, 80, :3]).all())
        self.assertEqual(out.shape, self.pic.shape)

    def test_opacity_scales_alpha_only(self):
        out = reframe.style_picture(self.pic, 'rect', 0, 0.5)
        self.assertTrue((abs(out[..., 3].astype(int) - 127) <= 1).all())
        self.assertTrue((out[..., :3] == self.pic[..., :3]).all())

    def test_unknown_shape_refuses(self):
        with self.assertRaises(ValueError):
            reframe.style_picture(self.pic, 'star')

    def test_corner_overlay_uses_scale_and_style_when_composited(self):
        layout = type('L', (), {'w': 200, 'h': 400, 'u': 0.2, 'tall': True, 'steps_y': 0})()
        item = {'path': 'x.png', 'kind': 'image', 'at': 0, 'dur': 1, 'mode': 'corner', 'scale': 0.5, 'shape': 'circle', 'opacity': 0.5}
        over = reframe.Overlay(item, layout)
        over.size, over.at, over.first, over.last, over.process = (100, 100), (50, 150), 0, 30, object()
        over.picture = np.dstack([np.full((100, 100, 3), 255, np.uint8), np.full((100, 100), 255, np.uint8)])
        canvas = np.zeros((400, 200, 3), np.uint8)
        over.put(canvas, 3)
        self.assertEqual(int(canvas[0:150].max()), 0)                  # 小窗外面沒動
        self.assertTrue(120 <= int(canvas[200, 100, 0]) <= 135)        # 圓心：一半透明的白
        self.assertEqual(int(canvas[150, 50, 0]), 0)                   # 圓外的角落沒蓋


if __name__ == '__main__':
    unittest.main(verbosity=1)
