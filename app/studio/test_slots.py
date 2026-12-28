#!/usr/bin/env python3
"""模板素材欄位的不變量（純函式，不讀專案、不出片）。"""
import copy
import json
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import slots as s

KINDS = {'b1.mp4': 'video', 'b2.mp4': 'video', 'b3.mp4': 'video', 'c1.png': 'image', 'c2.png': 'image', 'song.mp3': 'audio'}
OVERLAYS = [{'asset': 'b1.mp4', 'at': 2.0, 'dur': 3.0, 'mode': 'broll'},
            {'asset': 'c1.png', 'at': 6.0, 'dur': 4.0, 'mode': 'corner', 'scale': 0.3, 'shape': 'round', 'x': 0.6, 'y': 0.1},
            {'asset': 'b2.mp4', 'at': 12.0, 'dur': 5.0, 'mode': 'split'},
            {'asset': 'c2.png', 'at': 20.0, 'dur': 2.0, 'mode': 'full', 'opacity': 0.8}]
ASSETS = [{'name': 'b1.mp4', 'kind': 'video', 'seconds': 8.0, 'role': 'cover'}, {'name': 'talk.mp4', 'kind': 'video', 'seconds': 60.0, 'role': 'main'},
          {'name': 'b2.mp4', 'kind': 'video', 'seconds': 9.0, 'role': 'cover'}, {'name': 'c1.png', 'kind': 'image', 'seconds': None, 'role': 'card'},
          {'name': 'c2.png', 'kind': 'image', 'seconds': None, 'role': 'card'}, {'name': 'song.mp3', 'kind': 'audio', 'seconds': 90.0, 'role': 'music'}]


def shape(items):
    return [{k: v for k, v in item.items() if k != 'asset'} for item in items]


