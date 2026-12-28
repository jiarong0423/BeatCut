#!/usr/bin/env python3
"""逐刀清單與單刀救回的不變量（純函式，不讀專案、不出片）。"""
import copy
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cutlist as c
import roughcut

FPS = 30
UNITS = [{'u': 'v:a.mp4', 'len': 900, 'card': False, 'footage': 'a.mp4'}, {'u': 'v:b.mp4', 'len': 600, 'card': False, 'footage': 'b.mp4'}]
WHOLE = [('v:a.mp4', 0, 900, 1.0), ('v:b.mp4', 0, 600, 1.0)]


def without(clips, unit, ranges):
    """跟頁面的 without 一樣：片段扣掉 ranges，剩不到 3 格的丟掉。"""
    out = []
    for name, a, b, speed in clips:
        if name != unit:
            out.append((name, a, b, speed))
            continue
        at = a
        for x, y in sorted(ranges):
            x, y = max(x, a), min(y, b)
            if y - x < 3:
                continue
            if x - at >= 3:
                out.append((name, at, x, speed))
            at = max(at, y)
        if b - at >= 3:
            out.append((name, at, b, speed))
    return out


def used(clips, unit):
    return sorted((a, b) for name, a, b, _ in clips if name == unit)


def joined(clips):
    """相連、同速、同一支的片段併起來（切開但沒動過的接縫不算差別）。"""
    out = []
    for name, a, b, speed in clips:
        if out and out[-1][0] == name and out[-1][2] == a and out[-1][3] == speed:
            out[-1] = (name, out[-1][1], b, speed)
        else:
            out.append((name, a, b, speed))
    return out


def frames_in(ranges):
    return sum(b - a for a, b in ranges)


def keys(result):
    return [(r['unit'], r['a'], r['b']) for r in result['rows']]


def random_clips(rng):
    """隨機切、刪、搬、變速：每個單元的片段互不重疊。"""
    clips = []
    for unit in UNITS:
        marks = sorted(rng.sample(range(3, unit['len'] - 3, 3), rng.randint(2, 12)))
        edges = [0] + marks + [unit['len']]
        for a, b in zip(edges, edges[1:]):
            if rng.random() < 0.6:
                clips.append((unit['u'], a + rng.choice([0, 0, 1, 4]) if b - a > 12 else a, b, rng.choice([1.0, 1.0, 1.0, 0.5, 2.0])))
    if not clips:
        clips = [('v:a.mp4', 0, 30, 1.0)]
    if rng.random() < 0.4:
        rng.shuffle(clips)
    return clips


SEGMENTS = [{'words': [[0.50, 0.90, '大家'], [0.90, 1.30, '好'], [1.60, 1.90, '嗯'], [2.20, 2.60, '今天'], [2.60, 3.10, '要講'],
                       [3.10, 3.60, '剪片。'], [5.00, 5.40, '第一'], [5.40, 5.80, '步驟'], [5.80, 6.30, '是'], [6.30, 6.80, '匯入。'],
                       [8.00, 8.40, '第一'], [8.40, 8.80, '步驟'], [8.80, 9.30, '是'], [9.30, 9.90, '匯入素材。'],
                       [12.0, 12.5, '然後'], [12.5, 13.0, '按'], [13.0, 13.6, '聽寫。']]}]
WORDS = [(w['s'] * FPS, w['e'] * FPS, w['raw'].strip()) for w in roughcut.words_of(SEGMENTS)]
QUIET = [[0, 12], [42, 45], [60, 63], [111, 147], [207, 237], [300, 357], [411, 897]]


