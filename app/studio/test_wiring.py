"""接線完整度測試：後端 ride/ripple_state、ui.html 補接路徑、mcp_server 全量 action/欄位、server.py 降載與錯誤處理。"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import core  # noqa: E402
import edl  # noqa: E402
import mcp_server  # noqa: E402
import safezone  # noqa: E402
import sound  # noqa: E402


class BackendRippleTest(unittest.TestCase):
    def test_freeze_insertion_pushes_later_items_forward(self):
        was = [('s1', 0, 300, 1.0)]
        now = [('s1', 0, 150, 1.0), ('f:s1:150:60', 0, 60, 1.0), ('s1', 150, 300, 1.0)]
        state = {
            'fx': [
                {'name': 'fade', 'at': 0.0, 'dur': 10.0, 'strength': 1.0},   # 整支濾鏡 → 跟著變長
                {'name': 'pop', 'at': 6.0, 'dur': 1.0, 'strength': 1.0},     # 在定格之後 → 往後移 2 秒
                {'name': 'wipe', 'on': ['s1', 150], 'dur': 0.5},             # 轉場不動
            ],
            'overlays': [{'asset': 'b.mp4', 'at': 7.0, 'dur': 2.0, 'mode': 'corner'}],
            'audio': [
                {'asset': 'bgm.mp3', 'at': 0.0, 'volume': -12},              # 片頭配樂留在 0
                {'asset': 'sfx.wav', 'at': 8.0, 'volume': 0},                # 定格後音效往後移 2 秒
            ],
        }
        lost = core.ripple_state(state, was, now, fps=30)
        self.assertEqual(lost, 0)
        self.assertAlmostEqual(state['fx'][0]['at'], 0.0)
        self.assertAlmostEqual(state['fx'][0]['dur'], 12.0)
        self.assertAlmostEqual(state['fx'][1]['at'], 8.0)
        self.assertEqual(state['fx'][2]['on'], ['s1', 150])
        self.assertAlmostEqual(state['overlays'][0]['at'], 9.0)
        self.assertAlmostEqual(state['audio'][0]['at'], 0.0)
        self.assertAlmostEqual(state['audio'][1]['at'], 10.0)

    def test_cut_pulls_later_items_back_and_counts_lost(self):
        was = [('s1', 0, 300, 1.0)]
        now = [('s1', 0, 90, 1.0), ('s1', 180, 300, 1.0)]   # 剪掉 3–6 秒
        state = {
            'fx': [{'name': 'pop', 'at': 4.0, 'dur': 1.0}],         # 整個落在被剪區間
            'overlays': [{'asset': 'a.png', 'at': 7.0, 'dur': 1.5}],
            'audio': [],
        }
        lost = core.ripple_state(state, was, now, fps=30)
        self.assertEqual(lost, 1)
        self.assertAlmostEqual(state['fx'][0]['at'], 3.0)
        self.assertAlmostEqual(state['overlays'][0]['at'], 4.0)


class UiAndServerWiringTest(unittest.TestCase):
    def test_ui_html_js_syntax_and_ripple_wiring(self):
        ui = (HERE / 'ui.html').read_text(encoding='utf-8')
        scripts = re.findall(r'<script[^>]*>(.*?)</script>', ui, re.S)
        self.assertEqual(len(scripts), 1)
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
            f.write(scripts[0])
            tmp = Path(f.name)
        try:
            res = subprocess.run(['node', '--check', str(tmp)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
        finally:
            tmp.unlink(missing_ok=True)
        for fn in ('removeAsset', 'clearAssets', 'wipeAll'):
            m = re.search(rf'async function {fn}\b.*?(?=\nasync function |\nfunction )', ui, re.S)
            self.assertIsNotNone(m, fn)
            self.assertIn('ripple(', m.group(0), f'{fn} 應該經過 ripple()')

    def test_server_placeholder_loadshed_and_indexerror(self):
        srv = (HERE / 'server.py').read_text(encoding='utf-8')
        m = re.search(r"if url\.path == '/api/placeholder':.*?(?=if url\.path == '/api/template':)", srv, re.S)
        self.assertIsNotNone(m)
        self.assertIn('machine.load() > 8.0', m.group(0))
        self.assertIn('IndexError', srv)


class McpWiringTest(unittest.TestCase):
    def _fake_project(self):
        return {
            'fps': 30,
            'rev': 'r1',
            'units': [{'u': 'v:a.mp4', 'len': 300, 'base': 0, 'card': False}],
            'shots': [],
            'assets': [{'name': 'a.mp4', 'kind': 'video'}],
            'sfx': [],
            'icons': [],
            'tones': [],
            'effects': [],
            'templates': [],
            'built': {'clean': True},
            'glossary': '人工只能=人工智慧',
            'brands': [{'key': 'b1', 'name': '品牌一'}],
            'quiet': {},
            'state': {
                'clips': [],
                'freeze': [],
                'footage': ['a.mp4'],
                'titles': {},
                'card': {},
                'motion': {},
                'sfx': {},
                'overlays': [],
                'audio': [],
                'fx': [{'name': 'pop', 'at': 7.0, 'dur': 1.0, 'strength': 1.0}],
                'adjust': {},
                'look': {},
                'voice': {},
                'output': {'ratio': '16:9', 'height': 1080, 'fill': 'blur'},
                'substyle': {},
                'captions': {'a.mp4': [[0, 60, '你好']]},
                'burn': True,
            },
        }

    def test_overlay_and_audio_all_fields_preserved(self):
        data = self._fake_project()
        state = data['state']
        mcp_server.overlay_add(data, state, {
            'asset': 'b.png', 'at': 1.0, 'dur': 2.0, 'mode': 'chroma',
            'x': 0.2, 'y': 0.3, 'scale': 0.4, 'opacity': 0.8, 'shape': 'round',
            'border': 0.05, 'chroma': 'green', 'rotate': 15, 'flip': 'h',
            'shadow': 0.5, 'blend': 'screen', 'anim_in': 'fade', 'anim_out': 'fade',
            'anim_dur': 0.3, 'follow': {'x': 0.5, 'y': 0.5, 'size': 0.2},
            'keys': [{'t': 0, 'x': 0.1}, {'t': 1, 'x': 0.9}], 'keep': True,
        })
        ov = state['overlays'][0]
        for k in ('scale', 'opacity', 'shape', 'border', 'chroma', 'rotate', 'flip',
                  'shadow', 'blend', 'anim_in', 'anim_out', 'anim_dur', 'follow', 'keys', 'keep'):
            self.assertIn(k, ov, f'overlay_add 漏掉 {k}')
        mcp_server.overlay_update(data, state, {'index': 0, 'rotate': 30, 'keep': False})
        self.assertEqual(ov['rotate'], 30)
        self.assertFalse(ov['keep'])

        mcp_server.audio_add(data, state, {
            'asset': 'bgm.mp3', 'at': 0.0, 'dur': 5.0, 'volume': -10,
            'fade_in': 0.5, 'fade_out': 1.0, 'duck': -8, 'keep': True,
        })
        au = state['audio'][0]
        for k in ('dur', 'fade_in', 'fade_out', 'duck', 'keep'):
            self.assertIn(k, au, f'audio_add 漏掉 {k}')
        mcp_server.audio_update(data, state, {'index': 0, 'duck': -12})
        self.assertEqual(au['duck'], -12)

    def test_mcp_clip_edits_ripple_fx(self):
        data = self._fake_project()
        state = data['state']
        mcp_server.ROUTES['speed'][0](data, state, {'unit': '*', 'speed': 2.0})
        self.assertAlmostEqual(state['fx'][0]['at'], 3.5)

    def test_mcp_new_read_and_edit_routes(self):
        calls = []
        proj = self._fake_project()

        def fake_req(path, body=None, since=None):
            calls.append((path, body))
            if path == '/api/project':
                return json.loads(json.dumps(proj))
            if path == '/api/state':
                return {'state': body, 'rev': 'r2'}
            if path.startswith('/api/textfile'):
                return '1\n00:00:00,000 --> 00:00:02,000\n你好\n'
            if path == '/api/words/cut':
                return {'clips': [['v:a.mp4', 0, 90, 1.0], ['v:a.mp4', 180, 300, 1.0]]}
            if path == '/api/captions/edit':
                return {'rows': [[0, 30, '你'], [30, 60, '好']]}
            if path == '/api/glossary/apply':
                return {'captions': {'a.mp4': [[0, 60, '人工智慧']]}}
            if path == '/api/brand/apply':
                return {'overlays': [{'asset': 'logo.png', 'at': 0, 'dur': 10, 'mode': 'corner', 'keep': True}], 'substyle': {'style': 'clean'}}
            if path in ('/api/template/fill', '/api/cover/auto'):
                return {'overlays': [{'asset': 'b.mp4', 'at': 2.0, 'dur': 2.0, 'mode': 'broll'}]}
            return {'ok': True}

        with mock.patch.object(mcp_server, 'request', side_effect=fake_req):
            for what, extra in [
                ('words', {}), ('cuts', {}), ('highlights', {'want': 20}), ('density', {}),
                ('safezone', {}), ('glossary', {}), ('brands', {}), ('polish', {}),
                ('projects', {}), ('caption_parts', {}),
                ('beats', {'asset': 'bgm.mp3'}), ('roughcut', {'asset': 'a.mp4'}),
                ('textfile', {'kind': 'edl'}),
            ]:
                out = mcp_server.tool_read({'what': what, **extra})
                self.assertIsNotNone(out)

            # word_cut should ripple fx from 7.0s -> 4.0s
            res = mcp_server.tool_edit({'action': 'word_cut', 'args': {'unit': 'v:a.mp4', 'from': 1, 'to': 3}})
            self.assertAlmostEqual(res['fx'][0]['at'], 4.0)

            res = mcp_server.tool_edit({'action': 'caption_op', 'args': {'asset': 'a.mp4', 'op': 'split', 'index': 0}})
            self.assertEqual(res['captions']['a.mp4'], 2)

            res = mcp_server.tool_edit({'action': 'glossary_apply', 'args': {}})
            self.assertEqual(res['done'], 'glossary_apply')

            res = mcp_server.tool_edit({'action': 'brand_apply', 'args': {'key': 'b1'}})
            self.assertEqual(res['substyle'], {'style': 'clean'})

            res = mcp_server.tool_edit({'action': 'auto_cover', 'args': {}})
            self.assertEqual(len(res['overlays']), 1)

            # direct post & project switch clears undo_stack
            self.assertTrue(mcp_server.undo_stack)
            mcp_server.tool_edit({'action': 'project_open', 'args': {'name': 'other'}})
            self.assertFalse(mcp_server.undo_stack)


class StepBFeaturesTest(unittest.TestCase):
    def test_t5_4k_output_and_frame_size(self):
        out = sound.clean_output({'ratio': '16:9', 'height': 2160})
        self.assertEqual(out['height'], 2160)
        self.assertEqual(sound.frame_size(out), (3840, 2160))
        out916 = sound.clean_output({'ratio': '9:16', 'height': 2160})
        self.assertEqual(sound.frame_size(out916), (2160, 3840))
        with self.assertRaises(ValueError):
            sound.clean_output({'ratio': '16:9', 'height': 240})

    def test_a6_fcpxml_roundtrip_with_speed_and_gap(self):
        rows = [
            {'name': 'clip_a.mp4', 'label': 'a', 'a': 30, 'b': 150, 'speed': 1.0, 'len': 120},
            {'name': None, 'label': '章節卡', 'a': 0, 'b': 60, 'speed': 1.0, 'len': 60},
            {'name': 'clip_a.mp4', 'label': 'a2', 'a': 180, 'b': 300, 'speed': 2.0, 'len': 60},
        ]
        xml = edl.build_fcpxml('測試&專案', rows, fps=30, width=1080, height=1920)
        self.assertIn('<fcpxml version="1.10">', xml)
        self.assertIn('width="1080" height="1920"', xml)
        parsed = edl.parse_fcpxml(xml, fps=30)
        self.assertEqual(len(parsed), 3)
        self.assertEqual((parsed[0]['name'], parsed[0]['a'], parsed[0]['b'], parsed[0]['at'], parsed[0]['len']),
                         ('clip_a.mp4', 30, 150, 0, 120))
        self.assertTrue(parsed[1]['black'])
        self.assertEqual((parsed[1]['at'], parsed[1]['len']), (120, 60))
        self.assertEqual((parsed[2]['name'], parsed[2]['a'], parsed[2]['b'], parsed[2]['speed'], parsed[2]['at']),
                         ('clip_a.mp4', 180, 300, 2.0, 180))

    def test_a8_safezone_check_items(self):
        box = [0.05, 0.02, 0.94, 0.80]
        overlays = [
            {'asset': 'ok.png', 'mode': 'corner', 'at': 1.0, 'x': 0.1, 'y': 0.1, 'scale': 0.2},
            {'asset': 'bad.png', 'mode': 'corner', 'at': 3.0, 'x': 0.8, 'y': 0.75, 'scale': 0.3},
            {'asset': 'full.mp4', 'mode': 'broll', 'at': 5.0},
        ]
        fx = [
            {'name': 'pop_text', 'at': 2.0, 'x': 0.5, 'y': 0.5, 'text': '安全'},
            {'name': 'pop_text', 'at': 4.0, 'x': 0.5, 'y': 0.92, 'text': '被底下按鈕蓋到'},
            {'name': 'wipe', 'on': ['s1', 30], 'dur': 0.5},
        ]
        warns = safezone.check_items(box, overlays, fx)
        self.assertEqual(len(warns), 2)
        self.assertEqual(warns[0]['kind'], 'overlay')
        self.assertIn('右', warns[0]['sides'])
        self.assertIn('下', warns[0]['sides'])
        self.assertEqual(warns[1]['kind'], 'fx')
        self.assertEqual(warns[1]['sides'], ['下'])


if __name__ == '__main__':
    unittest.main()
