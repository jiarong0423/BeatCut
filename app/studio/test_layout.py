#!/usr/bin/env python3
"""版面的不變量（不開瀏覽器、不看圖）。
頁面裡三個純函式從 ui.html 取出來用 node 跑：planTools（工具列放不下時誰只留圖示、誰收進「更多」）、
timelineRoom（時間軸高度的上下限）、menuSpot（選單擺哪裡）。再加幾條骨架檢查：工具列每一項都有分組與名次、
預覽框不再用寫死的高度算、多選列不佔時間軸的高度。
實際寬度要在瀏覽器裡量：頁面的 layoutAudit() 回傳 bad 清單，空的才算過。"""
import json
import random
import re
import subprocess
import unittest
from pathlib import Path

PAGE = (Path(__file__).resolve().parent / 'ui.html').read_text(encoding='utf-8')
SOURCE = ''.join(re.search(r'function %s\(.*?\n}\n' % name, PAGE, re.S).group(0) for name in ('planTools', 'timelineRoom', 'menuSpot'))


def run(expr, cases):
    code = SOURCE + f'\nconsole.log(JSON.stringify({json.dumps(cases)}.map(c => {expr})));'
    return json.loads(subprocess.run(['node', '-'], input=code, encoding='utf-8', capture_output=True, check=True, timeout=30).stdout)


def used(items, plan, gap, more):
    shown = [i for i in range(len(items)) if i not in plan['hide']]
    width = sum(items[i]['mini' if i in plan['mini'] else 'full'] for i in shown) + max(0, len(shown) - 1) * gap
    return width + (more if plan['hide'] else 0)


def tool(full, mini, rank, short=None):
    return {'full': full, 'mini': mini, 'rank': rank, 'short': rank if short is None else short}


class PlanTools(unittest.TestCase):
    def plan(self, cases):
        return run('planTools(c[0], c[1], c[2], c[3])', cases)

    def test_everything_shown_when_it_fits(self):
        items = [tool(70, 39, 12, 1), tool(180, 138, 10, 5), tool(96, 96, 4)]
        fits, = self.plan([[items, 400, 8, 69]])
        self.assertEqual(fits, {'mini': [], 'hide': []})                                    # 放得下：一個都不動

    def test_labels_go_first_then_low_rank_moves_out(self):
        items = [tool(70, 39, 12, 1), tool(70, 39, 12, 1), tool(182, 138, 10, 5), tool(110, 53, 8, 2), tool(70, 70, 4)]
        tight, tighter, tiny = self.plan([[items, 510, 8, 69], [items, 380, 8, 69], [items, 160, 8, 69]])
        self.assertEqual(tight, {'mini': [1], 'hide': []})                                  # 差一點：同名次先收後面那顆的字
        self.assertEqual(tighter['hide'], [])                                               # 只留圖示就夠：一個都不收走
        self.assertEqual(tighter['mini'], [0, 1, 2, 3])
        self.assertEqual(tiny['hide'], [2, 3, 4])                                           # 真的放不下：名次低的先進「更多」
        for plan, room in ((tight, 510), (tighter, 380), (tiny, 160)):
            self.assertLessEqual(used(items, plan, 8, 69), room)

    def test_random_bars_never_overflow_and_hide_the_lowest_rank_first(self):
        rng = random.Random(1224)
        cases = []
        for _ in range(600):
            items = []
            for _ in range(rng.randint(1, 14)):
                mini = rng.randint(30, 150)
                items.append(tool(mini + rng.choice([0, 0, 31, 44, 57]), mini, rng.randint(1, 12), rng.randint(1, 12)))
            cases.append([items, rng.randint(0, 1700), rng.choice([4, 8]), rng.randint(50, 80)])
        for (items, room, gap, more), plan in zip(cases, self.plan(cases)):
            mini, hide = set(plan['mini']), set(plan['hide'])
            self.assertFalse(mini & hide)
            self.assertEqual(plan['hide'], sorted(hide))                                    # 回傳照畫面順序
            if len(hide) < len(items):
                self.assertLessEqual(used(items, plan, gap, more), room)                    # 還有東西留在列上：一定放得下
            if sum(i['full'] for i in items) + (len(items) - 1) * gap <= room:
                self.assertEqual(plan, {'mini': [], 'hide': []})                            # 整排放得下就不動
            if hide:                                                                        # 收走的名次一定不高於留下的
                kept = [items[i]['rank'] for i in range(len(items)) if i not in hide]
                if kept:
                    self.assertLessEqual(max(items[i]['rank'] for i in hide), min(kept))
                self.assertTrue(all(i in mini or i in hide or items[i]['mini'] == items[i]['full'] for i in range(len(items))))   # 要收走之前，能縮的都先縮了