class Invariants(unittest.TestCase):
    def test_untouched_film_lists_nothing(self):
        got = c.listing(WHOLE, UNITS)
        self.assertEqual((got['rows'], got['removed_seconds'], got['count']), ([], 0, {}))

    def test_removed_and_used_tile_every_unit_exactly(self):
        rng = random.Random(7)
        for _ in range(300):
            clips = random_clips(rng)
            gone = c.removed(clips, UNITS)
            for unit in UNITS:
                spans = sorted(used(clips, unit['u']) + [(a, b) for name, a, b in gone if name == unit['u']])
                self.assertEqual(spans[0][0], 0)
                self.assertEqual(spans[-1][1], unit['len'])
                for (_, b), (a, _) in zip(spans, spans[1:]):
                    self.assertEqual(a, b)                            # 沒有洞、沒有重疊

    def test_rows_cover_the_removed_frames_and_never_touch_a_kept_frame(self):
        rng = random.Random(11)
        plan = roughcut.plan(SEGMENTS, 900, FPS)['cuts']
        for _ in range(300):
            clips = random_clips(rng)
            got = c.listing(clips, UNITS, {'v:a.mp4': plan}, {'v:a.mp4': WORDS}, {'v:a.mp4': QUIET})
            gone = c.removed(clips, UNITS)
            self.assertEqual(sum(r['frames'] for r in got['rows']), sum(b - a for _, a, b in gone))
            self.assertEqual(sum(got['count'].values()), len(got['rows']))
            for row in got['rows']:
                self.assertFalse(any(row['a'] < y and x < row['b'] for x, y in used(clips, row['unit'])))
                gap = next((a, b) for name, a, b in gone if name == row['unit'] and a <= row['a'] and row['b'] <= b)
                self.assertTrue(row['frames'] >= c.MIN_CLIP or gap[1] - gap[0] < c.MIN_CLIP)
                self.assertGreaterEqual(row['at'], 0)

    def test_restoring_one_row_brings_back_exactly_that_piece(self):
        rng = random.Random(23)
        plan = roughcut.plan(SEGMENTS, 900, FPS)['cuts']
        for _ in range(300):
            clips = random_clips(rng)
            args = ({'v:a.mp4': plan}, {'v:a.mp4': WORDS}, {'v:a.mp4': QUIET})
            before = c.listing(clips, UNITS, *args)
            if not before['rows']:
                continue
            row = rng.choice(before['rows'])
            kept = copy.deepcopy(clips)
            after_clips = c.restore(clips, UNITS, row['unit'], row['a'], row['b'])
            self.assertEqual(clips, kept)                             # 不改傳進來的
            for unit in UNITS:
                more = row['frames'] if unit['u'] == row['unit'] else 0
                self.assertEqual(frames_in(used(after_clips, unit['u'])), frames_in(used(clips, unit['u'])) + more)
                spans = used(after_clips, unit['u'])
                self.assertTrue(all(b <= a for (_, b), (a, _) in zip(spans, spans[1:])))     # 不重疊
            self.assertTrue(any(name == row['unit'] and a <= row['a'] and row['b'] <= b for name, a, b, _ in after_clips))
            self.assertEqual(sorted(keys(c.listing(after_clips, UNITS, *args))), sorted(k for k in keys(before) if k != (row['unit'], row['a'], row['b'])))

    def test_restore_keeps_the_order_and_speed_of_everything_else(self):
        rng = random.Random(31)
        for _ in range(300):
            clips = random_clips(rng)
            rows = c.listing(clips, UNITS)['rows']
            if not rows:
                continue
            row = rng.choice(rows)
            after = c.restore(clips, UNITS, row['unit'], row['a'], row['b'])

            back = []                                                 # 把救回的那一段再扣掉，要跟原本一模一樣
            for name, a, b, speed in after:
                if name != row['unit'] or b <= row['a'] or a >= row['b']:
                    back.append((name, a, b, speed))
                    continue
                if a < row['a']:
                    back.append((name, a, row['a'], speed))
                if b > row['b']:
                    back.append((name, row['b'], b, speed))
            self.assertEqual(back, clips)

    def test_restoring_everything_gives_the_original_film_back(self):
        rng = random.Random(41)
        for _ in range(200):
            clips = [x for x in random_clips(random.Random(rng.random())) if x[3] == 1.0]
            clips.sort(key=lambda x: ([u['u'] for u in UNITS].index(x[0]), x[1]))        # 沒搬動過、原速
            rows = c.listing(clips or [('v:a.mp4', 0, 30, 1.0)], UNITS)['rows']
            order = list(rows)
            rng.shuffle(order)
            now = clips or [('v:a.mp4', 0, 30, 1.0)]
            for row in order:                                          # 一刀一刀、順序隨便
                now = c.restore(now, UNITS, row['unit'], row['a'], row['b'])
            self.assertEqual(joined(now), WHOLE)                       # 使用者自己切開的接縫照留，畫面是連續的
            self.assertEqual(joined(c.restore_many(clips or [('v:a.mp4', 0, 30, 1.0)], UNITS, [(r['unit'], r['a'], r['b']) for r in rows])), WHOLE)

    def test_a_piece_already_in_the_film_is_refused(self):
        clips = without(WHOLE, 'v:a.mp4', [(100, 200)])
        for a, b in [(90, 150), (150, 260), (0, 50), (100, 901), (-1, 150), (150, 150)]:
            with self.assertRaises(ValueError):
                c.restore(clips, UNITS, 'v:a.mp4', a, b)
        with self.assertRaises(ValueError):
            c.restore(clips, UNITS, 'v:nope.mp4', 100, 200)
        with self.assertRaises(ValueError):
            c.restore_many(clips, UNITS, [('v:a.mp4', 100, 150), ('v:a.mp4', 140, 200)])   # 有一刀不行就整個不做
        self.assertEqual(c.restore(clips, UNITS, 'v:a.mp4', 100, 200), WHOLE)

    def test_word_cuts_come_back_with_their_reason_and_words(self):
        plan = roughcut.plan(SEGMENTS, 900, FPS)['cuts']
        self.assertTrue(plan)
        clips = without(WHOLE, 'v:a.mp4', [(a, b) for a, b, _, _ in plan])
        got = c.listing(clips, UNITS, {'v:a.mp4': plan}, {'v:a.mp4': WORDS}, {'v:a.mp4': QUIET})
        self.assertEqual([(r['a'], r['b'], r['why'], r['text']) for r in got['rows']], [tuple(x) for x in plan])
        self.assertEqual({r['kind'] for r in got['rows']}, {'filler', 'retake'})
        self.assertIn('嗯', [r['text'] for r in got['rows']])
        self.assertEqual(got['removed_seconds'], roughcut.plan(SEGMENTS, 900, FPS)['removed_seconds'])

    def test_quiet_cuts_are_called_quiet_and_hand_cuts_show_the_lost_words(self):
        clips = without(WHOLE, 'v:a.mp4', [(111, 147), (300, 357)])
        got = c.listing(clips, UNITS, {'v:a.mp4': []}, {'v:a.mp4': WORDS}, {'v:a.mp4': QUIET})
        self.assertEqual([(r['kind'], r['why'], r['text']) for r in got['rows']], [('quiet', '空白', '')] * 2)
        clips = without(WHOLE, 'v:a.mp4', [(360, 420)])                 # 12.0～14.0 秒：「然後按聽寫。」
        got = c.listing(clips, UNITS, {'v:a.mp4': []}, {'v:a.mp4': WORDS}, {'v:a.mp4': QUIET})
        self.assertEqual([(r['kind'], r['why'], r['text']) for r in got['rows']], [('manual', '自己剪的', '然後按聽寫。')])
        got = c.listing(clips, UNITS)                                    # 沒聽寫、沒量聲音：只知道是自己剪的
        self.assertEqual([(r['kind'], r['text']) for r in got['rows']], [('manual', '')])

    def test_a_word_cut_that_was_only_half_cut_is_not_blamed_on_the_word(self):
        plan = roughcut.plan(SEGMENTS, 900, FPS)['cuts']
        a, b, _, _ = next(x for x in plan if x[3] == '嗯')
        clips = without(WHOLE, 'v:a.mp4', [(a, a + 6)])                  # 只剪到「嗯」前面的停頓
        got = c.listing(clips, UNITS, {'v:a.mp4': plan}, {'v:a.mp4': WORDS}, {'v:a.mp4': QUIET})
        self.assertEqual([(r['a'], r['b'], r['why'] in ('空白', '自己剪的'), r['text']) for r in got['rows']], [(a, a + 6, True, '')])

    def test_deleted_whole_piece_goes_back_where_it_was(self):
        clips = [('v:a.mp4', 0, 300, 1.0), ('v:a.mp4', 300, 600, 1.0), ('v:a.mp4', 600, 900, 1.0), ('v:b.mp4', 0, 600, 1.0)]
        cut = [clips[0], clips[2], clips[3]]                             # 中間那段整段刪掉
        row = c.listing(cut, UNITS)['rows'][0]
        self.assertEqual((row['a'], row['b'], row['at']), (300, 600, 10.0))
        self.assertEqual(c.restore(cut, UNITS, 'v:a.mp4', 300, 600), WHOLE)
        gone = [clips[0], clips[1], clips[2]]                            # 整支 b 刪掉
        row = c.listing(gone, UNITS, labels={'v:b.mp4': '第二支'})['rows'][0]
        self.assertEqual((row['whole'], row['text'], row['at']), (True, '第二支', 30.0))
        self.assertEqual(c.restore(gone, UNITS, 'v:b.mp4', 0, 600), gone + [('v:b.mp4', 0, 600, 1.0)])
        first = [('v:b.mp4', 0, 600, 1.0)]                               # 整支 a 刪掉：放回 b 前面
        self.assertEqual(c.restore(first, UNITS, 'v:a.mp4', 0, 900), WHOLE)

    def test_a_whole_silent_video_that_was_deleted_is_not_called_quiet(self):
        gone = [('v:a.mp4', 0, 900, 1.0)]
        row, = c.listing(gone, UNITS, quiet={'v:b.mp4': [[0, 600]]})['rows']
        self.assertEqual((row['kind'], row['why'], row['whole']), ('manual', '自己剪的', True))

    def test_pieces_at_different_speeds_are_not_glued_together(self):
        clips = [('v:a.mp4', 0, 300, 2.0), ('v:a.mp4', 360, 900, 1.0), ('v:b.mp4', 0, 600, 1.0)]
        after = c.restore(clips, UNITS, 'v:a.mp4', 300, 360)
        self.assertEqual(after, [('v:a.mp4', 0, 360, 2.0), ('v:a.mp4', 360, 900, 1.0), ('v:b.mp4', 0, 600, 1.0)])
        row = c.listing(clips, UNITS)['rows'][0]
        self.assertEqual(row['at'], 5.0)                                 # 300 格 2 倍速＝成片 5 秒處

    def test_freeze_units_are_never_listed(self):
        units = UNITS + [{'u': 'freeze:x', 'len': 60, 'card': False, 'freeze': {'of': 'v:a.mp4', 'frame': 10}}]
        self.assertEqual(c.listing(WHOLE, units)['rows'], [])
        with self.assertRaises(ValueError):
            c.restore(WHOLE, units, 'freeze:x', 0, 60)

    def test_same_input_same_output(self):
        rng = random.Random(5)
        clips = random_clips(rng)
        plan = roughcut.plan(SEGMENTS, 900, FPS)['cuts']
        args = (clips, UNITS, {'v:a.mp4': plan}, {'v:a.mp4': WORDS}, {'v:a.mp4': QUIET})
        kept = copy.deepcopy(args)
        self.assertEqual(c.listing(*args), c.listing(*args))
        self.assertEqual(args, kept)


if __name__ == '__main__':
    unittest.main(verbosity=1)
