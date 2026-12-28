"""開源版自己的檢查：素材包、第一次打開、隨附的模型與字型、健檢、有沒有帶到私人資料。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent / 'cover')]
import autoplace  # noqa: E402
import blank  # noqa: E402
import captions  # noqa: E402
import clipfx  # noqa: E402
import checkup  # noqa: E402
import board  # noqa: E402
import core  # noqa: E402
import fonts  # noqa: E402
import fx  # noqa: E402
import inorder  # noqa: E402
import library  # noqa: E402
import live  # noqa: E402
import mcp_server  # noqa: E402
import packs  # noqa: E402
import registry  # noqa: E402
import segments  # noqa: E402

COMIC = [k for k, e in registry.ENTRIES.items() if e.get('scene')]


class Box:
    """假專案：只有素材夾。"""

    def __init__(self, folder):
        self.assets = Path(folder) / 'assets'


class Packs(unittest.TestCase):
    def test_every_asset_has_a_licence_a_preview_and_an_untouched_file(self):
        import hashlib
        cards = packs.cards()
        self.assertGreaterEqual(len(cards), 180)
        self.assertEqual(sum(i['group'] == '綜藝' for i in packs.items()), 43)
        for key, (card, folder) in cards.items():
            self.assertTrue(card['licence'] and card['zh'] and card['en'], key)
            self.assertTrue(packs.preview(key).is_file(), key)
            self.assertEqual(hashlib.sha256(packs.locate(key).read_bytes()).hexdigest(), card['sha256'], key)

    def test_take_copies_once_and_refuses_unknown_or_swapped_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            name = library.take(Box(tmp), 'packs', 'comic/word-boom')
            self.assertEqual(name, library.take(Box(tmp), 'packs', 'comic/word-boom'))
            self.assertTrue((Path(tmp) / 'assets' / name).is_file())
            with self.assertRaises(ValueError):
                library.take(Box(tmp), 'packs', '../../secret')
            fake = Path(tmp) / 'packs' / 'mine'
            fake.mkdir(parents=True)
            (fake / 'a.png').write_bytes(b'changed')
            card = {'id': 'a', 'kind': 'word', 'zh': '甲', 'en': 'A', 'file': 'a.png', 'preview': 'a.png', 'licence': 'CC0-1.0', 'sha256': '0' * 64}
            (fake / 'catalog.json').write_text(json.dumps({'items': [card, dict(card, id='b', licence='')]}))
            with mock.patch.object(packs, 'ROOT', fake.parent):
                self.assertEqual(list(packs.cards()), ['mine/a'])                # 沒寫授權的不列
                with self.assertRaises(ValueError):
                    packs.take(Box(tmp), 'mine/a')

    def test_the_songs_are_on_the_music_shelf_and_keep_time(self):
        """附的配樂只出現在配樂曲庫；收得進專案、存模板認得回來；標的速度和量到的一樣（差一倍算同一個）。"""
        import beatfit
        import library
        songs = packs.songs()
        self.assertEqual(len(songs), 30)
        said = (HERE.parents[1] / 'THIRD_PARTY.md').read_text(encoding='utf-8')
        for card, _ in packs.cards().values():
            if card['kind'] == 'music':                                       # 別人的曲子：出處和作者都要寫
                self.assertIn(f"{card['zh']}：{card['en']}，{card['maker']}", said)
                self.assertTrue(card['source'].startswith('https://archive.org/download/freepd/'))
        self.assertFalse({i['id'] for i in packs.items()} & {i['id'][len(packs.SONG):] for i in songs})
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(core, 'MUSIC_LIBRARY', Path(tmp) / 'none'):
            self.assertEqual([i['id'] for i in library.music(None)], [i['id'] for i in songs])
            box = Box(tmp)
            name = core.Project.add_music(box, songs[0]['id'])
            self.assertTrue((box.assets / name).is_file())
            self.assertEqual(core.Project.library_track(box, name), songs[0]['id'])
        for song in songs:
            self.assertGreaterEqual(song['seconds'], 40, song['name'])
            raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(library.music_path(song['id'])), '-t', '90', '-ac', '2', '-ar', str(beatfit.RATE), '-f', 'f32le', '-'], capture_output=True).stdout
            both = np.frombuffer(raw, np.float32).reshape(-1, 2)
            self.assertLess(np.abs(both).max(), 1.0, song['name'])
            ratio = beatfit.tempo(both.mean(1))[0] / song['bpm']
            self.assertLess(min(abs(ratio / k - 1) for k in (0.5, 0.75, 1, 1.5, 2)), 0.004, f"{song['name']} {ratio}")

    def test_a_card_cannot_point_outside_its_pack(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            packs.inside(Path(tmp), '../outside.png')


class FirstRun(unittest.TestCase):
    def test_a_new_project_opens_in_an_empty_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = core.Project(str(blank.create(Path(tmp), '我的第一支片')))
            self.assertEqual(project.asset_list(), [])
            self.assertTrue(project.payload()['effects'])

    def test_check_names_what_is_missing_and_never_installs(self):
        with mock.patch.object(shutil, 'which', return_value=None), mock.patch('subprocess.Popen', side_effect=AssertionError('不能執行安裝')):
            with mock.patch.object(checkup, 'free_gb', return_value=8.0):
                found = checkup.report()
        self.assertFalse(found['ready'])
        self.assertIn('https://ffmpeg.org/download.html', checkup.words(found))

    def test_default_text_fonts_come_with_the_app(self):
        wanted = {f['default'] for e in registry.ENTRIES.values() for f in e['fields'] if f['key'] == 'font'}
        with mock.patch.object(fonts, 'ROOT', Path('/nowhere')):
            self.assertEqual([k for k in wanted if not fonts.path_of(k).is_file()], [])
            fonts.usable.cache_clear()
            self.assertEqual(fonts.usable('pixel'), 'noto')
        fonts.usable.cache_clear()

    def test_assistant_tools(self):
        self.assertEqual(set(mcp_server.TOOLS), {'studio_read', 'studio_edit', 'studio_render', 'studio_check'})
        with mock.patch.object(mcp_server, 'request', return_value={'sources': [{'key': 'packs', 'items': packs.items()}]}):
            self.assertEqual(mcp_server.tool_read({'what': 'library'})['groups']['漫畫大字'], 45)
            self.assertTrue(mcp_server.tool_read({'what': 'library', 'find': 'boom'})['found'])


class Comic(unittest.TestCase):
    def test_comic_effects_are_drawn_on_the_cropped_picture(self):
        self.assertEqual(len(COMIC), 39)
        self.assertTrue(all(fx.on_canvas(k) for k in COMIC))

    def test_formula_scenes_redraw_the_same_frame_and_leave_the_person_alone(self):
        """公式畫的場景：同一格重畫要一模一樣（分段出片才接得起來），每種配色都畫得出來，人的身上不能被畫到。"""
        picture, mask, marks = fx.sample_face()
        middle = mask.copy()
        import cv2
        middle = cv2.erode((mask > 0.5).astype(np.uint8), np.ones((41, 41), np.uint8)) > 0
        mine = [k for k in COMIC if any(f['key'] == 'colour' for f in registry.ENTRIES[k]['fields'])]
        self.assertEqual(len(mine), 22)
        for key in mine:
            colours = [o[0] for o in registry.ENTRIES[key]['fields'][0]['options']]
            seen = []
            for n, colour in enumerate(colours):
                item = {'name': key, 'f0': 0, 'f1': 90, 'colour': colour}
                a = fx.apply_item(picture, item, 40, None, mask, [], {}, True, marks)
                if n == 0:
                    np.testing.assert_array_equal(a, fx.apply_item(picture, item, 40, None, mask, [], {}, True, marks), key)
                    self.assertLess(np.abs(a[middle].astype(int) - picture[middle]).mean(), 2, key)
                    self.assertGreater(np.abs(a[mask < 0.1].astype(int) - picture[mask < 0.1]).mean(), 12, key)
                    self.assertEqual(fx.apply_item(picture, item, 40, None, None, [], {}, False, []).shape, picture.shape)      # 沒有人也畫得出來
                seen.append(a.tobytes())
            self.assertEqual(len(set(seen)), len(colours), key)

    def test_comic_words_do_not_stop_the_export(self):
        import cover_gate
        plan = {'ratio': '9:16', 'height': 1080, 'fx': [{'name': k, 'f0': 0, 'f1': 30} for k in COMIC + ['text_behind']]}
        self.assertEqual(cover_gate.studio_items(plan), [])

    def test_the_bundled_model_works_without_the_big_one(self):
        with mock.patch.object(fx, 'ISNET', '/nowhere.onnx'):
            people = fx.People()
            for size in ((640, 360), (360, 640)):
                mask = people.matte(np.full((*size, 3), 90, np.uint8))
                self.assertEqual(mask.shape, size)
                self.assertTrue(0 <= mask.min() and mask.max() <= 1)

    def test_a_moving_person_shows_no_old_backdrop(self):
        """人每格都在動：漫畫特效的每一格都不能露出綠底。"""
        frames = []
        for i in range(6):
            frame = np.full((640, 360, 3), (0, 177, 64), np.uint8)
            frame[220:, 90 + i * 14:230 + i * 14] = (150, 90, 80)
            frames.append(frame)
        item = {'name': 'manga_flash', 'f0': 0, 'f1': 6}
        done = list(fx.process(frames, [item], {}, True))
        self.assertEqual(len(done), 6)
        for i, frame in enumerate(done):
            r, g, b = (frame[..., k].astype(int) for k in range(3))
            self.assertLess(((g - np.maximum(r, b)) > 60).mean(), 0.0005, f'第 {i} 格露出綠底')

    def test_flecks_beside_the_person_are_not_outlined(self):
        """去背誤認的小碎塊不能跟著描白邊；比它大的東西（手、拿著的商品）要留著。"""
        frame = np.full((640, 360, 3), 90, np.uint8)
        frame[200:, 100:260] = frame[40:52, 40:48] = frame[60:110, 280:330] = (200, 40, 40)
        mask = (frame[..., 0] == 200).astype(np.float32)
        item = {'name': 'comic_dots', 'f0': 0, 'f1': 30, 'colour': 'blue'}
        done = fx.apply_item(frame, item, 20, None, mask, [], {}, True, [])
        bare = mask.copy()
        bare[40:52, 40:48] = 0
        np.testing.assert_array_equal(done[30:62, 30:58], fx.apply_item(frame, item, 20, None, bare, [], {}, True, [])[30:62, 30:58])
        self.assertLess(np.abs(done[80:90, 300:310].astype(int) - frame[80:90, 300:310]).mean(), 3)

    def test_comic_lettering_follows_the_person(self):
        import _comic
        for cx in range(0, 1081, 60):
            at = _comic.beside(cx, 1080, 500)
            self.assertTrue(250 <= at <= 830)                       # 不出界
            self.assertTrue(at == cx or not 290 <= cx <= 790)       # 放得下就在頭的正上方
        self.assertEqual(_comic.beside(100, 1080, 1300), 540)       # 太寬就置中

    def test_light_from_the_green_screen_is_taken_off_the_face(self):
        import cutout
        frame = np.full((640, 360, 3), (0, 177, 64), np.uint8)
        alpha = np.zeros((640, 360), np.float32)
        frame[100:, 60:300], alpha[100:, 60:300] = (170, 120, 95), 1
        frame[200:300, 270:300] = (90, 150, 95)                     # 臉頰被綠幕照到
        frame[400:440, 170:190] = (40, 160, 60)                     # 衣服中間本來就是綠的圖案
        out = cutout.clean_colour(frame, alpha).astype(int)
        cheek = out[240:260, 275:285]
        self.assertLessEqual((cheek[..., 1] - np.maximum(cheek[..., 0], cheek[..., 2])).max(), 2)
        self.assertTrue((out[420, 180] == frame[420, 180]).all())
        self.assertTrue((out[300, 180] == frame[300, 180]).all())
        room = frame.copy()
        room[alpha == 0] = (120, 118, 110)
        self.assertTrue((cutout.clean_colour(room, alpha)[250, 280] == room[250, 280]).all())      # 一般房間不動顏色

    def test_green_screen_is_cut_by_its_colour(self):
        frame = np.full((640, 360, 3), (0, 177, 64), np.uint8)
        frame[200:, 100:260] = (150, 90, 80)
        mask = fx.People().matte(frame)
        self.assertLess(mask[:180].max(), 0.02)
        self.assertGreater(mask[300:600, 120:240].min(), 0.98)


class Placing(unittest.TestCase):
    """比例與自動擺位：畫面跟著影片、字跟著人，不寫死。"""

    def test_a_new_project_takes_the_shape_of_its_first_video(self):
        for size, want in (((720, 1280), '9:16'), ((1080, 1920), '9:16'), ((1920, 1080), '16:9'), ((1080, 1080), '1:1'), ((1080, 1350), '4:5')):
            self.assertEqual(core.nearest_ratio(*size), want)
        for turn, want in ((0, (1920, 1080)), (-90, (1080, 1920)), (90, (1080, 1920)), (180, (1920, 1080))):      # 手機直拍：存成橫的加旋轉記號
            told = json.dumps({'streams': [{'width': 1920, 'height': 1080, 'side_data_list': [{'rotation': turn}]}]})
            with mock.patch.object(core.subprocess, 'run', return_value=mock.Mock(stdout=told)):
                self.assertEqual(core.shown_size('x.mov'), want)

    def test_words_stay_off_the_head_wherever_the_person_stands(self):
        rng = np.random.default_rng(5)
        for size in ((1080, 1920), (1920, 1080), (1080, 1080)):
            for _ in range(60):
                w, h = size[0] // 8, size[1] // 8
                head_w = int(min(w, h) * rng.uniform(0.12, 0.42))
                x, y = int(rng.uniform(0, w - head_w)), int(rng.uniform(0, h * 0.5))
                head, person = np.zeros((h, w), bool), np.zeros((h, w), bool)
                head[y:y + int(head_w * 1.3), x:x + head_w] = True
                person[y:, max(x - head_w // 2, 0):x + head_w * 3 // 2] = True
                for kind, aspect in (('word', 1.6), ('sticker', 1.0)):
                    got = autoplace.spot(size, aspect, person, head, kind)
                    left, top = got['x'] * w, got['y'] * h
                    wide, high = got['scale'] * w, got['scale'] * w / aspect
                    self.assertGreaterEqual(min(left, top), 0)
                    self.assertLessEqual(left + wide, w + 1.5)
                    self.assertLessEqual(top + high, h + 1.5)
                    self.assertFalse(head[int(np.ceil(top)):int(top + high), int(np.ceil(left)):int(left + wide)].any(), (size, x, y, head_w, kind, got))

    def test_it_uses_the_room_there_is_and_leaves_other_windows_alone(self):
        empty = np.zeros((192, 108), bool)
        big = autoplace.spot((1080, 1920), 1.6, empty, empty, 'word')
        crowded = empty.copy()
        crowded[40:] = True
        self.assertGreater(big['scale'], autoplace.spot((1080, 1920), 1.6, crowded, crowded, 'word')['scale'])        # 空間大字就大
        first = autoplace.spot((1080, 1920), 1.0, empty, empty, 'sticker')
        box = [first['x'], first['y'], first['x'] + first['scale'], first['y'] + first['scale'] * 1080 / 1920]
        other = autoplace.spot((1080, 1920), 1.0, empty, empty, 'sticker', [box])
        apart = (other['x'] >= box[2] - 0.02 or other['x'] + other['scale'] <= box[0] + 0.02
                 or other['y'] >= box[3] - 0.02 or other['y'] + other['scale'] * 1080 / 1920 <= box[1] + 0.02)
        self.assertTrue(apart, (first, other))

    def test_a_moving_sticker_never_swings_into_the_head(self):
        """自動擺位連動的範圍一起算；出片前被挪開時，換回來的位置也要對得上。"""
        import motion2d
        gate = captions.sibling(HERE.parent / 'cover', 'cover_gate')
        path = packs.locate('comic/sticker-tears-of-joy')
        size, head = (1080, 1920), np.zeros((240, 135), bool)
        head[60:120, 45:90] = True
        for kind in motion2d.MOVES:
            item = {'move': kind, 'anim_in': 'pop', 'anim_dur': 0.3}
            got = autoplace.fit(path, size, head, head, 'sticker', (), item)
            w = got['scale'] * size[0]
            h = w * gate.asset_aspect(path, 'image')
            for n in range(120):
                _, _, x, y, pw, ph = motion2d.geometry(item, motion2d.state(item, n / 30, 4), (w, h), (got['x'] * size[0], got['y'] * size[1]), size)
                self.assertFalse(head[max(int(y / 8) + 1, 0):int((y + ph) / 8), max(int(x / 8) + 1, 0):int((x + pw) / 8)].any(), (kind, n))
            plan = {'overlays': [dict(item, path=str(path), kind='image', mode='corner', at=0, dur=4)]}
            left, top, wide, high = motion2d.room(item, (1000, 1000 * gate.asset_aspect(path, 'image')))
            box = (0.1, 0.2, 0.1 + 0.3 * wide, 0.2 + 0.2 * high)
            gate.apply_moves(plan, {'moves': [{'id': 'overlay0'}], 'boxes': {'overlay0': box}})
            moved = plan['overlays'][0]
            self.assertAlmostEqual(moved['scale'], 0.3, 3)
            self.assertAlmostEqual(moved['x'], 0.1 - left * 0.3, 3)
            self.assertAlmostEqual(moved['y'], 0.2 - top * 0.2, 3)

    def test_the_assistant_gets_a_spot_only_when_none_is_given(self):
        state = {'overlays': []}
        with mock.patch.object(mcp_server, 'request', return_value={'mode': 'corner', 'scale': 0.6, 'x': 0.2, 'y': 0.1, 'seen': 3}) as asked:
            mcp_server.overlay_add({}, state, {'asset': 'boom.png', 'at': 1, 'dur': 2})
            mcp_server.overlay_add({}, state, {'asset': 'boom.png', 'at': 1, 'dur': 2, 'x': 0.5, 'y': 0.5, 'scale': 0.2})
            self.assertEqual(asked.call_count, 1)
        self.assertEqual([o['x'] for o in state['overlays']], [0.2, 0.5])


class Pipeline(unittest.TestCase):
    """出片的骨架：中間畫布跟著影片、幾格同時算但結果和順序不變。"""

    def project(self, sizes, ratio='9:16', blank='s01', theme=''):
        it = core.Project.__new__(core.Project)
        it.job, it.footage_cache = {'blank': blank}, {}
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        it.asset_path = lambda name: Path(folder.name) / name
        for name in sizes:
            it.asset_path(name).write_bytes(b'x')
        patch = mock.patch.object(core, 'shown_size', side_effect=lambda path: sizes[path.name])
        patch.start()
        self.addCleanup(patch.stop)
        return it, {'footage': list(sizes), 'output': {'ratio': ratio, 'theme': theme}}

    def test_the_canvas_follows_the_footage_only_when_all_of_it_fits(self):
        for sizes, extra, want in (({'a.mp4': (1080, 1920)}, {}, [1080, 1920]), ({'a.mp4': (720, 1280), 'b.mp4': (2160, 3840)}, {}, [1080, 1920]),
                                   ({'a.mp4': (1080, 1350)}, {'ratio': '4:5'}, [1080, 1350]),
                                   ({'a.mp4': (1080, 1920), 'b.mp4': (1920, 1080)}, {}, [1920, 1080]),       # 橫直混放：照舊，橫的要跟著臉裁
                                   ({'分鏡_k1m_0123456789.mp4': (1080, 1920), 'b.mp4': (1920, 1080)}, {}, [1080, 1920]),      # 有分鏡板的卡片：照出片的形狀
                                   ({'a.mp4': (1920, 1080)}, {}, [1920, 1080]), ({'a.mp4': (1080, 1920)}, {'blank': None}, [1920, 1080]),
                                   ({'a.mp4': (1080, 1920)}, {'theme': 'console'}, [1920, 1080]), ({}, {}, [1920, 1080])):
            it, state = self.project(sizes, **extra)
            self.assertEqual(it.canvas(state), want, (sizes, extra))

    def test_a_wide_video_beside_cards_is_cut_to_the_face_or_shown_whole(self):
        with tempfile.TemporaryDirectory() as folder:
            film, out = Path(folder) / 'film.mp4', Path(folder) / 'out.mp4'
            segments.assemble.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=red:s=640x360:r=30:d=1', '-vf', 'drawbox=x=0:w=80:color=blue:t=fill,drawbox=x=560:w=80:color=lime:t=fill',
                                   '-pix_fmt', 'yuv420p', str(film)])
            self.addCleanup(segments.use_canvas, segments.WIDE)
            segments.use_canvas((1080, 1920))
            for face, wants in (((560, 100, 640, 200), {(540, 960): 0, (1000, 960): 1}), (None, {(20, 960): 2, (540, 960): 0, (1060, 960): 1})):
                segments.aim.cache_clear()
                with mock.patch.object(fx, 'faces_at', return_value=(face,) if face else ()):
                    segments.draw_footage({'path': str(film), 'len': 6}, out)
                got = next(fx.read_frames(out, 1))
                self.assertEqual(got.shape, (1920, 1080, 3))
                for (x, y), channel in wants.items():
                    self.assertEqual(int(got[y, x].argmax()), channel, (face, x, y, got[y, x]))
                self.assertGreater(got[40, 540].max(), 60)                                # 上下不是黑的

    def test_an_upright_video_keeps_its_detail_and_gets_no_black_edge(self):
        import cv2
        page = np.full((1920, 1080, 3), 240, np.uint8)
        for y in range(40, 1900, 30):
            cv2.putText(page, 'Sharp 0123456789 the quick brown fox jumps over', (4, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (20, 20, 20), 1, cv2.LINE_AA)
        with tempfile.TemporaryDirectory() as folder:
            still, film, out = (Path(folder) / n for n in ('page.png', 'film.mp4', 'out.mp4'))
            cv2.imwrite(str(still), page)
            segments.assemble.run(['ffmpeg', '-y', '-v', 'error', '-loop', '1', '-framerate', '30', '-i', str(still), '-frames:v', '6',
                                   '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-crf', '8', str(film)])
            self.addCleanup(segments.use_canvas, segments.WIDE)
            segments.use_canvas((1080, 1920))
            segments.draw_footage({'path': str(film), 'len': 6}, out)
            got = next(fx.read_frames(out, 1))
        self.assertEqual(got.shape, page.shape)
        self.assertLess(np.abs(got.astype(int) - page).mean(), 4)
        self.assertGreater(got[:, 0].mean(), 200)
        self.assertNotEqual(segments.shaped('k'), 'k')
        segments.use_canvas(segments.WIDE)
        self.assertEqual(segments.shaped('k'), 'k')                 # 橫式的舊快取照用

    def test_several_at_once_come_out_in_order(self):
        import time
        def job(n):
            return lambda: (time.sleep(0.02 if n % 3 == 0 else 0), n)[1]
        self.assertEqual(list(inorder.run((job(n) if n % 4 else n for n in range(40)), 3)), list(range(40)))
        ahead = []
        first = next(inorder.run((ahead.append(n) or job(n) for n in range(40)), 3))
        self.assertEqual((first, len(ahead) <= 5), (0, True))       # 不會一次把整支片讀進記憶體
        with self.assertRaises(ZeroDivisionError):
            list(inorder.run([job(1), lambda: 1 / 0], 3))

    def test_comic_effects_are_the_same_one_by_one_or_several_at_once(self):
        frame = np.full((640, 360, 3), (0, 177, 64), np.uint8)
        yy, xx = np.mgrid[0:640, 0:360]
        frame[((xx - 180) / 90) ** 2 + ((yy - 250) / 110) ** 2 < 1] = (220, 170, 150)
        frame[(yy > 350) & (abs(xx - 180) < 130)] = (60, 60, 90)
        for name in COMIC[:4]:
            item = [{'name': name, 'f0': 1, 'f1': 7, 'strength': 1.0}]
            runs = []
            for count in ('1', '3'):
                with mock.patch.dict(os.environ, {'BEATCUT_HANDS': count}):
                    runs.append(list(fx.process((frame.copy() for _ in range(8)), item, {}, True)))
            self.assertTrue(all(np.array_equal(a, b) for a, b in zip(*runs)) and len(runs[1]) == 8, name)


class LivePreview(unittest.TestCase):
    """即時預覽：跳著看和照順序看一樣、只重算改到的那幾格、伺服器走了引擎就走。"""

    TOTAL = 24

    @classmethod
    def setUpClass(cls):
        import reframe
        reframe.use_canvas()
        cls.folder = tempfile.TemporaryDirectory()
        cls.film = Path(cls.folder.name) / 'preview.mp4'
        yy, xx = np.mgrid[0:960, 0:540]
        shots = []
        for n in range(cls.TOTAL):
            frame = np.full((960, 540, 3), (0, 177, 64), np.uint8)
            frame[((xx - 250 - n * 2) / 90) ** 2 + ((yy - 380) / 110) ** 2 < 1] = (220, 170, 150)
            frame[(yy > 480) & (abs(xx - 250 - n * 2) < 150)] = (60, 60, 90)
            shots.append(frame.tobytes())
        segments.assemble.run(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '540x960', '-r', '30', '-i', '-', '-c:v', 'libx264',
                               '-crf', '10', '-pix_fmt', 'yuv420p', str(cls.film)], input=b''.join(shots))

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def plan(self, strength=1.0, runs=None, **unit):
        runs = runs or [[0, self.TOTAL, 1.0, self.TOTAL]]
        total = sum(r[3] for r in runs)
        return {'ratio': '9:16', 'height': 540, 'fill': 'auto', 'segments': [[0, total, 'video']], 'title_y': None, 'events': [], 'overlays': [],
                'substyle': None, 'fx': [{'name': COMIC[0], 'f0': 8, 'f1': 18, 'strength': strength}], 'before': [], 'runs': runs, 'total': total,
                'canvas': [540, 960], 'units': [dict({'base': 0, 'len': self.TOTAL, 'key': 'film', 'made': True, 'path': str(self.film), 'adjust': {}, 'look': {}}, **unit)]}

    def test_jumping_in_shows_the_same_picture_as_playing_from_the_start(self):
        engine = live.Engine(lambda *message: None)
        engine.take({'plan': self.plan(), 'version': 1})
        whole = dict(engine.view.run(0, self.TOTAL))
        self.assertEqual(sorted(whole), list(range(self.TOTAL)))
        for start in (12, 3, 20):
            for n, picture in engine.view.run(start, min(start + 3, self.TOTAL)):
                self.assertLess(np.abs(picture.astype(int) - whole[n]).mean(), 0.5, n)
        self.assertGreater(np.abs(whole[12].astype(int) - whole[7]).mean(), 20)              # 特效真的有畫上去

    def test_only_touched_frames_are_done_again_and_the_person_is_not_cut_out_twice(self):
        engine = live.Engine(lambda *message: None)
        engine.take({'plan': self.plan(), 'version': 1})
        before = engine.view.keys
        list(engine.view.run(8, 12))
        engine.take({'plan': self.plan(strength=0.5), 'version': 2})
        self.assertEqual([n for n, (a, b) in enumerate(zip(before, engine.view.keys)) if a != b], list(range(8, 18)))
        with mock.patch.object(engine.people.people, 'matte', side_effect=AssertionError('又去背了一次')):
            self.assertEqual(len(list(engine.view.run(8, 12))), 4)
        engine.take({'plan': self.plan(runs=[[4, self.TOTAL, 2.0, 10]]), 'version': 3})       # 剪掉開頭、兩倍速
        self.assertEqual([engine.view.index(n) for n in (0, 1, 9)], [4, 6, 22])

    def test_the_page_gets_frames_and_nothing_is_left_running(self):
        plan = dict(self.plan(), subs=True)
        project = mock.Mock(studio=Path(self.folder.name))
        project.stamps.return_value, project.stale.return_value, project.plan_live.side_effect = ('1', '1'), True, live.NotReady()
        it = live.Live(project)
        self.addCleanup(it.close)
        self.assertEqual(it.frames(9, 9, 1, False, 0)[0]['note'], '預覽片更新中')
        project.plan_live.side_effect = lambda: dict(plan)
        head, shots = it.frames(9, 9, 1, False, 40)
        self.assertEqual(([f[0] for f in head['frames']], head['width'], head['height'], head['error'], shots[0][:2]), ([9], 540, 960, '', b'\xff\xd8'))
        project.stamps.return_value, project.plan_live.side_effect = ('2', '1'), lambda: None      # 沒東西要合成：頁面照原本的播
        self.assertTrue(it.frames(9, 9, 1, False, 0)[0]['off'])
        process = it.process
        process.stdin.close()                                                                     # 伺服器走了
        self.assertEqual(process.wait(timeout=20), 0)

    def test_the_main_picture_is_changed_on_the_spot(self):
        """放大、鏡像、旋轉、倒放、調色：不用等預覽片重做，而且和出片用的 ffmpeg 濾鏡畫出來一樣。"""
        clip, still = Path(self.folder.name) / 'changed.mp4', (270, 480)
        for look, values in (({'zoom': 1.6, 'panx': 0.5, 'pany': -0.3}, {}), ({'flip': True, 'rotate': 90}, {'saturation': -60}),
                             ({'vflip': True, 'rotate': 270, 'zoom': 1.2}, {}), ({'rotate': 180}, {'brightness': 20}),
                             ({'reverse': True, 'marks': [0, 10]}, {})):
            clipfx.render(self.film, clip, look, self.TOTAL, ['-c:v', 'libx264', '-crf', '8', '-pix_fmt', 'yuv420p'], (540, 960))
            want = self.frames_of(clip)
            reel = live.Reel(self.plan(look=look, adjust=values), still, live.OrderedDict())
            for n in (0, 9, 10, 23):
                import cv2
                import adjust
                wanted = cv2.resize(adjust.apply(want[n], values), still, interpolation=cv2.INTER_AREA)
                self.assertLess(np.abs(reel.get(n).astype(int) - wanted).mean(), 3, (look, n))
            for film in reel.films.values():
                film.close()

    def frames_of(self, path):
        raw = segments.subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(-1, 960, 540, 3)

    def test_people_are_found_once_and_followed_through_zoom_and_turns(self):
        page = np.zeros((90, 160, 3), np.uint8)
        page[20:40, 100:130] = 255
        box = (100 / 160, 20 / 90, 130 / 160, 40 / 90)
        for look in ({}, {'flip': True}, {'vflip': True, 'rotate': 180}, {'rotate': 90}, {'rotate': 270, 'flip': True}, {'zoom': 1.5, 'panx': 0.6, 'pany': -0.8},
                     {'rotate': 90, 'zoom': 1.2}):
            ys, xs = np.nonzero(clipfx.apply(page, look, (1600, 900))[..., 0] > 128)
            seen = xs.min() / 1600, ys.min() / 900, (xs.max() + 1) / 1600, (ys.max() + 1) / 900
            self.assertTrue(all(abs(a - b) < 0.015 for a, b in zip(clipfx.carry(box, look, 16 / 9), seen)), (look, seen, clipfx.carry(box, look, 16 / 9)))
        self.assertIsNone(clipfx.carry((0, 0, 0.1, 0.1), {'zoom': 3.0, 'panx': 1.0, 'pany': 1.0}, 16 / 9))

    def test_words_on_an_upright_page_are_placed_like_the_export(self):
        size, item = (1080, 1920), {'text': '標題', 'y': 0.5}
        box = fx.element_image('text_white_edge', item, (), size)[1]
        layer, x, y = fx.rest_layer(registry.ENTRIES['text_white_edge'], dict(registry.clean_fields(registry.ENTRIES['text_white_edge'], item),
                                                                             name='text_white_edge'), size)
        want = [x / 1080, y / 1920, (x + layer.shape[1]) / 1080, (y + layer.shape[0]) / 1920]
        self.assertTrue(all(abs(a / k - b) < 0.002 for a, k, b in zip(box, (1920, 1080, 1920, 1080), want)), (box, want))


class Tracks(unittest.TestCase):
    """主畫面上面可以疊好幾軌：軌號決定誰蓋住誰，影片可以從中間放、可以出聲。"""

    def test_things_at_the_same_time_get_their_own_track(self):
        row = lambda at, dur, **k: dict({'at': at, 'dur': dur}, **k)
        self.assertEqual(core.settle([row(0, 5), row(1, 2), row(2, 9), row(12, 1)]), [1, 2, 3, 1])
        self.assertEqual(core.settle([row(0, 5, track=3), row(6, 2, track=3), row(1, 2, track=3), row(1, 2)]), [3, 3, 4, 5])
        with self.assertRaises(ValueError):
            core.settle([row(0, 5)] * 13)

    def test_the_page_uses_the_same_rule(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('沒有 node')
        page = (HERE / 'ui.html').read_text(encoding='utf-8')
        cut = lambda name: re.search(r'^function ' + name + r'\(.*?^}', page, re.S | re.M).group(0)
        rows = [[{'at': (i * 7 % 11) / 2, 'dur': 1 + i % 4, **({'track': 1 + i % 3} if i % 2 else {})} for i in range(n)] for n in (1, 4, 9)]
        code = 'const MAX_TRACK = 12, LANE = 32, LANE_TOP = 12;' + cut('tracksOf') + cut('laneAt') + cut('headTrim') + \
            f'const r = {json.dumps(rows)};console.log(JSON.stringify([r.map(tracksOf), [0, 13, 45, 200].map(y => laneAt(y, 2)),' \
            'headTrim({at: 2, dur: 3, from: 1}, -5, true), headTrim({at: 2, dur: 3}, -5, false), headTrim({at: 2, dur: 3}, 9, true)]))'
        got = json.loads(segments.subprocess.run([node, '-'], input=code, encoding='utf-8', capture_output=True, check=True).stdout)
        self.assertEqual(got, [[core.settle(r) for r in rows], [3, 2, 1, 1], {'at': 1, 'dur': 4, 'from': 0}, {'at': 0, 'dur': 5},
                               {'at': 4.8, 'dur': 0.2, 'from': 2.8}])

    def test_upper_track_covers_lower_and_a_film_starts_where_asked(self):
        import reframe
        with tempfile.TemporaryDirectory() as folder:
            film = Path(folder) / 'steps.mp4'                          # 每一格亮度不一樣，看得出放到第幾格
            shots = b''.join(np.full((180, 320, 3), n * 4, np.uint8).tobytes() for n in range(60))
            segments.assemble.run(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '320x180', '-r', '30', '-i', '-',
                                   '-c:v', 'libx264', '-crf', '4', '-pix_fmt', 'yuv420p', str(film)], input=shots)
            item = {'path': str(film), 'kind': 'video', 'seconds': 2.0, 'at': 1.0, 'dur': 3.0, 'mode': 'broll', 'from': 0.5}
            layer = reframe.Overlay(item, reframe.Layout(960, 540))
            self.addCleanup(layer.close)
            canvas = np.zeros((540, 960, 3), np.uint8)
            for n, want in ((30, 15), (40, 25), (80, 58)):             # 最後那格：影片放完停在結尾
                layer.put(canvas, n)
                self.assertLess(abs(int(canvas[200, 200, 0]) - want * 4), 7, n)
            plain = segments.overlay_chain([item], 1.0, 1.0, 1, 'v0')[0]
            self.assertEqual(plain[plain.index('-ss') + 1], '0.500')
        project = mock.Mock(asset_path=lambda name: Path(name))
        state = {'overlays': [{'asset': 'a.png', 'at': 0, 'dur': 3, 'track': 2}, {'asset': 'b.png', 'at': 0, 'dur': 3, 'track': 1},
                              {'asset': 'c.png', 'at': 0, 'dur': 3, 'off': True, 'track': 5}]}
        self.assertEqual([o['asset'] for o in core.Project.overlay_plan(project, state)], ['b.png', 'a.png'])       # 後面的蓋住前面的；藏起來的不算

    def test_a_film_on_an_upper_track_can_be_heard(self):
        with tempfile.TemporaryDirectory() as folder:
            base, film, out = (Path(folder) / n for n in ('base.mp4', 'film.mp4', 'out.mp4'))
            for path, sound in ((base, 'anullsrc=r=48000:cl=stereo'), (film, 'aevalsrc=if(gt(t\\,1)\\,0.3*sin(2764*t)\\,0):s=48000')):
                segments.assemble.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=s=64x64:r=30:d=3', '-f', 'lavfi', '-i', sound, '-t', '3',
                                       '-c:v', 'libx264', '-c:a', 'aac', str(path)])
            project = mock.Mock(asset_path=lambda name: Path(folder) / name, length=lambda *a: 3.0)
            project.overlay_sounds = lambda state: core.Project.overlay_sounds(project, state)
            item = {'asset': 'film.mp4', 'at': 0.5, 'dur': 1.0, 'from': 1.0, 'volume': 0}
            segments.subprocess.run(core.compose_command(project, {'audio': [], 'overlays': [item]}, base, out), check=True, timeout=60)
            raw = segments.subprocess.run(['ffmpeg', '-v', 'error', '-i', str(out), '-ac', '1', '-ar', '8000', '-f', 's16le', '-'], capture_output=True).stdout
            loud = np.abs(np.frombuffer(raw, np.int16).astype(float))
            self.assertLess(loud[:3500].mean(), 100)
            self.assertGreater(loud[4800:11200].mean(), 1500)          # 只有 0.5～1.5 秒有聲音，而且是影片第 1 秒之後的內容
            self.assertLess(loud[13000:22000].mean(), 100)
            self.assertEqual(project.overlay_sounds({'overlays': [dict(item, off=True), {k: v for k, v in item.items() if k != 'volume'}]}), [])

    def test_stacking_on_purpose_does_not_stop_the_export(self):
        gate = captions.sibling(HERE.parent / 'cover', 'cover_gate')
        box = lambda name, **k: dict({'id': name, 'kind': 'overlay', 't0': 0, 't1': 2, 'box': (0.1, 0.1, 0.4, 0.4)}, **k)
        rules = lambda a, b: [r['rule'] for r in gate.breaks(a, a['box'], [], [a, b])]
        self.assertEqual(rules(box('a', track=2), box('b', track=1)), [])
        self.assertEqual(rules(box('a', track=1), box('b', track=1)), ['pair'])
        self.assertEqual(rules(box('a', track=1), box('c', kind='caption')), ['pair'])      # 蓋到字幕還是不行


class Storyboard(unittest.TestCase):
    """分鏡板：先排圖和秒數就是時間軸，影片做好再一顆一顆換上去。"""

    def setUp(self):
        import blank
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.project = core.Project(str(blank.create(Path(self.dir.name), '分鏡')))
        self.project.assets.mkdir(parents=True, exist_ok=True)

    def film(self, name, seconds):
        segments.assemble.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', f'testsrc=s=180x320:r=30:d={seconds}', '-pix_fmt', 'yuv420p',
                               str(self.project.assets / name)])

    def do(self, op, **ask):
        self.said = ''
        state, self.said = board.edit(self.project, {'op': op, **ask})
        return state

    def seen(self):
        return [(r['note'], r['seconds'], r['filmed']) for r in board.view(self.project, self.project.state())]

    def test_a_script_becomes_a_timeline(self):
        state = self.do('add', ratio='9:16', rows=[{'note': '開門', 'seconds': 2.5}, {'note': '坐下', 'seconds': 1}, {'note': '打字', 'seconds': 3}])
        self.assertEqual(self.seen(), [('開門', 2.5, False), ('坐下', 1.0, False), ('打字', 3.0, False)])
        self.assertEqual((state['output']['ratio'], self.project.length(state['clips'], state)), ('9:16', 6.5))
        self.assertEqual([a['name'] for a in self.project.asset_list()], [])          # 頂替的小片不混進使用者的素材
        self.do('move', id=state['board'][2]['id'], to=0)
        self.do('set', id=state['board'][0]['id'], seconds=4)
        self.assertEqual(self.seen(), [('打字', 3.0, False), ('開門', 4.0, False), ('坐下', 1.0, False)])
        self.do('add', index=1, rows=[{'note': '特寫', 'seconds': 0.5}])
        self.do('remove', id=state['board'][1]['id'])
        self.assertEqual([r[0] for r in self.seen()], ['打字', '特寫', '開門'])
        self.do('set', id=state['board'][0]['id'], seconds=40)
        self.assertIn('最長', self.said)

    def test_swapping_in_a_film_keeps_everything_else_in_place(self):
        state = self.do('add', rows=[{'note': '甲', 'seconds': 2}, {'note': '乙', 'seconds': 2}, {'note': '丙', 'seconds': 2}])
        keys = [r['id'] for r in state['board']]
        state['fx'] = [{'name': 'flash', 'at': 4.5, 'dur': 0.5, 'strength': 1}]
        state['adjust'] = {'v:' + state['board'][1]['clip']: {'saturation': -50}}
        self.project.save(state)
        self.film('long.mp4', 3)
        self.film('short.mp4', 1)
        state = self.do('swap', rows=[{'id': keys[1], 'video': 'long.mp4'}])
        self.assertEqual(self.seen(), [('甲', 2.0, False), ('乙', 2.0, True), ('丙', 2.0, False)])
        self.assertEqual((state['fx'][0]['at'], state['adjust']), (4.5, {}))          # 圖的調色不帶到影片上
        self.do('set', id=keys[1], **{'from': 1})
        self.assertEqual(next(c for c in self.project.state()['clips'] if c[0] == 'v:long.mp4')[1:], [30, None])
        with self.assertRaises(ValueError):                                           # 一支影片只能放一顆
            self.do('swap', rows=[{'id': keys[2], 'video': 'long.mp4'}])
        state = self.do('swap', rows=[{'id': keys[0], 'video': 'short.mp4'}])
        self.assertIn('只有 1.0 秒', self.said)
        self.assertEqual((self.seen()[0], state['fx'][0]['at']), (('甲', 1.0, True), 3.5))      # 變短了，後面的特效跟著畫面往前
        self.do('swap', rows=[{'id': keys[1], 'video': None}])
        self.assertEqual(self.seen()[1], ('乙', 2.0, False))

    def test_the_timeline_is_the_truth(self):
        state = self.do('add', rows=[{'note': n, 'seconds': 2} for n in '甲乙丙'])
        self.assertEqual(self.project.cut_list(state)['rows'], [])                    # 圖沒放滿不算「剪掉」，也不會被「剪空白」整顆剪掉
        self.assertFalse(any(k.startswith('v:分鏡') for k in self.project.shape(self.project.units_now(state))[1]))
        a, b, c = state['clips']
        saved = self.project.save({**state, 'clips': [c, a]})
        self.assertEqual([r['note'] for r in saved['board']], ['丙', '甲'])
        self.assertEqual(self.project.save(state)['board'], state['board'])           # 復原：拿掉的那顆回得來
        for bad in ([{'id': 'x', 'clip': 'a.mp4'}], [{'id': 'k1', 'clip': 'a.mp4', 'path': '/etc'}], 'x'):
            with self.assertRaises(ValueError):
                self.project.save({**state, 'board': bad})
        while self.project.state()['board']:
            last = self.do('remove', id=self.project.state()['board'][0]['id'])
        self.assertEqual((last['footage'], last['clips']), ([], []))

    def test_pictures_fill_the_frame_and_ratio_redraws(self):
        from PIL import Image
        Image.new('RGB', (400, 300), (200, 30, 30)).save(self.project.assets / 'a.png')
        state = self.do('add', ratio='9:16', rows=[{'image': 'a.png', 'seconds': 1}, {'note': '很長的說明' * 40, 'seconds': 1}])
        tall = state['board'][0]['clip']
        self.assertEqual(core.shown_size(self.project.assets / tall), (1080, 1920))
        drawn = np.asarray(board.picture((1080, 1920), '', self.project.assets / 'a.png'))
        self.assertGreater(drawn[960, 540, 0], 190)
        self.assertGreater(drawn[100, 540, 0], 60)                                    # 上下不是黑邊
        state = self.do('ratio', ratio='16:9')
        self.assertEqual(core.shown_size(self.project.assets / state['board'][0]['clip']), (1920, 1080))
        self.assertEqual([r[1] for r in self.seen()], [1.0, 1.0])
        self.do('ratio', ratio='9:16')
        self.assertEqual(self.project.state()['board'][0]['clip'], tall)              # 換回來：沿用做過的小片
        plan = self.project.plan_live()
        self.assertTrue(plan is None or plan['canvas'] == [1080, 1920])

    def test_clearing_edits_keeps_the_planned_shots(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('沒有 node')
        page = (HERE / 'ui.html').read_text(encoding='utf-8')
        code = re.search(r'^const isStill.*$', page, re.M).group(0) + re.search(r'^function wholeClips\(.*?^}', page, re.S | re.M).group(0) + """
