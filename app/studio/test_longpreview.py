"""長片的不變量：預覽片用小一號的、出片只從原檔切用到的那幾段，而且和整支先轉一遍的做法出一樣的畫面。python3 -B test_longpreview.py"""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import assemble
import core
import segments

BITS = 9


def film(path, frames, rate, size=(320, 180), hold=()):
    """每一格都畫上自己的號碼（九條黑白直條）。hold＝(第幾格起, 幾格)：這段時間沒有新畫面，像螢幕錄影停住。"""
    w, h = size
    pipe = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{w}x{h}', '-r', str(rate), '-i', '-',
                             '-f', 'lavfi', '-i', 'sine=440:r=48000', '-shortest', '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '90', '-pix_fmt', 'yuv420p',
                             '-c:a', 'aac', *(['-vf', f'select=not(between(n\\,{hold[0] + 1}\\,{hold[0] + hold[1]}))', '-fps_mode', 'vfr'] if hold else []), str(path)],
                            stdin=subprocess.PIPE)
    for n in range(frames):
        row = np.repeat([200 if n >> b & 1 else 30 for b in range(BITS)], w // BITS + 1)[:w].astype(np.uint8)
        pipe.stdin.write(np.tile(row, (h, 1)).tobytes())
    pipe.stdin.close()
    assert pipe.wait() == 0


def numbers(path, size):
    """一格一格讀回號碼。"""
    w, h = size
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vf', f'scale={w}:{h}', '-f', 'rawvideo', '-pix_fmt', 'gray', '-'], capture_output=True, check=True).stdout
    rows = np.frombuffer(raw, np.uint8).reshape(-1, h, w)[:, h // 2]
    step = 320 // BITS + 1
    spots = [int((b * step + min((b + 1) * step, 320)) / 2 * w / 320) for b in range(BITS)]
    return [sum(int(r[x] > 115) << b for b, x in enumerate(spots)) for r in rows]


class Long(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(segments.use_canvas, segments.WIDE)
        self.root = Path(folder.name)
        shots = [{'id': 's01', 'frame0': 0, 'frames': 30, 'chapter': 0, 'note': ''}]
        for name, content in (('spec', {'chapters': ['章']}), ('job', {}), ('timeline', shots), ('cards', {'s01': {'title': 'a'}})):
            core.write_json(self.root / f'{name}.json', content)

        def gray(drawer, unit, out):                                           # 不畫圖卡：直接放一段灰色底
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c=0x303030:s={segments.W}x{segments.H}:r=30:d={unit["len"] / 30}',
                            *segments.ENCODE, str(out)], check=True)
        for name, fake in (('Drawer', lambda *args: None), ('draw_clean', gray)):
            patch = mock.patch.object(segments, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def build(self, path, length, clips=None, cache='cache', long=100, canvas=(320, 180), fx=(), preview=True, **more):
        plan = {**{k: str(self.root / f'{k}.json') for k in ('spec', 'job', 'timeline', 'cards')}, 'canvas': canvas,
                'footage': [{'name': path.name, 'path': str(path), 'len': length}], 'cache': str(self.root / cache), 'audio': str(self.root / 'none.mp4'),
                'preview': str(self.root / f'{cache}.preview.mp4') if preview else None, 'final': None, 'adjust': {}, 'look': {}, 'freeze': [], 'substyle': None, **more}
        out = self.root / f'{cache}.final.mp4'
        if clips:
            plan['final'] = {'out': str(out), 'clips': clips, 'events': [], 'overlays': [], 'fx': list(fx)}
        with mock.patch.object(segments, 'LONG', long), mock.patch.object(core, 'has_audio', lambda p: Path(p).is_file()):
            segments.build(plan)
        return out

    def kept(self, cache='cache'):
        return sorted(p.name.split('-')[0] for p in (self.root / cache).iterdir())

    def test_a_piece_from_the_middle_is_the_same_frame_for_every_kind_of_film(self):
        for rate, hold in ((30, ()), (24, ()), (25, ()), ('30000/1001', ()), (60, ()), (30, (100, 50))):
            with self.subTest(rate=rate, hold=hold):
                path = self.root / f'f{str(rate).replace("/", "_")}{len(hold)}.mp4'
                film(path, 330, rate, hold=hold)
                length = int(core.duration(path) * 30) - 1
                unit = {'u': 'v:a', 'footage': 'a.mp4', 'path': str(path), 'len': length}
                segments.use_canvas((320, 180))
                full = self.root / 'full.mp4'
                segments.draw_light(unit, (320, 180), full)
                want = numbers(full, (320, 180))
                for a, b in ((0, 9), (7, 20), (61, 75), (118, 131), (length - 12, length)):
                    part = self.root / 'part.mp4'
                    segments.draw_piece(unit, a, b, part)
                    self.assertEqual(numbers(part, (320, 180)), want[a:b], (a, b))

    def test_the_export_is_the_same_as_turning_the_whole_film_first(self):
        path = self.root / 'a.mp4'
        film(path, 400, 30)
        name, still = 'v:a.mp4', 'z:v:a.mp4@77x12'
        clips = [['s01', 0, 30, 1.0], [name, 200, 230, 1.0], [name, 40, 100, 2.0], [still, 0, 12, 1.0], [name, 390, 400, 1.0]]
        for look, values in (({}, {}), ({name: {'reverse': True, 'marks': [40, 100, 200, 230, 390]}}, {}), ({name: {'flip': True}}, {name: {'brightness': 20}})):
            with self.subTest(look=look):
                more = {'freeze': [still], 'look': look, 'adjust': values, 'fx': [{'name': 'push_in', 'f0': 35, 'f1': 50, 'strength': 1.0}]}
                old = self.build(path, 400, clips, 'old', long=10 ** 6, **more)
                new = self.build(path, 400, clips, 'new', **more)
                frames = [np.frombuffer(subprocess.run(['ffmpeg', '-v', 'error', '-i', str(p), '-f', 'rawvideo', '-pix_fmt', 'gray', '-'], capture_output=True,
                                                       check=True).stdout, np.uint8).reshape(-1, 180, 320).astype(int) for p in (old, new)]
                self.assertEqual(len(frames[0]), 30 + 30 + 30 + 12 + 10)
                self.assertEqual(len(frames[1]), len(frames[0]))
                self.assertLess(np.abs(frames[0] - frames[1]).mean(axis=(1, 2)).max(), 4)      # 差一格的話，至少一整條會黑白對調（≥19）
                self.assertIn('clean', self.kept('old'))
                again = [np.array(numbers(self.root / f'{c}.preview.mp4', (320, 180))) for c in ('old', 'new')]
                self.assertTrue(np.array_equal(*again))

    def test_the_preview_is_small_and_nothing_big_is_kept(self):
        path = self.root / 'a.mp4'
        film(path, 300, 30)
        self.build(path, 300, canvas=(1920, 1080))
        shown = self.root / 'cache.preview.mp4'
        self.assertEqual((core.shown_size(shown), assemble.frame_count(shown)), ((1280, 720), 330))
        self.assertEqual(self.kept(), ['clean', 'light', 'light'])            # clean 是那張一秒的卡片，不是整支片
        self.assertEqual(numbers(shown, (320, 180))[30:], list(range(300)))
        final = self.build(path, 300, [['v:a.mp4', 50, 80, 1.0], ['v:a.mp4', 120, 135, 1.0]], canvas=(1920, 1080))
        self.assertEqual((core.shown_size(final), numbers(final, (320, 180))), ((1920, 1080), [*range(50, 80), *range(120, 135)]))
        self.assertEqual(self.kept(), ['clean', 'light', 'light', 'piece', 'piece'])
        self.assertEqual(sorted(assemble.frame_count(p) for p in (self.root / 'cache').glob('piece-*')), [15, 30])

    def test_only_the_changed_piece_is_made_again_and_unused_ones_go(self):
        path, made = self.root / 'a.mp4', []
        film(path, 300, 30)
        real = (segments.draw_piece, segments.draw_light)
        with mock.patch.object(segments, 'draw_piece', lambda u, a, b, out: made.append((a, b)) or real[0](u, a, b, out)), \
                mock.patch.object(segments, 'draw_light', lambda u, *rest: made.append(u['u']) or real[1](u, *rest)):
            self.build(path, 300, [['v:a.mp4', 50, 80, 1.0], ['v:a.mp4', 120, 135, 1.0]])
            self.assertEqual(sorted(made, key=str), [(120, 135), (50, 80), 's01', 'v:a.mp4'])
            made.clear()
            self.build(path, 300, [['v:a.mp4', 50, 80, 1.0], ['v:a.mp4', 120, 140, 1.0]])
            self.assertEqual(made, [(120, 140)])
            made.clear()
            self.build(path, 300)                                              # 只更新預覽：上次出片切好的留著
            self.assertEqual((made, self.kept().count('piece')), ([], 2))

    def test_an_export_does_not_join_the_same_preview_again(self):
        path, joined, real = self.root / 'a.mp4', [], segments.concat
        film(path, 300, 30)
        with mock.patch.object(segments, 'concat', lambda parts, sound, out, *rest: joined.append(out.name) or real(parts, sound, out, *rest)):
            for name in ('one', 'two', 'three'):
                shown = self.root / 'cache.preview.mp4'
                if name == 'three':                                            # 預覽片內容變了就要重接
                    film(path, 280, 30)
                self.build(path, 280 if name == 'three' else 300, [['v:a.mp4', 50, 80, 1.0]])
                if shown.is_file():
                    shown.replace(self.root / 'preview.mp4')
        self.assertEqual(joined, ['cache.preview.mp4', 'cache.final.mp4', 'cache.final.mp4', 'cache.preview.mp4', 'cache.final.mp4'])

    def test_a_short_film_is_done_the_old_way(self):
        path = self.root / 'a.mp4'
        film(path, 90, 30)
        self.build(path, 90, [['v:a.mp4', 10, 40, 1.0]])
        self.assertEqual(self.kept(), ['clean', 'clean', 'cut'])
        still = {'u': 'x', 'footage': '分鏡.mp4', 'len': 10 ** 6}
        with mock.patch.object(segments.board, 'is_still', lambda name: name == '分鏡.mp4'):
            self.assertFalse(segments.is_long([still]))                        # 分鏡板的頂替小片不算
        self.assertTrue(segments.is_long([dict(still, len=segments.LONG)] + [dict(still, len=1)]))

    def test_one_effect_preview_only_cuts_what_it_shows(self):
        path = self.root / 'a.mp4'
        film(path, 300, 30)
        out, made, real = self.root / 'w.mp4', [], segments.draw_piece
        window = {'f0': 100, 'f1': 130, 'out': str(out), 'clips': [['v:a.mp4', 0, 300, 1.0]], 'overlays': [], 'fx': [{'name': 'push_in', 'f0': 100, 'f1': 130, 'strength': 1.0}]}
        with mock.patch.object(segments, 'draw_piece', lambda u, a, b, o: made.append((a, b)) or real(u, a, b, o)):
            self.build(path, 300, window=window)
        self.assertEqual((made, assemble.frame_count(out)), ([(100, 130)], 30))


if __name__ == '__main__':
    unittest.main()
