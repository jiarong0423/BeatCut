#!/usr/bin/env python3
"""辨識模型／配音聲音兩個下拉選單背後的規則。不載任何模型。用法：python3 -B test_menus.py"""
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import captions  # noqa: E402
import dub  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'core'))
import asr  # noqa: E402


class Menus(unittest.TestCase):
    def test_every_menu_entry_resolves_to_a_downloaded_model_role(self):
        self.assertEqual(captions.menu()[0]['role'], 'source', '預設要是原本的中文模型')
        for entry in captions.menu():
            try:
                self.assertGreaterEqual(asr.role(entry['role'])['beam'], 1)
            except RuntimeError as error:                              # 沒加裝字幕的電腦：角色要對得到，只差模型檔
                self.assertIn('模型檔不存在', str(error))

    def test_english_lines_keep_whole_words_and_break_at_sentences(self):
        spoken = 'I had two models team up for a hackathon. Then I checked the repository myself'.split()
        words = [[i * 0.3, i * 0.3 + 0.25, ' ' + w] for i, w in enumerate(spoken)]
        rows = captions.lines([{'s': 0.0, 'e': 9.0, 'text': '', 'words': words}], 300, lambda text: True)
        self.assertEqual(' '.join(r[2] for r in rows).split(), [w.strip('.') for w in spoken])
        self.assertTrue(all(len(r[2]) <= captions.MAX_LATIN for r in rows))
        self.assertTrue(any(r[2].endswith('hackathon') for r in rows))
        self.assertTrue(all(a[1] <= b[0] for a, b in zip(rows, rows[1:])))

    def test_dubbing_runs_isolated_from_the_studio_folder(self):
        self.assertIn('-I', dub.command('job.json'))

    def test_dubbing_refuses_chinese_and_empty_subtitles(self):
        for rows in ([], [[0, 1, '你好']]):
            with self.assertRaises(ValueError):
                dub.check_rows(rows)

    def test_silence_is_cut_and_level_is_capped(self):
        line = np.zeros(dub.SAMPLE_RATE, dtype=np.float32)
        line[6000:12000] = 0.02
        self.assertEqual(len(dub.trim(line)), 6000 + 2 * int(dub.MARGIN * dub.SAMPLE_RATE))
        self.assertAlmostEqual(20 * np.log10(float(dub.level(line).max())), dub.LEVEL, places=1)

    def test_lines_never_overlap_and_long_ones_speed_up(self):
        asked = []

        def speak(text, speed):
            asked.append((text, speed))
            return np.ones(int(len(text) * dub.SAMPLE_RATE / speed), dtype=np.float32)

        audio = dub.place([[0.0, 1.0, 'abcd'], [2.0, 3.0, 'e']], speak)     # 第一句要 4 秒、只有 2 秒空檔
        self.assertIn(('abcd', dub.FASTEST), asked)
        self.assertLessEqual(float(audio.max()), 1.0)
        self.assertAlmostEqual(len(audio) / dub.SAMPLE_RATE, 4 / dub.FASTEST + 1.0, places=2)


class Styles(unittest.TestCase):
    def test_style_templates_only_use_existing_items(self):
        import core  # noqa: F401  載入全部外掛
        import registry
        for key in ('style_talking', 'style_vlog'):
            names = [i['name'] for i in registry.TEMPLATES[key]['items'] if 'name' in i]
            self.assertEqual([n for n in names if n not in registry.ENTRIES], [], key)

    def test_placeholder_draws_a_video(self):
        import placeholder
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'stand_in.mp4'
            placeholder.render('vlog', out, 0.5)
            self.assertGreater(out.stat().st_size, 1000)
            with self.assertRaises(ValueError):
                placeholder.render('nobody', out)


class PreviewLock(unittest.TestCase):
    def test_project_switch_during_preview_returns_the_right_lock(self):
        import threading
        from types import SimpleNamespace
        import server
        old = SimpleNamespace(status={'running': False}, files=threading.Lock())
        new = SimpleNamespace(status={'running': False}, files=threading.Lock())
        new.files.acquire()                       # 新專案正在出片
        handler = SimpleNamespace(render=old)

        def plan_window(index):                   # 預覽做到一半換了專案
            handler.render = new
            return None, Path(__file__)

        handler.project = SimpleNamespace(plan_window=plan_window)
        server.Handler.fx_clip(handler, 0)
        self.assertTrue(new.files.locked())
        self.assertFalse(old.files.locked())


class Names(unittest.TestCase):
    """選單上的名字不撞名：同一個分頁裡，兩個不同的效果不會叫同一個名字；模板也是。"""

    def test_names_are_unique_where_they_are_shown(self):
        import fx
        catalog, shown = fx.catalog(), {}
        self.assertEqual(len({e['key'] for e in catalog}), len(catalog))
        for entry in catalog:
            self.assertTrue(entry['name'].strip() and entry['use'].strip(), entry['key'])       # 每個都有白話名字和用途
            for tab in {entry['tab'], *(also[0] for also in entry.get('also') or [])}:
                self.assertEqual(shown.setdefault((tab, entry['name']), entry['key']), entry['key'], f'{tab} 分頁有兩個「{entry["name"]}」')
        templates = fx.templates()
        self.assertEqual(len({t['name'] for t in templates}), len(templates))
        self.assertEqual(len({t['key'] for t in templates}), len(templates))


class Failures(unittest.TestCase):
    def test_refusals_from_the_load_guard_read_plainly(self):
        import server
        busy = server.plain_failure(RuntimeError('SEGMENTS_OK drawn=0 / ERROR 降載：一分鐘負載 16.2 > 8.0，不啟動重工作'))
        self.assertIn('太忙', busy)
        self.assertIn('16.2', busy)
        self.assertIn('8.0', busy)
        for word in ('RuntimeError', '降載', 'ERROR', 'SEGMENTS'):
            self.assertNotIn(word, busy)
        low = server.plain_failure(RuntimeError('ERROR 降載：可用記憶體 22% < 35%，不啟動重工作（先關大型程式）'))
        self.assertIn('記憶體不夠', low)
        self.assertIn('22%', low)
        self.assertNotIn('ERROR', low)
        self.assertEqual(server.plain_failure(RuntimeError('記憶體不夠，先關掉一些程式再試')), '記憶體不夠，先關掉一些程式再試')
        self.assertEqual(server.plain_failure(KeyError('x')), "KeyError: 'x'")          # 其他錯誤照舊帶種類，方便查


if __name__ == '__main__':
    unittest.main()