class Invariants(unittest.TestCase):
    def test_overlays_become_named_slots_in_time_order(self):
        got = s.capture(list(reversed(OVERLAYS)), KINDS, 30.0)
        self.assertEqual([(g['label'], g['role'], g['from'], g['dur'], g['mode']) for g in got],
                         [('補畫面 1', 'cover', 2.0, 3.0, 'broll'), ('圖卡 1', 'card', 6.0, 4.0, 'corner'),
                          ('補畫面 2', 'cover', 12.0, 5.0, 'split'), ('圖卡 2', 'card', 20.0, 2.0, 'full')])
        self.assertEqual({k: got[1][k] for k in ('scale', 'shape', 'x', 'y')}, {'scale': 0.3, 'shape': 'round', 'x': 0.6, 'y': 0.1})
        self.assertNotIn('asset', json.dumps(got))                                            # 素材本身不存，只存位置
        self.assertEqual(s.summary(got), '補畫面 2、圖卡 2')
        self.assertEqual(s.clean(got), got)
        whole = s.capture([{'asset': 'c1.png', 'at': 0.0, 'dur': 30.0, 'mode': 'full'}], KINDS, 30.0)
        self.assertTrue(whole[0]['whole'])
        self.assertEqual(s.capture([{'asset': 'song.mp3', 'at': 0, 'dur': 5, 'mode': 'broll'}, {'asset': 'gone.mov', 'at': 0, 'dur': 5, 'mode': 'broll'}], KINDS, 30.0), [])

    def test_saving_then_applying_to_the_same_film_puts_everything_back(self):
        got = s.fill(s.capture(OVERLAYS, KINDS, 30.0), ASSETS, 30.0)
        self.assertEqual(shape(got['placed']), shape(OVERLAYS))
        self.assertEqual([p['asset'] for p in got['placed']], ['b1.mp4', 'c1.png', 'b2.mp4', 'c2.png'])
        self.assertEqual(got['notes'], [])

    def test_length_rules_are_applied_and_reported(self):
        slots = s.capture(OVERLAYS, KINDS, 30.0)
        short = s.fill(slots, ASSETS, 14.0)                                                   # 片子只有 14 秒
        self.assertEqual([(p['at'], p['dur']) for p in short['placed']], [(2.0, 3.0), (6.0, 4.0), (12.0, 2.0)])
        self.assertEqual(len(short['notes']), 2)
        self.assertIn('補畫面 2：片子不夠長，從 5.0 秒截成 2.0 秒', short['notes'])
        self.assertIn('圖卡 2：片子只有 14.0 秒，放不到 20.0 秒那裡', short['notes'])
        tiny = [dict(ASSETS[0], seconds=1.2)] + ASSETS[1:]                                    # 素材比欄位短：照素材的長度
        got = s.fill(slots, tiny, 30.0)
        self.assertEqual((got['placed'][0]['at'], got['placed'][0]['dur']), (2.0, 1.2))
        self.assertTrue(any('b1.mp4 只有 1.2 秒' in n for n in got['notes']))
        crumb = [dict(ASSETS[0], seconds=0.3)] + ASSETS[1:]                                   # 短到放哪都不行的影片不拿：下一個素材遞補
        got = s.fill(slots, crumb, 30.0)
        self.assertEqual([(p['asset'], p['at']) for p in got['placed']], [('b2.mp4', 2.0), ('c1.png', 6.0), ('c2.png', 20.0)])
        self.assertEqual(got['notes'], ['補畫面 2：沒有素材可放（素材庫裡分到「補畫面」的不夠）'])
        whole = s.fill([{'role': 'card', 'label': '圖卡 1', 'from': 0.0, 'dur': 30.0, 'mode': 'full', 'whole': True}], ASSETS, 75.0)
        self.assertEqual((whole['placed'][0]['dur'], whole['notes']), (75.0, []))               # 整支的背景：蓋到新片子的片尾

    def test_not_enough_material_leaves_the_slot_empty_and_says_so(self):
        slots = s.capture(OVERLAYS, KINDS, 30.0)
        got = s.fill(slots, [a for a in ASSETS if a['name'] != 'b2.mp4'], 30.0)
        self.assertEqual([p['asset'] for p in got['placed']], ['b1.mp4', 'c1.png', 'c2.png'])
        self.assertEqual(got['notes'], ['補畫面 2：沒有素材可放（素材庫裡分到「補畫面」的不夠）'])
        main_only = s.fill(slots, [ASSETS[1]], 30.0)                                          # 主畫面的影片不拿來當補畫面
        self.assertEqual((main_only['placed'], len(main_only['notes'])), ([], 4))
        wrong = s.fill(slots, [{'name': 'x.png', 'kind': 'image', 'seconds': None, 'role': 'cover'}], 30.0)
        self.assertEqual(wrong['placed'], [])                                                 # 角色和種類對不上的不拿

    def test_what_is_already_on_the_film_is_neither_reused_nor_covered(self):
        slots = s.capture(OVERLAYS, KINDS, 30.0)
        busy = [{'asset': 'b1.mp4', 'at': 12.5, 'dur': 2.0, 'mode': 'broll'}]
        got = s.fill(slots, ASSETS, 30.0, busy)
        self.assertNotIn('b1.mp4', [p['asset'] for p in got['placed']])                       # 已經放上去的不再拿
        self.assertEqual([(p['asset'], p['at']) for p in got['placed']], [('b2.mp4', 2.0), ('c1.png', 6.0), ('c2.png', 20.0)])
        self.assertTrue(any('補畫面 2' in n for n in got['notes']))
        corner = s.fill(slots, ASSETS, 30.0, [{'asset': 'z.png', 'at': 6.0, 'dur': 4.0, 'mode': 'broll'}])
        self.assertIn('c1.png', [p['asset'] for p in corner['placed']])                       # 小窗可以疊在滿版上

    def test_applying_at_the_playhead_shifts_every_slot(self):
        got = s.fill(s.capture(OVERLAYS, KINDS, 30.0), ASSETS, 60.0, at=10.0)
        self.assertEqual([p['at'] for p in got['placed']], [12.0, 16.0, 22.0, 30.0])

    def test_bad_slots_are_refused_when_saving(self):
        good = s.capture(OVERLAYS, KINDS, 30.0)
        for bad in ('x', [1], [dict(good[0], role='main')], [dict(good[0], mode='tile')], [dict(good[0], dur=0)], [dict(good[0], **{'from': -1})],
                    [dict(good[0], dur=True)], good * 20):
            with self.assertRaises(ValueError):
                s.clean(bad)

    def test_random_films_keep_every_invariant(self):
        rng = random.Random(11)
        for _ in range(400):
            n = rng.randint(0, 8)
            overlays, t = [], 0.0
            for k in range(n):
                t += rng.uniform(0.0, 6.0)
                kind = rng.choice(['video', 'image'])
                long = round(rng.uniform(0.3, 8.0), 2)
                overlays.append({'asset': f'{kind}{k}', 'at': round(t, 2), 'dur': long, 'mode': rng.choice(s.MODES)})
                t += long
            kinds = {o['asset']: o['asset'].rstrip('0123456789') for o in overlays}
            slots = s.capture(overlays, kinds, t + 1)
            assets = [{'name': f'a{k}', 'kind': rng.choice(['video', 'image', 'audio']), 'seconds': round(rng.uniform(0.2, 12.0), 2), 'role': rng.choice(['cover', 'card', 'main', 'music'])}
                      for k in range(rng.randint(0, 10))]
            busy = [{'asset': rng.choice(assets)['name'] if assets and rng.random() < 0.5 else 'old', 'at': round(rng.uniform(0, 30), 2), 'dur': round(rng.uniform(0.5, 6), 2),
                     'mode': rng.choice(s.MODES)} for _ in range(rng.randint(0, 3))]
            dur, at = round(rng.uniform(1.0, 50.0), 2), rng.choice([0.0, 0.0, round(rng.uniform(0, 10), 2)])
            frozen = copy.deepcopy((slots, assets, busy))
            got = s.fill(slots, assets, dur, busy, at)
            self.assertEqual((slots, assets, busy), frozen)                                    # 不改傳進來的
            self.assertEqual(got, s.fill(slots, assets, dur, busy, at))                        # 同輸入同輸出
            names = [p['asset'] for p in got['placed']]
            self.assertEqual(len(names), len(set(names)))
            self.assertFalse(set(names) & {b['asset'] for b in busy})
            by_name = {a['name']: a for a in assets}
            self.assertLessEqual(len(got['placed']), len(slots))
            self.assertGreaterEqual(len(got['placed']) + len(got['notes']), len(slots))        # 每個欄位不是放了就是有說明
            walls = [(b['at'], b['at'] + b['dur']) for b in busy if b['mode'] != 'corner']
            for p in got['placed']:
                asset = by_name[p['asset']]
                self.assertEqual(s.ROLE_OF[asset['kind']], asset['role'])
                self.assertTrue(p['at'] >= at - 1e-9 and p['dur'] >= s.MIN and p['at'] + p['dur'] <= dur + 0.011, (p, dur))
                self.assertLessEqual(p['dur'], max(sl['dur'] for sl in slots) + 0.011)
                if asset['kind'] == 'video':
                    self.assertLessEqual(p['dur'], asset['seconds'] + 0.011)
                if p['mode'] != 'corner':
                    self.assertFalse(any(p['at'] < b - 0.05 and p['at'] + p['dur'] > a + 0.05 for a, b in walls), (p, walls))


