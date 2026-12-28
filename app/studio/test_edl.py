#!/usr/bin/env python3
"""EDL 匯出的不變量（純函式，不讀專案、不出片）。"""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import edl

ROWS = [{'name': None, 'label': '開場', 'a': 0, 'b': 30, 'speed': 1, 'len': 30},
        {'name': '口播 A.mp4', 'a': 15, 'b': 315, 'speed': 1, 'len': 300},
        {'name': '口播 A.mp4', 'a': 400, 'b': 520, 'speed': 2, 'len': 60},
        {'name': 'b-roll.mov', 'a': 0, 'b': 45, 'speed': 0.5, 'len': 90}]


class Invariants(unittest.TestCase):
    def test_the_text_is_what_an_editor_expects(self):
        text = edl.build('我的片\n第二行', ROWS)
        lines = text.splitlines()
        self.assertEqual(lines[:2], ['TITLE: 我的片 第二行', 'FCM: NON-DROP FRAME'])
        self.assertIn('001  BL       V     C        00:00:00:00 00:00:01:00 00:00:00:00 00:00:01:00', lines)
        self.assertIn('002  AX       AA/V  C        00:00:00:15 00:00:10:15 00:00:01:00 00:00:11:00', lines)
        self.assertIn('* FROM CLIP NAME: 口播 A.mp4', lines)
        self.assertIn('003  AX       AA/V  C        00:00:13:10 00:00:17:10 00:00:11:00 00:00:13:00', lines)
        self.assertIn('M2   AX       060.0                00:00:13:10', lines)                # 兩倍速＝每秒 60 格
        self.assertIn('M2   AX       015.0                00:00:00:00', lines)
        self.assertTrue(any('帶不過去' in line and '字幕' in line for line in lines))          # 會掉什麼寫在檔案裡
        self.assertEqual(edl.code(30 * 3723 + 7), '01:02:03:07')
        self.assertEqual(edl.frames('01:02:03:07'), 30 * 3723 + 7)
        self.assertEqual(edl.build('', []).splitlines()[0], 'TITLE: BeatCut')

    def test_write_then_read_gives_back_every_piece(self):
        back = edl.parse(edl.build('x', ROWS))
        self.assertEqual([(r['name'], r['speed'], r['len']) for r in back], [(r['name'], r['speed'], r['len']) for r in ROWS])
        self.assertEqual([(r['a'], r['b']) for r in back[1:]], [(r['a'], r['b']) for r in ROWS[1:]])
        self.assertEqual([r['black'] for r in back], [True, False, False, False])

    def test_random_timelines_keep_every_invariant(self):
        rng = random.Random(11)
        for _ in range(300):
            rows = []
            for _ in range(rng.randint(0, 30)):
                speed = rng.choice([0.5, 0.75, 1, 1.25, 1.5, 2])
                a = rng.randint(0, 100000)
                b = a + rng.randint(3, 3000)
                name = rng.choice([None, 'a.mp4', '長片 final (1).mov'])
                rows.append({'name': name, 'label': 's01', 'a': a, 'b': b, 'speed': speed if name else 1, 'len': max(1, round((b - a) / (speed if name else 1)))})
            text = edl.build('t', rows)
            self.assertEqual(text, edl.build('t', rows))
            back = edl.parse(text)
            self.assertEqual(len(back), len(rows))
            at = 0
            for row, got in zip(rows, back):
                self.assertEqual(got['at'], at)                                               # 首尾相接
                at += row['len']
                self.assertEqual((got['name'], got['len'], got['speed']), (row['name'], row['len'], row['speed']))
                if row['name']:
                    self.assertEqual((got['a'], got['b']), (row['a'], row['b']))
                    self.assertEqual(max(1, round((got['b'] - got['a']) / got['speed'])), got['len'])   # 來源長度÷速度＝成片長度
            self.assertEqual(at, sum(r['len'] for r in rows))


if __name__ == '__main__':
    unittest.main(verbosity=1)
