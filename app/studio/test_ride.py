#!/usr/bin/env python3
"""主軌剪了、搬了、變速之後，特效、貼字、疊加素材、音效跟著原本壓著的畫面走：頁面裡的純函式 ride 從 ui.html 取出來用 node 跑
（不開瀏覽器、不出片）。python3 -B test_ride.py

不變量：主軌沒變＝一個數字都不變；起點壓著的那一格還在＝新的起點還是壓著那一格；那一格被剪掉＝停在接縫；
  只剪不搬＝先後順序不變；從片頭開始的聲音留在片頭；蓋到片尾的照樣蓋到片尾；片尾之後的不動；
  長度＝壓著的畫面現在佔多久，剩不到 0.2 秒（被剪光或順序換了）就照舊；剪掉再救回＝原樣；同輸入同輸出。
"""
import json
import random
import re
import subprocess
import unittest
from pathlib import Path

import core

import textcut

FPS = 30
PAGE = (Path(__file__).resolve().parent / 'ui.html').read_text(encoding='utf-8')
SOURCE = re.search(r'function ride\(.*?\n}\n', PAGE, re.S).group(0)


def lay(clips):
    """[(單元, 起格, 迄格, 速度)] → 頁面 layout() 排出來的樣子。"""
    out, at = [], 0
    for u, a, b, speed in clips:
        frames = max(1, round((b - a) / speed))
        out.append({'u': u, 'a': a, 'b': b, 'speed': speed, 'out': at, 'frames': frames})
        at += frames
    return out


def full(cases):
    """cases＝[(主軌之前, 主軌之後, [(at, dur 或 None)])] → 每個東西的 (at, dur, 壓著的畫面是不是整個被剪掉了)。"""
    packed = [[lay(was), lay(now), [[at, dur] for at, dur in items]] for was, now, items in cases]
    code = SOURCE + f'\nconsole.log(JSON.stringify({json.dumps(packed)}.map(([was, now, items]) => ' \
                    f'items.map(([at, dur]) => ride(was, now, {FPS}, at, dur === null ? undefined : dur)))));'
    got = json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=60).stdout)
    return [[tuple(row) for row in rows] for rows in got]


def run(cases):
    """每個東西的 (at, dur)。"""
    return [[row[:2] for row in rows] for rows in full(cases)]


def one(was, now, at, dur=None):
    return run([(was, now, [(at, dur)])])[0][0]


def lost(was, now, at, dur=None):
    return full([(was, now, [(at, dur)])])[0][0][2]


def source(clips, at):
    """成片第 at 秒壓著哪一格：(單元, 來源格)；在片尾之後回 None。"""
    f = at * FPS
    for c in lay(clips):
        if f < c['out'] + c['frames'] - 1e-6:
            return c['u'], min(max(c['a'] + (f - c['out']) * c['speed'], c['a']), c['b'])
    return None


def length(clips):
    rows = lay(clips)
    return (rows[-1]['out'] + rows[-1]['frames']) / FPS


WHOLE = [('x', 0, 300, 1)]
CUT = [('x', 0, 60, 1), ('x', 120, 300, 1)]             # 第 2～4 秒剪掉