class AutoCover(unittest.TestCase):
    """自動補畫面的位置：只落在句子開頭、留片頭片尾、彼此隔開。"""

    SPOKEN = [[0.5, 2.5, '開場'], [3.2, 9.0, '很長的一句'], [9.5, 10.2, '短句'], [12.0, 14.0, '甲'], [16.0, 18.5, '乙'], [26.0, 29.5, '快結束'], [29.0, 30.0, '尾']]

    def test_each_piece_starts_at_a_sentence_and_keeps_head_tail_and_gaps(self):
        got = s.auto(self.SPOKEN, 30.0, 9)
        self.assertEqual([(x['from'], x['dur']) for x in got], [(3.2, 4.0), (16.0, 2.5)])      # 12 秒、26 秒那兩句離上一段不到 8 秒：不放
        self.assertEqual([x['label'] for x in got], ['補畫面 1', '補畫面 2'])
        self.assertTrue(all(x['role'] == 'cover' and x['mode'] == 'broll' for x in got))
        self.assertEqual(len(s.auto(self.SPOKEN, 30.0, 1)), 1)                                 # 素材只有一個：只排一段
        self.assertEqual(s.auto(self.SPOKEN, 4.0, 9), [])                                      # 片子太短：不放
        self.assertEqual(s.auto([], 30.0, 0), [])
        early = s.auto([[0.7, 1.9, '甲'], [2.0, 2.9, '乙']], 15.2, 9)                           # 字幕只在片頭：後面沒字幕的空檔照固定間隔放
        self.assertEqual([(x['from'], x['dur']) for x in early], [(3.0, 4.0)])
        self.assertEqual([(x['from'], x['dur']) for x in s.auto([[0.7, 1.9, '甲']], 40.0, 9)], [(3.0, 4.0), (15.0, 4.0), (27.0, 4.0)])
        plain = s.auto([], 40.0, 9)                                                            # 沒字幕：固定間隔
        self.assertEqual([(x['from'], x['dur']) for x in plain], [(3.0, 4.0), (15.0, 4.0), (27.0, 4.0)])

    def test_random_films_keep_every_invariant(self):
        rng = random.Random(3)
        for _ in range(400):
            dur, at, spoken = rng.uniform(1, 120), 0.0, []
            while at < dur and rng.random() < 0.95:
                a = at + rng.uniform(0, 3)
                b = a + rng.uniform(0.2, 9)
                spoken.append([round(a, 2), round(min(b, dur), 2), 'x'])
                at = b
            spoken = [r for r in spoken if r[0] < r[1]] if rng.random() < 0.85 else []
            count = rng.randint(0, 12)
            frozen = copy.deepcopy(spoken)
            got = s.auto(spoken, dur, count)
            self.assertEqual(spoken, frozen)
            self.assertEqual(got, s.auto(spoken, dur, count))
            self.assertLessEqual(len(got), count)
            starts = {r[0] for r in spoken}
            for x in got:
                self.assertGreaterEqual(x['from'], 3.0 - 1e-9)                                 # 片頭留給人
                self.assertLessEqual(x['from'] + x['dur'], dur - 2.0 + 1e-6)                   # 片尾留給人
                self.assertTrue(1.5 - 1e-9 <= x['dur'] <= 4.0 + 1e-9)
                inside = [r for r in spoken if r[0] < x['from'] + x['dur'] - 1e-6 and x['from'] < r[1] - 1e-6]
                self.assertTrue(x['from'] in starts or not inside, (x, inside))                # 從句子開頭開始，不然就整段落在沒字幕的空檔裡
            for left, right in zip(got, got[1:]):
                self.assertGreaterEqual(right['from'], left['from'] + left['dur'] + 8.0 - 0.011)   # 彼此隔開
            self.assertEqual(s.clean(got), got)                                                # 是合格的素材欄位，可以直接交給 fill


