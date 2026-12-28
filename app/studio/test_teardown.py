"""拆解模板工具箱的時間層：用 ffmpeg 合成一支「疊化＋硬切」的片，量得出來、零件可勾選、組出的模板內容對。
python3 -B test_teardown.py"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import teardown


def make(path):
    colors = ['0x202020', '0xe0e0e0', '0x505050']
    inputs = sum((['-f', 'lavfi', '-i', f'color=c={c}:s=160x284:r=25:d=2'] for c in colors), [])
    graph = '[0:v][1:v]xfade=transition=fade:duration=0.6:offset=1.4[x];[x][2:v]concat=n=2:v=1:a=0[v]'
    subprocess.run(['ffmpeg', '-y', '-v', 'error', *inputs, '-filter_complex', graph, '-map', '[v]', '-pix_fmt', 'yuv420p', str(path)], check=True)


class Teardown(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.video = Path(cls.tmp.name) / 'cuts.mp4'
        make(cls.video)
        cls.an = teardown.analyze(cls.video, with_audio=False)
        cls.parts = teardown.parts(cls.an)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_finds_both_cuts_with_the_right_kinds(self):
        kinds = [c['type'] for c in self.an['cuts']]
        self.assertEqual(kinds, ['dissolve', 'hard'], self.an['cuts'])
        self.assertAlmostEqual(self.an['cuts'][0]['t'], 1.7, delta=0.3)
        self.assertAlmostEqual(self.an['cuts'][1]['t'], 3.4, delta=0.15)

    def test_parts_are_checkable_and_consistent(self):
        keys = [p['key'] for p in self.parts]
        self.assertEqual(keys[0], 'cut')
        self.assertIn('dissolve', keys)
        self.assertIn('hard', keys)
        for p in self.parts:
            for item in p['items']:
                if item.get('join'):
                    self.assertIn(item['from'], p['cuts'])     # 轉場一定掛在自己的切點上

    def test_build_only_uses_ticked_parts(self):
        only_cut = teardown.build(['cut'], self.parts)
        self.assertEqual(len(only_cut['cuts']), 2)
        self.assertEqual(only_cut['items'], [])
        dis = teardown.build(['dissolve'], self.parts)
        self.assertEqual(len(dis['cuts']), 1)
        self.assertEqual([i['name'] for i in dis['items']], ['dissolve'])
        self.assertEqual(teardown.build([], self.parts), {'items': [], 'cuts': []})

    def test_json_safe(self):
        import json
        json.dumps({'a': self.an, 'p': self.parts})


if __name__ == '__main__':
    unittest.main(verbosity=1)
