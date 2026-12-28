#!/usr/bin/env python3
"""品牌包的不變量（純函式，不讀專案、不出片）。"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import brand as b

KINDS = {'logo.png': 'image', 'card.png': 'image', 'b1.mp4': 'video', 'calm.wav': 'audio', 'voice.wav': 'audio'}
OVERLAYS = [{'asset': 'b1.mp4', 'at': 2.0, 'dur': 3.0, 'mode': 'broll'},
            {'asset': 'logo.png', 'at': 0, 'dur': 30.0, 'mode': 'corner', 'scale': 0.18, 'x': 0.8, 'y': 0.04, 'opacity': 0.9, 'keep': True},
            {'asset': 'card.png', 'at': 6.0, 'dur': 4.0, 'mode': 'corner', 'scale': 0.3}]
AUDIO = [{'asset': 'kit:tone-ding-high', 'at': 1, 'volume': -10}, {'asset': 'voice.wav', 'at': 0, 'volume': -3}, {'asset': 'calm.wav', 'at': 0, 'volume': -20}]
SUB = {'style': 'bold_box', 'font': 'noto'}
OUT = {'ratio': '9:16', 'theme': 'console', 'accent': '#48D6E8', 'height': 1080}
track_of = lambda name: '1_底樂/calm.wav' if name == 'calm.wav' else None


def kit():
    return b.capture('我的頻道', OVERLAYS, AUDIO, SUB, OUT, KINDS, 30.0, track_of)


class Invariants(unittest.TestCase):
    def test_only_the_four_brand_things_are_kept(self):
        got = kit()
        self.assertEqual(got, {'name': '我的頻道', 'substyle': SUB, 'accent': '#48d6e8',
                               'logo': {'asset': 'logo.png', 'x': 0.8, 'y': 0.04, 'scale': 0.18, 'opacity': 0.9},
                               'music': {'track': '1_底樂/calm.wav', 'volume': -20}})
        self.assertEqual(b.parts(got), '字幕樣式、主色、標誌、配樂')
        plain = b.capture('只有字', [], [], SUB, {}, KINDS, 30.0, track_of)
        self.assertEqual(plain, {'name': '只有字', 'substyle': SUB})                           # 沒有的就不存
        short = b.capture('短的不算標誌', OVERLAYS[2:], [], SUB, {'accent': '#48d6e8'}, KINDS, 30.0, track_of)
        self.assertEqual(sorted(short), ['name', 'substyle'])                                 # 只出現 4 秒的角落圖不是標誌；沒套版型的主色不存
        for bad in ('', ' ', '字' * 31, None):
            with self.assertRaises(ValueError):
                b.capture(bad, OVERLAYS, AUDIO, SUB, OUT, KINDS, 30.0, track_of)
        with self.assertRaises(ValueError):
            b.capture('空的', OVERLAYS[:1], AUDIO[:2], {}, {}, KINDS, 30.0, track_of)           # 沒有任何一樣可存

    def test_applying_puts_the_logo_over_the_whole_film_once_and_marks_it_kept(self):
        other = [{'asset': 'b9.mp4', 'at': 1.0, 'dur': 2.0, 'mode': 'broll'}, {'asset': 'logo.png', 'at': 3, 'dur': 5, 'mode': 'corner', 'scale': 0.5}]
        got = b.apply(kit(), other, {'theme': 'console'}, 48.2)
        marks = [o for o in got['overlays'] if o['asset'] == 'logo.png']
        self.assertEqual(marks, [{'asset': 'logo.png', 'at': 0, 'dur': 48.2, 'mode': 'corner', 'keep': True, 'x': 0.8, 'y': 0.04, 'scale': 0.18, 'opacity': 0.9}])
        self.assertEqual([o for o in got['overlays'] if o['asset'] != 'logo.png'], other[:1])  # 其他疊加素材原樣
        self.assertEqual((got['substyle'], got['accent'], got['music']), (SUB, '#48d6e8', {'track': '1_底樂/calm.wav', 'volume': -20}))
        self.assertEqual((got['done'], got['notes']), (['字幕樣式', '主色', '標誌', '配樂'], []))
        again = b.apply(kit(), got['overlays'], {'theme': 'console'}, 48.2)
        self.assertEqual(again['overlays'], got['overlays'])                                  # 套兩次和套一次一樣

    def test_what_cannot_be_done_is_said_not_forced(self):
        got = b.apply(kit(), OVERLAYS[:1], {}, 20.0, logo_ready=False)
        self.assertEqual(got['overlays'], OVERLAYS[:1])
        self.assertNotIn('accent', got)
        self.assertEqual(got['done'], ['字幕樣式', '配樂'])
        self.assertEqual(len(got['notes']), 2)
        self.assertTrue(any('logo.png' in n for n in got['notes']) and any('版型' in n for n in got['notes']))
        self.assertEqual(b.apply({'name': 'x', 'logo': {'asset': 'logo.png'}}, [], {}, 0.1)['overlays'], [])

    def test_save_then_apply_to_the_same_film_changes_nothing(self):
        got = b.apply(kit(), OVERLAYS, OUT, 30.0)
        key = lambda o: (o['asset'], o['at'])
        self.assertEqual(sorted(got['overlays'], key=key), sorted(OVERLAYS, key=key))
        self.assertEqual((got['substyle'], got['accent']), (SUB, OUT['accent'].lower()))

    def test_same_input_same_output_and_inputs_untouched(self):
        frozen = copy.deepcopy((OVERLAYS, AUDIO, SUB, OUT))
        one = kit()
        self.assertEqual(one, kit())
        saved = copy.deepcopy(one)
        self.assertEqual(b.apply(one, OVERLAYS, OUT, 30.0), b.apply(one, OVERLAYS, OUT, 30.0))
        self.assertEqual((OVERLAYS, AUDIO, SUB, OUT), frozen)
        self.assertEqual(one, saved)


if __name__ == '__main__':
    unittest.main(verbosity=1)