const one = '分鏡_k1_0123456789.mp4', gone = '分鏡_k2_0123456789.mp4', unit = (f, len) => ({ u: 'v:' + f, footage: f, len });
const P = { project: { blank: true }, units: [{ u: 's01', len: 30 }, unit(one, 450), unit(gone, 450), unit('a.mp4', 90), unit('b.mp4', 60)] };
let S = { board: [{ clip: one }, { clip: 'a.mp4' }] };
const L = [{ u: 'v:a.mp4', a: 15, frames: 45 }, { u: 'v:' + one, a: 0, frames: 20 }, { u: 'v:' + one, a: 20, frames: 40 }];
const got = wholeClips(); S = {}; console.log(JSON.stringify([got, wholeClips()]));"""
        got = json.loads(segments.subprocess.run([node, '-'], input=code, encoding='utf-8', capture_output=True, check=True).stdout)
        self.assertEqual(got, [[['v:a.mp4', 15, 60], ['v:分鏡_k1_0123456789.mp4', 0, 60], ['v:b.mp4', 0, None]], []])

    def test_a_still_shot_is_the_same_picture_all_the_way(self):
        state = self.do('add', ratio='9:16', rows=[{'note': '甲', 'seconds': 2}])
        unit, out = self.project.units_now(state)[-1], Path(self.dir.name) / 'o.mp4'
        segments.draw_footage(unit, out)
        raw = segments.subprocess.run(['ffmpeg', '-v', 'error', '-i', str(out), '-vf', 'scale=96:54', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'], capture_output=True).stdout
        shots = np.frombuffer(raw, np.uint8).reshape(-1, 54, 96).astype(int)
        self.assertEqual(len(shots), 450)
        self.assertLess(abs(shots - shots[0]).max(), 12)
        times = segments.subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', str(out)], capture_output=True, text=True).stdout.split()
        gaps = np.diff([float(t.strip(',')) for t in times])
        self.assertLess(gaps.max(), 0.035)                                            # 接起來的地方時間沒有跳
        self.assertGreater(gaps.min(), 0.032)

    def test_moving_cards_move_and_fall_back_when_they_cannot(self):
        def shots(name, at):
            raw = segments.subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(at), '-i', str(name), '-frames:v', '1', '-vf', 'scale=54:96', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'], capture_output=True).stdout
            return np.frombuffer(raw, np.uint8).astype(int)
        state = self.do('add', ratio='9:16', rows=[{'note': '先看節奏順不順', 'seconds': 2, 'card': 'bounce'}, {'note': '乙', 'seconds': 1}])
        name = state['board'][0]['clip']
        self.assertTrue(board.is_still(name) and board.is_moving(name) and not board.is_moving(state['board'][1]['clip']))
        out = Path(self.dir.name) / 'o.mp4'
        segments.draw_footage(next(u for u in self.project.units_now(state) if u.get('footage') == name), out)
        self.assertGreater(abs(shots(out, 0.1) - shots(out, 1.5)).max(), 60)          # 出片時真的在動，不是只剩第一格
        self.assertEqual(core.shown_size(self.project.assets / name), (1080, 1920))
        state = self.do('set', id=state['board'][0]['id'], note='很長的說明' * 10)
        self.assertIn('字太多', self.said)                                            # 放不下就用一般文字卡，字不會不見
        self.assertFalse(board.is_moving(state['board'][0]['clip']))
        state = self.do('set', id=state['board'][0]['id'], note='短一點')
        self.assertTrue(board.is_moving(state['board'][0]['clip']))
        for ratio, size in (('16:9', (1920, 1080)), ('1:1', (1080, 1080)), ('4:5', (1080, 1350))):
            state = self.do('ratio', ratio=ratio)
            self.assertEqual((self.said, board.is_moving(state['board'][0]['clip'])), ('', True))
            self.assertEqual(core.shown_size(self.project.assets / state['board'][0]['clip']), size)
        state = self.do('cards', card=None)
        self.assertEqual([r.get('card') for r in state['board']], [None, None])
        self.assertEqual([r[1] for r in self.seen()], [2.0, 1.0])
        with self.assertRaises(ValueError):
            self.do('cards', card='沒有這種')

    def test_moving_cards_bring_their_own_sound(self):
        def loud(name, a, b):
            samples = segments.sound_of(name)[int(a * 48000):int(b * 48000)].astype(float)
            return 20 * np.log10(np.abs(samples).max() / 32768 + 1e-9) if len(samples) else -180
        film = lambda state, n=0: self.project.assets / state['board'][n]['clip']
        state = self.do('add', ratio='9:16', rows=[{'note': '這支片還沒拍，我就先剪完了', 'seconds': 2, 'card': 'slam'}, {'note': '乙', 'seconds': 1}])
        first, clips = film(state), [c[1:] for c in state['clips']]
        self.assertGreater(loud(first, 0.60, 0.68), loud(first, 0.45, 0.58) + 10)          # 砸到底那一格才響
        self.assertLess(loud(first, 5, 15), -60)                                          # 動完就安靜
        self.assertFalse(core.has_audio(film(state, 1)))                                  # 一般文字卡沒有聲音
        with self.assertRaises(ValueError):
            self.project.check_listen(first.name)                                         # 不會拿音效去聽寫
        self.assertEqual(self.project.word_view(state)['missing'], [])
        key = state['board'][0]['id']
        state = self.do('set', id=key, sound=False)
        self.assertFalse(core.has_audio(film(state)))
        self.assertTrue(state['board'][0]['mute'] and first.is_file())
        self.assertEqual(self.do('set', id=key, note='換一句')['board'][0].get('mute'), True)   # 改字不會自己又響
        self.assertEqual([c[1:] for c in self.project.state()['clips']], clips)
        state = self.do('cards', sound=True)
        self.assertEqual([(r.get('card'), r.get('mute')) for r in state['board']], [('slam', None), (None, None)])   # 只動聲音，不動動法
        self.assertTrue(core.has_audio(film(state)))
        for bad in ('開', None, 1):
            with self.assertRaises(ValueError):
                self.do('set', id=key, sound=bad)

    def test_everyday_words_find_free_material(self):
        words = [i['words'] for i in packs.items()]
        for want in ('驚訝', 'boom', '開心', '難過', '好笑'):                          # 前兩個是說明文件和搜尋框寫的例子
            self.assertTrue(any(want in w for w in words), want)
        self.assertLessEqual(set(packs.ALIAS), {i['name'] for i in packs.items()})

    def test_heavy_work_stops_when_the_workbench_is_gone(self):
        with tempfile.TemporaryDirectory() as folder:
            mark = Path(folder) / 'alive'
            work = f"import time,pathlib\nfor _ in range(400): pathlib.Path({str(mark)!r}).write_text(str(time.time())); time.sleep(0.1)"
            shed = str(HERE.parent / 'pipeline' / 'loadshed.py')
            code = f"import os,subprocess,sys,time;subprocess.Popen([sys.executable,'-I','-B',{shed!r},'--log-dir',{folder!r},'--',sys.executable,'-c',{work!r}])\nfor _ in range(600):\n if os.path.exists({str(mark)!r}): break\n time.sleep(0.1)\ntime.sleep(0.5)"
            segments.subprocess.run([sys.executable, '-c', code], env={**os.environ, 'BEATCUT_START_LOAD': '99', 'BEATCUT_START_FREE': '1', 'BEATCUT_POLL': '0.3'},
                                    stdout=segments.subprocess.DEVNULL, stderr=segments.subprocess.DEVNULL, check=True)
            self.assertTrue(mark.is_file(), '重工作沒有開始')
            for _ in range(20):                                               # 慢的電腦多等一下；自己跑完要四十秒，等得到就是真的被停掉
                last = mark.read_text()
                time.sleep(0.6)
                if mark.read_text() == last:
                    return
            self.fail('工作台關了，它還在跑')

    def test_mcp_shows_a_frame_and_takes_files_from_the_computer(self):
        data = {'fps': 30, 'units': [{'u': 'v:a.mp4', 'base': 0, 'len': 60, 'footage': 'a.mp4'}], 'state': {**json.loads(json.dumps(core.EMPTY)), 'footage': ['a.mp4']}, 'rev': 1}
        asked = []

        def answer(path, body=None, since=None):
            asked.append(path)
            if path == '/api/project':
                return data
            if path.startswith('/api/live'):
                return json.dumps({'frames': [[45, 4]]}).encode() + b'\nJPEGmore'
            raise ValueError(path)
        with mock.patch.object(mcp_server, 'request', side_effect=answer):
            self.assertEqual(mcp_server.film_still(data, data['state'], 45), (b'JPEG', ''))
            mcp_server.tool_read({'what': 'frame', 'at': 1.5})
            self.assertTrue(any('at=45&' in path for path in asked))
            with self.assertRaisesRegex(ValueError, '只有 2.0 秒'):
                mcp_server.tool_read({'what': 'frame', 'at': 99})
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / 'a.txt'
            note.write_text('x')
            for path, why in ((str(note), '不收這種檔'), (folder + '/none.mp4', '找不到這個檔')):
                with self.assertRaisesRegex(ValueError, why):
                    mcp_server.add_asset({'path': path})

    def test_mcp_undo_that_takes_a_video_away_reads_the_parts_again(self):
        full = {**json.loads(json.dumps(core.EMPTY)), 'footage': ['a.mp4']}
        empty = {**full, 'footage': []}
        now = [{'fps': 30, 'units': [{'u': 'v:a.mp4', 'base': 0, 'len': 60, 'footage': 'a.mp4'}], 'state': full, 'rev': 2, 'shots': []}]

        def answer(path, body=None, since=None):
            if path != '/api/project':
                now[0] = {**now[0], 'units': [], 'state': empty, 'rev': 3}
                return {'state': empty, 'rev': 3}
            return now[0]
        with mock.patch.object(mcp_server, 'request', side_effect=answer), mock.patch.object(mcp_server, 'undo_stack', [(empty, 1)]):
            self.assertEqual(mcp_server.tool_edit({'action': 'undo'})['footage'], [])

    def test_camera_settings_light_the_picture_like_a_camera(self):
        entry = registry.ENTRIES['camera_light']
        maths = entry['fn'].__globals__
        base = {f['key']: f['default'] for f in entry['fields']}
        self.assertAlmostEqual(maths['stops'](base), 13.5 - np.log2(3.5 ** 2 * 800), places=6)
        for change, more in (({'iso': 200}, 1), ({'shutter': 400}, 1), ({'shutter': 1600}, -1), ({'ev': 12.5}, -1), ({'aperture': 3.5 * 2 ** 0.5}, -1)):
            self.assertAlmostEqual(maths['stops']({**base, **change}) - maths['stops'](base), more, places=6, msg=str(change))
        self.assertAlmostEqual(maths['blur'](base), 85 ** 2 / (3.5 * 4415) * 10 / 14.5 / 36, places=6)
        for change in ({'aperture': 8}, {'focal': 35}, {'distance': 9}, {'behind': 1}):
            self.assertLess(maths['blur']({**base, **change}), maths['blur'](base), change)
        page = np.random.default_rng(3).integers(40, 130, (360, 640, 3), np.uint8)
        mask = np.zeros((360, 640), np.float32)
        mask[60:300, 220:420] = 1
        def run(mask, strength=1.0, **values):
            item = {'name': 'camera_light', **registry.clean_fields(entry, values)}
            c = registry.Ctx(item)
            c.mask, c.strength = mask, strength
            return entry['fn'](page, c)
        level = {'ev': float(np.log2(3.5 ** 2 * 800))}                                   # 曝光剛好：人一點都不變，只有背景糊
        got = run(mask, **level, aperture=3.5)
        self.assertTrue(np.array_equal(got[80:280, 240:400], page[80:280, 240:400]))
        self.assertLess(got[:, :180].std(), page[:, :180].std() * 0.6)
        self.assertTrue(np.array_equal(run(None, **level), page))                       # 沒有人又曝光剛好：原樣
        light, dark = run(None, **level, iso=200).mean(), run(None, **level, iso=50).mean()
        self.assertAlmostEqual((light / 255) ** 2.2 / (page.mean() / 255) ** 2.2, 2, delta=0.12)
        self.assertLess(dark, page.mean())
        with self.assertRaises(ValueError):
            registry.clean_fields(entry, {'iso': 0})
        node = shutil.which('node')
        if not node:
            self.skipTest('沒有 node')
        html = (HERE / 'ui.html').read_text(encoding='utf-8')
        cut = lambda name: re.search(r'^function ' + name + r'\(.*?^}', html, re.S | re.M).group(0)
        texts = ['camera:\n  ambient_light_ev: 13.5\n  subject_distance_m: 4.5\n  focal_length_mm: 85\n  iso: 100\n  aperture: "f/3.5"\n  shutter_speed: "1/800 s"\n  tripod: false',
                 '{"iso": 6400, "aperture": "f/1.8", "shutter_speed": "2 s", "tripod": true}', 'ISO：999999\n光圈：F2.8\n快門：1/60', '今天天氣很好']
        other = {**base, 'iso': 1600, 'aperture': 1.8, 'shutter': 30, 'focal': 50}
        fixed = {**other, 'auto': 'yes'}                                                # 亮度固定：只剩背景模糊
        self.assertEqual((maths['stops'](fixed), maths['blur'](fixed)), (0, maths['blur'](other)))
        code = cut('parseCamera') + cut('cameraNote') + f"const specs = {json.dumps(entry['fields'])};console.log(JSON.stringify([{json.dumps(texts)}.map(t => parseCamera(t, specs)), " + \
            f'{json.dumps([base, other, fixed])}.map(cameraNote)]))'
        parsed, notes = json.loads(segments.subprocess.run([node, '-'], input=code, encoding='utf-8', capture_output=True, check=True).stdout)
        self.assertEqual(parsed, [{'values': {'ev': 13.5, 'distance': 4.5, 'focal': 85, 'iso': 100, 'aperture': 3.5, 'shutter': 800, 'tripod': 'no'}, 'skipped': []},
                                  {'values': {'iso': 6400, 'aperture': 1.8, 'shutter': 0.5, 'tripod': 'yes'}, 'skipped': []},
                                  {'values': {'aperture': 2.8, 'shutter': 60}, 'skipped': ['ISO']}, {'values': {}, 'skipped': []}])
        for values, note in zip((base, other, fixed), notes):                                  # 頁面寫的說明和真的套用的是同一套算法
            self.assertAlmostEqual(note['stops'], maths['stops'](values), places=6)
            self.assertAlmostEqual(note['blur'], maths['blur'](values), places=6)
        self.assertNotIn('腳架', notes[0]['text'])
        self.assertIn('腳架', notes[1]['text'])

    def test_effect_values_change_over_time(self):
        entry = registry.ENTRIES['camera_light']
        item = {'name': 'camera_light', 'iso': 100, 'keys': [{'t': 1, 'iso': 400, 'ev': 10}, {'t': 0, 'iso': 100}, {'t': 0.5, 'iso': 200}]}
        item.update(registry.clean_keys(entry, item))
        self.assertEqual([k['t'] for k in item['keys']], [0, 0.5, 1])
        at = lambda t: registry.at_time(entry, item, t)
        self.assertEqual([round(at(t)['iso'], 6) for t in (0, 0.5, 1)], [100, 200, 400])        # 照倍數走，剛好經過每一點
        self.assertEqual((at(0.2)['ev'], 'keys' in at(0.2)), (10, False))                       # 只記過一次＝整段都是它
        walk = [at(t)['iso'] for t in np.linspace(0, 1, 101)]
        self.assertTrue(np.all(np.diff(walk) >= -1e-9))                                         # 一路往上，不會先衝過頭再回來
        self.assertLess(max(np.abs(np.diff(np.log(walk), 2))), 0.004)                            # 中間那一點不會頓一下
        for keys in ([{'t': 2, 'iso': 100}], [{'t': 0, 'tripod': 'yes'}], [{'t': 0, 'iso': 0}], [{'t': 0, 'iso': 100}, {'t': 0, 'iso': 200}], [{'t': 0, 'iso': 100}] * 30, 'x'):
            with self.assertRaises(ValueError, msg=str(keys)[:60]):
                registry.clean_keys(entry, {'keys': keys})
        with self.assertRaisesRegex(ValueError, '不能隨時間變'):
            registry.clean_keys(registry.ENTRIES['lens_dof'], {'keys': [{'t': 0, 'x': 1}]})
        page = np.full((90, 160, 3), 90, np.uint8)                                              # 真的套到畫面上：前暗後亮
        level = float(np.log2(3.5 ** 2 * 800))
        ramp = {'name': 'camera_light', 'f0': 0, 'f1': 21, 'strength': 1.0, 'ev': level, 'keys': [{'t': 0, 'iso': 50}, {'t': 1, 'iso': 200}]}
        people = mock.Mock(faces=lambda f: [], points=[], matte=lambda f: np.zeros(f.shape[:2], np.float32))
        got = [f.mean() for f in fx.process(iter([page] * 21), [ramp], {}, lambda n: True, people)]
        self.assertTrue(np.all(np.diff(got) >= 0))
        self.assertLess(got[0], 70)
        self.assertGreater(got[-1], 115)
        data = {'effects': registry.catalog()}
        state = {'fx': [{'name': 'camera_light', 'at': 0, 'dur': 2, 'strength': 1, 'keys': [{'t': 0, 'iso': 100, 'ev': 9}, {'t': 1, 'iso': 400}]}]}
        mcp_server.effect_update(data, state, {'index': 0, 'fields': {'iso': 800}})             # 助理指定固定值：這個欄位就不再變
        self.assertEqual((state['fx'][0]['iso'], state['fx'][0]['keys']), (800, [{'t': 0, 'ev': 9}]))
        node = shutil.which('node')
        if not node:
            self.skipTest('沒有 node')
        html = (HERE / 'ui.html').read_text(encoding='utf-8')
        cut = lambda name: re.search(r'^function ' + name + r'\(.*?^}', html, re.S | re.M).group(0)
        times = [n / 20 for n in range(21)]
        spec = next(f for f in entry['fields'] if f['key'] == 'iso')
        code = cut('glide') + cut('fieldAt') + f"console.log(JSON.stringify({times}.map(t => fieldAt({json.dumps(item)}, {json.dumps(spec)}, t))))"
        shown = json.loads(segments.subprocess.run([node, '-'], input=code, encoding='utf-8', capture_output=True, check=True).stdout)
        np.testing.assert_allclose(shown, [at(t)['iso'] for t in times], rtol=1e-9)              # 頁面顯示的＝真的套用的

    @staticmethod
    def drawn_face(skin=(205, 160, 135), lip=(180, 85, 90), move=(0, 0)):
        """畫一張假臉：(畫面, 五點, 臉框, 皮膚、嘴唇、眼睛各在哪)。皮膚上有斑（中等大小）和毛孔（很細）。"""
        import cv2
        h, w = 480, 640
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        x, y = xx - 320 - move[0], yy - 240 - move[1]
        blob = lambda cx, cy, rx, ry: ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 < 1
        page = np.empty((h, w, 3), np.float32)
        page[:] = (40, 70, 90)
        page[blob(0, -10, 120, 160)] = (30, 22, 20)                                              # 頭髮
        face = blob(0, 10, 85, 120)
        spots = 9 * np.sin(x / 3.5) * np.sin(y / 3.5)
        pores = 4 * np.where((np.floor(x) + np.floor(y)) % 2 == 0, 1, -1)
        page[face] = (np.float32(skin) + (spots + pores)[..., None])[face]
        eyes, mouth = blob(-35, -20, 13, 6) | blob(35, -20, 13, 6), blob(0, 62, 26, 10)
        brows = blob(-37, -45, 20, 4) | blob(37, -45, 20, 4)
        page[brows] = np.float32(skin) * 0.5
        page[eyes], page[mouth] = (25, 20, 20), lip
        points = np.float32([(-35, -20), (35, -20), (0, 18), (-26, 62), (26, 62)]) + (320 + move[0], 240 + move[1])
        box = (320 + move[0] - 85, 240 + move[1] - 95, 320 + move[0] + 85, 240 + move[1] + 130)
        cheeks = blob(-45, 25, 14, 14) | blob(45, 25, 14, 14)
        return cv2.GaussianBlur(page, (0, 0), 0.4).clip(0, 255).astype(np.uint8), points, box, {'face': face, 'eyes': eyes, 'brows': blob(-37, -45, 16, 2) | blob(37, -45, 16, 2), 'mouth': blob(0, 62, 20, 6), 'cheeks': cheeks}

    def makeup(self, page, points, box, strength=1.0, **values):
        entry = registry.ENTRIES['makeup']
        off = {f['key']: 0 for f in entry['fields'] if f['type'] == 'number' and f['key'] not in ('area', 'soft')}
        c = registry.Ctx({'name': 'makeup', **registry.clean_fields(entry, {**off, **values})})
        c.faces, c.strength = [{'box': box, 'points': points}] if box else [], strength
        return entry['fn'](page, c)

    def test_makeup_only_touches_what_it_should(self):
        import cv2
        for name, skin, lip in (('淺', (225, 185, 165), (190, 100, 105)), ('中', (190, 140, 110), (165, 75, 75)), ('深', (110, 72, 55), (125, 50, 55))):
            with self.subTest(name):
                page, points, box, where = self.drawn_face(skin, lip)
                change = lambda out: np.abs(out.astype(int) - page).max(axis=2)
                self.assertTrue(np.array_equal(self.makeup(page, points, box), page))            # 全部歸零＝原樣
                self.assertTrue(np.array_equal(self.makeup(page, points, None, smooth=100), page))
                out = self.makeup(page, points, box, smooth=100)
                away = cv2.dilate(where['face'].astype(np.uint8), np.ones((9, 9))) == 0
                self.assertLessEqual(change(out)[away].max(), 1)                                 # 頭髮、背景不動
                self.assertLessEqual(np.percentile(change(out)[where['eyes']], 90), 2)           # 眼睛不動
                self.assertLessEqual(np.percentile(change(out)[where['brows']], 90), 6)          # 眉毛不會被磨淡
                band = lambda image, a, b: (cv2.GaussianBlur(image.astype(np.float32), (0, 0), a) - cv2.GaussianBlur(image.astype(np.float32), (0, 0), b))[where['cheeks']].std()
                self.assertLess(band(out, 1.5, 8), band(page, 1.5, 8) * 0.6)                     # 斑變淡
                fine = lambda image: (image.astype(np.float32) - cv2.GaussianBlur(image.astype(np.float32), (0, 0), 0.8))[where['cheeks']].std()
                self.assertGreater(fine(out), fine(page) * 0.8)                                  # 毛孔還在
                tint = lambda out, spot: (cv2.cvtColor(out, cv2.COLOR_RGB2LAB)[spot].astype(float).mean(axis=0) - cv2.cvtColor(page, cv2.COLOR_RGB2LAB)[spot].astype(float).mean(axis=0))
                lips = self.makeup(page, points, box, lips=100, lip_tone='red')
                self.assertGreater(tint(lips, where['mouth'])[1], 6)
                self.assertLess(abs(tint(lips, where['cheeks'])[1]), 1)                          # 口紅不會塗到臉上
                blush = self.makeup(page, points, box, blush=100)
                self.assertGreater(tint(blush, where['cheeks'])[1], 5)
                self.assertGreater(tint(self.makeup(page, points, box, bright=100), where['cheeks'])[0], 8)
                self.assertLess(np.abs(tint(self.makeup(page, points, box, bright=100, strength=0.1), where['cheeks'])[0]), 6)

    def test_lipstick_stays_on_the_lips_in_half_light_and_while_talking(self):
        import cv2
        page, points, box, where = self.drawn_face()
        yy, xx = np.mgrid[0:480, 0:640].astype(np.float32)
        x, y = xx - 320, yy - 240
        blob = lambda cx, cy, rx, ry: ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 < 1
        lips, hole, teeth = blob(0, 72, 27, 22), blob(0, 72, 20, 13), blob(0, 63, 14, 4)          # 張開的嘴：一圈嘴唇、裡面黑的、上面一排牙
        page = page.astype(np.float32)
        page[lips], page[hole], page[teeth] = (180, 85, 90), (22, 12, 12), (215, 205, 195)
        page *= (1 - 0.6 * np.clip((x - 5) / 40, 0, 1))[..., None]                               # 右半邊臉在陰影裡
        page = cv2.GaussianBlur(page, (0, 0), 0.6).clip(0, 255).astype(np.uint8)
        lab = lambda image: cv2.cvtColor(image, cv2.COLOR_RGB2LAB).astype(float)[..., 1]
        more = lab(self.makeup(page, points, box, lips=100, lip_tone='red')) - lab(page)
        ring = lips & ~blob(0, 72, 22, 15)
        self.assertGreater(more[ring & (y > 84)].mean(), 5)                                      # 下唇
        self.assertGreater(more[ring & (y < 58) & (x < 5)].mean(), 5)                            # 上唇
        self.assertLess(np.abs(more[blob(0, 63, 11, 2)]).mean(), 2)                              # 牙齒不染色
        self.assertLess(np.abs(more[where['face'] & ~blob(0, 72, 36, 31)]).max(), 4)             # 陰影裡的皮膚不會被當成嘴唇

    def test_makeup_mask_follows_the_face_and_shows_only_in_the_preview(self):
        page, points, box, _ = self.drawn_face()
        moved, points2, box2, _ = self.drawn_face(move=(40, 24))
        look = dict(smooth=60, blush=80, lips=80, lip_tone='red')
        a, b = (self.makeup(*args, **look).astype(int) for args in ((page, points, box), (moved, points2, box2)))
        self.assertLess(np.abs(a[60:400, 180:460] - b[84:424, 220:500]).mean(), 0.3)             # 臉移到哪，妝就到哪
        self.assertTrue(np.array_equal(self.makeup(page, points, box, peek='yes'), page))        # 出片：看遮罩沒有作用
        with mock.patch.object(registry, 'PEEK', True):
            size = [np.any(self.makeup(page, points, box, peek='yes', area=area) != page, axis=2).sum() for area in (60, 100)]
        self.assertGreater(size[0], 2000)
        self.assertGreater(size[1], size[0] * 1.3)                                               # 遮罩大小拉得動

    def test_camera_mask_can_grow_shrink_and_soften(self):
        trimmed = registry.ENTRIES['camera_light']['fn'].__globals__['trimmed']
        mask = np.zeros((1080, 1920), np.float32)
        mask[300:800, 600:1200] = 1
        self.assertTrue(np.array_equal(trimmed(mask, 0, 0), mask))
        self.assertGreater(trimmed(mask, 50, 0).sum(), mask.sum() * 1.05)
        self.assertLess(trimmed(mask, -50, 0).sum(), mask.sum() * 0.95)
        edge = trimmed(mask, 0, 100)[500, 560:640]
        self.assertTrue(np.all(np.diff(edge) >= 0) and ((edge > 0.05) & (edge < 0.95)).sum() > 30)

    def test_face_marks_ride_on_the_skin_not_on_the_detector(self):
        """偵測每格亂跳 3 個點：照臉上的紋理走的位置，抖動要小很多，而且不會慢半拍。"""
        import cv2
        page, points, box, _ = self.drawn_face()
        noise = np.random.default_rng(5).normal(0, 14, page.shape[:2] + (1,))
        page = np.clip(page + cv2.GaussianBlur(noise, (0, 0), 1.2)[..., None] * 2, 0, 255).astype(np.uint8)
        jitter, before, after = np.random.default_rng(6), fx.Track(), fx.Track()
        wrong = {'before': [], 'after': []}
        for n in range(40):
            move = np.float32((n * 2.5, 12 * np.sin(n / 5)))
            frame = cv2.warpAffine(page, np.float32([[1, 0, move[0] - 50], [0, 1, move[1]]]), (640, 480), borderMode=cv2.BORDER_REPLICATE)
            true = points + move - (50, 0)
            seen = true + jitter.normal(0, 3, true.shape)
            place = np.float32(box) + np.tile(move - (50, 0), 2)
            for name, track, args in (('before', before, ()), ('after', after, (frame,))):
                wrong[name].append(track.update([tuple(place)], [seen], *args)[0]['points'] - true)
        shake = {k: float(np.abs(np.diff(v[5:], axis=0)).mean()) for k, v in wrong.items()}
        late = {k: float(np.abs(np.mean(v[5:], axis=0)[:, 0]).mean()) for k, v in wrong.items()}
        self.assertLess(shake['after'], shake['before'] * 0.6)
        self.assertLess(late['after'], 1.0)
        self.assertLess(late['after'], late['before'] * 0.6)
        self.assertEqual(len(after.update([], [], frame)), 1)                                    # 偵測閃掉一格：還在

    def test_page_knows_which_parts_the_preview_lacks(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('沒有 node')
        page = (HERE / 'ui.html').read_text(encoding='utf-8')
        code = re.search(r'^function bareUnit\(.*?^}', page, re.S | re.M).group(0) + '''
            const a = {base: 0, len: 90, footage: 'a.mp4'}, b = {base: 90, len: 60, footage: 'b.mp4'}, hold = {base: 150, len: 30, freeze: {}}, shot = {base: 0, len: 90};
            const none = {clean: false, footage: []}, one = {clean: true, footage: ['a.mp4']}, both = {clean: true, footage: ['a.mp4', 'b.mp4']};
            console.log(JSON.stringify([bareUnit(a, none, ['a.mp4'], 30), bareUnit(a, one, ['a.mp4', 'b.mp4'], 90), bareUnit(b, one, ['a.mp4', 'b.mp4'], 90),
              bareUnit(b, both, ['a.mp4', 'b.mp4'], 150), bareUnit(b, both, ['b.mp4'], 150), bareUnit(hold, both, ['a.mp4', 'b.mp4'], 150), bareUnit(hold, both, ['a.mp4', 'b.mp4'], 180),
              bareUnit(shot, none, [], 0), bareUnit(shot, none, [], 90)]))'''
        got = json.loads(segments.subprocess.run([node, '-'], input=code, encoding='utf-8', capture_output=True, check=True).stdout)
        self.assertEqual(got, [True, False, True, False, True, True, False, False, False])

    def test_page_reads_scripts_and_hands_out_files(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('沒有 node')
        page = (HERE / 'ui.html').read_text(encoding='utf-8')
        cut = lambda name: re.search(r'^function ' + name + r'\(.*?^}', page, re.S | re.M).group(0)
        text = '1. 開門　2.5秒\n\n鏡頭2：坐下 (3s)\n2026 年的早上\n打字，99秒\n3.5 倍速'
        rows = [{'id': 'k1', 'clip': 'a.mp4'}, {'id': 'k2', 'clip': '分鏡_k2_0123456789.mp4', 'image': 'x.png'}, {'id': 'k3', 'clip': '分鏡_k3_0123456789.mp4'}]
        code = re.search(r'^const isStill.*$', page, re.M).group(0) + cut('parseShots') + cut('fillPlan') + f'const b = {json.dumps(rows)};' + \
            f'console.log(JSON.stringify([parseShots({json.dumps(text)}), fillPlan(b, ["10.mp4", "9.mp4", "11.mp4"], true), fillPlan(b, ["2.png"], false)]))'
        got = json.loads(segments.subprocess.run([node, '-'], input=code, encoding='utf-8', capture_output=True, check=True).stdout)
        self.assertEqual([(r['note'], r['seconds']) for r in got[0]], [('開門', 2.5), ('坐下', 3), ('2026 年的早上', 2), ('打字', 15), ('3.5 倍速', 2)])
        self.assertEqual(got[1], {'give': [['k2', '9.mp4'], ['k3', '10.mp4']], 'rest': ['11.mp4']})
        self.assertEqual(got[2], {'give': [['k3', '2.png']], 'rest': []})


class OtherComputers(unittest.TestCase):
    def test_memory_is_read_on_linux_too(self):
        shed = captions.sibling(HERE.parent / 'pipeline', 'loadshed')
        text = 'MemTotal: 16000000 kB\nMemFree: 100 kB\nMemAvailable: 8000000 kB\n'
        with mock.patch.object(shed.sys, 'platform', 'linux'), mock.patch('builtins.open', mock.mock_open(read_data=text)):
            self.assertEqual(shed.free_pct(), 50)

    def test_a_missing_speech_model_is_explained(self):
        asr = captions.sibling(HERE.parent / 'core', 'asr')
        with tempfile.TemporaryDirectory() as empty, mock.patch.dict(os.environ, {'HF_HUB_CACHE': empty}):
            self.assertFalse(asr.here('sub_auto'))
            with self.assertRaisesRegex(RuntimeError, "download_model"):
                asr.load('sub_auto')


class Clean(unittest.TestCase):
    def test_nothing_private_is_shipped(self):
        bad = re.compile(r'/Users/[a-z]|[\w.]+@gmail\.com|~/Developer|hackathons/|gdrive|主人|medialib|slices/|(?i:autocut)|e2e_sample|CLAUDE\.md|ig_study|clone_narrate|HANDOFF|redgate|紅隊|待填|暫名|AIza[\w-]{20}|sk-[A-Za-z0-9]{20}')
        for path in ROOT.rglob('*'):
            if path.suffix in ('.py', '.json', '.html', '.md', '.command', '.toml', '.yml', '.txt') and path != Path(__file__).resolve() \
                    and not {'out', '.git', '__pycache__', '.runtime', 'try', 'films'} & set(path.relative_to(ROOT).parts):
                found = bad.search(path.read_text(encoding='utf-8'))
                self.assertIsNone(found, f'{path.relative_to(ROOT)}: {found and found[0]}')


if __name__ == '__main__':
    os.environ.setdefault('BEATCUT_HOME', tempfile.gettempdir())
    unittest.main()
