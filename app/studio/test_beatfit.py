"""直播切片（小窗、定格重擊、卡點）的不變量。python3 -B test_beatfit.py"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import beatfit
import mcp_server
import reframe
import registry
import server
import sound


class Beat(unittest.TestCase):
    def test_every_still_lands_on_the_beat_and_speech_is_untouched(self):
        rng = np.random.default_rng(3)
        for beat in (12.7, 14.4, 20.0):
            rows = []
            for _ in range(8):
                rows += [[int(rng.integers(40, 400)), False, 0] for _ in range(int(rng.integers(1, 4)))] + [[45, True, 60]]
            got, first = beatfit.fit(rows, beat, 30)
            at, starts = 0, []
            for (length, still, most), new in zip(rows, got):
                if still:
                    starts.append(at)
                    self.assertTrue(30 <= new <= most)
                else:
                    self.assertEqual(new, length)
                at += new
            self.assertEqual(starts[0], first)
            for s in starts:
                n = (s - first) / beat
                self.assertLessEqual(abs(round(n) * beat - (s - first)), 0.51)

    def test_no_still_or_no_room_changes_nothing(self):
        self.assertEqual(beatfit.fit([[90, False, 0]], 14.4, 30), ([90], None))
        self.assertEqual(beatfit.fit([[30, True, 30], [100, False, 0], [30, True, 30]], 40, 30)[0], [30, 100, 30])

    def test_tempo_finds_a_drum(self):
        for bpm, first in ((125, 0.4), (90, 0.1)):
            x = np.random.default_rng(1).normal(0, 0.002, beatfit.RATE * 20).astype(np.float32)
            hit = np.exp(-np.arange(1500) / 200) * np.sin(np.arange(1500) * 0.05)
            for t in np.arange(first, 19.8, 60 / bpm):
                x[int(t * beatfit.RATE):][:1500] += hit[:len(x) - int(t * beatfit.RATE)][:1500]
            got, start, sure = beatfit.tempo(x)
            self.assertAlmostEqual(got, bpm, delta=0.1)
            self.assertLess(abs((start - first + 30 / bpm) % (60 / bpm) - 30 / bpm), 0.04)
            self.assertGreater(sure, 3)
        self.assertIsNone(beatfit.tempo(np.zeros(beatfit.RATE * 10)))


class WindowGate(unittest.TestCase):
    def test_ghost_body_below_the_window_is_ignored_but_real_cover_is_caught(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'cover'))
        import cover_gate as gate
        full = [('1' if 0.4 < r / gate.ROWS < 0.85 else '0') * gate.COLS for r in range(gate.ROWS)]     # 模型把身體補到框外（框只到 0.69）
        fresh = lambda: {'size': [1080, 1920], 'protect': [{'t': 1.0, 'faces': [], 'person': list(full)}, {'t': 3.0, 'faces': [], 'person': list(full)}]}
        plan = {'fill': 'window', 'segments': [[0, 150, 'video']], 'fx': [{'name': 'face_punch', 'f0': 80, 'f1': 100}, {'name': 'text_white', 'f0': 0, 'f1': 150}]}

        def broken(plan, y):
            got = gate.only_inside_window(fresh(), plan)['protect']
            item = {'id': 'text0', 'kind': 'text', 't0': 0, 't1': 5, 'box': [0.03, y, 0.97, y + 0.08]}
            return [row['t'] for row in got if gate.check(*gate.load_scene({'protect': [row], 'items': [dict(item)]}))]
        self.assertEqual(broken(plan, 0.78), [3.0])                            # 框外：平常不算；小窗正在放大時照算
        self.assertEqual(broken(dict(plan, fx=[dict(plan['fx'][0], f1=90)]), 0.78), [])   # 放大剛好在這一格結束：已經回到原位
        self.assertEqual(broken(plan, 0.50), [1.0, 3.0])                       # 壓在框裡的人：一定抓到
        self.assertEqual(broken(dict(plan, fill='crop'), 0.78), [1.0, 3.0])     # 不是小窗：不變
        self.assertEqual(broken(dict(plan, segments=[[0, 150, 'card']]), 0.78), [1.0, 3.0])

    def test_a_title_above_the_window_is_not_pushed_by_the_face_margin(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'cover'))
        import cover_gate as gate
        x, y, w, h = reframe.Window.place(reframe.Layout(1080, 1920))
        top = y / 1920
        plan = {'fill': 'window', 'segments': [[0, 150, 'video']], 'fx': [{'name': 'face_punch', 'f0': 80, 'f1': 100}]}

        def broken(face, box, kind='text', plan=plan):
            rows = [{'t': t, 'faces': [face], 'person': None} for t in (1.0, 3.0)]
            rows = gate.only_inside_window({'size': [1080, 1920], 'protect': rows}, plan)['protect']
            return [r['t'] for r in rows if gate.check(*gate.load_scene({'protect': [r], 'items': [{'id': 'a', 'kind': kind, 't0': 0, 't1': 5, 'box': box}]}))]
        face, title = [0.4, top + 0.005, 0.6, top + 0.125], [0.2, top - 0.08, 0.8, top - 0.006]          # 臉貼著框的上緣，標題在框外
        self.assertEqual(broken(face, title), [3.0])                           # 平常不算；小窗正在放大時照算
        self.assertEqual(broken(face, title, plan=dict(plan, fill='crop')), [1.0, 3.0])                    # 不是小窗：不變
        self.assertEqual(broken(face, [0.2, top - 0.05, 0.8, top + 0.03]), [1.0, 3.0])                     # 真的伸進框裡蓋到臉：一定抓到
        self.assertEqual(broken(face, [0.61, top + 0.05, 0.9, top + 0.1]), [1.0, 3.0])                     # 框裡面的外擴照舊
        self.assertEqual(broken(face, [0.2, top - 0.05, 0.8, top + 0.03], 'caption'), [1.0, 3.0])


class LiveCut(unittest.TestCase):
    def composer(self, ratio, size=(1280, 720), who=700, **plan):
        plan = {'ratio': ratio, 'height': 720, 'fill': 'window', 'segments': [[0, 60, 'video']], 'events': [[0, 60, '字幕在框下面', []]], **plan}
        routes = [{'who': 'face', 'range': [0, 1, 0, 1], 'samples': [(f, (who, 300, 200)) for f in range(0, 60, 5)]}]
        return reframe.Composer(plan, size, 60, plan['segments'], routes)

    def test_the_person_stays_whole_inside_the_window(self):
        for ratio in ('9:16', '4:5', '1:1'):
            for who in (150, 700, 1130):                                       # 靠左、中間、靠右
                composer = self.composer(ratio, who=who)
                frame = np.zeros((720, 1280, 3), np.uint8)
                frame[60:600, who - 110:who + 110] = (0, 255, 0)               # 假的人
                got = composer.under(10, frame)
                x, y, w, h = composer.window.box
                green = (got[..., 1] > 200) & (got[..., 0] < 60)
                rows, cols = np.nonzero(green)
                self.assertTrue(x <= cols.min() and cols.max() < x + w and y <= rows.min() and rows.max() < y + h, (ratio, who))
                self.assertAlmostEqual((cols.max() - cols.min()) / (220 * h / 720), 1, delta=0.03)          # 整個人都在，沒有被裁
                self.assertTrue(x >= 0 and x + w <= composer.width and composer.window.box[1] > composer.height * 0.15)      # 上面留給標題

    def test_captions_sit_below_the_window(self):
        for ratio in ('9:16', '4:5', '1:1'):
            composer = self.composer(ratio)
            bottom = composer.window.box[1] + composer.window.box[3]
            self.assertGreater(composer.caption(0).box[1], bottom, ratio)

    def test_other_shapes_are_left_alone(self):
        self.assertIsNone(self.composer('16:9').window)                        # 比例一樣：不用框
        self.assertEqual(sound.clean_output({'ratio': '9:16', 'fill': 'window'})['fill'], 'window')

    def test_hit_settles_and_holds_still(self):
        entry = registry.ENTRIES['live_hit']
        frame = np.random.default_rng(2).integers(0, 255, (18, 10, 3), np.uint8).repeat(20, 0).repeat(20, 1)
        shots = [entry['fn'](frame, registry.Ctx({'name': 'live_hit'}, i, 40)) for i in (0, 5, 9, 20, 39)]
        self.assertTrue(all(s.shape == frame.shape and s.dtype == np.uint8 for s in shots))
        self.assertGreater(np.abs(shots[0].astype(int) - shots[2]).mean(), 5)
        self.assertTrue((shots[2] == shots[3]).all() and (shots[3] == shots[4]).all())                      # 停住就不再動

    def test_listening_reports_how_far_it_got(self):
        render = object.__new__(server.Render)
        render.project, render.status = None, {'stage': '聽寫字幕 a.mp4'}
        render.project, render.heard = mock.Mock(), {}
        render.project.hearing.side_effect = [None, {'upto': 60, 'total': 600, 'again': False}, {'upto': 120, 'total': 600, 'again': False}]
        done = mock.Mock()
        done.wait.side_effect = [False, False, False, True]
        with mock.patch.object(server.time, 'time', side_effect=[0, 0, 60, 60, 60]):       # 60 秒聽了 60 秒，還有 480 秒
            render.project.set_captions.return_value = (7, True)
            render.follow('a.mp4', done)
        self.assertEqual(render.status['stage'], '聽寫字幕 a.mp4（20%，大約還要 8 分鐘）')
        self.assertEqual((render.heard['a.mp4']['append'], render.heard['a.mp4']['message']), (True, '先聽好 2:00，7 句'))       # 聽好的先放上去

    def test_two_lines_break_at_the_space(self):
        size = 60
        limit = reframe.text_width('創業越來越容易 你', 'noto', size)
        self.assertEqual(reframe.wrap('創業越來越容易 你們知道嗎', 'noto', size, limit), ['創業越來越容易', '你們知道嗎'])
        rows = reframe.wrap('整個台灣一年要 100 億台幣', 'noto', size, reframe.text_width('整個台灣一年要 100', 'noto', size))
        self.assertEqual(''.join(rows).replace(' ', ''), '整個台灣一年要100億台幣')

    def test_last_frame_can_be_a_few_ms_early(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = Path(folder) / 'a.mp4'                 # 30 格卻比 1 秒短一點，像很多段接起來的影片
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=64x48:rate=30:duration=1', '-vf', 'setpts=PTS*0.99',
                            '-fps_mode', 'passthrough', '-video_track_timescale', '90000', str(clip)], check=True)
            self.assertEqual(reframe.grab(clip, 29, (64, 48)).shape, (48, 64, 3))
            with self.assertRaises(RuntimeError):
                reframe.grab(clip, 90, (64, 48))

    def test_freeze_beat_moves_only_the_stills(self):
        units = [{'u': 'a', 'len': 900, 'card': False}, *({'u': f'z{k}', 'len': 60, 'card': False, 'freeze': {'of': 'a', 'frame': 9}} for k in (1, 2, 3))]
        clips = [['a', 0, 130, 1], ['z1', 0, 45, 1], ['a', 130, 341, 1], ['z2', 0, 45, 1], ['a', 341, 500, 1], ['z3', 0, 45, 1], ['a', 500, 600, 1]]
        state = {'clips': clips, 'freeze': ['z1', 'z2', 'z3'], 'audio': [{'asset': 'm.mp3', 'at': 0.0, 'dur': 5}], 'fx': [], 'overlays': []}
        data = {'fps': 30, 'units': units, 'quiet': {}}
        with mock.patch.object(mcp_server, 'request', return_value={'tempo': {'bpm': 125.0, 'first': 0.488, 'sure': 9}}), \
                mock.patch.object(mcp_server, 'clips_of', side_effect=lambda d, s: [list(c) for c in s['clips']]):
            mcp_server.freeze_beat(data, state, {'asset': 'm.mp3'})
        at, start = 0, state['audio'][0]['at'] + 0.488
        for (u, a, b, _), old in zip(state['clips'], clips):
            if u == 'a':
                self.assertEqual([a, b], old[1:3])
            else:
                beats = (at / 30 - start) / (60 / 125)
                self.assertLess(abs(beats - round(beats)) * 60 / 125, 0.02)     # 差不到一格
            at += b - a
        self.assertTrue(0 <= state['audio'][0]['at'] < 0.48)


if __name__ == '__main__':
    unittest.main()
