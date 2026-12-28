#!/usr/bin/env python3
"""疊太滿提醒的不變量（純函式，不讀專案、不出片）。"""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import density as d


def kinds(result):
    return sorted({n['kind'] for n in result['notes']})


def seconds(rows):
    return round(sum(b - a for a, b, *_ in rows), 2)


class Invariants(unittest.TestCase):
    def test_empty_film_has_nothing_to_say(self):
        got = d.measure(8.0, cuts=[0, 2, 4, 6])
        self.assertEqual((got['ok'], got['notes'], got['plain_share']), (True, [], 1.0))
        self.assertTrue(d.measure(0.0)['ok'])

    def test_three_things_at_once_is_flagged_with_its_time(self):
        got = d.measure(8.0, overlays=[(1, 3, 'corner')], effects=[(2, 3)], texts=[(2.5, 2)], cuts=[0, 4])
        self.assertEqual(got['busy'], [[2.5, 4.0, 3]])
        self.assertEqual(kinds(got), ['busy'])
        self.assertIn('2.5～4.0 秒同時疊了 3 樣', got['notes'][0]['text'])

    def test_two_overlays_at_once_is_flagged_even_if_total_is_two(self):
        got = d.measure(10.0, overlays=[(0, 4, 'broll'), (2, 3, 'corner')], cuts=[0, 4])
        self.assertEqual(got['stacked'], [[2.0, 4.0, 2]])
        self.assertEqual(got['busy'], [])

    def test_brief_overlap_under_hold_is_not_flagged(self):
        got = d.measure(8.0, overlays=[(0, 2.3, 'corner'), (2, 2, 'corner')], cuts=[0, 4])        # 只疊 0.3 秒
        self.assertEqual(got['stacked'], [])
        got = d.measure(8.0, overlays=[(0, 2.5, 'corner'), (2, 2, 'corner')], cuts=[0, 4])        # 剛好 0.5 秒
        self.assertEqual(got['stacked'], [[2.0, 2.5, 2]])

    def test_things_after_the_end_do_not_count(self):
        got = d.measure(5.0, overlays=[(6, 2, 'corner'), (7, 2, 'corner')], effects=[(6, 3)], texts=[(6, 3)])
        self.assertTrue(got['ok'])
        got = d.measure(5.0, overlays=[(4, 9, 'corner'), (4, 9, 'corner')])                       # 超出片尾的部分截掉
        self.assertEqual(got['stacked'], [[4.0, 5.0, 2]])

    def test_long_take_without_a_picture_change_is_flagged(self):
        self.assertEqual(d.measure(30.0, cuts=[0, 21])['still'], [[0.0, 21.0]])
        self.assertEqual(d.measure(30.0, cuts=[0, 21], overlays=[(8, 3, 'broll')])['still'], [])          # 中間蓋一段 B-roll：0–8、11–21 都不超過
        self.assertEqual(d.measure(30.0, cuts=[0, 21], overlays=[(8, 3, 'corner')])['still'], [[0.0, 21.0]])   # 小窗不算換畫面
        self.assertEqual(d.measure(30.0, cuts=[0, 21], moves=[10.5])['still'], [[0.0, 10.5], [10.5, 21.0]])     # 鏡頭動作算換畫面，但兩邊都還是超過 10 秒
        self.assertEqual(d.measure(30.0, cuts=[0, 21], moves=[10.0, 20.0])['still'], [])

    def test_no_clean_picture_is_flagged_only_for_films_long_enough(self):
        full = [(0, 20, 'corner'), (20, 20, 'corner'), (40, 20, 'corner')]
        self.assertIn('plain', kinds(d.measure(60.0, overlays=full, cuts=range(0, 60, 5))))
        self.assertNotIn('plain', kinds(d.measure(60.0, overlays=full[:2], cuts=range(0, 60, 5))))   # 還有三分之一乾淨
        self.assertNotIn('plain', kinds(d.measure(6.0, overlays=[(0, 2, 'corner'), (2, 2, 'corner'), (4, 2, 'corner')], cuts=[0, 3])))   # 太短不看

    def test_ranges_are_sorted_inside_the_film_and_do_not_overlap(self):
        rng = random.Random(7)
        for _ in range(200):
            total = rng.uniform(3, 60)
            make = lambda n: [(rng.uniform(-2, total + 3), rng.uniform(0.1, 12)) for _ in range(n)]
            got = d.measure(total, overlays=[(a, b, rng.choice(['corner', 'broll'])) for a, b in make(rng.randint(0, 8))],
                            effects=make(rng.randint(0, 8)), texts=make(rng.randint(0, 8)), cuts=sorted(rng.uniform(0, total) for _ in range(5)))
            for name in ('busy', 'stacked', 'still'):
                rows = got[name]
                self.assertTrue(all(0 <= a < b <= total + 0.1 for a, b, *_ in rows), (name, rows))
                self.assertTrue(all(x[1] <= y[0] for x, y in zip(rows, rows[1:])), (name, rows))
            self.assertTrue(0.0 <= got['plain_share'] <= 1.0)
            self.assertEqual(got['ok'], not got['notes'])
            self.assertEqual([n['t0'] for n in got['notes'] if n['kind'] != 'plain'], sorted(n['t0'] for n in got['notes'] if n['kind'] != 'plain'))

    def test_adding_a_thing_never_makes_it_less_crowded(self):
        rng = random.Random(11)
        for _ in range(200):
            total = rng.uniform(5, 40)
            over = [(rng.uniform(0, total), rng.uniform(0.5, 8), 'corner') for _ in range(rng.randint(0, 5))]
            fx = [(rng.uniform(0, total), rng.uniform(0.5, 8)) for _ in range(rng.randint(0, 5))]
            before = d.measure(total, overlays=over, effects=fx)
            extra = (rng.uniform(0, total), rng.uniform(0.5, 8), 'corner')
            after = d.measure(total, overlays=over + [extra], effects=fx)
            self.assertGreaterEqual(seconds(after['busy']), seconds(before['busy']))
            self.assertGreaterEqual(seconds(after['stacked']), seconds(before['stacked']))
            self.assertLessEqual(after['plain_share'], before['plain_share'] + 1e-9)

    def test_same_spot_is_only_mentioned_once(self):
        got = d.measure(20.0, overlays=[(2, 4, 'corner'), (2, 4, 'corner')], texts=[(2, 4)], cuts=range(0, 20, 4))
        self.assertEqual((got['busy'], got['stacked']), ([[2.0, 6.0, 3]], [[2.0, 6.0, 2]]))    # 兩種都量到
        self.assertEqual([n['kind'] for n in got['notes']], ['busy'])                          # 提醒只講一次

    def test_whole_film_look_is_not_a_thing(self):
        things = dict(overlays=[(2, 4, 'corner')], texts=[(2, 4)], cuts=range(0, 20, 4))
        self.assertEqual(d.measure(20.0, effects=[(0, 20)], **things)['busy'], [])               # 整支的色調：不算
        self.assertEqual(d.measure(20.0, effects=[(2, 4)], **things)['busy'], [[2.0, 6.0, 3]])   # 只有那幾秒的特效：算

    def test_whole_film_backdrop_is_not_a_thing(self):
        things = dict(overlays=[(0, 20, 'cutout'), (2, 4, 'corner')], texts=[(2, 4)], cuts=range(0, 20, 4))
        got = d.measure(20.0, **things)
        self.assertEqual((got['busy'], got['stacked']), ([], []))                     # 整支的背景：不算疊加、不算一樣東西
        self.assertEqual(got['plain_share'], 0.8)
        self.assertEqual(d.measure(20.0, overlays=[(0, 9, 'cutout'), (2, 4, 'corner')], cuts=range(0, 20, 4))['stacked'], [[2.0, 6.0, 2]])   # 只蓋一段的照算

    def test_removing_the_flagged_things_clears_the_note(self):
        over = [(0, 4, 'corner'), (2, 4, 'corner'), (10, 2, 'corner')]
        got = d.measure(20.0, overlays=over, cuts=range(0, 20, 4))
        self.assertEqual(got['stacked'], [[2.0, 4.0, 2]])
        self.assertTrue(d.measure(20.0, overlays=[over[0], over[2]], cuts=range(0, 20, 4))['ok'])

    def test_limits_file_is_read_and_bad_values_fall_back(self):
        got = d.limits()
        self.assertEqual(set(got), set(d.DEFAULT))
        self.assertTrue(all(v > 0 for v in got.values()))
        loose = d.measure(8.0, overlays=[(0, 4, 'corner'), (0, 4, 'corner')], cuts=[0, 4], limit={'overlays_at_once': 2})
        self.assertEqual(loose['stacked'], [])

    def test_owner_film_numbers_from_1219_are_flagged(self):
        # 那支（A 版）的時間數字：整支一張背景底圖＋10 個接力的疊加素材（不重疊）、15 個文字貼紙（佔七成）、13 個鏡頭動作
        cuts = [0, 10.87, 13.6, 34.57, 37.23, 55.37, 63.3]
        over = [(0, 64.04, 'cutout'), (3.3, 1.5, 'broll'), (8.85, 3.5, 'corner'), (17.0, 1.9, 'broll'), (18.97, 4.4, 'corner'), (23.55, 2.35, 'broll'),
                (25.92, 1.5, 'broll'), (28.37, 4.6, 'corner'), (39.91, 3.3, 'corner'), (43.36, 5.2, 'broll'), (49.86, 1.5, 'broll')]
        texts = [(3.3, 7.58), (11.02, 2.59), (13.72, 3.0), (20.92, 3.2), (25.92, 3.5), (29.62, 3.4), (33.22, 1.38), (34.78, 2.5), (41.16, 2.1),
                 (43.36, 4.3), (47.86, 1.8), (49.86, 2.6), (52.66, 1.5), (54.26, 1.16), (59.84, 3.4)]
        moves = [(25.92, 2.0), (49.86, 2.0), (52.66, 2.0), (9.0, 0.5), (16.32, 0.5), (35.78, 0.5), (62.64, 0.5), (16.72, 4.0), (29.52, 3.6),
                 (34.88, 2.4), (10.88, 1.2), (37.28, 1.5)]
        got = d.measure(64.04, overlays=over, effects=moves + [(63.64, 0.4)], texts=texts, cuts=cuts, moves=[m[0] for m in moves])
        self.assertEqual(kinds(got), ['busy', 'plain'])
        self.assertEqual(got['stacked'], [])                                           # 背景底圖不算，其餘是接力不是重疊
        self.assertEqual(got['still'], [])
        self.assertEqual(len(got['busy']), 6)
        self.assertTrue(all(n == 3 for _, _, n in got['busy']))
        self.assertAlmostEqual(got['plain_share'], 0.158, delta=0.01)


if __name__ == '__main__':
    unittest.main()