class Ride(unittest.TestCase):
    def test_a_new_clip_in_front_does_not_stretch_what_was_first(self):
        """片頭 2 秒的特效，前面再插一支影片：跟著原本那支走，不會變長蓋住新的；整支都蓋的才跟著變長。後端同一套規則。"""
        was, now = [('v:a', 0, 90, 1)], [('v:b', 0, 600, 1), ('v:a', 0, 90, 1)]
        self.assertEqual(one(was, now, 0, 2.0), (20, 2.0))
        self.assertEqual(one(was, now, 0, 3.0), (0, 23))
        state = {'fx': [{'name': 'x', 'at': 0, 'dur': 2.0}], 'audio': [{'asset': 'm', 'at': 0, 'dur': 2.0}]}
        core.ripple_state(state, was, now, fps=FPS)
        self.assertEqual((state['fx'][0]['at'], state['fx'][0]['dur'], state['audio'][0]['at']), (20.0, 2.0, 0))      # 片頭的配樂留在片頭

    def test_nothing_changes_when_the_track_does_not(self):
        items = [(0, 10.0), (1.23, 0.5), (4.07, None), (9.99, 2.0), (12.5, 1.0)]
        self.assertEqual(run([(CUT, CUT, items)])[0], items)

    def test_things_after_a_cut_move_earlier_and_things_before_stay(self):
        before, after, sound = run([(WHOLE, CUT, [(1.0, 0.5), (5.0, 1.0), (7.5, None)])])[0]
        self.assertEqual(before, (1.0, 0.5))
        self.assertEqual(after, (3.0, 1.0))                # 少 2 秒
        self.assertEqual(sound, (5.5, None))

    def test_a_thing_whose_picture_is_cut_stops_at_the_seam_with_its_length(self):
        self.assertEqual(one(WHOLE, CUT, 3.0, 0.5), (2.0, 0.5))
        self.assertEqual(one(WHOLE, CUT, 2.5, None), (2.0, None))

    def test_a_thing_over_the_cut_gets_shorter_by_the_cut_and_comes_back_on_restore(self):
        self.assertEqual(one(WHOLE, CUT, 1.0, 4.0), (1.0, 2.0))
        self.assertEqual(one(CUT, WHOLE, 1.0, 2.0), (1.0, 4.0))
        self.assertEqual(one(CUT, WHOLE, 3.0, 1.0), (5.0, 1.0))        # 救回＝後面的往後退回去

    def test_an_end_that_was_cut_stays_at_the_seam_when_the_cut_comes_back(self):
        """真影片實測找到：結尾落在被剪掉的那一截裡，剪完停在接縫；救回時留在接縫前面，不會連救回的那一截一起蓋住。"""
        whole = [('v', 0, 2101, 1)]
        cut = [('v', 0, 286, 1), ('v', 365, 972, 1), ('v', 1032, 1614, 1), ('v', 1647, 2101, 1)]
        self.assertEqual(one(whole, cut, 50.5, 4.0), (45.867, 3.3))
        self.assertEqual(one(cut, whole, 45.867, 3.3), (50.5, 3.3))    # 被剪掉的 0.7 秒不會自己長回來（⌘Z 才是原樣）
        self.assertEqual(one(WHOLE, CUT, 1.0, 2.5), (1.0, 1.0))
        self.assertEqual(one(CUT, WHOLE, 1.0, 1.0), (1.0, 1.0))

    def test_clear_all_puts_kept_things_back_on_their_picture(self):
        """「清空全部」把切開、刪除、變速、順序全部還原：標了「保留」的東西回到它壓著的那一格，不留在原本的秒數。"""
        edited = [('y', 0, 150, 1), ('x', 0, 60, 2), ('x', 120, 300, 1)]         # y 搬到前面、x 前 2 秒兩倍速、x 第 2～4 秒剪掉
        plain = [('x', 0, 300, 1), ('y', 0, 150, 1)]
        for at, dur in ((1.0, 2.0), (5.5, None), (6.5, 3.0), (9.0, 1.5)):
            got = one(edited, plain, at, dur)
            self.assertEqual(source(plain, got[0]), source(edited, at), (at, dur))                   # 還是壓著同一格
            if dur is not None:
                self.assertAlmostEqual(got[1], dur, delta=2.5 / FPS, msg=(at, dur))                  # 壓著的畫面沒被剪，長度不變
        self.assertEqual(one(edited, plain, 0, length(edited)), (0, length(plain)))                  # 整支的濾鏡還是整支
        self.assertEqual(one(edited, plain, 0, None), (0, None))                                     # 片頭的配樂留在片頭
        self.assertEqual(one(edited, plain, 5.5, None)[0], 1.0)                                      # 兩倍速那段的第 30 格回到 1.0 秒，不是留在 5.5
        self.assertEqual(one(edited, plain, 6.0, None)[0], 4.0)                                      # 剪掉那段後面的第 120 格回到 4.0 秒

    def test_speed_change_keeps_it_on_the_same_picture(self):
        self.assertEqual(one(WHOLE, [('x', 0, 300, 2)], 4.0, 2.0), (2.0, 1.0))
        self.assertEqual(one([('x', 0, 300, 2)], WHOLE, 2.0, 1.0), (4.0, 2.0))

    def test_moving_a_clip_carries_what_sits_on_it(self):
        was, now = [('a', 0, 90, 1), ('b', 0, 90, 1)], [('b', 0, 90, 1), ('a', 0, 90, 1)]
        self.assertEqual(one(was, now, 1.0, 0.5), (4.0, 0.5))
        self.assertEqual(one(was, now, 4.0, None), (1.0, None))
        self.assertEqual(one(was, now, 2.5, 1.0), (5.5, 1.0))          # 跨在兩段中間、順序換了：長度照舊

    def test_what_starts_at_the_head_stays_at_the_head(self):
        was, now = [('a', 0, 90, 1), ('b', 0, 90, 1)], [('b', 0, 90, 1), ('a', 0, 90, 1)]
        self.assertEqual(one(was, now, 0, None), (0, None))            # 配樂從片頭開始：搬段落不會跟著跑
        self.assertEqual(one(WHOLE, [('x', 45, 300, 1)], 0, None), (0, None))
        self.assertEqual(one(WHOLE, CUT, 0, 10.0), (0, 8.0))           # 整支都蓋的濾鏡：跟著片長

    def test_a_whole_film_thing_stays_whole_and_others_follow_their_picture_when_clips_swap(self):
        """真影片實測找到：整支都蓋的濾鏡（0～70 秒，片長 70.03）在前後半對調後不能只剩半支；片尾淡出跟著它壓的畫面走、長度不變。"""
        was, now = [('v', 0, 900, 1), ('v', 900, 2101, 1)], [('v', 900, 2101, 1), ('v', 0, 900, 1)]
        self.assertEqual(one(was, now, 0, 70.0), (0, 70.0))
        self.assertEqual(one(was, now, 67.5, 2.5), (37.5, 2.5))
        self.assertEqual(one(was, now, 0.3, 2.8), (40.333, 2.8))
        self.assertEqual(one(WHOLE, [('x', 0, 300, 2)], 0, 9.99), (0, 4.99))      # 差不到一格也算蓋到片尾

    def test_it_says_which_things_lost_their_whole_picture(self):
        self.assertTrue(lost(WHOLE, CUT, 2.5, None))                    # 音效那一下被剪掉
        self.assertTrue(lost(WHOLE, CUT, 2.2, 1.5))                     # 從頭到尾都在被剪掉的那一截裡
        self.assertFalse(lost(WHOLE, CUT, 3.0, 2.0))                    # 起點被剪、後半還在：縮短，不算
        self.assertEqual(one(WHOLE, CUT, 3.0, 2.0), (2.0, 1.0))
        self.assertFalse(lost(WHOLE, CUT, 1.0, 0.5))
        self.assertFalse(lost(WHOLE, CUT, 5.0, None))
        self.assertFalse(lost(WHOLE, CUT, 12.0, 1.0))                   # 片尾之後的
        self.assertFalse(lost(WHOLE, [('x', 90, 300, 1)], 0, None))     # 真影片實測找到：片頭被剪，從片頭開始的配樂不算
        self.assertTrue(lost(WHOLE, [('x', 90, 300, 1)], 0, 2.0))       # 從片頭開始的貼字，壓著的畫面整個被剪：算

    def test_what_reaches_the_end_still_reaches_the_end(self):
        self.assertEqual(one(WHOLE, CUT, 9.0, 1.0), (7.0, 1.0))        # 片尾淡出還在
        self.assertEqual(one(WHOLE, [('x', 0, 285, 1)], 9.0, 1.0), (9.0, 0.5))   # 剪到淡出裡面：短一點，還是淡到最後一格
        self.assertEqual(one(WHOLE, CUT, 9.0, 3.0), (7.0, 3.0))        # 本來就超出片尾的：超出的量不變

    def test_things_past_the_end_do_not_move(self):
        self.assertEqual(run([(WHOLE, CUT, [(10.0, 1.0), (12.5, None)])])[0], [(10.0, 1.0), (12.5, None)])

    def test_random_cuts_keep_every_invariant(self):
        rng = random.Random(25)
        cases, facts = [], []
        for _ in range(300):
            was, at = [], 0
            for unit, size in (('x', 600), ('y', 400)):
                edge = 0
                while edge < size - 20:
                    stop = min(size, edge + rng.randint(10, 200))
                    was.append((unit, edge, stop, rng.choice([0.5, 1, 1, 1, 1.5, 2])))
                    edge = stop + rng.choice([0, 0, rng.randint(3, 40)])
            now = was
            for _ in range(rng.randint(1, 4)):
                unit = rng.choice(['x', 'y'])
                f0 = rng.randint(0, 550 if unit == 'x' else 350)
                try:
                    now = textcut.carve(now, unit, f0, f0 + rng.randint(3, 120))
                except ValueError:
                    pass
            end = length(was)
            items = [(round(rng.uniform(0, end + 1), 2), rng.choice([None, round(rng.uniform(0.2, 6), 2)])) for _ in range(12)]
            cases.append((was, now, items))
            facts.append((was, now, items))
        answers = run(cases)
        self.assertEqual(answers, run(cases))                           # 同輸入同輸出
        moved = 0
        for (was, now, items), got in zip(facts, answers):
            end0, end1 = length(was), length(now)
            live = []
            for (at, dur), (at1, dur1) in zip(items, got):
                if at >= end0:
                    self.assertEqual((at1, dur1), (at, dur))             # 片尾之後的不動
                    continue
                live.append((at, at1))
                self.assertTrue(0 <= at1 <= end1 + 0.0006, (at, at1, end1))          # 四捨五入到毫秒
                self.assertEqual(dur1 is None, dur is None)
                if dur is not None:
                    self.assertTrue(dur1 == dur or dur1 >= 0.2, (dur, dur1))
                    if at + dur < end0 and dur1 != dur:
                        self.assertLess(dur1, dur + 2.5 / FPS)           # 只剪不搬：不會變長（變速的段落切開後各自四捨五入，最多差半格一段）
                    if at + dur >= end0 and dur1 != dur:
                        self.assertAlmostEqual(at1 + dur1, end1 + (at + dur - end0), delta=0.0011)   # 蓋到片尾的照樣蓋到片尾
                spot = source(was, at)
                home = next((c for c in lay(now) if c['u'] == spot[0] and c['a'] <= spot[1] < c['b']), None)
                if at > 0 and home:                                      # 起點壓著的那一格還在：新的起點離那一格不到半格
                    want = home['out'] + (spot[1] - home['a']) / home['speed']
                    self.assertLessEqual(abs(at1 * FPS - want), 0.52, (at, at1, spot, home))
                    moved += at1 != at
            for (t0, n0), (t1, n1) in zip(sorted(live), sorted(live)[1:]):
                self.assertLessEqual(n0, n1 + 0.0011, (t0, t1, n0, n1))  # 先後順序不變
        self.assertGreater(moved, 300)                                   # 真的有測到會動的