class TemplatePerRatio(unittest.TestCase):
    """頁面裡 templateForRatio 的不變量：從 ui.html 取出來用 node 跑。"""

    def pick(self, cases):
        import re
        import subprocess
        from pathlib import Path
        page = (Path(__file__).resolve().parent / 'ui.html').read_text(encoding='utf-8')
        source = re.search(r'function templateForRatio\(.*?\n}\n', page, re.S).group(0)
        code = source + f'\nconst list = {json.dumps(self.LIST)};\nconsole.log(JSON.stringify({json.dumps(cases)}.map(([key, ratio]) => {{ const r = templateForRatio(list, list.find(t => t.key === key), ratio); return [r.template.key, r.note]; }})));'
        return json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)

    LIST = [{'key': 'built', 'name': '內建'}, {'key': 'a169', 'name': '口播', 'mine': True, 'ratio': '16:9'}, {'key': 'a916', 'name': '口播', 'mine': True, 'ratio': '9:16'},
            {'key': 'old', 'name': '舊的', 'mine': True}, {'key': 'b916', 'name': '直式', 'mine': True, 'ratio': '9:16'}]

    def test_the_copy_for_the_current_ratio_is_used_and_a_missing_one_is_said(self):
        got = self.pick([('a169', '16:9'), ('a169', '9:16'), ('a916', '16:9'), ('a169', '1:1'), ('old', '16:9'), ('old', '9:16'), ('built', '9:16'), ('b916', '16:9')])
        self.assertEqual(got[0], ['a169', ''])                                               # 比例一樣：原樣
        self.assertEqual(got[1][0], 'a916')                                                  # 有同名的直式版：改用它
        self.assertIn('9:16', got[1][1])
        self.assertEqual(got[2][0], 'a169')
        self.assertEqual(got[3][0], 'a169')                                                  # 沒有方形版：照用，並說位置可能要調
        self.assertIn('1:1', got[3][1])
        self.assertIn('16:9', got[3][1])
        self.assertEqual(got[4], ['old', ''])                                                # 以前存的沒記比例：當 16:9
        self.assertEqual(got[5][0], 'old')
        self.assertTrue(got[5][1])
        self.assertEqual(got[6], ['built', ''])                                              # 內建模板不分比例
        self.assertEqual(got[7][0], 'b916')
        self.assertTrue(got[7][1])


if __name__ == '__main__':
    unittest.main(verbosity=1)