class TimelineRoom(unittest.TestCase):
    def test_height_stays_between_its_limits(self):
        rng = random.Random(7)
        cases = [[rng.randint(-200, 2000), rng.randint(300, 1600), rng.choice([122, 128, 140]), 150, 170] for _ in range(500)]
        for (want, tall, fixed, least, keep), got in zip(cases, run('timelineRoom(c[0], c[1], c[2], c[3], c[4])', cases)):
            self.assertGreaterEqual(got, least)                                             # 時間軸不會矮到看不到
            if tall - fixed - keep >= least:
                self.assertGreaterEqual(tall - fixed - got, keep)                           # 中間（預覽）至少留 keep
                if least <= want <= tall - fixed - keep:
                    self.assertEqual(got, want)                                             # 範圍內就照拖的
            else:
                self.assertEqual(got, least)


class MenuSpot(unittest.TestCase):
    def test_menu_stays_inside_the_window(self):
        rng = random.Random(3)
        cases = []
        for _ in range(600):
            view = {'w': rng.randint(320, 1920), 'h': rng.randint(480, 1200)}
            left, top = rng.randint(0, view['w'] - 40), rng.randint(0, view['h'] - 30)
            head = {'left': left, 'top': top, 'right': left + rng.randint(40, 140), 'bottom': top + 29}
            cases.append([head, {'w': rng.randint(120, 420), 'h': rng.randint(40, 900)}, view, 6])
        for (head, size, view, pad), spot in zip(cases, run('menuSpot(c[0], c[1], c[2], c[3])', cases)):
            self.assertGreaterEqual(spot['left'], pad)
            self.assertLessEqual(spot['left'] + spot['wide'], view['w'] - pad + 1)           # 不超出右邊
            self.assertGreaterEqual(spot['top'], pad - 1)
            self.assertLessEqual(spot['top'] + spot['high'], view['h'] - pad + 1)            # 不超出下面
            self.assertLessEqual(spot['high'], size['h'])
            below = view['h'] - pad - (head['bottom'] + 4)
            if size['h'] <= below:
                self.assertEqual((spot['top'], spot['high']), (head['bottom'] + 4, size['h']))   # 下面放得下：貼在按鈕下面、不限高


class Skeleton(unittest.TestCase):
    def test_every_tool_is_a_ranked_unit(self):
        tools = re.search(r'<div class="tools" id="tools">(.*?)\n  </div>\n  <div class="menu" id="more"', PAGE, re.S).group(1)
        opens = re.findall(r'\n    <span class="unit[^"]*"([^>]*)>', tools)
        self.assertGreaterEqual(len(opens), 8)
        self.assertTrue(all('data-rank="' in attrs for attrs in opens))                     # 每一組都有名次：放不下時才知道先收誰
        depth = 0                                                                           # 工具列第一層只有分組，沒有散落的按鈕
        for tag in re.findall(r'<(/?)(span|div|button|select)\b([^>]*)>', tools):
            if tag[0]:
                depth -= 1
                continue
            if depth == 0:
                self.assertIn('class="unit', tag[2], tag)
            depth += 1
        self.assertEqual(depth, 0)

    def test_no_fixed_numbers_left_from_the_old_layout(self):
        css = PAGE[:PAGE.index('</style>')]
        self.assertNotIn('310px', css)                                                      # 時間軸高度不再寫死
        self.assertIn('container-type:size', re.search(r'\.stage \{[^}]*\}', css).group(0))  # 預覽框照自己那一格算
        self.assertIn('aspect-ratio:16/9', re.search(r'\n\.screen \{[^}]*\}', css).group(0))
        self.assertRegex(css, r'\.multibar-under \{[^}]*grid-column:1 / -1')                # 多選列橫跨整個時間軸
        self.assertRegex(css, r'\.item \{ position:relative')                               # 卡片上的小按鈕跟著卡片
        self.assertIn('overflow:hidden', re.search(r'\n\.layer \{[^}]*\}', css).group(0))  # 疊上去的東西超出畫面就裁掉，不把整頁撐寬
        self.assertIn('text-overflow:ellipsis', re.search(r'\.broll-row button:first-child \{[^}]*\}', css).group(0))   # 長檔名收成 …

    def test_page_has_the_self_check(self):
        self.assertIn('function layoutAudit()', PAGE)
        for word in ('整頁比視窗寬', '按鈕被裁掉', '預覽框比例不對', '字比按鈕寬'):
            self.assertIn(word, PAGE)


if __name__ == '__main__':
    unittest.main()
