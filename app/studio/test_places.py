"""預覽裡的字、小圖放在哪裡，要和出片的遮擋閘門放的一樣。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import live  # noqa: E402
import places  # noqa: E402
import reframe  # noqa: E402

TOTAL = 90


def person(top=0.12, left=0.3, right=0.7):
    """站在中間的人：一張臉加整個身體。"""
    rows = [''.join('1' if left <= (c + .5) / 36 <= right and (r + .5) / 64 >= top else '0' for c in range(36)) for r in range(64)]
    return {'faces': [[left + .08, top, right - .08, top + .2]], 'person': rows}


def text(words, y, f0=0, f1=TOTAL, x=0.5, size=80, name='text_white_edge'):
    return {'name': name, 'f0': f0, 'f1': f1, 'strength': 1.0, 'text': words, 'size': size, 'x': x, 'y': y}


class SamePlaces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.film, cls.sticker = Path(cls.folder.name) / 'film.mp4', Path(cls.folder.name) / 'sticker.png'
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', f'testsrc2=size=270x480:rate=30,trim=end_frame={TOTAL}', '-pix_fmt', 'yuv420p', str(cls.film)], check=True)
        Image.new('RGB', (200, 100), (200, 30, 30)).save(cls.sticker)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def plan(self, ratio='9:16', plain=False, **more):
        said = [[0, 30, '第一句字幕', []], [30, 60, '第二句字幕比較長一點', []], [60, TOTAL, '最後一句', []]]
        return {'ratio': ratio, 'height': 270, 'fill': 'auto', 'segments': [[0, TOTAL, 'video']], 'title_y': None, 'events': [] if plain else said, 'overlays': [],
                'substyle': None, 'fx': [], 'before': [], 'runs': [[0, TOTAL, 1.0, TOTAL]], 'total': TOTAL, 'canvas': [270, 480],
                'units': [{'base': 0, 'len': TOTAL, 'key': 'film', 'made': True, 'path': str(self.film), 'adjust': {}, 'look': {}}],
                'gate': {'plain': plain, 'height': 1080, 'events': said if plain else [], 'order': {'fx': [], 'overlays': []}}, **more}

    def small(self, at=0.0, dur=3.0, **more):
        return dict({'asset': 's', 'path': str(self.sticker), 'kind': 'image', 'at': at, 'dur': dur, 'mode': 'corner', 'x': 0.4, 'y': 0.3, 'scale': 0.3}, **more)

    def engine(self, plan, look=None):
        sent = []
        engine = live.Engine(lambda message, data=b'': sent.append(message))
        engine.eye = mock.Mock(side_effect=lambda frame: look or person())
        engine.take({'plan': plan, 'version': 1})
        self.addCleanup(lambda: [thing.close() for thing in (engine.view.composer, *engine.films.values())])
        return engine, sent

    def exported(self, plan, look=None):
        """出片會怎麼放：真的跑一次閘門的指令。"""
        gate = plan['gate']
        whole = dict(plan, height=gate['height'])
        if gate['plain']:
            whole = {'substyle': None, 'final': {'events': gate['events'], 'overlays': plan['overlays'], 'fx': plan['fx']}}
        rows = [{'t': round(k / 5, 3), **(look or person())} for k in range((TOTAL + 5) // 6)]
        with tempfile.TemporaryDirectory() as folder:
            a, b = Path(folder) / 'plan.json', Path(folder) / 'protect.json'
            a.write_text(json.dumps(whole), encoding='utf-8')
            b.write_text(json.dumps({'size': [202, 360], 'protect': rows}), encoding='utf-8')
            with mock.patch('builtins.print'):
                code = places.cover_gate.main(['plain' if gate['plain'] else 'studio', str(a), '--protect', str(b), '--fix', '--apply'])
            done = json.loads(a.read_text(encoding='utf-8'))
        return code, done['final'] if gate['plain'] else done

    @staticmethod
    def spots(plan):
        return [[e.get(k) for k in ('x', 'y', 'size')] for e in plan['fx']], [[o.get(k) for k in ('x', 'y', 'scale')] for o in plan['overlays']], plan.get('caption_y') or {}

    def test_the_preview_puts_words_and_small_pictures_where_the_export_does(self):
        two = [text('第一行標題', .09), text('第二行標題', .17, size=100, name='text_gold_edge')]
        cases = [self.plan(fx=two), self.plan('1:1', fx=two), self.plan('16:9', True, fx=two), self.plan('1200:628', fx=two),
                 self.plan(fx=[text('前半', .3, 0, 40), text('後半', .4, 45, TOTAL)], overlays=[self.small(1.6, 1.0)]),
                 self.plan('16:9', True, fx=[text('旁邊', .3, 10, 40)], overlays=[self.small(0.5, 1.0)])]
        changed = 0
        for k, plan in enumerate(cases):
            code, want = self.exported(plan)
            engine, _ = self.engine(plan)
            self.assertEqual(code, 0, k)
            self.assertEqual(engine.settle(0, TOTAL)[0], True)
            self.assertEqual(self.spots(engine.view.plan), self.spots(want), k)
            changed += self.spots(want) != self.spots(plan)
        self.assertGreaterEqual(changed, 5)                           # 真的有被挪過，不是兩邊都沒動

    def test_when_the_export_would_stop_the_words_stay_where_they_were_put(self):
        everywhere = {'faces': [[0.0, 0.0, 1.0, 1.0]], 'person': ['1' * 36] * 64}
        plan = self.plan(fx=[text('放不下', .3)])
        self.assertEqual(self.exported(plan, everywhere)[0], 6)
        engine, _ = self.engine(plan, everywhere)
        engine.settle(0, TOTAL)
        self.assertEqual(self.spots(engine.view.plan), self.spots(plan))

    def test_only_what_you_look_at_is_worked_out_and_only_once(self):
        plan = self.plan(fx=[text('前半', .3, 0, 25), text('後半', .3, 65, 85)])
        engine, _ = self.engine(plan)
        before = engine.view.keys
        self.assertEqual(engine.settle(0, 10), (True, True))
        seen = engine.eye.call_count
        self.assertLess(seen, 9)                                      # 後半還沒看到，不用先量
        self.assertEqual({n for n, (a, b) in enumerate(zip(before, engine.view.keys)) if a != b} - set(range(30)), set())
        self.assertEqual(engine.view.plan['fx'][1]['y'], .3)
        moved = engine.view.plan['fx'][0]['y']
        engine.take({'plan': dict(plan, fx=[text('前半', .3, 0, 25), text('改了字', .3, 65, 85)]), 'version': 2})
        self.assertEqual((engine.eye.call_count, engine.view.plan['fx'][0]['y']), (seen, moved))      # 看過的直接用，一開始就在對的位置

    def test_a_long_title_is_placed_roughly_first_then_looked_at_closely(self):
        plan = self.plan(fx=[text('整支都在的標題', .3)])
        with mock.patch.object(live.Engine, 'SOON', 6), mock.patch.object(places, 'FEW', 5):
            engine, sent = self.engine(plan)
            self.assertEqual(engine.settle(0, 5), (True, True))
            self.assertEqual((engine.eye.call_count, len(engine.loose())), (5, 1))
            engine.tell()
            self.assertTrue(sent[-1]['rough'])
            engine.box.put({'at': 3})
            self.assertFalse(engine.settle(rest=True)[0])             # 有新消息就先放下，看過的留著
            self.assertEqual(engine.eye.call_count, 6)
            engine.box.get()
            self.assertTrue(engine.settle(rest=True)[0])
        engine.tell()
        self.assertEqual((engine.eye.call_count, engine.loose(), sent[-1]['rough']), (15, [], False))
        self.assertEqual(self.spots(engine.view.plan), self.spots(self.exported(plan)[1]))

    def test_the_page_is_told_what_was_moved(self):
        plan = self.plan(fx=[text('標題', .3)], overlays=[self.small()])
        plan['gate']['order'] = {'fx': [4], 'overlays': [2]}
        engine, sent = self.engine(plan)
        engine.settle(0, TOTAL)
        engine.tell()
        got, now = sent[-1]['places'], engine.view.plan
        self.assertEqual(got['fx'][4], {'was': {'x': .5, 'y': .3, 'size': 80}, **{k: now['fx'][0][k] for k in ('x', 'y', 'size')}})
        self.assertEqual(got['overlays'][2]['was'], {'x': .4, 'y': .3, 'scale': .3})
        self.assertNotEqual((got['overlays'][2]['x'], got['overlays'][2]['y']), (.4, .3))

    def test_a_broken_measure_does_not_stop_the_preview(self):
        plan = self.plan(fx=[text('標題', .3)])
        engine, _ = self.engine(plan)
        engine.eye.side_effect = RuntimeError('壞了')
        with self.assertLogs('studio.live', 'ERROR'):
            self.assertEqual(engine.settle(0, TOTAL), (True, False))
        self.assertEqual(len(list(engine.view.run(0, 2))), 2)

    def test_a_small_picture_that_follows_something_is_tracked_on_the_same_frames(self):
        plan = self.plan(overlays=[self.small(0.3, 1.0, follow={'x': .3, 'y': .3, 'size': .2})])
        engine, _ = self.engine(plan)
        self.assertIsNotNone(engine.places)
        self.assertTrue(any(i['id'].startswith('overlay0@') for p in engine.places.parts for i in p.items))
        found = engine.view.track(plan['overlays'][0], 9, 39)
        self.assertEqual((sorted(found), found[12]), ([12, 18, 24, 30, 36], (.3, .3)))

    def test_the_single_picture_check_moves_words_too(self):
        plan = self.plan(fx=[text('標題', .3)])
        plan.update(source=str(self.film), still={'image': '', 'frame': 40, 'total': TOTAL})
        plan['gate'] = {'height': 270, 'shown': list(range(0, TOTAL, 6))}
        with mock.patch.object(places.cover_gate, 'watcher', return_value=lambda frame: person()):
            got = reframe.still_places(plan, 40, TOTAL, lambda f, index: mock.Mock(under=lambda n, frame: np.zeros((480, 270, 3), np.uint8)), (270, 480))
        self.assertEqual(self.spots(got)[0], self.spots(self.exported(self.plan(fx=[text('標題', .3)]))[1])[0])

    def test_layers_are_counted_from_the_bottom(self):
        rows = [{'at': 0, 'dur': 2, 'track': 2}, {'at': 0, 'dur': 2, 'track': 1}, {'at': 0, 'dur': 2, 'off': True, 'track': 3}]
        self.assertEqual(core.layered(rows), [1, 0])


if __name__ == '__main__':
    unittest.main()