class Wired(unittest.TestCase):
    def test_every_cut_path_in_the_page_goes_through_ripple(self):
        """頁面裡會改主軌的路都要帶著其他東西走：拖、切、刪、變速走 editClips；刪字、救回、只留精華、還原剪接、清空全部直接換 S.clips。"""
        body = re.search(r'function editClips\(.*?\n}\n', PAGE, re.S).group(0)
        self.assertIn('ripple(() => { fn(); store(); }, stay)', body)
        self.assertEqual(len(re.findall(r'change\(\(\) => \{ ripple\(\(\) => \{ S\.clips = (?:got|cut)\.clips; \}\); sel = null; \}\)', PAGE)), 3)
        self.assertEqual(PAGE.count('ripple(() => { S.clips = wholeClips(); S.freeze = []; })'), 2)              # 還原剪接、清空全部
        self.assertNotRegex(PAGE, r'change\(\(\) => \{ S\.clips = \[\]')                                  # 沒有不經過 ripple 就把剪接清掉的
        clear = re.search(r"\$\('clearall'\)\.onclick = .*?\n\}\);\n", PAGE, re.S).group(0)
        self.assertLess(clear.index('S.audio = S.audio.filter(x => x.keep)'), clear.index('ripple('))   # 先拿掉沒保留的，被剪掉的數量才不會把它們算進去
        self.assertNotRegex(PAGE, r'change\(\(\) => \{ S\.clips = (?:got|cut)\.clips')
        self.assertIn('}, [a]);', re.search(r'function cutToBeats\(.*?\n}\n', PAGE, re.S).group(0))     # 切點對拍：那條配樂不動

    def test_clear_all_button_keeps_the_kept_and_moves_them(self):
        """把頁面裡「清空全部」那一段原樣拿出來跑（主軌排法用假的）：沒標保留的拿掉、標了保留的跟著還原後的畫面走、
        壓在定格上的停在接縫並報數、轉場與片頭配樂不動。"""
        ripple = re.search(r'function ripple\(.*?\n}\n', PAGE, re.S).group(0)
        clear = re.search(r"\$\('clearall'\)\.onclick = .*?\n\}\);\n", PAGE, re.S).group(0)
        state = {'clips': [['y', 0, None], ['x', 0, 60, 2], ['z:x@60x30', 0, None], ['x', 120, 300]], 'freeze': ['z:x@60x30'],
                 'fx': [{'name': 'a', 'at': 8.0, 'dur': 2.0, 'keep': True}, {'name': 'b', 'at': 1.0, 'dur': 1.0},
                        {'name': 't', 'on': ['x', 120], 'dur': 0.5, 'keep': True}],
                 'overlays': [{'asset': 'p', 'at': 6.5, 'dur': 0.3, 'keep': True}, {'asset': 'q', 'at': 9.0, 'dur': 1.0}],
                 'audio': [{'asset': 'm', 'at': 0, 'keep': True}, {'asset': 'n', 'at': 9.0}],
                 'look': {'x': {'flip': True}}, 'adjust': {}, 'motion': {}, 'sfx': {}}
        whole = re.search(r'^const isStill.*?$', PAGE, re.M).group(0) + '\n' + re.search(r'function wholeClips\(.*?\n}\n', PAGE, re.S).group(0)
        code = SOURCE + ripple + whole + f"""
const UNITS = {{ x: {{ len: 300 }}, y: {{ len: 150 }}, 'z:x@60x30': {{ len: 30, freeze: true }} }};
let S = {json.dumps(state)}, L = [], sel = 1, outTimeKept = 5, said = [], status = {{ textContent: '' }};
const P = {{ fps: {FPS} }}, handlers = {{}};
function layout() {{
  const clips = S.clips.length ? S.clips : ['x', 'y', ...S.freeze].map(u => [u, 0, null]);
  let out = 0;
  L = clips.map(([u, a, b, speed = 1]) => {{ b = b === null || b === undefined ? UNITS[u].len : b;
    const frames = Math.max(1, Math.round((b - a) / speed)), c = {{ u, a, b, speed, out, frames, unit: UNITS[u] }}; out += frames; return c; }});
}}
const $ = id => id === 'status' ? status : {{ set onclick(f) {{ handlers[id] = f; }} }};
const sure = (el, text, fn) => fn(), change = fn => fn(), say = text => {{ status.textContent = text; said.push(text); }}, tell = say;
const save = () => Promise.resolve(false), load = () => {{}};
layout();
{clear}
handlers.clearall();
setTimeout(() => console.log(JSON.stringify({{ S, said, sel, outTimeKept }})), 5);
"""
        got = json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=60).stdout)
        after = got['S']
        self.assertEqual((after['clips'], after['freeze'], after['look'], got['sel'], got['outTimeKept']), ([], [], {}, None, 0))
        self.assertEqual(after['fx'], [{'name': 'a', 'at': 5.0, 'dur': 2.0, 'keep': True},            # x 第 150 格：8.0 秒 → 5.0 秒
                                       {'name': 't', 'on': ['x', 120], 'dur': 0.5, 'keep': True}])     # 轉場掛在段落上，不動
        self.assertEqual(after['overlays'], [{'asset': 'p', 'at': 4.0, 'dur': 0.3, 'keep': True}])     # 壓在定格上：停在定格後面那個接縫
        self.assertEqual(after['audio'], [{'asset': 'm', 'at': 0, 'keep': True}])                      # 片頭配樂留在片頭
        self.assertIn('4 項標了「保留」的留著', got['said'][0])
        self.assertIn('1 個特效、素材或音效壓著的畫面被剪掉了', got['said'][-1])                         # 只算留下來的，沒把拿掉的算進去


if __name__ == '__main__':
    unittest.main()
