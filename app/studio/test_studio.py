#!/usr/bin/env python3
"""剪輯台的不變量：壞的編輯不落檔、切開排序變速算得對、剪接格格精準、空白找得到、疊加指令對得上。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import adjust
import assemble
import blank
import captions
import clipfx
import core
import polish  # noqa: E402
import fonts
import fx
import layouts
import library
import mcp_server
import fxlib
import registry
import segments
import server
import sound
import typeset

CARDS = {'s01': {'tag': '大數字', 'title': 't', 'label': 'l', 'big': '+12', 'icon': 'star'},
         's02': {'tag': '重點', 'title': 't', 'big': 'x'}}


def kit_missing():
    """測試用到、但這台機器的音效包（assets/sfx-kit，CC0；assets/ 不進 git）沒有的音效代號。"""
    ids = {i['sound'][4:] for t in registry.TEMPLATES.values() for i in t['items'] if str(i.get('sound', '')).startswith('kit:')}
    ids |= {e['sound'][4:] for e in registry.catalog() if e['sound']}
    return sorted(i for i in ids if i not in core.sfxkit.sounds())


def needs_kit(test):
    """音效包缺代號就 skip（不是 error）：assets/ 不在版本裡，乾淨 checkout 沒有它。"""
    def run(self, *args, **kwargs):
        missing = kit_missing()
        if missing:
            self.skipTest(f'音效包 assets/sfx-kit 缺 {missing}（assets/ 不進版本；放回音效包才會跑這項）')
        return test(self, *args, **kwargs)
    run.__name__, run.__doc__ = test.__name__, test.__doc__
    return run


class Fake(core.Project):
    """不碰真的工作夾：時間軸兩鏡共 8 秒。"""
    def __init__(self, root):
        self.work = root
        self.studio, self.assets, self.film = root / 'studio', root / 'studio' / 'assets', root / 'full_cards'
        core.write_json(root / 'cards.json', CARDS)
        (root / 'voice').mkdir()
        self.job = {'cards': str(root / 'cards.json'), 'voice': str(root / 'voice'), 'music': 'm.mp3', 'beat': 0.32608}
        core.write_json(self.film / 'rank_full_cards.timeline.json',
                        [{'id': 's01', 'frame0': 0, 'frames': 120, 'sub': '原字幕一'},
                         {'id': 's02', 'frame0': 120, 'frames': 120, 'sub': '原字幕二'}])
        self.shapes, self.marks_cache, self.plans, self.fitting = {}, {}, {}, None
        self.footage_cache = {}
        core.write_json(self.film / 'full.spec.json', {})


class OneFace(fx.People):
    """不跑模型：固定一張臉、固定一塊人。"""

    BOX = (700.0, 200.0, 1220.0, 800.0)

    def faces(self, frame):
        h, w = frame.shape[:2]
        box = tuple(v * w / 1920 for v in self.BOX)
        x0, y0, x1, y1 = box
        self.points = [[(x0 + (x1 - x0) * a, y0 + (y1 - y0) * b) for a, b in
                        ((0.3, 0.4), (0.7, 0.4), (0.5, 0.6), (0.35, 0.75), (0.65, 0.75))]]
        return [box]

    def matte(self, frame):
        h, w = frame.shape[:2]
        mask = np.zeros((h, w), np.float32)
        mask[h // 8:, w // 3:w * 2 // 3] = 1
        return mask


class StudioTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.project = Fake(Path(self.dir.name))
        self.project.assets.mkdir(parents=True)
        (self.project.assets / 'logo.png').write_bytes(b'x')
        (self.project.assets / 'bgm.wav').write_bytes(b'x')

    def test_saved_template_round_trip(self):
        self.project.template_file = lambda: Path(self.dir.name) / 'my_templates.json'
        library = Path(self.dir.name) / 'library'
        (library / '1_底樂').mkdir(parents=True)
        (library / '1_底樂' / 'calm.wav').write_bytes(b'x')
        items = [{'name': 'push_in', 'from': 1, 'dur': 3}, {'name': 'push', 'from': 4, 'join': True, 'dur': 0.5},
                 {'name': 'text_black_box', 'from': 0, 'dur': 24, 'text': '標題', 'whole': True},
                 {'sound': 'kit:tone-ding-high', 'from': 2, 'db': -14}]
        with mock.patch.object(core, 'MUSIC_LIBRARY', library):
            key, skipped = self.project.save_template('我的口播', items, {'asset': 'calm.wav', 'volume': -18}, None, [4, 1.5, 4, 'x'][:3])
            self.assertEqual(skipped, [])
            row, = self.project.saved_templates()
            self.assertEqual(row['cuts'], [1.5, 4.0])                          # 切點排序、去重
            self.assertEqual((row['key'], row['name'], row['music'], row['group']), (key, '我的口播', '1_底樂/calm.wav', '我的模板'))
            self.assertEqual([i.get('name', i.get('sound')) for i in row['items']], ['push_in', 'push', 'text_black_box', 'kit:tone-ding-high'])
            _, skipped = self.project.save_template('我的口播', items, {'asset': 'other.mp3', 'volume': -18})
            self.assertEqual(len(self.project.saved_templates()), 1)          # 同名蓋掉
            self.assertIn('other.mp3', skipped[0])
        over = [{'asset': 'logo.png', 'at': 1, 'dur': 2, 'mode': 'corner', 'scale': 0.3}, {'asset': '不見了.png', 'at': 5, 'dur': 2, 'mode': 'broll'}]
        key2, _ = self.project.save_template('有欄位', items, None, None, None, over, 24)       # 疊加素材存成素材欄位：只存位置和樣子
        row = next(r for r in self.project.saved_templates() if r['key'] == key2)
        self.assertEqual(row['slots'], [{'role': 'card', 'label': '圖卡 1', 'from': 1, 'dur': 2, 'mode': 'corner', 'scale': 0.3}])
        self.assertIn('素材欄位：圖卡 1', row['use'])
        self.assertNotIn('logo.png', json.dumps(row, ensure_ascii=False))
        got = self.project.template_fill(row['slots'], overlays=[])                             # 套用：填進這支片自己的圖
        self.assertEqual((got['placed'], got['notes']), ([{'asset': 'logo.png', 'at': 1, 'dur': 2, 'mode': 'corner', 'scale': 0.3}], []))
        self.assertEqual(self.project.save({**self.project.state(), 'overlays': got['placed']})['overlays'], got['placed'])   # 填出來的東西存得進去
        again = self.project.template_fill(row['slots'])                                        # 已經放上去的素材不再拿
        self.assertEqual((again['placed'], len(again['notes'])), ([], 1))
        self.project.save({**self.project.state(), 'overlays': []})
        key3, _ = self.project.save_template('只有欄位', [], None, None, None, over[:1], 24)     # 沒有特效、只有素材欄位也能存
        self.assertTrue(any(r['key'] == key3 and r['items'] == [] for r in self.project.saved_templates()))
        tall, _ = self.project.save_template('有欄位', items, None, None, None, None, 24, '9:16')   # 同名、不同比例：各存一份
        rows = {r['key']: r for r in self.project.saved_templates()}
        self.assertEqual((tall != key2, rows[key2]['ratio'], rows[tall]['ratio'], rows[tall]['name']), (True, '16:9', '9:16', '有欄位'))
        self.assertIn('9:16', rows[tall]['use'])
        self.assertEqual(self.project.save_template('有欄位', items, None, None, None, None, 24, '9:16')[0], tall)   # 同名同比例才蓋掉
        self.assertEqual(self.project.save_template('有欄位', items, None, None, None, over, 24, None)[0], key2)   # 沒說比例當 16:9
        odd = self.project.save_template('有欄位', items, None, None, None, over, 24, '7:3')[0]                       # 自訂尺寸也各存一份
        self.assertNotIn(odd, (key2, tall))
        self.project.delete_template(odd)
        self.project.delete_template(tall)
        with self.assertRaises(ValueError):
            self.project.template_fill([{'role': 'main', 'label': 'x', 'from': 0, 'dur': 2, 'mode': 'broll'}])
        self.project.delete_template(key2)
        self.project.delete_template(key3)
        for bad in ([], [{'sound': 'kit:tone-ding-high', 'from': 0}], [{'name': '沒這個', 'from': 0}]):
            with self.assertRaises(ValueError):
                self.project.save_template('壞的', bad)
        with self.assertRaises(ValueError):
            self.project.save_template('  ', items)
        with self.assertRaises(ValueError):
            self.project.save_template('切點壞', items, None, None, ['abc'])
        self.project.delete_template(key)
        self.assertEqual(self.project.saved_templates(), [])

    def test_longest_subtitle_shrinks_then_is_refused(self):
        """文字過長的規則用最長字串實測：只縮不放大，縮到最小字級還放不下就不收。"""
        cards, pen = core.film_cards, core.burn.Pen(1)
        for glyph in ('國', 'W', 'i', '１', 'あ'):
            low, high = 1, 400                                                              # 放得下的最長字數（二分找）
            while low < high:
                mid = (low + high + 1) // 2
                low, high = (mid, high) if self.project.fits(glyph * mid) else (low, mid - 1)
            most = low
            self.assertFalse(self.project.fits(glyph * (most + 1)), glyph)                    # 再多一個字就不收
            size = cards.sub_size(pen, glyph * most)
            self.assertTrue(36 <= size <= cards.SUB_SIZE, glyph)
            self.assertLessEqual(pen.width_of(glyph * most, size, 'Bold'), cards.SUB_LIMIT)   # 收下來的一定排得進去
            self.assertEqual(cards.sub_size(pen, glyph), cards.SUB_SIZE)                      # 短的不放大
            sizes = [cards.sub_size(pen, glyph * k) for k in range(1, most + 1, max(1, most // 8))]
            self.assertEqual(sizes, sorted(sizes, reverse=True))                              # 越長只會越小
        with self.assertRaises(ValueError):
            self.project.check_captions({'x.mp4': [[0, 30, '國' * (core.MAX_TITLE + 1)]]}, {'x.mp4': {'footage': 'x.mp4', 'len': 90}})

    def test_brand_kit_round_trip(self):
        root = Path(self.dir.name)
        self.project.brand_file, self.project.brand_dir = (lambda: root / 'brand_kits.json'), (lambda: root / 'brand_kits')
        over = [{'asset': 'logo.png', 'at': 0, 'dur': 24, 'mode': 'corner', 'scale': 0.2, 'x': 0.8, 'y': 0.05}, {'asset': '不見了.png', 'at': 0, 'dur': 24, 'mode': 'corner'}]
        key = self.project.save_brand('我的頻道', over, [], {}, {}, 24)
        kit, = self.project.saved_brands()
        self.assertEqual((kit['key'], kit['name'], kit['parts'], kit['logo']), (key, '我的頻道', '標誌', {'asset': 'logo.png', 'x': 0.8, 'y': 0.05, 'scale': 0.2}))
        self.assertTrue((root / 'brand_kits' / key / 'logo.png').is_file())                   # 標誌檔跟著品牌包存一份
        (self.project.assets / 'logo.png').unlink()                                           # 當成換了一個沒有這個檔的專案
        got = self.project.brand_apply(key, overlays=[])
        self.assertTrue((self.project.assets / 'logo.png').is_file())                         # 套用時複製進來
        mark, = got['overlays']
        self.assertEqual({k: v for k, v in mark.items() if k != 'dur'}, {'asset': 'logo.png', 'at': 0, 'mode': 'corner', 'keep': True, 'x': 0.8, 'y': 0.05, 'scale': 0.2})
        self.assertEqual((got['done'], got['notes']), (['標誌'], []))
        saved = self.project.save({**self.project.state(), 'overlays': got['overlays']})      # 套出來的東西存得進去、整支都在
        self.assertEqual(saved['overlays'], got['overlays'])
        self.assertEqual(self.project.brand_apply(key)['overlays'], got['overlays'])          # 再套一次不會疊兩個
        self.assertEqual(self.project.save_brand('我的頻道', over[:1], [], {}, {}, 24), key)   # 同名蓋掉
        self.assertEqual(len(self.project.saved_brands()), 1)
        with self.assertRaises(ValueError):
            self.project.save_brand('空的', [], [], {}, {}, 24)
        with self.assertRaises(ValueError):
            self.project.brand_apply('brand_nope')
        self.project.delete_brand(key)
        self.assertEqual(self.project.saved_brands(), [])
        self.assertFalse((root / 'brand_kits' / key).exists())
        self.assertTrue((self.project.assets / 'logo.png').is_file())                         # 專案裡的素材不動
        self.project.delete_brand('../..')                                                    # 不認得的代號：什麼都不做

    def test_good_edits_are_saved(self):
        saved = self.project.save({'motion': {'s01': 'pop'}, 'sfx': {'s01': ''}, 
                                   'overlays': [{'asset': 'logo.png', 'at': 1, 'dur': 2, 'mode': 'corner'}],
                                   'audio': [{'asset': 'sfx:slot', 'at': 3, 'volume': -3}]})
        self.assertEqual(self.project.state(), saved)
        self.assertNotIn('motion', core.read_json(self.project.job['cards'])['s01'])      # 專案卡片資料不動

    def test_removed_asset_is_only_hidden_and_stays_while_used(self):
        names = lambda: [a['name'] for a in self.project.asset_list()]
        with mock.patch.object(core, 'duration', lambda path: 1.0):
            self.project.hide_asset('bgm.wav')
            self.assertEqual(names(), ['logo.png'])
            self.assertTrue((self.project.assets / 'bgm.wav').is_file(), '檔案要留著')
            self.project.save({'audio': [{'asset': 'bgm.wav', 'at': 0, 'volume': 0}]})     # 復原＝又用到
            self.assertIn('bgm.wav', names())
            self.project.save({'audio': []})
            self.project.hide_asset('bgm.wav', False)
            self.assertIn('bgm.wav', names())

    def test_assets_are_sorted_into_five_roles_and_owner_choice_wins(self):
        role = lambda name: next(a['role'] for a in self.project.asset_list() if a['name'] == name)
        self.assertEqual([core.asset_role('video', 30), core.asset_role('video', 5), core.asset_role('video', 5, on_main=True),
                          core.asset_role('video', 30, on_top=True), core.asset_role('image', 0), core.asset_role('audio', 90), core.asset_role('audio', 2)],
                         ['main', 'cover', 'main', 'cover', 'card', 'music', 'sfx'])
        with mock.patch.object(core, 'duration', lambda path: 1.0):
            self.assertEqual((role('logo.png'), role('bgm.wav')), ('card', 'sfx'))
            self.project.set_role('bgm.wav', 'music')
            self.assertEqual(role('bgm.wav'), 'music')
            self.project.set_role('bgm.wav', None)                                         # 改回自動
            self.assertEqual(role('bgm.wav'), 'sfx')
            with self.assertRaises(ValueError):
                self.project.set_role('bgm.wav', 'main')                                   # 聲音不能當主畫面
            with self.assertRaises(ValueError):
                self.project.set_role('logo.png', 'cover')

    def test_density_note_counts_things_on_screen_and_changes_nothing(self):
        before = self.project.state()
        self.assertTrue(self.project.density()['ok'])
        crowded = dict(before, overlays=[{'asset': 'logo.png', 'at': 1, 'dur': 3, 'mode': 'corner'},
                                         {'asset': 'logo.png', 'at': 2, 'dur': 3, 'mode': 'corner'}])
        got = self.project.density(self.project.check_state(crowded))
        self.assertEqual(got['stacked'], [[2.0, 4.0, 2]])
        self.assertIn('同時有 2 個疊加素材', got['notes'][0]['text'])
        self.assertEqual(self.project.state(), before)                                      # 只算不改

    def test_pinned_asset_cannot_be_hidden_until_unpinned(self):
        names = lambda: [a['name'] for a in self.project.asset_list()]
        with mock.patch.object(core, 'duration', lambda path: 1.0):
            self.project.pin_asset('bgm.wav')
            self.assertTrue(next(a for a in self.project.asset_list() if a['name'] == 'bgm.wav')['pinned'])
            with self.assertRaises(ValueError):
                self.project.hide_asset('bgm.wav')
            self.assertIn('bgm.wav', names())
            self.project.pin_asset('bgm.wav', False)
            self.project.hide_asset('bgm.wav')
            self.assertNotIn('bgm.wav', names())

    def test_two_tabs_never_overwrite_each_other(self):
        base, since = self.project.snapshot()
        first = dict(base, titles={'s01': '甲改的'}, audio=[{'asset': 'sfx:slot', 'at': 1, 'volume': 0}])
        one = self.project.commit(first, since)
        second = dict(base, burn=False, titles={'s02': '乙改的'})
        two = self.project.commit(second, since)                              # 拿舊版本存：要合併
        self.assertTrue(two['merged'])
        self.assertEqual(two['state']['titles'], {'s01': '甲改的', 's02': '乙改的'})
        self.assertEqual((two['state']['burn'], len(two['state']['audio'])), (False, 1))
        # 同一個音軌，一邊加淡入、一邊加淡出：兩個都留
        mine, since = self.project.snapshot()
        fade_in, fade_out = json.loads(json.dumps(mine)), json.loads(json.dumps(mine))
        fade_in['audio'][0]['fade_in'] = 1
        fade_out['audio'][0]['fade_out'] = 2
        self.project.commit(fade_in, since)
        track = self.project.commit(fade_out, since)['state']['audio'][0]
        self.assertEqual((track['fade_in'], track['fade_out']), (1.0, 2.0))
        # 同一處改得不一樣：拒收、什麼都不寫
        now, since = self.project.snapshot()
        self.project.commit(dict(now, titles={**now['titles'], 's01': '先到的'}), since)
        with self.assertRaises(core.Conflict):
            self.project.commit(dict(now, titles={**now['titles'], 's01': '後到的'}), since)
        self.assertEqual(self.project.state()['titles']['s01'], '先到的')
        with self.assertRaises(core.Conflict):
            self.project.commit(now, 'unknown-version')
        self.assertIn('audio', self.project.commit(self.project.state(), None)['state'])   # 沒帶版本號照舊可存

    def test_deleting_footage_keeps_item_times(self):
        items = {'overlays': [{'asset': 'logo.png', 'at': 6.5, 'dur': 1.5, 'mode': 'corner'}],
                 'audio': [{'asset': 'sfx:slot', 'at': 7, 'volume': 0}],
                 'fx': [{'name': 'text_gold_grad', 'at': 6, 'dur': 2, 'text': '字'}]}
        full = self.project.save(items)
        cut = self.project.save(dict(full, clips=[['s01', 0, None]]))            # 只留前 4 秒
        for key in items:
            self.assertEqual([(i['at'], i.get('dur')) for i in cut[key]], [(i['at'], i.get('dur')) for i in full[key]], key)
        self.assertEqual(core.fx_frames([('s01', 0, 120, 1.0)], cut['fx']), [])  # 片尾後的不進成片
        joined = self.project.save(dict(full, fx=[{'name': 'dissolve', 'on': ['s02', 0], 'dur': 0.5}]))
        gone = self.project.save(dict(joined, clips=[['s01', 0, None]]))
        self.assertEqual(gone['fx'], joined['fx'])                               # 整段剪掉：轉場留著
        self.assertEqual(core.fx_frames([('s01', 0, 120, 1.0)], gone['fx']), [])
        full = self.project.save(dict(full))
        back = self.project.save(dict(cut, clips=[]))
        self.assertEqual(back, full)

    def test_output_settings(self):
        for plain in ({}, {'ratio': '16:9', 'height': 1080, 'fill': 'blur'}, {'person': 'sticker'}):
            self.assertEqual(sound.clean_output(plain), {}, plain)
        self.assertEqual(sound.clean_output({'theme': 'console'})['theme'], 'console')
        self.assertEqual(sound.clean_output({'ratio': '9:16'})['fill'], 'auto')
        for bad in ({'theme': 'x'}, {'person': 'x'}, {'accent': 'red'}, {'ratio': '5:1'}, {'ratio': 'x'}, {'height': 1081}, {'height': 200}, {'else': 1}):
            with self.assertRaises(ValueError, msg=bad):
                sound.clean_output(bad)

    def layout_of(self, state, clips=(('s01', 0, 120, 1.0), ('s02', 0, 120, 1.0)), effects=(), graded=()):
        units = [{'u': 's01#card', 'shot': 's01', 'base': 0, 'len': 60, 'card': True},
                 {'u': 's01', 'shot': 's01', 'base': 60, 'len': 120, 'card': False},
                 {'u': 's02', 'shot': 's02', 'base': 180, 'len': 120, 'card': False},
                 {'u': 'v:me.mp4', 'shot': None, 'base': 300, 'len': 300, 'card': False, 'footage': 'me.mp4'}]
        shots = [{'id': 's01', 'chapter': 0, 'note': '出處甲', 'seconds': 4, 'sub': '', 'speech': None, 'start_beat': 0},
                 {'id': 's02', 'chapter': 1, 'note': '', 'seconds': 4, 'sub': '', 'speech': None, 'start_beat': 12}]
        full = {**json.loads(json.dumps(core.EMPTY)), 'output': sound.clean_output({'ratio': '9:16', 'theme': 'console'}), **state}
        overlays = [{'path': 'logo.png', 'kind': 'image', 'at': 1, 'dur': 2, 'mode': 'corner'}]
        return layouts.plan(full, shots, units, [list(c) for c in clips], CARDS, ['#5 甲', '總結'], 0.32608,
                            list(effects), [[0, 30, '字', []]], overlays, set(graded))

    def test_layout_plan_covers_the_cut_and_keeps_edits(self):
        plan, kept = self.layout_of({}, clips=[('s01#card', 0, 60, 1.0), ('s01', 0, 60, 2.0), ('s02', 0, 120, 1.0),
                                              ('v:me.mp4', 0, 100, 1.0), ('v:me.mp4', 100, 300, 1.0)])
        self.assertEqual(kept, 0)
        self.assertEqual(plan['segments'], [[0, 60, 'card'], [60, 90, 'card'], [90, 210, 'card'], [210, 510, 'video']])
        pages = plan['theme']['pages']
        self.assertEqual([(p['at'], p['seconds']) for p in pages], [(0.0, 2.0), (2.0, 1.0), (3.0, 4.0)])
        self.assertEqual(pages[0]['reveal'], [5, '甲'])
        self.assertEqual((pages[1]['card'], pages[1]['speed'], pages[1]['line']), (CARDS['s01'], 2.0, '出處甲'))
        self.assertEqual(plan['theme']['chapters'], [{'at': 0.0, 'mark': '#5', 'name': '甲', 'seconds': 0}])
        self.assertEqual((len(plan['events']), len(plan['overlays'])), (1, 1))
        self.assertEqual(self.layout_of({'burn': False})[0]['events'], [])
        # 圖卡上有使用者加的特效或調色：那段不重畫
        plan, kept = self.layout_of({}, effects=[{'name': 'flash', 'f0': 10, 'f1': 20}], graded=['s02'])
        self.assertEqual((kept, plan['theme']['pages']), (2, []))
        # 原版面換比例：不換圖卡
        state = {'output': sound.clean_output({'ratio': '1:1'})}
        units_plan = self.layout_of(state)[0]
        self.assertNotIn('theme', units_plan)

    def test_backdrop_cards_follow_the_footage(self):
        marks = [{'on': ['v:me.mp4', 100], 'card': 's02'}, {'on': ['v:me.mp4', 200], 'card': ''}]
        clips = [('v:me.mp4', 0, 100, 1.0), ('v:me.mp4', 100, 150, 1.0), ('v:me.mp4', 160, 200, 1.0), ('v:me.mp4', 200, 300, 1.0)]
        plan, _ = self.layout_of({'backdrop': marks, 'output': sound.clean_output({'theme': 'console', 'person': 'sticker'})},
                                 clips=clips)
        self.assertEqual([(round(p['at'] * 30), round(p['seconds'] * 30), p['card']) for p in plan['theme']['pages']],
                         [(100, 50, CARDS['s02']), (150, 40, CARDS['s02'])])
        self.assertTrue(layouts.needs_matte(plan))
        plan['theme']['person'] = 'ring'
        self.assertFalse(layouts.needs_matte(plan))
        saved = self.project.save({'backdrop': [{'on': ['v:me.mp4', 5], 'card': 's01'}, {'on': ['v:me.mp4', 5], 'card': 's02'}]})
        self.assertEqual(saved['backdrop'], [{'on': ['v:me.mp4', 5], 'card': 's02'}])
        for bad in ([{'on': ['v:me.mp4', 0], 'card': 's99'}], [{'on': ['s01', 0], 'card': 's02'}]):
            with self.assertRaises(ValueError, msg=bad):
                self.project.save({'backdrop': bad})

    def test_bad_edits_never_reach_disk(self):
        bad = [{'motion': {'s02': 'roll'}}, {'sfx': {'s01': 'boom'}}, {'clips': [['../x', 0, None]]},
               {'overlays': [{'asset': '../../etc/passwd', 'at': 0, 'dur': 1, 'mode': 'full'}]},
               {'overlays': [{'asset': 'bgm.wav', 'at': 0, 'dur': 1, 'mode': 'full'}]},
               {'audio': [{'asset': 'logo.png', 'at': 0}]}, {'audio': [{'asset': 'sfx:slot', 'at': 999}]}, {'other': 1}]
        for state in bad:
            with self.assertRaises((ValueError, KeyError), msg=state):
                self.project.save(state)
        self.assertFalse((self.project.studio / 'edits.json').exists())

    def test_split_reorder_delete_and_speed(self):
        units = self.project.units()
        self.assertEqual([(u['u'], u['base'], u['len']) for u in units], [('s01', 0, 120), ('s02', 120, 120)])
        saved = self.project.save({'clips': [['s02', 0, None, 2], ['s01', 60, 120], ['s01', 0, 30, 0.5]]})
        self.assertEqual(saved['clips'], [['s02', 0, None, 2.0], ['s01', 60, None], ['s01', 0, 30, 0.5]])
        resolved = core.resolve_clips(units, saved['clips'])
        self.assertEqual(core.frame_runs(units, resolved), [[120, 240, 2.0], [60, 120, 1.0], [0, 30, 0.5]])
        self.assertAlmostEqual(self.project.length(saved['clips']), (60 + 60 + 60) / 30)
        # 切開但沒動順序、沒刪：剪接出來是同一段；完全沒改就存成空清單
        self.assertEqual(core.frame_runs(units, core.resolve_clips(units, [['s01', 0, 50], ['s01', 50, None], ['s02', 0, None]])),
                         [[0, 240, 1.0]])
        self.assertEqual(self.project.save({'clips': [['s01', 0, 120], ['s02', 0, None, 1]]})['clips'], [])

    def test_bad_clips_are_refused(self):
        for clips in ([['s09', 0, None]], [['s01', 0, 60], ['s01', 30, None]], [['s01', -1, None]],
                      [['s01', 1.5, None]], [['s01', 0, 1]], [['s01', 0, None, 4]]):
            with self.assertRaises(ValueError, msg=clips):
                self.project.save({'clips': clips})
        kept = self.project.save({'clips': [['s01', 0, None]], 'audio': [{'asset': 'sfx:slot', 'at': 5}]})
        self.assertEqual(kept['audio'][0]['at'], 5.0)                      # 剪短後在片尾外的素材：時間原樣留著

    def test_quiet_stretches_are_found_and_cards_left_alone(self):
        film = Path(self.dir.name) / 'q.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:d=4',
                        '-af', "volume=0:enable='between(t,1,2)'", '-c:a', 'aac', str(film)], check=True, timeout=60)
        units = [{'u': 's01', 'base': 0, 'len': 60, 'card': False}, {'u': 's02#card', 'base': 60, 'len': 60, 'card': True}]
        peaks, quiet = core.film_shape(film, units)
        self.assertEqual(len(peaks), 120)
        self.assertEqual(list(quiet), ['s01'])                             # 章節卡不列
        (a, b), = quiet['s01']
        self.assertTrue(30 <= a <= 34 and 56 <= b <= 60, (a, b))

    def test_titles_are_checked(self):
        saved = self.project.save({'titles': {'s01': '  改過的字  ', 's02': '原字幕二'}, 'burn': False})
        self.assertEqual(saved['titles'], {'s01': '改過的字'})             # 跟原文一樣的不存
        self.assertFalse(saved['burn'])
        for bad in ({'titles': {'s09': 'x'}}, {'titles': {'s01': '兩\n行'}}, {'titles': {'s01': '很長' * 40}},
                    {'burn': 'yes'}):
            with self.assertRaises(ValueError, msg=bad):
                self.project.save(bad)

    def test_card_fields_can_be_edited_and_checked(self):
        card = {'tag': '對照', 'title': '標題', 'left': {'head': '左', 'icon': 'check', 'cue': '左', 'lines': ['一', {'text': '二', 'cue': '二'}]},
                'right': {'head': '右', 'tone': 'red', 'lines': []}}
        fields = core.fields_of(card)
        self.assertEqual(fields['left.lines.1.text'], '二')
        self.assertEqual((fields['left.tone'], fields['right.tone']), ('blue', 'red'))
        self.assertNotIn('left.cue', fields)
        self.assertNotIn('tag', fields)
        changed = core.set_field(card, 'left.lines.1.text', '改了')
        self.assertEqual((changed['left']['lines'][1]['text'], card['left']['lines'][1]['text']), ('改了', '二'))
        self.assertEqual(core.set_field(card, 'left.tone', 'gold')['left']['tone'], 'gold')
        self.assertEqual(core.set_field(card, 'left.icon', 'key')['left']['icon'], 'key')
        for path, value in (('tag', 'x'), ('left.cue', 'x'), ('nope', 'x'), ('title', '兩\n行'), ('left.icon', '../x'),
                            ('left.icon', '沒有這個'), ('left.tone', '紫'), ('title', '長' * 61)):
            with self.assertRaises(ValueError, msg=(path, value)):
                core.set_field(card, path, value)

    def test_render_plan_uses_segments_and_per_clip_events(self):
        self.project.save({'clips': [['s02', 0, None], ['s01', 0, None]], 'audio': [{'asset': 'sfx:thump', 'at': 1, 'volume': 0}]})
        (self.project.film / 'rank_full_cards.mp4').write_bytes(b'x')
        core.write_json(self.project.film / 'full.job.json', self.project.job)
        self.project.marks = lambda shots, job: {}
        steps = self.project.plan_render('py')[0]
        self.assertEqual([name for name, _, _ in steps], ['量人物位置（原版面）', '檢查字和素材有沒有蓋到人', '重做改到的段落', '混音軌', '量聲音大小'])   # 有字幕：原版面也先過遮擋閘門
        self.assertIn('還沒有數字', self.project.loudness()['say'][0])
        core.write_json(self.project.studio / 'loudness.json', {'mix': core.read_json(self.project.studio / 'meter.json')['mix'], 'say': ['x'], 'sfx': []})
        self.assertFalse(self.project.loudness()['old'])
        state = self.project.state()
        for change in ({'audio': [{'asset': 'sfx:thump', 'at': 1, 'volume': -6}]}, {'clips': [['s02', 0, None]]}):          # 改聲音、改剪接：數字標成舊的
            self.assertNotEqual(self.project.mix_mark({**state, **change}), self.project.mix_mark(state))
        self.assertEqual(self.project.mix_mark({**state, 'burn': False}), self.project.mix_mark(state))                      # 不影響聲音的不算
        plan = core.read_json(self.project.studio / 'segments.json')
        self.assertEqual(plan['final']['clips'], [['s02', 0, 120, 1.0], ['s01', 0, 120, 1.0]])
        self.assertEqual(plan['final']['events'], [[0, 120, '原字幕二', []], [120, 240, '原字幕一', []]])
        self.assertTrue(plan['final']['out'].endswith('body.next.mp4'))
        self.assertEqual([name for name, _, _ in self.project.plan_render('py', True)[0]], ['重做改到的段落'])
        self.assertIsNone(core.read_json(self.project.studio / 'segments.json')['final'])
        self.project.save({'sfx': {'s01': ''}})
        self.assertEqual(self.project.plan_render('py')[0][0][0], '重做聲音')

    def test_reshaped_film_draws_screen_effects_after_cropping(self):
        """換直式：改臉改人畫在原片上（另留一份沒打碼的給取景），畫面特效和文字貼紙交給版型那一步畫。"""
        effects = [{'name': n, 'at': 1, 'dur': 2, 'strength': 1.0} for n in
                   ('face_mosaic', 'thin_border', 'push_in', 'sticker_arrow')]
        self.project.save({'fx': effects, 'output': {'ratio': '9:16'}})
        core.write_json(self.project.film / 'full.spec.json', {'chapters': ['#5 甲', '總結']})
        timeline = self.project.film / 'rank_full_cards.timeline.json'
        core.write_json(timeline, [dict(s, chapter=0, note='') for s in core.read_json(timeline)])
        (self.project.film / 'rank_full_cards.mp4').write_bytes(b'x')
        core.write_json(self.project.film / 'full.job.json', self.project.job)
        self.project.marks = lambda shots, job: {}
        self.project.plan_render('py')
        plan = core.read_json(self.project.studio / 'segments.json')['final']
        layout = core.read_json(self.project.studio / 'reframe.json')
        self.assertEqual([e['name'] for e in plan['fx']], ['face_mosaic'])
        self.assertEqual([e['name'] for e in layout['fx']], ['thin_border', 'push_in', 'sticker_arrow'])
        self.assertNotIn('content', layout)
        self.assertEqual(layout['detect'], plan['detect'])
        steps = self.project.plan_render('py')[0]                           # 有字幕：排版型之前先過遮擋閘門
        names = [name for name, _, _ in steps]
        self.assertEqual(names[-3:], ['量人物位置', '檢查字和素材有沒有蓋到人', '排版型、燒字幕'])
        measure, gate = steps[-3][1], steps[-2][1]
        self.assertEqual(measure[-2], '--clean')
        self.assertEqual((gate[3], gate[gate.index('--clean') + 1]), ('studio', measure[-1]))
        self.assertTrue({'--fix', '--apply'} <= set(gate))
        with mock.patch.dict(os.environ, {'BEATCUT_COVER_GATE': 'off'}):
            off = self.project.plan_render('py')[0]
            self.assertNotIn('量人物位置', [name for name, _, _ in off])
            skipped = [cmd for name, cmd, _ in off if 'BEATCUT_COVER_GATE=off' in name]      # 關掉要留痕，不能悄悄略過
            self.assertEqual(len(skipped), 1)
            self.assertEqual(skipped[0][3], 'skipped')
        text_only = core.read_json(self.project.studio / 'reframe.json')
        text_only.update(events=[], overlays=[], fx=[{'name': 'text_white_edge', 'f0': 0, 'f1': 30, 'text': '字'}])
        self.assertTrue(core.gate_needed(text_only))                          # 只有文字特效也要過閘門
        text_only['fx'] = [{'name': 'push_in', 'f0': 0, 'f1': 30}]
        self.assertFalse(core.gate_needed(text_only))
        self.project.save({'fx': effects})                                  # 16:9 原版面照舊：全部畫在分段那一步
        self.project.plan_render('py')
        plan = core.read_json(self.project.studio / 'segments.json')['final']
        self.assertEqual((len(plan['fx']), 'detect' in plan), (4, False))
        self.project.save({'fx': effects, 'output': {'height': 720}})       # 16:9 只改解析度：一樣先過閘門，縮放放最後
        names = [name for name, _, _ in self.project.plan_render('py')[0]]
        self.assertEqual((names[:2], names[-1]), (['量人物位置（原版面）', '檢查字和素材有沒有蓋到人'], '改比例與解析度'))

    def plain_project(self, **state):
        """16:9 原版面的剪輯台專案（小片，不出片，只看出片計畫）。"""
        self.project.save(state)
        core.write_json(self.project.film / 'full.spec.json', {'chapters': ['#5 甲', '總結']})
        timeline = self.project.film / 'rank_full_cards.timeline.json'
        core.write_json(timeline, [dict(s, chapter=0, note='') for s in core.read_json(timeline)])
        (self.project.film / 'rank_full_cards.mp4').write_bytes(b'x')
        core.write_json(self.project.film / 'full.job.json', self.project.job)
        self.project.marks = lambda shots, job: {}
        return self.project

    def test_every_export_entry_is_gated_or_explicitly_not_an_export(self):
        """每個出片入口各一條。入口＝plan_render 的四種走法；預覽小片不是出片。"""
        gate = ['量人物位置（原版面）', '檢查字和素材有沒有蓋到人']
        names = lambda p, prepare=False: [name for name, _, _ in p.plan_render('py', prepare)[0]]
        # 入口 1：原版面＋字幕（預設就有字幕）
        p = self.plain_project()
        got = p.plan_render('py')[0]
        self.assertEqual([n for n, _, _ in got][:3], gate + ['重做改到的段落'])
        clean = core.read_json(p.studio / 'segments.clean.json')
        final = core.read_json(p.studio / 'segments.json')['final']
        self.assertIsNone(clean['final'])
        self.assertEqual((clean['clean']['clips'], clean['clean']['out']), (final['clips'], str(p.studio / 'cover.clean.mp4')))
        check = got[1][1]
        self.assertEqual((check[3], check[check.index('--clean') + 1]), ('plain', clean['clean']['out']))
        self.assertTrue({'--fix', '--apply'} <= set(check))
        # 入口 2：只有疊加素材（關字幕）
        p = self.plain_project(burn=False, overlays=[{'asset': 'logo.png', 'at': 0, 'dur': 1, 'mode': 'corner'}])
        self.assertEqual(names(p)[:2], gate)
        # 入口 3：只有文字特效（沒字幕、沒素材）
        p = self.plain_project(burn=False, fx=[{'name': 'text_white_edge', 'at': 0, 'dur': 1, 'strength': 1.0}])
        self.assertEqual(names(p)[:2], gate)
        # 入口 4：16:9 只改解析度 → 前面兩步是閘門、最後是縮放（見 reshaped 測試）
        p = self.plain_project(output={'height': 720})
        self.assertEqual((names(p)[:2], names(p)[-1]), (gate, '改比例與解析度'))
        # 沒有任何會蓋人的層：沒東西可檢查，不跑閘門（不是豁免）
        p = self.plain_project(burn=False, fx=[{'name': 'push_in', 'at': 0, 'dur': 1, 'strength': 1.0}])
        self.assertNotIn(gate[0], names(p))
        # 關閘門：留痕，放在畫面分段之前；不再有 plain 檢查
        p = self.plain_project()
        with mock.patch.dict(os.environ, {'BEATCUT_COVER_GATE': 'off'}):
            got = p.plan_render('py')[0]
        self.assertEqual(got[0][0], '遮擋閘門已關（BEATCUT_COVER_GATE=off）')
        self.assertEqual((got[0][1][3], got[1][0]), ('skipped', '重做改到的段落'))
        # 預覽小片（prepare）不是交付：沒有字幕與素材，不跑閘門
        p = self.plain_project()
        self.assertEqual(names(p, True), ['重做改到的段落'])

    def test_clean_pass_builds_a_film_with_motion_but_no_captions_overlays_or_text(self):
        """原版面閘門的乾淨版：真的合成兩個單元（1 秒＋1 秒），只留鏡頭動作；格數對、位置上沒有字幕帶的亮點。"""
        root = Path(self.dir.name)
        shots = [{'id': 's01', 'frame0': 0, 'frames': 30, 'chapter': 0, 'note': ''}, {'id': 's02', 'frame0': 30, 'frames': 30, 'chapter': 0, 'note': ''}]
        for name, content in (('spec', {'chapters': ['章']}), ('job', {}), ('timeline', shots), ('cards', {'s01': {'title': 'a'}, 's02': {'title': 'b'}})):
            core.write_json(root / f'{name}.json', content)

        def gray(drawer, unit, out):                                           # 不畫圖卡：直接放一段灰色底
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c=0x303030:s=1920x1080:r={segments.FPS}:d={unit["len"] / segments.FPS}',
                            *segments.ENCODE, str(out)], check=True, timeout=120)
        out = root / 'cover.clean.mp4'
        plan = {'spec': str(root / 'spec.json'), 'job': str(root / 'job.json'), 'timeline': str(root / 'timeline.json'), 'cards': str(root / 'cards.json'),
                'footage': [], 'cache': str(root / 'cache'), 'audio': str(root / 'none.mp4'), 'preview': None, 'final': None, 'adjust': {}, 'look': {},
                'freeze': [], 'substyle': None,
                'clean': {'out': str(out), 'clips': [['s01', 0, 30, 1.0], ['s02', 0, 30, 1.0]],
                          'fx': [{'name': 'text_white_edge', 'f0': 0, 'f1': 60, 'text': '重點'}, {'name': 'face_mosaic', 'f0': 0, 'f1': 60}, {'name': 'push_in', 'f0': 10, 'f1': 50, 'strength': 1.0}]}}
        with mock.patch.object(segments, 'Drawer', lambda *args: None), mock.patch.object(segments, 'draw_clean', gray):
            segments.build(plan)
        self.assertEqual(assemble.frame_count(out), 60)
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(out), '-vf', 'select=eq(n\\,10)', '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                             capture_output=True, check=True, timeout=60).stdout
        frame = np.frombuffer(raw, np.uint8).reshape(1080, 1920, 3).astype(int)
        self.assertLess(frame.max() - frame.min(), 24)                         # 純灰底：沒有字幕、素材、文字、馬賽克

    def test_a_failing_gate_stops_the_export_before_any_later_step(self):
        """閘門非零結束碼（不過 6、輸入錯 2、讀不到 3）一律不往下：後面的步驟不跑、不產出成片。"""
        for code in (6, 2, 3):
            marker = Path(self.dir.name) / f'later{code}.txt'
            steps = [('遮擋閘門', [sys.executable, '-c', f'import sys; print("ERROR COVER_GATE"); sys.exit({code})'], None),
                     ('燒字幕', [sys.executable, '-c', f'open({str(marker)!r}, "w").write("x")'], None)]
            self.project.plans = {}
            render = server.Render(self.project)
            with mock.patch.object(self.project, 'plan_render', lambda *a: (steps, {})), \
                    mock.patch.object(render, 'shed', lambda command, logs, env=None: render.stream(command, logs, env)), \
                    mock.patch.object(render, 'check_memory'), mock.patch.object(self.project, 'finish_render') as finish:
                self.project.studio.mkdir(parents=True, exist_ok=True)
                with self.assertRaises(RuntimeError, msg=code):
                    render.once(False)
            self.assertFalse(marker.exists(), code)
            finish.assert_not_called()

    def test_kit_gap_makes_the_three_sound_tests_skip_not_error(self):
        some = sorted(core.sfxkit.sounds())[:1]
        with mock.patch.object(core.sfxkit, 'sounds', lambda: {k: {} for k in some}):
            self.assertTrue(kit_missing())
            result = unittest.TestResult()
            for name in ('test_templates_only_use_things_that_exist', 'test_combos_and_transition_sounds_exist', 'test_mcp_routes_edit_through_the_same_rules'):
                StudioTest(name).run(result)
        self.assertEqual((len(result.errors), len(result.failures), len(result.skipped)), (0, 0, 3))

    def test_corner_overlay_width_follows_scale_in_the_plain_path(self):
        chains = segments.overlay_chain([{'at': 0, 'dur': 1, 'kind': 'image', 'path': 'a.png', 'mode': 'corner', 'scale': 0.25}], 0, 1.0, 1, 'v0')[1]
        self.assertIn('scale=480:-2', chains[0])
        chains = segments.overlay_chain([{'at': 0, 'dur': 1, 'kind': 'image', 'path': 'a.png', 'mode': 'corner'}], 0, 1.0, 1, 'v0')[1]
        self.assertIn('scale=520:-2', chains[0])

    def test_only_the_edited_shot_and_its_neighbour_get_new_keys(self):
        shots = [{'id': f's0{n}', 'frame0': (n - 1) * 90, 'frames': 90, 'chapter': 0} for n in (1, 2, 3)]
        units = core.Project.units(None, shots)
        cards = {s['id']: {'title': s['id']} for s in shots}
        before = segments.clean_keys(units, shots, cards, ['章'])
        after = segments.clean_keys(units, shots, dict(cards, s01={'title': '改'}), ['章'])
        self.assertEqual([u for u in before if before[u] != after[u]], ['s01', 's02'])      # s02 開頭轉場看得到 s01
        shots[1]['chapter'] = 1                                             # 換章就看不到了
        before = segments.clean_keys(units, shots, cards, ['章'])
        after = segments.clean_keys(units, shots, dict(cards, s01={'title': '改'}), ['章'])
        self.assertEqual([u for u in before if before[u] != after[u]], ['s01'])

    @needs_kit
    def test_mcp_routes_edit_through_the_same_rules(self):
        units = self.project.units()
        state = json.loads(json.dumps(core.EMPTY))
        data = {'units': units, 'quiet': {'s01': [[30, 60]]}, 'fps': 30, 'shots': [{'id': 's01', 'sub': '原字幕一'}],
                'effects': fx.catalog(), 'templates': fx.templates()}

        def server(path, body=None, since=None):
            if path == '/api/project':
                saved, rev = self.project.snapshot()
                return dict(data, state=saved, rev=rev)
            return self.project.commit(body, since)
        mcp_server.request, mcp_server.undo_stack[:] = server, []
        mcp_server.tool_edit({'action': 'subtitle', 'args': {'shot': 's01', 'text': '助理改的'}})
        out = mcp_server.tool_edit({'action': 'trim_silence'})
        self.assertEqual((out['subtitles_changed'], out['clips'], out['seconds']), (['s01'], 3, 7.0))
        mcp_server.tool_edit({'action': 'undo'})
        self.assertEqual(self.project.state()['clips'], [])
        mcp_server.tool_edit({'action': 'trim_silence'})                    # 助理改完，使用者在頁面上又改字幕
        mine, rev = self.project.snapshot()
        self.project.commit(dict(mine, titles=dict(mine['titles'], s01='使用者後來改的')), rev)
        mcp_server.tool_edit({'action': 'undo'})                            # 只退助理自己的那一步
        self.assertEqual((self.project.state()['clips'], self.project.state()['titles']['s01']), ([], '使用者後來改的'))
        for bad in ({'action': 'nope'}, {'action': 'card', 'args': {}}, {'action': 'speed', 'args': {'speed': 9}}):
            with self.assertRaises(ValueError, msg=bad):
                mcp_server.tool_edit(bad)
        listing = mcp_server.handle({'id': 1, 'method': 'tools/list'})['result']['tools']
        self.assertEqual([t['name'] for t in listing], ['studio_read', 'studio_edit', 'studio_render', 'studio_check'])
        self.assertEqual(set(mcp_server.tool_read({'what': 'routes'})), set(mcp_server.ROUTES))
        for key in registry.TEMPLATES:                                      # 每個模板套上去都過得了伺服器檢查
            out = mcp_server.tool_edit({'action': 'template', 'args': {'name': key, 'at': 4.5}})
            self.assertTrue(out['fx'], key)
            mcp_server.tool_edit({'action': 'undo'})
        out = mcp_server.tool_edit({'action': 'fx_add', 'args': {'name': 'text_gold_grad', 'at': 1, 'fields': {'text': '助理的字'}}})
        out = mcp_server.tool_edit({'action': 'fx_update', 'args': {'index': 0, 'fields': {'size': 90}}})
        self.assertEqual((out['fx'][0]['text'], out['fx'][0]['size']), ('助理的字', 90.0))
        out = mcp_server.tool_edit({'action': 'look', 'args': {'unit': 's01', 'values': {'reverse': True}}})
        self.assertEqual(out['look'], {'s01': {'reverse': True}})
        with self.assertRaises(ValueError):
            mcp_server.tool_edit({'action': 'fx_update', 'args': {'index': 0, 'fields': {'nope': 1}}})

    def test_export_pressed_during_preview_update_is_queued(self):
        render, ran = server.Render(self.project), []

        def once(prepare):
            ran.append(prepare)
            if len(ran) == 1:
                render.start(False)                       # 更新預覽途中按出片
                render.refresh()                          # 又改了一下
                with self.assertRaises(ValueError):
                    render.start(True)
            return 'ok'
        render.once = once
        self.project.stale = lambda: False
        render.status['running'] = True
        render.preview_only = True
        render.run(True)
        self.assertEqual(ran, [True, False])
        self.assertEqual((render.status['running'], render.status['ok']), (False, True))

    def test_effects_follow_their_clip_and_reject_unknown_names(self):
        saved = self.project.save({'clips': [['s01', 0, None], ['s02', 0, None]],
                                   'fx': [{'name': 'flash', 'at': 1, 'dur': 0.5, 'strength': 0.5},
                                          {'name': 'dissolve', 'on': ['s02', 0], 'dur': 0.5},
                                          {'name': 'wipe', 'on': ['s01', 0]}]})       # 第一段前面沒東西
        self.assertEqual([x['name'] for x in saved['fx']], ['flash', 'dissolve'])
        units = self.project.units()
        frames = core.fx_frames(core.resolve_clips(units, saved['clips']), saved['fx'])
        self.assertEqual([(x['f0'], x['f1']) for x in frames], [(30, 45), (120, 135)])
        swapped = core.resolve_clips(units, [['s02', 0, None], ['s01', 0, None]])
        self.assertEqual(core.transition_clip(swapped, ['s02', 0]), None)             # 移到最前面就沒有轉場
        with self.assertRaises(ValueError):
            self.project.save({'fx': [{'name': 'nope', 'at': 0}]})
        self.assertEqual({r['kind'] for r in fx.catalog()}, set(registry.KINDS))

    def test_effect_window_changes_only_its_own_frames_and_avoids_people(self):
        base = np.full((1080, 1920, 3), 40, np.uint8)

        class Fake(fx.People):
            def faces(self, frame):
                return []

            def matte(self, frame):
                mask = np.zeros(frame.shape[:2], np.float32)
                mask[:, 960:] = 1                                   # 右半邊當作人
                return mask
        item = [{'name': 'invert_flash', 'f0': 1, 'f1': 3, 'strength': 1}]
        out = list(fx.process(iter([base] * 4), item, {}, True, Fake()))
        self.assertTrue(np.array_equal(out[0], base) and np.array_equal(out[3], base))
        self.assertGreater(int(out[1][500, 200, 0]), 100)           # 背景有套
        self.assertEqual(int(out[1][500, 1500, 0]), 40)             # 人身上不套
        card = list(fx.process(iter([base] * 4), item, {}, False, Fake()))
        self.assertGreater(int(card[1][500, 1500, 0]), 100)         # 字卡沒有人：整個畫面套
        punch = registry.ENTRIES['punch_zoom']
        self.assertEqual(fx.safe_strength(punch, 1.0, [(0, 0, 100, 100)], (1920, 1080)), 0.0)          # 臉貼邊：不推

    def test_every_entry_has_a_use_note_and_a_thumbnail_that_changes(self):
        import cv2
        self.assertEqual(registry.FAILED, {})                                   # 每支外掛都載得起來
        for row in fx.catalog():
            self.assertTrue(row['use'] and row['name'] != row['key'], row['key'])
            strip = cv2.imdecode(np.frombuffer(fx.thumb(row['key']), np.uint8), cv2.IMREAD_COLOR).astype(np.int16)
            self.assertEqual(strip.shape, (90, 160 * (fx.THUMB_FRAMES + 1), 3), row['key'])
            tiles = np.hsplit(strip, fx.THUMB_FRAMES + 1)[1:]
            plain = cv2.resize(fx.sample_picture(), (160, 90), interpolation=cv2.INTER_AREA)[..., ::-1].astype(np.int16)
            moved = max(np.abs(t - tiles[0]).mean() for t in tiles)
            self.assertTrue(moved > 0.3 or max(np.abs(t - plain).mean() for t in tiles) > 2.0, row['key'])     # 會動，或跟原圖不一樣
        with self.assertRaises(ValueError):
            fx.thumb('nothing')

    def test_kinetic_text_keeps_moving_and_shows_in_the_preview(self):
        import cv2
        import _element
        def shot(name, i, n=90, **item):
            c = registry.Ctx(dict(item, name=name, f0=0, f1=n), i, n)
            layer, x0, y0 = registry.ENTRIES[name]['fn'](c)
            canvas = np.zeros((1080, 1920, 4), np.int16)
            canvas[y0:y0 + layer.shape[0], x0:x0 + layer.shape[1]] = layer[:1080 - y0, :1920 - x0]
            return canvas
        def steps_that_move(name, **item):                       # 進場（半秒）之後還有幾段在變
            frames = [shot(name, i, **item) for i in range(15, 75, 4)]
            return sum(int((np.abs(a - b).max(axis=2) > 24).sum()) > 500 for a, b in zip(frames, frames[1:]))
        looping = {'shake', 'wave', 'bounce', 'blink', 'pulse', 'grow', 'punch', 'heartbeat', 'swing', 'jelly', 'flip',
                   'shine', 'rainbow', 'neon', 'glitch'}
        for anim, label in _element.ANIMS:
            if anim in looping:
                self.assertGreaterEqual(steps_that_move('text_move_blink', anim=anim, text='測試AB', style='white_edge'), 4, label)
        self.assertEqual(steps_that_move('text_move_blink', anim='none', text='測試AB'), 0)
        fast = shot('text_move_pulse', 30, text='甲', tempo=2.0)            # 速度 2 倍＝原速兩倍時間點的樣子
        self.assertTrue(np.array_equal(fast, shot('text_move_pulse', 60, n=120, text='甲')))
        self.assertFalse(np.array_equal(fast, shot('text_move_pulse', 30, text='甲', tempo=0.5)))
        moving = [k for k in registry.ENTRIES if k.startswith('text_move_')]
        self.assertGreaterEqual(len(moving), 12)
        for name in moving:                                      # 左側「動態字」點下去就是會動的
            if not name.endswith('typewriter'):
                self.assertGreaterEqual(steps_that_move(name), 4, name)
        for name, entry in registry.ENTRIES.items():             # 每個文字、貼紙在預覽畫面都有逐格圖
            if entry['kind'] != 'element':
                continue
            data, info = fx.element_strip(name, {}, 2.0)
            sheet = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
            box = info['box']
            self.assertEqual(info['frames'], 30, name)
            self.assertEqual(sheet.shape[2], 4, name)
            self.assertAlmostEqual(sheet.shape[1] / info['cols'], (box[2] - box[0]) * fx.PLAY_SCALE, delta=2, msg=name)
            self.assertGreater(int(sheet[..., 3].max()), 200, name)
        still = fx.element_image('text_move_pulse', {'text': '甲'})
        self.assertEqual(still[1], fx.element_image('text_move_pulse', {'text': '甲', 'anim': 'none'})[1])   # 停住的位置不受動畫影響
        with self.assertRaises(ValueError):
            fx.element_strip('glow', {}, 2.0)

    def test_social_templates_carry_music_from_the_library_only(self):
        rows = {t['key']: t for t in fx.templates()}
        for t in rows.values():                                  # 內建模板不指定配樂：別人的電腦沒有那首
            self.assertFalse(t.get('music'), t['key'])
        for t in rows.values():                                  # 模板裡的項目都存在、參數都過得了檢查
            for item in t['items']:
                if 'sound' in item:                       # 聲音項目由 test_templates_only_use_things_that_exist 檢查
                    continue
                entry = registry.ENTRIES[item['name']]
                params = {k: v for k, v in item.items() if k not in ('name', 'from', 'dur', 'join')}
                self.assertEqual(set(registry.clean_fields(entry, params)), set(params), (t['key'], item['name']))
        library = Path(self.dir.name) / 'library'
        (library / 'a').mkdir(parents=True)
        (library / 'a' / '歌.wav').write_bytes(b'RIFF')
        (Path(self.dir.name) / 'outside.wav').write_bytes(b'RIFF')
        old, core.MUSIC_LIBRARY = core.MUSIC_LIBRARY, library
        try:
            self.assertEqual(self.project.add_music('a/歌.wav'), '歌.wav')
            self.assertTrue((self.project.assets / '歌.wav').is_file())
            for bad in ('../outside.wav', 'a/沒有.wav', '/etc/hosts'):
                with self.assertRaises(ValueError):
                    self.project.add_music(bad)
        finally:
            core.MUSIC_LIBRARY = old

    def test_two_requests_can_look_for_faces_at_once(self):
        import concurrent.futures
        watcher = fx.People()
        shots = [np.full((h, w, 3), 80, np.uint8) for w, h in ((1920, 1080), (1080, 1920), (1280, 720)) * 8]
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            self.assertEqual(list(pool.map(watcher.faces, shots)), [[]] * len(shots))

    def test_light_and_retro_effects_are_alive(self):
        frame = np.full((180, 320, 3), 40, np.uint8)
        frame[40:140, 60:260] = 235
        frame[80:100, 120:200] = (240, 80, 60)
        for label in ('光暈', '漏光', '掃描線', '色散', '放射色散'):
            name = next(k for k, e in registry.ENTRIES.items() if e['name'] == label)
            shots = [registry.ENTRIES[name]['fn'](frame.copy(), registry.Ctx({'name': name}, i, 90)).astype(np.int16)
                     for i in range(0, 48, 3)]
            self.assertGreater(max(np.abs(a - b).max() for a, b in zip(shots, shots[1:])), 12, label)

    def test_every_transition_and_effect_keeps_its_promise(self):
        import cv2
        a = cv2.resize(fx.sample_picture(), (1920, 1080))
        b = cv2.resize(fx.sample_picture(True), (1920, 1080))
        a.setflags(write=False)
        b.setflags(write=False)
        mask = np.zeros((1080, 1920), np.float32)
        mask[300:1080, 800:1100] = 1
        face = [(880.0, 350.0, 1020.0, 520.0)]
        for key, entry in registry.ENTRIES.items():
            if entry['kind'] == 'transition':                                   # 頭尾就是前後兩個畫面
                for t, want in ((0.0, a), (1.0, b)):
                    out = entry['fn'](a, b, t, registry.Ctx({'name': key}, 0, 10, t))
                    self.assertLess(np.abs(out.astype(int) - want).mean(), 1.0, (key, t))
                continue
            item = {'name': key, 'f0': 0, 'f1': 60, 'strength': 1.0}
            for i in (2, 30):
                out = fx.apply_item(a, item, i, None, mask, face if entry['kind'] != 'overlay' else [], {}, True)
                self.assertEqual((out.shape, out.dtype), (a.shape, np.uint8), key)
                if entry['kind'] == 'overlay' and entry['cover'] in ('background', 'person'):    # 避開整個人
                    self.assertLessEqual(np.abs(out[320:1060, 820:1080].astype(int) - a[320:1060, 820:1080]).max(), 1, key)
                if entry['kind'] == 'element':                                  # 文字、貼紙不蓋臉
                    self.assertLessEqual(np.abs(out[380:490, 900:1000].astype(int) - a[380:490, 900:1000]).max(), 1, key)

    def test_face_effects_change_only_what_they_say(self):
        a, mask, marks = fx.sample_face()
        a.setflags(write=False)

        def run(name, strength=1.0, seen=marks, **extra):
            item = dict({'name': name, 'f0': 0, 'f1': 60, 'strength': strength}, **extra)
            return fx.apply_item(a, item, 30, None, mask, [], {}, True, seen)

        def moved(out, box):
            x0, y0, x1, y1 = box
            return int((np.abs(out[y0:y1, x0:x1].astype(int) - a[y0:y1, x0:x1]).max(axis=2) > 8).sum())

        corner = (0, 0, 120, 60)
        for name in ('face_lens', 'eye_apart', 'big_mouth', 'face_mosaic', 'good_look', 'face_punch'):
            self.assertIs(run(name, seen=()), a, name)                                       # 沒偵測到臉就原樣
        self.assertIs(fx.apply_item(a, {'name': 'lens_dof', 'f0': 0, 'f1': 60}, 30, None, None, [], {}), a)   # 沒有人就不虛化
        for name in ('face_lens', 'eye_apart', 'big_mouth', 'face_mosaic', 'good_look'):
            self.assertEqual(moved(run(name), corner), 0, name)                              # 只動臉附近
            self.assertGreater(moved(run(name), (240, 62, 400, 268)), 100, name)
        for name in ('eye_apart', 'big_mouth'):                                              # 最低強度也看得出是搞怪
            self.assertGreater(moved(run(name, strength=0.1), (240, 62, 400, 268)), 300, name)
        hidden = run('face_mosaic', strength=0.1)
        self.assertGreater(np.abs(hidden[140:160, 282:302].astype(int) - a[140:160, 282:302]).mean(), 20)   # 低強度也不透出眼睛
        self.assertLessEqual(np.abs(run('lens_dof')[120:250, 270:370].astype(int) - a[120:250, 270:370]).max(), 1)
        self.assertGreater(moved(run('lens_dof'), (0, 280, 140, 360)), 100)                   # 背景有虛化
        self.assertEqual(moved(run('face_lens', target='back'), (290, 140, 350, 230)), 0)     # 只扭背景時臉不動

    def test_sound_kit_is_usable_on_the_audio_track(self):
        import sfxkit
        kit = sfxkit.listing()
        if not kit['sounds']:
            self.skipTest('這台沒有音效包')
        self.assertEqual(len(kit['sounds']), len({s['name'] for s in kit['sounds']}))          # 中文名不重複
        for title, ids in sfxkit.MOMENTS:
            for sound_id in ids.split():
                self.assertTrue(sfxkit.path(sound_id).is_file(), (title, sound_id))           # 情境表列的都真的有
        for s in kit['sounds']:
            self.assertTrue(-40 <= s['db'] <= 6, s['id'])
        with self.assertRaises(ValueError):
            sfxkit.path('../sounds')
        state = dict(self.project.state(), audio=[{'asset': 'kit:whoosh-fast-hard', 'at': 0.0, 'volume': -4}])
        command = core.compose_command(self.project, state, self.project.studio / 'a.mp4', self.project.studio / 'b.mp4')
        chain = command[command.index('-filter_complex') + 1]
        self.assertIn('atrim=start=0.092', chain)                                              # 片頭放不下：剪頭不延後
        state['audio'][0]['at'] = 2.0
        chain = (c := core.compose_command(self.project, state, self.project.studio / 'a.mp4', self.project.studio / 'b.mp4'))[c.index('-filter_complex') + 1]
        self.assertIn('adelay=1908|1908', chain)                                               # 撞點 2.0 秒，提早 0.092 秒開始

    def test_face_and_person_edits_travel_with_every_move(self):
        """打碼／換背景疊鏡頭、分屏、轉場：結果必須等於「先改好原畫面，再做那個動作」，清單順序不影響。"""
        frames = [np.random.default_rng(i).integers(0, 255, (360, 640, 3), np.uint8) for i in range(6)]
        before = np.random.default_rng(99).integers(0, 255, (360, 640, 3), np.uint8)

        def item(name):
            return {'name': name, 'f0': 0, 'f1': 6, 'strength': 1.0}

        def run(items, source, anchor):
            anchors = {i: anchor for i, x in enumerate(items) if fx.kind(x['name']) == 'transition'}
            return list(fx.process(iter(source), items, anchors, True, OneFace()))
        for edit in ('face_mosaic', 'bg_black', 'bg_white'):
            done = run([item(edit)], frames, before)
            done_before = run([item(edit)], [before], before)[0]
            self.assertFalse(np.array_equal(done[0], frames[0]), edit)
            for move in ('split2', 'split4', 'pan_left', 'push_in', 'face_punch', 'slide_left', 'dissolve', 'zoom_in', 'mirror'):
                want = run([item(move)], done, done_before)
                for order in ([item(edit), item(move)], [item(move), item(edit)]):
                    got = run(order, frames, before)
                    for i in range(6):
                        self.assertTrue(np.array_equal(got[i], want[i]), (edit, move, i))

    def test_text_and_stickers_step_aside_1(self):
        self.step_aside(0)

    def test_text_and_stickers_step_aside_2(self):
        self.step_aside(1)

    def test_text_and_stickers_step_aside_3(self):
        self.step_aside(2)

    def test_text_and_stickers_step_aside_4(self):
        self.step_aside(3)

    def step_aside(self, part):
        """每一個文字和貼紙都要整個讓開臉；項目多，分四份好同時跑，合起來就是全部。"""
        card = np.full((1080, 1920, 3), 40, np.uint8)

        class Nobody(OneFace):
            def faces(self, frame):
                return []
        face = fxlib.face_mask(card.shape[:2], [OneFace.BOX], 1.0, 0.15)
        for row in [r for r in fx.catalog() if r['kind'] == 'element'][part::4]:
            item = dict({f['key']: f['default'] for f in row['fields']}, name=row['key'], f0=0, f1=90, strength=1.0)   # 剛拖進來的樣子
            free = list(fx.process(iter([card] * 61), [item], {}, False, Nobody()))[60]
            beside = list(fx.process(iter([card] * 61), [item], {}, True, OneFace()))[60]
            seen = int((free != card).any(axis=2).sum())
            kept = int((beside != card).any(axis=2).sum())
            self.assertGreater(kept, seen * 0.97, row['key'])                                     # 整個都還看得到
            self.assertFalse(((beside != card).any(axis=2) & (face > 0.99)).any(), row['key'])     # 臉上一點都沒蓋
            box = fx.element_strip(row['key'], item, 3.0, [OneFace.BOX])[1]['box']                  # 預覽和出片同一個位置
            ys, xs = np.nonzero((beside != card).any(axis=2))
            self.assertTrue(box[0] - 2 <= xs.min() and xs.max() <= box[2] + 2 and box[1] - 2 <= ys.min() and ys.max() <= box[3] + 2,
                            (row['key'], box, xs.min(), ys.min(), xs.max(), ys.max()))

    def test_a_title_keeps_one_place_across_segments(self):
        """跨切點的字：分段算圖前就定位一次，每段拿到同一個位置，而且避開整段出現過的臉。"""
        item = {'name': 'text_gold_edge', 'f0': 30, 'f1': 120, 'strength': 1.0}
        item.update({f['key']: f['default'] for f in registry.ENTRIES['text_gold_edge']['fields']})
        clips = [['a', 0, 60, 1.0], ['b', 0, 90, 1.0]]
        seen = []
        real = fx.faces_at
        fx.faces_at = lambda path, stamp, seconds: seen.append((Path(path).name, round(seconds, 2))) or (
            (OneFace.BOX,) if Path(path).name == 'b' else ())
        try:
            (self.project.studio / 'a').write_bytes(b'a'), (self.project.studio / 'b').write_bytes(b'b')
            placed = segments.place_elements([item], clips, lambda name, index: (self.project.studio / name, '', index))
        finally:
            fx.faces_at = real
        self.assertEqual(seen, [('a', 1.0), ('a', 1.5), ('b', 0.0), ('b', 0.5), ('b', 1.0), ('b', 1.5)])
        self.assertNotEqual(placed[0]['spot'], [0, 0])                      # 臉只在第二段出現，第一段就先讓開
        card = np.full((1080, 1920, 3), 40, np.uint8)
        parts = [segments.local_fx(placed, at, n)[0] for at, n in ((0, 60), (60, 90))]
        ends = [list(fx.process(iter([card] * n), [part], {}, False, people))[i] for part, n, i, people in
                ((parts[0], 60, 59, self._nobody()), (parts[1], 90, 0, OneFace()))]
        boxes = [np.argwhere((e != card).any(axis=2)).min(axis=0).tolist() for e in ends]
        self.assertLessEqual(max(abs(a - b) for a, b in zip(*boxes)), 6, boxes)

    @staticmethod
    def _nobody():
        class Nobody(OneFace):
            def faces(self, frame):
                return []
        return Nobody()

    def test_fade_out_ends_where_the_sound_is_heard_to_end(self):
        real = core.duration
        core.duration = lambda path: 60.0                                   # 配樂比片子長
        try:
            state = dict(self.project.state(), audio=[{'asset': 'bgm.wav', 'at': 2.0, 'volume': 0, 'fade_out': 2}])
            command = core.compose_command(self.project, state, self.project.studio / 'a.mp4', self.project.studio / 'b.mp4')
        finally:
            core.duration = real
        total = self.project.length(state.get('clips', []), state)
        self.assertIn(f'afade=t=out:st={total - 2.0 - 2.0:.3f}:d=2', command[command.index('-filter_complex') + 1])

    def test_sound_can_play_only_its_first_seconds(self):
        real = core.duration
        core.duration = lambda path: 60.0
        try:
            def chain(**item):
                state = dict(self.project.state(), audio=[{'asset': 'bgm.wav', 'at': 2.0, 'volume': 0, **item}])
                command = core.compose_command(self.project, state, self.project.studio / 'a.mp4', self.project.studio / 'b.mp4')
                return command[command.index('-filter_complex') + 1]
            self.assertNotIn('atrim', chain())                              # 沒寫＝整個放完
            self.assertIn('atrim=duration=1.500,asetpts=PTS-STARTPTS,afade=t=out:st=1.250:d=0.250', chain(dur=1.5))      # 收尾輕輕淡掉
            faded = chain(dur=1.5, fade_out=1)                              # 自己設了淡出：照他的，收在剪短後的結尾
            self.assertIn('afade=t=out:st=0.500:d=1', faded)
            self.assertEqual(faded.count('afade'), 1)
            self.assertNotIn('atrim', chain(dur=90))                        # 比聲音本身還長＝整個放完
        finally:
            core.duration = real
        kept = self.project.save({'audio': [{'asset': 'sfx:thump', 'at': 1, 'dur': 0.5}, {'asset': 'sfx:thump', 'at': 2}]})['audio']
        self.assertEqual((kept[0]['dur'], 'dur' in kept[1]), (0.5, False))
        with self.assertRaises(ValueError):
            self.project.save({'audio': [{'asset': 'sfx:thump', 'at': 1, 'dur': -1}]})

    def test_long_titles_shrink_to_fit(self):
        png, box = fx.element_image('text_gold_edge', {'text': '這是一個非常非常非常非常非常非常非常長的標題一定放不下' * 2, 'size': 200})
        self.assertTrue(box[0] >= -1 and box[2] <= 1921, box)

    def test_vertical_title_clears_the_hair_too(self):
        item = {f['key']: f['default'] for f in registry.ENTRIES['text_gold_edge']['fields']}
        item.update(name='text_gold_edge', text='標題', y=0.45)
        face = (230.0, 640.0, 850.0, 1500.0)                                # 直式大臉
        _, dy = fx.spot_for('text_gold_edge', item, [face], (1080, 1920))
        layer, _, y0 = fx.rest_layer(registry.ENTRIES['text_gold_edge'], item, (1080, 1920))
        bottom = y0 + dy + np.nonzero(layer[..., 3] > 5)[0].max()
        self.assertLess(bottom, face[1] - 0.3 * (face[3] - face[1]))

    def test_vertical_title_goes_to_the_saved_height(self):
        entry = registry.ENTRIES['text_gold_edge']
        item = {f['key']: f['default'] for f in entry['fields']}
        item.update(name='text_gold_edge', text='標題', y=0.45)
        face = (230.0, 640.0, 850.0, 1500.0)

        def centre(it, saved):
            dy = fx.spot_for('text_gold_edge', it, [face], (1080, 1920), saved)[1]
            layer, _, y0 = fx.rest_layer(entry, it, (1080, 1920))
            rows = np.nonzero(layer[..., 3].max(axis=1) > 38)[0]
            return (y0 + dy + (rows[0] + rows[-1]) / 2) / 1920
        for saved in (0.14, 0.17, 0.2):
            self.assertAlmostEqual(centre(item, saved), saved, delta=0.003)
        self.assertAlmostEqual(centre(dict(item, y=0.1), 0.2), 0.1, delta=0.02)       # 自己擺在沒壓到臉的地方就不動
        path = self.project.studio / 'portrait.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"title_y": 0.19}', encoding='utf-8')
        self.assertEqual(layouts.title_height(path), 0.19)
        path.write_text('壞掉', encoding='utf-8')
        self.assertIsNone(layouts.title_height(path))

    def test_face_detector_keeps_the_picture_shape(self):
        """直式畫面硬壓成 640×360 會認不出臉（字就蓋在臉上）。"""
        seen = []

        class Spy:
            def setInputSize(self, size):
                self.size = size

            def detect(self, image):
                seen.append((self.size, image.shape[1], image.shape[0]))
                return 1, np.array([[image.shape[1] / 4, image.shape[0] / 4, image.shape[1] / 2, image.shape[0] / 2] + [0] * 11],
                                   np.float32)
        people = fx.People()
        people.detector = Spy()
        for width, height, small in ((1920, 1080, (640, 360)), (1080, 1920, (360, 640)), (1080, 1350, (512, 640))):
            box = people.faces(np.zeros((height, width, 3), np.uint8))[0]
            self.assertEqual(seen[-1], (small, *small))
            np.testing.assert_allclose(box, (width / 4, height / 4, width * 3 / 4, height * 3 / 4), atol=2)

    def test_tracked_face_is_smoothed_and_held(self):
        track = fx.Track()
        points = [(10, 10), (30, 10), (20, 20), (12, 30), (28, 30)]
        self.assertEqual(track.update([(0, 0, 40, 40)], [points])[0]['box'], (0, 0, 40, 40))
        self.assertEqual(track.update([(8, 0, 48, 40)], [points])[0]['box'], (4, 0, 44, 40))   # 小移動取一半
        for _ in range(fx.Track.HOLD):
            self.assertEqual(len(track.update([], [])), 1)                                     # 閃掉幾格先沿用
        self.assertEqual(track.update([], []), [])

    def test_camera_moves_never_show_an_edge(self):
        white = np.full((360, 640, 3), 255, np.uint8)
        for key, entry in registry.ENTRIES.items():
            if entry['group'] == '鏡頭動作' and entry['safe'] and key not in ('shake', 'punch_zoom', 'zoom_blur', 'push_in', 'rock'):
                for i in range(0, 90, 7):
                    out = entry['fn'](white, registry.Ctx({'name': key}, i, 90), 1.0)
                    self.assertGreaterEqual(int(out.min()), 250, (key, i))

    @needs_kit
    def test_templates_only_use_things_that_exist(self):
        for key, template in registry.TEMPLATES.items():
            for item in template['items']:
                if 'sound' in item:
                    kind, name = item['sound'].split(':', 1)
                    self.assertTrue(core.sfxkit.path(name).is_file() if kind == 'kit' else name in core.own_sfx.MAKERS, (key, item['sound']))
                    continue
                entry = registry.ENTRIES[item['name']]
                params = {k: v for k, v in item.items() if k not in ('name', 'from', 'dur', 'join')}
                self.assertEqual(registry.clean_fields(entry, params), params, (key, item['name']))
                self.assertEqual(bool(item.get('join')), entry['kind'] == 'transition', (key, item['name']))

    @needs_kit
    def test_combos_and_transition_sounds_exist(self):
        combos = [t for t in registry.TEMPLATES.values() if t['group'] == '常用組合']
        self.assertEqual(len(combos), 18)
        self.assertTrue(all(any('sound' in i for i in t['items']) for t in combos))
        voiced = {e['key']: e['sound'] for e in registry.catalog() if e['sound']}
        self.assertTrue(voiced and all(registry.ENTRIES[k]['kind'] == 'transition' for k in voiced))
        for asset in voiced.values():
            self.assertTrue(core.sfxkit.path(asset[4:]).is_file(), asset)

    def test_text_and_stickers_keep_their_settings(self):
        saved = self.project.save({'fx': [{'name': 'text_gold_grad', 'at': 1, 'dur': 2, 'text': '第一名', 'size': 90, 'x': 0.2},
                                          {'name': 'sticker_arrow', 'at': 1, 'dur': 2, 'colour': 'gold'}]})
        self.assertEqual((saved['fx'][0]['text'], saved['fx'][0]['size'], saved['fx'][0]['x']), ('第一名', 90.0, 0.2))
        frames = core.fx_frames(core.resolve_clips(self.project.units(), []), saved['fx'])
        self.assertEqual((frames[0]['text'], frames[1]['colour']), ('第一名', 'gold'))
        for bad in ({'x': 7}, {'font': 'nope'}, {'text': 'a' * 99}):
            with self.assertRaises(ValueError):
                self.project.save({'fx': [dict({'name': 'text_soft', 'at': 0, 'dur': 1}, **bad)]})
        data, box = fx.element_image('text_white_edge', {'text': '標題', 'y': 0.5})
        self.assertTrue(data.startswith(b'\x89PNG') and box[2] > box[0] and abs((box[1] + box[3]) / 2 - 540) < 2)
        for key, _ in fonts.available():                                        # 每個字型都畫得出中英文（缺字用黑體補）
            self.assertGreater(int(typeset.render('Ab龘排行', 'white_edge', key, 60)[..., 3].max()), 200, key)

    def test_styled_subtitles_stay_inside_the_band(self):
        import burn
        burn.LOOK = {'style': 'gold_grad', 'font': 'noto'}
        self.addCleanup(setattr, burn, 'LOOK', None)
        band = np.frombuffer(burn.strip('很長的一句字幕' * 5, ['字幕']), np.uint8).reshape(burn.BAND, 1920, 4)
        lit = np.argwhere(band[..., 3] > 40)
        self.assertTrue(len(lit) and lit[:, 1].min() > 20 and lit[:, 1].max() < 1900)

    def test_picture_tools_and_freeze_frames(self):
        root = Path(self.dir.name)
        source, out = root / 'ramp.mp4', root / 'out.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=1920x1080:r=30:d=4', *segments.ENCODE,
                        str(source)], check=True, timeout=120)
        pick = lambda path, i: fx.grab(path, i).astype(int)
        clipfx.render(source, out, {'reverse': True}, 120, segments.ENCODE)     # 兩段以上分段倒放
        self.assertEqual(assemble.frame_count(out), 120)
        for i in (0, 59, 60, 119):
            self.assertLess(np.abs(pick(out, i) - pick(source, 119 - i)).mean(), 4, i)
        clipfx.render(source, out, {'flip': True}, 120, segments.ENCODE)
        self.assertLess(np.abs(pick(out, 30) - pick(source, 30)[:, ::-1]).mean(), 4)
        clipfx.render(source, out, {'rotate': 90, 'zoom': 1.5}, 120, segments.ENCODE)
        self.assertEqual(fx.grab(out, 0).shape, (1080, 1920, 3))
        clipfx.freeze(source, 45, out, 40, segments.ENCODE)
        self.assertEqual(assemble.frame_count(out), 40)
        self.assertLess(np.abs(pick(out, 39) - pick(source, 45)).mean(), 4)

        saved = self.project.add_freeze('s01', 60, 1.0)
        self.assertEqual([c[0] for c in saved['clips']], ['s01', 'z:s01@60x30', 's01', 's02'])
        units = self.project.units_now(saved)
        self.assertEqual((units[-1]['len'], units[-1]['base'], units[-1]['shot']), (30, 240, 's01'))
        self.assertEqual(self.project.length(saved['clips'], saved), 9.0)
        events = core.sub_events(units, [[240, 270, 1.0]], {'s01': [[0, []], [50, ['字']]]}, {'s01': '原字幕一'})
        self.assertEqual(events, [[0, 30, '原字幕一', ['字']]])
        gone = self.project.save(dict(saved, clips=[['s01', 0, None], ['s02', 0, None]]))    # 時間軸上刪掉就不留
        self.assertEqual(gone['freeze'], [])
        kept = self.project.save({'look': {'s01': {'flip': True, 'zoom': 1.0}, 'gone': {'flip': True}, 's02': {'rotate': 0}}})
        self.assertEqual(kept['look'], {'s01': {'flip': True}})
        with self.assertRaises(ValueError):
            self.project.save({'look': {'s01': {'rotate': 45}}})

    def test_voice_export_size_and_beats(self):
        root = Path(self.dir.name)
        clip, out = root / 'a.mp4', root / 'b.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=1920x1080:r=30:d=2', '-f', 'lavfi', '-i',
                        'sine=frequency=330:sample_rate=48000:d=2', '-ac', '2', '-t', '2', '-preset', 'ultrafast', str(clip)],
                       check=True, timeout=120)
        for key in sound.VOICES:                                                # 變聲不改長度
            state = self.project.check_state({'voice': {'effect': key, 'denoise': True, 'loudnorm': True}})
            command = core.compose_command(self.project, dict(state, clips=[]), clip, out)
            command[command.index('-t') + 1] = '2.000'
            subprocess.run(command, check=True, timeout=300)
            self.assertAlmostEqual(core.duration(out), 2.0, delta=0.1, msg=key)
        for ratio, fill, size in (('9:16', 'blur', (1080, 1920)), ('1:1', 'crop', (1080, 1080)), ('4:5', 'black', (1080, 1350))):
            command = sound.format_command(clip, out, {'ratio': ratio, 'height': 1080, 'fill': fill}, segments.ENCODE)
            subprocess.run(command, check=True, timeout=300)
            found = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries', 'stream=width,height',
                                    '-of', 'csv=p=0', str(out)], capture_output=True, text=True, check=True, timeout=60).stdout
            self.assertEqual(found.strip(), f'{size[0]},{size[1]}')
        clicks = np.zeros(22050 * 4, dtype='<i2')
        for k in range(1, 8):
            clicks[k * 11025:k * 11025 + 600] = 20000
        wav = root / 'clicks.raw'
        wav.write_bytes(clicks.tobytes())
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 's16le', '-ar', '22050', '-ac', '1', '-i', str(wav), str(root / 'c.wav')],
                       check=True, timeout=60)
        found = sound.beats(root / 'c.wav')
        self.assertEqual(len(found), 7)
        self.assertTrue(all(abs(t - k * 0.5) < 0.08 for k, t in enumerate(found, 1)), found)
        with self.assertRaises(ValueError):
            self.project.save({'voice': {'effect': 'nope'}})
        with self.assertRaises(ValueError):
            self.project.save({'output': {'ratio': '3:0'}})

    def test_each_adjustment_moves_the_picture_the_way_its_name_says(self):
        ramp = np.tile(np.linspace(10, 245, 256, dtype=np.uint8)[None, :, None], (64, 1, 3))
        colour = np.zeros((64, 64, 3), np.uint8)
        colour[:] = (170, 120, 90)
        do = lambda image, **v: adjust.apply(image, v).astype(np.float64)
        self.assertIs(adjust.apply(ramp, {}), ramp)
        self.assertGreater(do(ramp, brightness=40).mean(), ramp.mean() + 10)
        self.assertGreater(do(ramp, exposure=40).mean(), ramp.mean() + 10)
        self.assertGreater(do(ramp, contrast=50).std(), ramp.std() + 5)
        self.assertLess(do(ramp, contrast=-50).std(), ramp.std() - 5)
        grey = do(colour, saturation=-100)
        self.assertLessEqual(np.ptp(grey, axis=2).max(), 1)
        self.assertGreater(np.ptp(do(colour, saturation=50), axis=2).mean(), 80)
        self.assertGreater(np.ptp(do(colour, vibrance=100), axis=2).mean(), 80)
        warm, magenta = do(colour, temperature=60), do(colour, tint=60)
        self.assertGreater(warm[..., 0].mean() - warm[..., 2].mean(), 90)
        self.assertLess(magenta[..., 1].mean(), 120)
        high, low = do(ramp, highlights=100) - ramp, do(ramp, shadows=100) - ramp
        self.assertGreater(high[:, 200:].mean(), 15)         # 亮部只動亮的那邊
        self.assertLess(abs(high[:, :56].mean()), 1)
        self.assertGreater(low[:, :56].mean(), 15)           # 陰影只動暗的那邊
        self.assertLess(abs(low[:, 200:].mean()), 1)
        edge = np.where(ramp < 128, 90, 160).astype(np.uint8)
        self.assertGreater(np.ptp(do(edge, sharpen=80)), np.ptp(edge) + 20)
        for low in (-100, 100):
            for key in ('brightness', 'contrast', 'exposure', 'temperature', 'tint', 'highlights', 'shadows'):
                self.assertTrue((np.diff(adjust.tables({key: low}).astype(int), axis=0) >= 0).all(), (key, low))

    def test_adjustments_are_kept_per_shot_and_checked(self):
        state = self.project.check_state(dict(core.EMPTY, adjust={'*': {'contrast': 20}, 's01': {'contrast': 20},
                                                                  's02': {}, 'gone': {'tint': 5}}))
        self.assertEqual(state['adjust'], {'*': {'contrast': 20}, 's02': {}})
        self.assertEqual(adjust.effective(state['adjust'], 's01'), {'contrast': 20})
        self.assertEqual(adjust.effective(state['adjust'], 's02'), {})
        self.assertEqual(self.project.check_state(dict(core.EMPTY, adjust={'s01': {'tint': 0}}))['adjust'], {})
        for bad in ({'s01': {'tint': 500}}, {'s01': {'hsl': 1}}):
            with self.assertRaises(ValueError):
                self.project.check_state(dict(core.EMPTY, adjust=bad))

    def test_own_video_joins_the_main_track(self):
        clip = self.project.assets / 'mine.mp4'
        self.project.assets.mkdir(parents=True, exist_ok=True)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=s=640x360:r=25:d=2', str(clip)],
                       check=True, timeout=120)
        saved = self.project.add_footage('mine.mp4', 1)
        self.assertEqual(saved['footage'], ['mine.mp4'])
        self.assertEqual(saved['clips'][1][0], 'v:mine.mp4')
        footage = self.project.footage(saved)
        units = self.project.units(footage=footage)
        self.assertEqual((units[-1]['len'], units[-1]['base']), (60, units[-2]['base'] + units[-2]['len']))
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=black:s=320x180:r=30:d=8', '-f', 'lavfi',
                        '-i', 'sine=frequency=440:sample_rate=48000:d=8', '-t', '8', '-preset', 'ultrafast',
                        str(self.project.base_film())], check=True, timeout=120)
        peaks, quiet = self.project.shape(units)
        self.assertEqual(len(peaks), units[-1]['base'] + 60)
        self.assertNotIn('v:mine.mp4', quiet)                       # 沒聲音軌不當空白
        out = Path(self.dir.name) / 'own.mp4'
        segments.draw_footage(units[-1], out)
        self.assertEqual(assemble.frame_count(out), 60)
        sound = segments.source_audio(self.project.base_film(), units)
        self.assertEqual(len(sound), (units[-1]['base'] + 60) * 1600)
        with self.assertRaises(ValueError):
            self.project.add_footage('mine.mp4')

    def test_heard_words_break_into_readable_lines(self):
        words = [[0.0, 0.3, '今天'], [0.3, 0.6, '我們'], [0.6, 0.9, '來看'], [2.0, 2.4, '第二個'], [2.4, 2.8, '專案。']]
        long = [[4.0 + i * 0.2, 4.2 + i * 0.2, c] for i, c in enumerate('這個工具可以幫你把很長很長的一句話自動切成好幾行字幕不用自己動手')]
        rows = captions.lines([{'s': 0.0, 'e': 2.8, 'text': '', 'words': words}, {'s': 4.0, 'e': 11.0, 'text': '', 'words': long}],
                              300, lambda text: len(text) <= captions.MAX_CHARS)
        self.assertEqual([r[2] for r in rows[:2]], ['今天我們來看', '第二個專案'])       # 停頓換行、句尾標點拿掉
        self.assertTrue(all(len(r[2]) <= captions.MAX_CHARS for r in rows))
        self.assertGreater(len(rows), 3)
        self.assertEqual(''.join(r[2] for r in rows[2:]), ''.join(w[2] for w in long))    # 一個字都沒掉
        self.assertTrue(all(0 <= a < b <= 300 for a, b, _ in rows))
        self.assertTrue(all(x[1] <= y[0] for x, y in zip(rows, rows[1:])))                # 不重疊
        self.assertLess(rows[0][1], rows[1][0])                                           # 停頓中間不掛字
        dated = [[i * 0.2, i * 0.2 + 0.2, w] for i, w in enumerate(['限', '制', '數', '字', '都', '是', ' 12', ' 月', ' 11', ' 日', '早', '上', '查', '的'])]
        for row in captions.lines([{'s': 0.0, 'e': 3.0, 'text': '', 'words': dated}], 300, lambda text: len(text) <= 10):
            self.assertFalse(row[2].rstrip()[-1].isdigit(), row[2])                       # 數字不和單位拆開

    def test_own_video_captions_follow_cuts_and_speed(self):
        clip = self.project.assets / 'mine.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=s=320x180:r=30:d=4', '-f', 'lavfi',
                        '-i', 'sine=frequency=440:d=4', '-t', '4', '-preset', 'ultrafast', str(clip)], check=True, timeout=120)
        self.project.add_footage('mine.mp4')
        saved = self.project.save({**self.project.state(), 'captions': {'mine.mp4': [[0, 30, '第一句'], [60, 90, '第二句']]}})
        self.assertEqual(len(saved['captions']['mine.mp4']), 2)
        cut = self.project.caption_edit('mine.mp4', 'split', 0, 2)['rows']                   # 字幕細修：分行、合併、挪詞都只算不存
        self.assertEqual(cut, [[0, 20, '第一'], [20, 30, '句'], [60, 90, '第二句']])
        self.assertEqual(self.project.caption_edit('mine.mp4', 'merge', 0, rows=cut)['rows'], saved['captions']['mine.mp4'])
        self.assertEqual(self.project.caption_edit('mine.mp4', 'merge', 0)['rows'], [[0, 90, '第一句第二句']])
        moved = self.project.caption_edit('mine.mp4', 'up', 0)['rows']
        self.assertEqual((moved[0][0], moved[1][1], moved[0][1], moved[0][2] + moved[1][2]), (0, 90, moved[1][0], '第一句第二句'))
        self.assertTrue(len(moved[0][2]) > 3 and 60 < moved[0][1] < 90)
        for bad in (('split', 0, 0), ('split', 5, 1), ('merge', 1, None), ('boom', 0, None)):
            with self.assertRaises(ValueError):
                self.project.caption_edit('mine.mp4', *bad)
        with self.assertRaises(ValueError):
            self.project.caption_edit('nope.mp4', 'merge', 0)
        with self.assertRaises(ValueError):
            self.project.caption_edit('mine.mp4', 'merge', 0, rows=[[0, 40, '甲'], [30, 60, '乙']])
        self.assertEqual(self.project.state()['captions'], saved['captions'])                # 沒有存檔
        units = self.project.units(footage=self.project.footage(saved))
        base = units[-1]['base']
        runs = [[base + 60, base + 120, 2.0], [base, base + 30, 1.0]]                     # 第二句那段兩倍速、排到前面
        events = core.sub_events(units, runs, {}, {}, saved['captions'])
        self.assertEqual(events, [[0, 15, '第二句', []], [30, 60, '第一句', []]])
        for bad in ([[0, 40, '甲'], [30, 60, '乙']], [[0, 999, '甲']], [[0, 30, '字' * 200]]):
            with self.assertRaises(ValueError):
                self.project.save({**saved, 'captions': {'mine.mp4': bad}})
        self.assertEqual(self.project.save({**saved, 'footage': [], 'clips': []})['captions'], {})   # 影片拿掉，字幕跟著走
        self.project.save(saved)
        core.write_json(self.project.transcript('mine.mp4'),
                        {'size': clip.stat().st_size, 'segments': [{'s': 1.0, 'e': 2.0, 'text': '聽到的話', 'words': []}]})
        self.assertEqual(self.project.set_captions('mine.mp4'), (1, False))
        self.assertEqual(self.project.state()['captions']['mine.mp4'][0][2], '聽到的話')
        with self.assertRaises(ValueError):                                                  # 自動補畫面：沒有分在補畫面的影片就說
            self.project.auto_cover()
        self.project.set_role('mine.mp4', 'cover')                                           # 主軌上的影片就算分到補畫面也不拿來蓋自己
        with self.assertRaises(ValueError):
            self.project.auto_cover()
        self.project.set_role('mine.mp4', None)
        extra = self.project.assets / 'cover1.mp4'
        shutil.copyfile(clip, extra)
        self.project.set_role('cover1.mp4', 'cover')
        auto = self.project.auto_cover(captions_now={'mine.mp4': [[0, 30, '第一句'], [60, 90, '第二句']]})
        total = core.clip_starts(core.resolve_clips(self.project.units_now(self.project.state()), self.project.state()['clips']))[-1] / core.FPS
        self.assertEqual(auto['want'], len(auto['placed']) + sum('沒有' in n or '不放' in n for n in auto['notes']) if auto['want'] else 0)
        for item in auto['placed']:
            self.assertEqual((item['asset'], item['mode']), ('cover1.mp4', 'broll'))
            self.assertTrue(3.0 <= item['at'] and item['at'] + item['dur'] <= total - 2.0 + 1e-6)
        self.assertLessEqual(len(auto['placed']), 1)                                         # 素材只有一個：最多放一段
        self.assertEqual(self.project.state()['overlays'], saved['overlays'])                # 只算不存
        root = Path(self.dir.name)                                                           # 詞庫：存一次，自動字幕先照著換
        self.project.glossary_file = lambda: root / 'glossary_test.json'
        with self.assertRaises(ValueError):
            self.project.glossary_apply()                                                    # 詞庫是空的
        self.assertEqual(self.project.save_glossary('聽到=聽見\n\n話 ＝ 話語'), '聽到=聽見\n話=話語\n')
        got = self.project.glossary_apply()
        self.assertEqual((got['captions']['mine.mp4'][0][2], got['changed'], got['swaps'], got['skipped']), ('聽見的話語', 1, 2, 0))
        self.assertEqual(self.project.state()['captions']['mine.mp4'][0][2], '聽到的話')     # 只算不存
        self.assertEqual(self.project.glossary_apply(got['captions'])['changed'], 0)          # 再套一次沒有東西可換
        self.assertEqual(self.project.set_captions('mine.mp4'), (1, False))
        self.assertEqual(self.project.state()['captions']['mine.mp4'], got['captions']['mine.mp4'])   # 自動字幕先照詞庫換，時間不動
        self.project.save_glossary('聽見=' + '長' * 40 + '\n話語=' + '寬' * 40)
        long = self.project.glossary_apply()
        self.assertEqual((long['changed'], long['skipped'], long['captions']), (0, 1, got['captions']))   # 換完放不下：那一句不換
        with self.assertRaises(ValueError):
            self.project.save_glossary('沒有等號')
        self.project.save_glossary('')
        self.assertEqual(self.project.set_captions('mine.mp4'), (1, False))
        self.assertEqual(self.project.state()['captions']['mine.mp4'][0][2], '聽到的話')
        self.assertEqual(self.project.roughcut('mine.mp4')['cuts'], [])                      # 沒有逐詞時間：不剪
        core.write_json(self.project.transcript('mine.mp4'), {'size': clip.stat().st_size, 'segments': [
            {'s': 0.5, 'e': 2.0, 'text': '今天嗯開始', 'words': [[0.5, 0.9, '今天'], [1.1, 1.4, '嗯'], [1.6, 2.0, '開始']]}]})
        plan = self.project.roughcut('mine.mp4')
        self.assertEqual([c[2:] for c in plan['cuts']], [['贅字', '嗯']])
        self.assertTrue(all(27 <= a < b <= 48 for a, b, _, _ in plan['cuts']))               # 只落在「今天」和「開始」之間
        self.assertEqual(self.project.roughcut('mine.mp4', ('retake',))['cuts'], [])
        name, text = self.project.text_file('edl')                                           # 時間軸 EDL：照現在的剪接，寫出去讀回來＝每一段
        rows = core.edl.parse(text)
        now = core.resolve_clips(self.project.units_now(self.project.state()), self.project.state()['clips'])
        self.assertEqual((name, len(rows)), ('timeline.edl', len(now)))
        self.assertEqual(sum(r['len'] for r in rows), core.clip_starts(now)[-1])
        self.assertEqual([r['name'] for r in rows if r['name']], ['mine.mp4'] * sum(c[0] == 'v:mine.mp4' for c in now))
        self.assertEqual([(r['a'], r['b']) for r in rows if r['name']], [(c[1], c[2]) for c in now if c[0] == 'v:mine.mp4'])
        self.assertEqual(self.project.text_file('srt')[0], 'subtitles.srt')
        name, notes = self.project.text_file('notes')                                        # 剪輯說明：每一段的來源＋剪掉的每一刀
        self.assertEqual(name, 'edit_notes.txt')
        self.assertIn(f'共 {len(now)} 段', notes)
        self.assertEqual(notes.count('mine.mp4　'), sum(c[0] == 'v:mine.mp4' for c in now) + len(self.project.cut_list()['rows']))
        plain = core.edit_notes('片', [{'at': 0, 'len': 30, 'name': None, 'label': 's01', 'a': 0, 'b': 30, 'speed': 1},
                                      {'at': 30, 'len': 45, 'name': 'a.mp4', 'label': '', 'a': 60, 'b': 150, 'speed': 2}],
                                [{'unit': 'v:a.mp4', 'name': 'a.mp4', 'a': 0, 'b': 60, 'why': '贅字', 'text': '嗯'}])
        self.assertEqual(plain, '剪輯說明：片\n成片長度 0:02.5，共 2 段\n\n一、成片每一段的來源\n1. 成片 0:00.0–0:01.0　←　剪輯台算的畫面（s01）\n'
                                '2. 成片 0:01.0–0:02.5　←　a.mp4　0:02.0–0:05.0　2 倍速\n\n二、剪掉的部分（1 處）\n1. a.mp4　0:00.0–0:02.0　贅字「嗯」\n')
        with self.assertRaises(ValueError):
            self.project.text_file('exe')
        with self.assertRaises(ValueError):
            self.project.final_audio()                                                       # 還沒出片
        shutil.copyfile(clip, self.project.studio / 'final.mp4')
        sound = self.project.final_audio()
        probe = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type', '-of', 'csv=p=0', str(sound)], capture_output=True, text=True, timeout=60)
        self.assertEqual(probe.stdout.split(), ['audio'])                                    # 只有聲音
        self.assertEqual(self.project.final_audio().stat().st_mtime, sound.stat().st_mtime)  # 成片沒變：不重取
        (self.project.studio / 'final.mp4').unlink()
        sound.unlink()
        before = self.project.transcript('mine.mp4').read_text(encoding='utf-8')               # 挑精華：只回傳建議；只留這段：只算不存
        core.write_json(self.project.transcript('mine.mp4'), {'size': clip.stat().st_size, 'segments': [{'s': 0.2, 'e': 3.9, 'text': '', 'words': [
            [0.2, 0.6, '大家'], [0.6, 0.9, '好。'], [1.5, 1.9, '你知道'], [1.9, 2.3, '為什麼'], [2.3, 2.7, '要剪'], [2.7, 3.1, '片嗎？'], [3.6, 3.9, '掰。']]}]})
        found = self.project.highlight_picks(5.0, 2)
        self.assertEqual((found['missing'], [v['unit'] for v in found['videos']]), ([], ['v:mine.mp4']))
        best = found['videos'][0]['picks'][0]
        self.assertTrue(0 <= best['a'] < best['b'] <= 120 and 0.6 * 5 <= (best['b'] - best['a']) / 30 <= 1.15 * 5 + 0.4)
        kept = self.project.highlight_keep('v:mine.mp4', best['a'], best['b'])
        mine = [c for c in core.resolve_clips(self.project.units_now(self.project.state()), kept['clips']) if c[0] == 'v:mine.mp4']
        self.assertEqual([(c[1], c[2]) for c in mine], [(best['a'], best['b'])])               # 這支影片只剩這一段
        others = lambda rows: [tuple(c) for c in core.resolve_clips(self.project.units_now(self.project.state()), rows) if c[0] != 'v:mine.mp4']
        self.assertEqual(others(kept['clips']), others(self.project.state()['clips']))         # 別的不動
        self.assertAlmostEqual(kept['seconds'], (120 - (best['b'] - best['a'])) / 30, places=2)
        self.assertEqual(self.project.highlight_keep('v:mine.mp4', best['a'], best['b'], kept['clips'])['seconds'], 0)   # 再按一次：不變
        for bad in (('v:nope.mp4', 0, 60), ('v:mine.mp4', 50, 51), ('s01', 0, 20)):
            with self.assertRaises(ValueError):
                self.project.highlight_keep(*bad)
        self.assertEqual(self.project.highlight_keep('v:mine.mp4', 0, 60, [['v:mine.mp4', 80, 118]])['clips'], [['v:mine.mp4', 0, 60]])      # 已經剪成別段：整段換過去
        self.assertEqual(self.project.highlight_keep('v:mine.mp4', 0, 90, [['v:mine.mp4', 5, 40], ['v:mine.mp4', 50, 118]])['clips'],
                         [['v:mine.mp4', 5, 40], ['v:mine.mp4', 50, 90]])                    # 這一段裡面自己剪過的照樣
        self.project.transcript('mine.mp4').write_text(before, encoding='utf-8')
        a, b = plan['cuts'][0][:2]                                                           # 剪了什麼：逐刀清單與單刀救回
        with mock.patch.object(self.project, 'shape', lambda units: ([], {'v:mine.mp4': [[100, 120]]})):
            self.assertEqual(self.project.cut_list()['rows'], [])                            # 還沒剪：清單是空的
            keep = [['s01', 0, None], ['s02', 0, None]]
            cut = self.project.save({**self.project.state(), 'clips': keep + [['v:mine.mp4', 0, a], ['v:mine.mp4', b, 100]]})
            got = self.project.cut_list()
            self.assertEqual([(r['unit'], r['a'], r['b'], r['kind'], r['text']) for r in got['rows']],
                             [('v:mine.mp4', a, b, 'filler', '嗯'), ('v:mine.mp4', 100, 120, 'quiet', '')])
            self.assertEqual(got['rows'][0]['at'], round((240 + a) / 30, 3))                 # 在成片的位置：前面兩鏡 8 秒之後
            self.assertEqual(self.project.cut_restore([['v:mine.mp4', a, b]]), keep + [['v:mine.mp4', 0, 100]])
            self.assertEqual(self.project.state(), cut)                                      # 只算不存
            self.assertEqual(self.project.cut_restore([['v:mine.mp4', 100, 120], ['v:mine.mp4', a, b]]), [])   # 全部救回＝原片
            self.assertEqual(self.project.cut_restore([['v:mine.mp4', 100, 120]], clips=keep + [['v:mine.mp4', 0, 100]]), [])   # 頁面還沒存到的片段也算
            for bad in ([['v:mine.mp4', 0, 10]], [['v:nope', 0, 10]], [], None, [['v:mine.mp4', a]]):
                with self.assertRaises(ValueError):
                    self.project.cut_restore(bad)
            self.project.save({**cut, 'clips': [['v:mine.mp4', 0, None]]})                   # 整鏡刪掉：附上那一鏡的字幕
            whole = [(r['unit'], r['whole'], r['text'], r['kind']) for r in self.project.cut_list()['rows']]
            self.assertEqual(whole, [('s01', True, '原字幕一', 'manual'), ('s02', True, '原字幕二', 'manual')])
            self.project.save(cut)
            view = self.project.word_view()                                                  # 刪字等於剪片：逐詞稿現在的樣子
            video, = view['videos']
            self.assertEqual((view['missing'], video['name'], video['kept'], video['gone']), ([], 'mine.mp4', 2, 1))
            self.assertEqual([(w['t'], w['s'] is None, w['cut']) for w in video['words']], [('今天', False, None), ('嗯', True, [a, b]), ('開始', False, None)])
            self.assertEqual(video['words'][0]['s'], round((240 + 15) / 30, 3))              # 「今天」在成片 8.5 秒
            got = self.project.word_cut('v:mine.mp4', 2, 2, clips=[])                        # 從原片刪掉「開始」
            self.assertEqual(got, {'clips': keep + [['v:mine.mp4', 0, 44], ['v:mine.mp4', 60, None]], 'at': round((240 + 44) / 30, 3), 'seconds': 0.53})
            with self.assertRaises(ValueError):
                self.project.word_cut('v:mine.mp4', 1, 1)                                    # 「嗯」已經剪掉了
            with self.assertRaises(ValueError):
                self.project.word_cut('s01', 0, 0)                                           # 不是聽寫過的影片
            self.assertEqual(self.project.state(), cut)                                      # 只算不存
        core.write_json(self.project.transcript('mine.mp4'), {'size': 1, 'segments': []})
        self.assertEqual(self.project.word_view(), {'videos': [], 'missing': ['mine.mp4']})   # 影片換過內容：逐詞稿不算數
        with self.assertRaises(ValueError):
            self.project.roughcut('mine.mp4')                                                # 影片換過內容：要重聽

    def test_preview_blocked_by_memory_retries_by_itself(self):
        render, room, ran = server.Render(self.project), [False], []
        gate = server.loadshed.start_gate
        self.addCleanup(setattr, server.loadshed, 'start_gate', gate)

        def once(prepare):
            ran.append(prepare)
            if not room[0]:
                raise RuntimeError('ERROR 降載：可用記憶體 31% < 35%，不啟動重工作（先關大型程式）')
            return 'ok'

        def start_gate():
            if not room[0]:
                raise server.loadshed.Shed('ERROR 降載：可用記憶體 32% < 35%，不啟動重工作（先關大型程式）')
        render.once, render.check_memory, render.RETRY = once, lambda *a: None, 0.05
        server.loadshed.start_gate = start_gate
        render.wants = lambda: True
        self.addCleanup(render.close)

        def until(check):
            end = time.time() + 5
            while not check() and time.time() < end:
                time.sleep(0.01)
            self.assertTrue(check(), render.status)
        render.start(True)
        until(lambda: '32%' in render.status.get('waiting', ''))           # 說得出原因，而且一直在看
        self.assertEqual(ran, [True])                                      # 還沒空出來：不真的開工
        room[0] = True
        until(lambda: render.status['ok'])
        self.assertEqual((ran, render.status.get('waiting')), ([True, True], ''))
        self.assertEqual(server.short_reason('ValueError: 素材不存在'), '')     # 真的壞掉不會一直重試
        room[0], ran[:] = True, []

        def killed(prepare):
            ran.append(prepare)
            raise RuntimeError('記憶體不夠（要 2.4 GB，現在剩 1.0 GB），先關掉一些程式再試')
        render.once = killed
        render.start(True)
        until(lambda: len(ran) == 1 + render.MOST and not render.status['running'])
        time.sleep(0.2)
        self.assertEqual((len(ran), render.status['waiting']), (1 + render.MOST, ''))   # 開工又失敗幾次就停，不會沒完沒了

    def test_listening_shares_the_export_queue(self):
        render, ran = server.Render(self.project), []
        self.project.check_listen = lambda name: None
        self.project.stale = lambda: False

        def once(prepare):
            ran.append('preview' if prepare else 'export')
            if len(ran) == 1:
                render.listen('mine.mp4')                 # 預覽更新中按聽寫：排在後面
                with self.assertRaises(ValueError):
                    render.listen('other.mp4')            # 一次只收一支
                render.start(False)                       # 再按出片：等聽寫完
            return 'ok'

        def once_captions(name):
            ran.append(name)
            with self.assertRaises(ValueError):
                render.listen('other.mp4')
            return 'done'
        render.once, render.once_captions = once, once_captions
        render.status['running'], render.preview_only = True, True
        render.run(True)
        self.assertEqual(ran, ['preview', 'mine.mp4', 'export'])
        self.assertEqual((render.status['running'], render.status['ok'], render.heard['mine.mp4']['ok']), (False, True, True))

    def test_failed_listening_cancels_the_queued_export(self):
        render, ran = server.Render(self.project), []
        self.project.check_listen = lambda name: None
        self.project.stale = lambda: False

        def once_captions(name):
            render.start(False)                           # 聽寫中按出片
            raise RuntimeError('聽寫壞了')
        render.once, render.once_captions = lambda prepare: ran.append(prepare) or 'ok', once_captions
        render.status['running'], render.preview_only = True, True
        render.run(False, 'mine.mp4')
        self.assertEqual(ran, [])                         # 沒有出一支沒字幕的片
        self.assertEqual((render.status['running'], render.status['ok']), (False, False))
        self.assertIn('沒有出片', render.status['message'])

    def test_reverse_after_a_split_keeps_each_piece_in_place(self):
        root = Path(self.dir.name)
        source, out = root / 'ramp.mp4', root / 'out.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=1920x1080:r=30:d=4', *segments.ENCODE,
                        str(source)], check=True, timeout=120)
        pick = lambda path, i: fx.grab(path, i).astype(int)
        look = clipfx.clean({'reverse': True, 'marks': [120, 0, 45, 45]})
        self.assertEqual(look, {'reverse': True, 'marks': [0, 45, 120]})
        clipfx.render(source, out, look, 120, segments.ENCODE)
        self.assertEqual(assemble.frame_count(out), 120)
        for at, origin in ((0, 44), (44, 0), (45, 119), (104, 60), (105, 59), (119, 45)):
            self.assertLess(np.abs(pick(out, at) - pick(source, origin)).mean(), 4, at)
        self.assertEqual(clipfx.clean({'marks': [3]}), {})            # 沒倒放就不留切點
        with self.assertRaises(ValueError):
            clipfx.clean({'reverse': True, 'marks': [-1]})

    def test_each_export_format_keeps_its_latest_film(self):
        studio = Path(self.dir.name) / 'out'
        studio.mkdir()
        for text, output in (('wide', {}), ('tall', {'ratio': '9:16'}), ('tall2', {'ratio': '9:16'})):
            for name in ('final.mp4', 'final.srt'):
                (studio / f'{name}.new').write_text(text, encoding='utf-8')
                (studio / f'{name}.new').replace(studio / name)
            core.keep_format(studio, output)
        self.assertEqual(core.exports(studio), ['final_16x9.mp4', 'final_9x16.mp4'])
        self.assertEqual((studio / 'exports' / 'final_16x9.mp4').read_text(), 'wide')
        self.assertEqual((studio / 'exports' / 'final_9x16.srt').read_text(), 'tall2')

    def test_broll_fills_the_frame_and_holds_its_last_picture(self):
        root = Path(self.dir.name)
        main, clip, out = root / 'main.mp4', self.project.assets / 'cut.mp4', root / 'out.mp4'
        for path, source, seconds in ((main, 'color=c=blue:s=1920x1080', 3), (clip, 'color=c=red:s=720x1280', 0.5)):
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'{source}:r=30:d={seconds}', *segments.ENCODE,
                            str(path)], check=True, timeout=120)
        saved = self.project.save({'overlays': [{'asset': 'cut.mp4', 'at': 0.5, 'dur': 2, 'mode': 'broll'}]})
        plan = self.project.overlay_plan(saved)
        self.assertAlmostEqual(plan[0]['seconds'], 0.5, delta=0.05)
        segments.cut_segment(main, 0, 90, 1.0, [], plan, 0.0, out)
        red = lambda frame: frame[..., 0].mean() > 200 and frame[..., 2].mean() < 60
        for index, shown in ((5, False), (20, True), (60, True), (80, False)):     # 2 秒裡影片只有 0.5 秒
            frame = fx.grab(out, index)
            self.assertEqual(red(frame), shown, index)
            if shown:
                self.assertTrue(red(frame[:, :200]) and red(frame[:, -200:]))      # 直的素材裁滿橫的畫面，沒有黑邊
        import reframe
        second = root / 'second.mp4'                                               # 第二段開始時素材早就放完了
        segments.cut_segment(main, 45, 90, 1.0, [], plan, 1.5, second)
        self.assertTrue(red(fx.grab(second, 5)))
        layer = reframe.Overlay(plan[0], type('L', (), {'w': 108, 'h': 192, 'u': 0.1})())
        self.addCleanup(layer.close)
        canvas = np.zeros((192, 108, 3), np.uint8)
        layer.put(canvas, 60)
        self.assertGreater(canvas[..., 0].min(), 200)

    def test_unreadable_uploads_are_refused(self):
        root = Path(self.dir.name)
        good = root / 'good.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=64x64:r=30:d=0.2', *segments.ENCODE,
                        str(good)], check=True, timeout=120)
        core.check_media(good)
        for name, data in (('broken.mp4', b'not a film'), ('empty.png', b''), ('noise.wav', b'xxxx'), ('tool.exe', b'MZ')):
            (root / name).write_bytes(data)
            with self.assertRaises(ValueError, msg=name):
                core.check_media(root / name)

    def test_polish_keeps_voice_subtitles_and_beats_together(self):
        beat = 0.32608
        def shot(key, say, sub, hit, speech, beats, card=0):
            return {'id': key, 'type': 'vo', 'say': say, 'sub': sub, 'hit': hit, 'speech': speech, 'beats': beats,
                    'card_beats': card, 'visual': {'kind': 'canvas'}}
        shots = [shot('s01', '它放的主要是 markdown 文字檔。', '它放的主要是 markdown 文字檔', 'markdown', 2.7, 10),
                 shot('s02', '亮點三，README 列了十款模型，有 Qwen、DeepSeek、Gemma。', '亮點三：列了 10 款模型，有 Qwen、DeepSeek、Gemma', '10 款', 5.6, 19, 5),
                 shot('s03', '第三名，Basalt。', '第三名，Basalt', 'Basalt', 1.7, 9),
                 shot('s04', '限制：桌面版還在公開測試。', '限制：桌面版還在公開測試', '公開測試', 2.9, 11)]
        drafts = polish.clean_drafts({'s01': {'say': '主要是 markdown 文字檔。', 'sub': '主要是 markdown 文字檔'},
                                      's02': {'say': '亮點三，列了十款模型，有 Qwen、DeepSeek、Gemma。', 'sub': '亮點三，列了 10 款模型，有 Qwen、DeepSeek、Gemma'}}, shots)
        table = polish.plan(shots, drafts, beat)
        for row in table['rows']:
            end = row['at'] + row['seconds']
            self.assertAlmostEqual(row['at'] / beat, round(row['at'] / beat), 2)        # 鏡頭都在整拍上
            self.assertLessEqual(polish.LEAD + row['speech'], row['seconds'])            # 口白放得下
            self.assertEqual(polish.plain(''.join(l[2] for l in row['lines'])), polish.plain(row['sub']))
            self.assertTrue(all(row['at'] - 0.001 <= a < b <= end + 0.001 for a, b, _ in row['lines']), row['lines'])
            self.assertTrue(all(x[1] == y[0] for x, y in zip(row['lines'], row['lines'][1:])))
            self.assertTrue(all(polish.width(l[2]) <= polish.LINE for l in row['lines']), row['lines'])
        self.assertEqual([r['changed'] for r in table['rows']], [True, True, False, False])
        self.assertEqual(table['rows'][2]['beats'], 9)                                   # 沒改的鏡長度不動
        self.assertEqual(table['rows'][1]['issues'], [])
        self.assertEqual([x['id'] for x in polish.script(table)['shots']], ['s01', 's02'])
        bad = polish.plan(shots, {'s01': {'say': '主要是很棒的文字檔', 'sub': '文字檔'}}, beat)['rows'][0]['issues']
        self.assertEqual(len(bad), 3, bad)                                               # 加新字、字幕不同、重點詞不見
        with self.assertRaises(ValueError):
            polish.clean_drafts({'s99': {'say': 'x'}}, shots)

    def test_old_saved_fields_are_ignored(self):
        core.write_json(self.project.studio / 'edits.json', {'cuts': {'s01': [[0, 1]]}, 'motion': {'s01': 'pop'}})
        self.assertEqual(self.project.state()['motion'], {'s01': 'pop'})
        self.assertNotIn('cuts', self.project.state())

    def test_audio_cuts_are_sample_exact_and_keep_pitch(self):
        time = np.arange(48000) / 48000
        samples = np.concatenate([(np.sin(2 * np.pi * f * time) * 8000).astype('<i2') for f in (300, 600, 1200)])
        samples = np.stack([samples, samples], axis=1)

        def pitch(piece):
            return np.fft.rfftfreq(len(piece), 1 / 48000)[np.argmax(np.abs(np.fft.rfft(piece[:, 0].astype(float))))]
        out = assemble.cut_audio(samples, [[60, 90, 1.0], [0, 30, 1.0]])
        self.assertEqual(len(out), 96000)
        self.assertAlmostEqual(pitch(out[9600:38400]), 1200, delta=5)
        self.assertAlmostEqual(pitch(out[57600:86400]), 300, delta=5)
        out = assemble.cut_audio(samples, [[0, 30, 2.0], [30, 60, 0.5]])
        self.assertEqual(len(out), (15 + 60) * 1600)
        self.assertAlmostEqual(pitch(out[4800:19200]), 300, delta=10)          # 變速不變調
        self.assertAlmostEqual(pitch(out[48000:96000]), 600, delta=10)

    def test_subtitle_events_follow_the_cut(self):
        units = [{'u': 's01', 'shot': 's01', 'base': 0, 'len': 120, 'card': False},
                 {'u': 's02#card', 'shot': 's02', 'base': 120, 'len': 30, 'card': True},
                 {'u': 's02', 'shot': 's02', 'base': 150, 'len': 90, 'card': False}]
        marks = {'s01': [[0, []], [60, ['星']]], 's02': [[0, ['快']]]}
        texts = {'s01': '多了一顆星', 's02': '很快'}
        runs = [[150, 240, 2.0], [0, 120, 1.0]]                          # s02 提前而且兩倍速
        events = core.sub_events(units, runs, marks, texts)
        self.assertEqual(events, [[0, 45, '很快', ['快']], [45, 105, '多了一顆星', []], [105, 165, '多了一顆星', ['星']]])
        self.assertEqual(core.sub_events(units, [[120, 150, 1.0]], marks, texts), [])      # 章節卡沒字幕
        self.assertEqual(core.sub_events(units, runs, marks, {'s01': ''}), [])             # 清空＝不顯示
        self.assertIn('00:00:01,500 --> 00:00:05,500\n多了一顆星', core.srt(events))
        self.assertEqual(core.vtt(events), 'WEBVTT\n\n00:00:00.000 --> 00:00:01.500\n很快\n\n00:00:01.500 --> 00:00:05.500\n多了一顆星\n\n')   # 和 SRT 同一份內容
        self.assertEqual(core.transcript_text(events), '很快\n多了一顆星\n')
        self.assertEqual(core.vtt([]), 'WEBVTT\n\n')
        chapters = {'s01': '開場', 's02': '重點一'}
        self.assertEqual(core.chapter_marks(units, [[0, 240, 1.0]], chapters), [[120, '重點一']])          # 只有章節卡算章節
        self.assertEqual(core.chapter_text([[120, '重點一']]), '0:00 片頭\n0:04 重點一\n')                # 第一章不在片頭：補一行
        self.assertEqual(core.chapter_marks(units, [[150, 240, 2.0], [120, 135, 1.0], [135, 150, 1.0], [0, 120, 1.0]], chapters), [[45, '重點一']])   # 卡被切兩段只算一次、照成片時間
        self.assertEqual(core.chapter_text([[0, '開場'], [30 * 3700, '尾聲']]), '0:00 開場\n1:01:40 尾聲\n')
        self.assertEqual((core.chapter_text([]), core.chapter_marks(units, [[0, 120, 1.0]], chapters)), ('', []))

    def test_cut_segment_is_frame_exact_with_subtitle_overlay_and_speed(self):
        root = Path(self.dir.name)
        clean, out = root / 'clean.mp4', root / 'cut.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=black:s=1920x1080:r=30:d=1', '-f', 'lavfi',
                        '-i', 'color=c=blue:s=1920x1080:r=30:d=1', '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0',
                        '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', str(clean)], check=True, timeout=120)
        red = root / 'red.png'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=200x100', '-frames:v', '1', str(red)],
                       check=True, timeout=60)
        overlay = {'path': str(red), 'kind': 'image', 'at': 10.5, 'dur': 0.25, 'mode': 'corner', 'x': 0.1, 'y': 0.1}
        segments.cut_segment(clean, 15, 45, 1.0, [[5, 20, '測試字幕', ['字幕']]], [overlay], 10.0, out)
        self.assertEqual(assemble.frame_count(out), 30)

        def frame(index):
            raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(out), '-vf', f'select=eq(n\\,{index})', '-frames:v', '1',
                                  '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True, check=True, timeout=60).stdout
            return np.frombuffer(raw, np.uint8).reshape(1080, 1920, 3).astype(int)
        lit = [frame(i)[886:1026].min(axis=2).max() > 200 for i in (4, 5, 19, 20)]
        self.assertEqual(lit, [False, True, True, False])                       # 字幕只在指定格
        covered = [frame(i)[150, 250, 0] > 180 for i in (14, 15, 22, 23)]
        self.assertEqual(covered, [False, True, True, False])                   # 素材 0.5–0.75 秒
        self.assertEqual([int(frame(i)[500, 500, 2] > 180) for i in (14, 15)], [0, 1])   # 第 30 格起是藍色
        segments.cut_segment(clean, 0, 60, 2.0, [], [], 0.0, root / 'fast.mp4')
        self.assertEqual(assemble.frame_count(root / 'fast.mp4'), 30)

    def test_new_blank_project_takes_own_footage(self):
        work = blank.create(Path(self.dir.name) / 'projects', '我的新片')
        for bad in ('我的新片', '', '../x', '.hidden', 'a/b'):
            with self.assertRaises(ValueError, msg=bad):
                blank.create(work.parent, bad)
        project = core.Project(work)
        self.assertEqual(project.payload()['project'], {'name': '我的新片', 'blank': True})
        project.assets.mkdir(parents=True)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=1', *segments.ENCODE,
                        str(project.assets / 'take.mp4')], check=True, timeout=120)
        project.add_footage('take.mp4', None)
        self.assertEqual([c[0] for c in project.state()['clips']], ['v:take.mp4'])       # 佔位的空白鏡頭自己拿掉

    def test_media_sources_are_one_table(self):
        root = Path(self.dir.name)
        work = blank.create(root / 'projects', 'sources')
        project = core.Project(work)
        songs = root / 'songs'
        (songs / 'set').mkdir(parents=True)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=f=440:d=1', str(songs / 'set' / 'tune.wav')],
                       check=True, timeout=120)
        with mock.patch.object(core, 'MUSIC_LIBRARY', songs):
            listed = {s['key']: s for s in library.listing(project)}
            self.assertEqual([i['id'] for i in listed['music']['items'] if not i['id'].startswith('pack:')], ['set/tune.wav'])
            self.assertEqual(library.locate('music', 'set/tune.wav'), (songs / 'set' / 'tune.wav').resolve())
            for bad in ('../secret.wav', '/etc/hosts', 'set/none.wav'):
                with self.assertRaises(ValueError, msg=bad):
                    library.locate('music', bad)
            with self.assertRaises(ValueError):
                library.source('cloud')
            name = library.take(project, 'music', 'set/tune.wav')
        self.assertIn(name, [a['name'] for a in project.asset_list()])

    def test_upload_names_are_tamed(self):
        self.assertEqual(core.safe_name('../../我的 圖.PNG'), '我的 圖.png')
        for name in ('a.sh', 'noext', 'x.html'):
            with self.assertRaises(ValueError):
                core.safe_name(name)

    def test_audio_tracks_are_mixed_without_touching_the_picture(self):
        root = Path(self.dir.name)
        base, out = root / 'base.mp4', root / 'out.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=black:s=320x180:r=30:d=8', '-f', 'lavfi',
                        '-i', 'sine=frequency=440:sample_rate=48000:d=8', '-ac', '2', '-t', '8', '-preset', 'ultrafast', str(base)],
                       check=True, timeout=120)
        state = self.project.check_state({'audio': [{'asset': 'sfx:slot', 'at': 3}]})
        command = core.compose_command(self.project, state, base, out)
        self.assertEqual(command[command.index('-c:v') + 1], 'copy')
        subprocess.run(command, check=True, timeout=300)
        self.assertAlmostEqual(core.duration(out), 8.0, delta=0.1)

        def level(path, t):
            raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(t), '-t', '1', '-i', str(path), '-vn', '-ac', '1',
                                  '-f', 's16le', '-'], capture_output=True, check=True, timeout=60).stdout
            samples = np.frombuffer(raw, '<i2').astype(float)
            return 20 * np.log10(np.sqrt((samples ** 2).mean()) + 1)
        self.assertAlmostEqual(level(out, 6.0), level(base, 6.0), delta=0.3)     # 沒疊音效的地方音量不變

    def test_split_and_cutout_overlay_modes_are_accepted_and_force_layout(self):
        root = Path(self.dir.name)
        (self.project.assets / 'pic.png').write_bytes(b'')
        from PIL import Image
        Image.new('RGB', (16, 16), 'red').save(self.project.assets / 'pic.png')
        for mode in ('split', 'cutout'):
            state = self.project.check_state({'overlays': [{'asset': 'pic.png', 'at': 0, 'dur': 2, 'mode': mode}]})
            self.assertEqual(state['overlays'][0]['mode'], mode)
            self.assertTrue(layouts.reshaping(state), mode)        # 這兩種要在排完版的畫面上做，不能走 16:9 直疊
        with self.assertRaises(ValueError):
            self.project.check_state({'overlays': [{'asset': 'pic.png', 'at': 0, 'dur': 2, 'mode': 'diagonal'}]})
        plain = self.project.check_state({'overlays': [{'asset': 'pic.png', 'at': 0, 'dur': 2, 'mode': 'broll'}]})
        self.assertFalse(layouts.reshaping(plain))

    def test_keep_flag_survives_validation(self):
        """標了「保留」的素材、音軌、特效，存檔驗證後旗標還在；沒標的不會憑空多出來。"""
        from PIL import Image
        Image.new('RGB', (16, 16), 'blue').save(self.project.assets / 'keep.png')
        state = self.project.check_state({
            'overlays': [{'asset': 'keep.png', 'at': 0, 'dur': 2, 'mode': 'corner', 'keep': True}, {'asset': 'keep.png', 'at': 3, 'dur': 1, 'mode': 'corner'}],
            'audio': [{'asset': 'sfx:slot', 'at': 1, 'volume': 0, 'keep': True}, {'asset': 'sfx:slot', 'at': 2, 'volume': 0}]})
        self.assertEqual([bool(o.get('keep')) for o in state['overlays']], [True, False])
        self.assertEqual([bool(a.get('keep')) for a in state['audio']], [True, False])
        name = next(n for n, e in registry.ENTRIES.items() if fx.kind(n) == 'overlay')
        state = self.project.check_state({'fx': [{'name': name, 'at': 0, 'dur': 1, 'keep': True}, {'name': name, 'at': 2, 'dur': 1}]})
        self.assertEqual([bool(x.get('keep')) for x in state['fx']], [True, False])

    def test_still_of_the_last_frame_of_own_footage_is_a_picture(self):
        """自己的影片最後一格也拿得到畫面（時間四捨五入後不能剛好超過最後一格）。"""
        from types import SimpleNamespace
        clip = self.project.assets / 'tail.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=s=320x180:r=30:d=1.3', '-pix_fmt', 'yuv420p', str(clip)],
                       check=True, timeout=120)
        self.project.add_footage('tail.mp4')
        unit = next(u for u in self.project.units_now(self.project.state()) if u['u'] == 'v:tail.mp4')
        handler = SimpleNamespace(project=self.project)
        for frame in (0, unit['len'] // 2, unit['len'] - 1, unit['len'] + 50):      # 超過的收到最後一格
            data = server.Handler.graded_still(handler, 'v:tail.mp4', frame)
            self.assertEqual(data[:2], b'\xff\xd8', frame)
        first, last = (server.Handler.graded_still(handler, 'v:tail.mp4', f) for f in (0, unit['len'] - 1))
        self.assertNotEqual(first, last)                                         # 真的是不同格，不是都拿第一格

    def test_kept_items_are_pulled_in_when_the_main_track_got_shorter(self):
        """主軌變短（拿掉影片、全部清光）那一次存檔帶 fit：留下來的疊加素材與音軌比現在的長度長，收進來照存，不整筆退回。
        平常的存檔照舊：超出就不收。"""
        from PIL import Image
        Image.new('RGB', (16, 16), 'blue').save(self.project.assets / 'keep.png')
        far = 1e5
        wide = {'overlays': [{'asset': 'keep.png', 'at': far, 'dur': far, 'mode': 'corner', 'keep': True}],
                'audio': [{'asset': 'sfx:slot', 'at': far, 'volume': 0, 'keep': True}]}
        for part in ('overlays', 'audio'):
            with self.assertRaises(ValueError, msg=part):                        # 平常：超出片長不收
                self.project.check_state({part: wide[part]})
        state = self.project.check_state(wide, fit=True)
        over, sound = state['overlays'][0], state['audio'][0]
        self.assertTrue(over['keep'] and sound['keep'])                          # 「保留」還在
        self.assertLess(over['at'], far)
        self.assertLess(sound['at'], far)
        self.assertTrue(0.2 <= over['dur'] < far)
        self.assertEqual(self.project.check_state(state), state)                 # 收進來的結果，平常的存檔收得下、不再變
        for bad in ({'at': -1, 'dur': 2}, {'at': 0, 'dur': 0.05}):               # 負的起點、太短的長度，帶 fit 也不收
            with self.assertRaises(ValueError, msg=bad):
                self.project.check_state({'overlays': [{'asset': 'keep.png', 'mode': 'corner', **bad}]}, fit=True)
        saved = self.project.commit(wide, None, fit=True)['state']
        self.assertEqual(saved['overlays'], state['overlays'])

    def test_dropping_a_freeze_pulls_items_in_instead_of_refusing(self):
        """「還原剪接」「清空全部」或在時間軸上刪掉定格：主軌變短，原本放得下的疊加素材與音軌收進新的長度，不整筆退回（F3）。
        上一份存檔也收不下的位置照舊不收；主軌沒變短的存檔照舊。"""
        from PIL import Image
        Image.new('RGB', (16, 16), 'blue').save(self.project.assets / 'keep.png')
        saved = self.project.add_freeze('s01', 60, 1.0)                          # 8 秒 → 9 秒；最遠收到 18 秒
        items = {'audio': [{'asset': 'sfx:slot', 'at': 17.0, 'volume': 0}],
                 'overlays': [{'asset': 'keep.png', 'at': 17.0, 'dur': 17.5, 'mode': 'corner'}]}
        full = self.project.save({**saved, **items})
        self.assertEqual((full['audio'][0]['at'], full['overlays'][0]['at'], full['overlays'][0]['dur']), (17.0, 17.0, 17.5))
        for part, beyond in (('audio', [{'asset': 'sfx:slot', 'at': 18.5, 'volume': 0}]),
                             ('overlays', [{'asset': 'keep.png', 'at': 18.5, 'dur': 1, 'mode': 'corner'}])):
            with self.assertRaises(ValueError, msg=part):                        # 有定格時也收不下的：主軌變短那次照樣不收
                self.project.check_state({**full, 'clips': [], 'freeze': [], part: beyond})
        for name, reset in (('還原剪接', {**full, 'clips': [], 'freeze': []}),
                            ('時間軸上刪掉定格', {**full, 'clips': [['s01', 0, None], ['s02', 0, None]]})):
            after = self.project.check_state(reset)                              # 修之前這裡整筆被退回
            self.assertEqual(after['freeze'], [], name)
            self.assertEqual((after['audio'][0]['at'], after['overlays'][0]['at'], after['overlays'][0]['dur']), (16.0, 16.0, 16.0), name)
        after = self.project.commit({**full, 'clips': [], 'freeze': []}, None)['state']     # 頁面存檔走的那條路，沒帶 fit
        self.assertEqual(self.project.check_state(after), after)                 # 收進來之後，平常的存檔收得下、不再變
        with self.assertRaises(ValueError):                                      # 主軌沒變短：超出照舊不收
            self.project.check_state({**after, 'audio': [{'asset': 'sfx:slot', 'at': 17.0, 'volume': 0}]})

    def test_cut_caption_lines_show_only_the_words_still_spoken(self):
        unit = {'u': 'v:mine.mp4', 'base': 0, 'len': 300, 'footage': 'mine.mp4', 'card': False, 'shot': None}
        lines = {'mine.mp4': [[0, 100, '甲乙丙丁戊己庚辛壬癸'], [100, 160, '第二句']]}
        whole = [[0, 100, '甲乙丙丁戊己庚辛壬癸', []], [100, 160, '第二句', []]]
        self.assertEqual(core.sub_events([unit], [[0, 300, 1.0]], {}, {}, lines), whole)                       # 沒剪：原樣
        self.assertEqual(core.sub_events([unit], [[0, 50, 1.0], [50, 300, 1.0]], {}, {}, lines), whole)        # 只是切開沒拿掉：原樣
        middle = core.sub_events([unit], [[0, 40, 1.0], [70, 300, 1.0]], {}, {}, lines)                        # 中間拿掉 40～70 格
        self.assertEqual(middle, [[0, 70, '甲乙丙丁辛壬癸', []], [70, 130, '第二句', []]])
        self.assertEqual(core.sub_events([unit], [[0, 60, 1.0]], {}, {}, lines), [[0, 60, '甲乙丙丁戊己', []]])  # 後半拿掉
        trace = []
        events = core.sub_events([unit], [[0, 40, 1.0], [70, 300, 1.0]], {}, {}, lines, None, trace)
        self.assertEqual([[row[1], row[2], events[row[3]][2]] for row in trace if row[6] != events[row[3]][2]],
                         [[0, 40, '甲乙丙丁辛壬癸'], [70, 100, '甲乙丙丁辛壬癸']])                              # 預覽：這兩段來源都顯示併好的那一句
        clocks = {'mine.mp4': lambda a, b, text: [[a + 5 * k, a + 5 * k + 5] for k in range(len(text))] if text[0] == '甲' else None}
        timed = core.sub_events([unit], [[0, 20, 1.0], [35, 300, 1.0]], {}, {}, lines, clocks)                  # 有逐詞時間：照每個字講的時間
        self.assertEqual(timed[0][2], '甲乙丙丁辛壬癸')

    def test_saving_fewer_items_keeps_one_rollback_copy(self):
        """清空全部、多選刪除之類讓東西變少的存檔：變少前那份留在 edits.prev.json（只有一份）；只是變多或不變不動它。"""
        studio = self.project.studio
        one = {'audio': [{'asset': 'sfx:slot', 'at': 1, 'volume': 0}]}
        two = {'audio': [{'asset': 'sfx:slot', 'at': 1, 'volume': 0}, {'asset': 'sfx:slot', 'at': 2, 'volume': 0}]}
        self.project.save(self.project.check_state(one))
        self.project.save(self.project.check_state(two))
        self.assertFalse((studio / 'edits.prev.json').exists())        # 變多不留退回點
        self.project.save(self.project.check_state({}))                # 清空
        prev = json.loads((studio / 'edits.prev.json').read_text(encoding='utf-8'))
        self.assertEqual(len(prev['audio']), 2)                        # 退回點是清空前那份
        self.project.save(self.project.check_state(one))
        self.project.save(self.project.check_state({}))
        prev = json.loads((studio / 'edits.prev.json').read_text(encoding='utf-8'))
        self.assertEqual(len(prev['audio']), 1)                        # 永遠只留最近一份

    def test_picture_in_picture_fields_are_validated(self):
        from PIL import Image
        Image.new('RGB', (16, 16), 'green').save(self.project.assets / 'pip.png')
        item = {'asset': 'pip.png', 'at': 0, 'dur': 2, 'mode': 'corner', 'opacity': 0.6, 'scale': 0.4, 'shape': 'circle', 'border': 3}
        got = self.project.check_state({'overlays': [item]})['overlays'][0]
        self.assertEqual((got['opacity'], got['scale'], got['shape'], got['border']), (0.6, 0.4, 'circle', 3))
        plain = self.project.check_state({'overlays': [dict(item, opacity=1, shape='rect', border=0, scale=None)]})['overlays'][0]
        self.assertFalse({'opacity', 'shape', 'border', 'scale'} & set(plain))     # 預設值不寫進存檔
        for bad in ({'opacity': 0}, {'opacity': 2}, {'scale': 5}, {'shape': 'star'}, {'border': 99}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.project.check_state({'overlays': [dict(item, **bad)]})

    def test_duration_is_measured_once_per_unchanged_file(self):
        import wave
        from unittest import mock
        path = self.project.assets / 'tone.wav'
        with wave.open(str(path), 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b'\x00\x00' * 8000)
        real = core.subprocess.run
        with mock.patch.object(core.subprocess, 'run', side_effect=real) as spy:
            first, second = core.duration(path), core.duration(path)
            self.assertEqual((first, second, spy.call_count), (1.0, 1.0, 1))      # 第二次不再問 ffprobe
            with wave.open(str(path), 'wb') as w:                                   # 檔案變了就要重量
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(8000)
                w.writeframes(b'\x00\x00' * 16000)
            self.assertEqual(core.duration(path), 2.0)
            self.assertEqual(spy.call_count, 2)

    def test_music_ducks_under_speech(self):
        """配樂勾「說話時壓低」：人聲在時，配樂比不勾的低；人聲停了，兩者回到一樣大。音效不能勾。"""
        root = Path(self.dir.name)
        base, tune, out_duck, out_plain = root / 'dbase.mp4', root / 'tune.wav', root / 'duck.mp4', root / 'plain.mp4'
        # 前 4 秒有說話聲（440Hz 正弦代替），後 4 秒靜音；配樂是 1000Hz 正弦
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=black:s=320x180:r=30:d=8', '-f', 'lavfi',
                        '-i', 'sine=frequency=440:sample_rate=48000:d=4', '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo:d=4',
                        '-filter_complex', '[1:a]aformat=channel_layouts=stereo[a];[a][2:a]concat=n=2:v=0:a=1[o]', '-map', '0:v', '-map', '[o]',
                        '-t', '8', '-preset', 'ultrafast', str(base)], check=True, timeout=120)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=1000:sample_rate=48000:d=8', '-ac', '2', str(tune)],
                       check=True, timeout=60)
        (self.project.assets / 'tune.wav').write_bytes(tune.read_bytes()) if hasattr(self.project, 'assets') else None
        tune_name = 'tune.wav'
        try:
            self.project.asset_path(tune_name)
        except Exception:
            self.skipTest('素材夾放不進測試音檔')
        for out, duck in ((out_duck, True), (out_plain, False)):
            state = self.project.check_state({'audio': [dict({'asset': tune_name, 'at': 0, 'volume': -6}, **({'duck': True} if duck else {}))]})
            self.assertEqual(bool(state['audio'][0].get('duck')), duck)
            subprocess.run(core.compose_command(self.project, state, base, out), check=True, timeout=300)

        def band(path, t, hz):                                     # 取 t 秒起 1 秒裡 hz 附近的能量（dB）
            raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(t), '-t', '1', '-i', str(path), '-vn', '-ac', '1', '-ar', '48000',
                                  '-f', 's16le', '-'], capture_output=True, check=True, timeout=60).stdout
            x = np.frombuffer(raw, '<i2').astype(float)
            spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
            freqs = np.fft.rfftfreq(len(x), 1 / 48000)
            return 20 * np.log10(spec[(freqs > hz - 30) & (freqs < hz + 30)].max() + 1)
        self.assertLess(band(out_duck, 2.0, 1000), band(out_plain, 2.0, 1000) - 6)      # 有人聲時壓低至少 6 dB
        self.assertAlmostEqual(band(out_duck, 6.5, 1000), band(out_plain, 6.5, 1000), delta=2.0)   # 人聲停了回到原音量
        self.assertAlmostEqual(band(out_duck, 6.95, 1000), band(out_plain, 6.95, 1000), delta=1.0)  # 一路到片尾都在，不會少最後一秒
        with self.assertRaises(ValueError):
            self.project.check_state({'audio': [{'asset': 'sfx:slot', 'at': 1, 'volume': 0, 'duck': True}]})


if __name__ == '__main__':
    unittest.main()
