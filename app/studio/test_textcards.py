"""特效字卡：字不出界、最多兩行、每張卡長度剛好、同一格畫兩次一樣。"""
import json
import unittest

import fonts
import textcards as tc


class Cards(unittest.TestCase):
    def test_words_stay_inside(self):
        for text in ('先剪完了', '節奏順不順', '六個字也可以', '字'):
            size = tc.biggest(text, tc.W - tc.SIDE * 2 - 70, 290)
            self.assertLessEqual(fonts.load('noto', size).getlength(text), tc.W - tc.SIDE * 2 - 70)
        self.assertLessEqual(tc.box('一二三四五六七八九十一二三四').width, tc.W - tc.SIDE)

    def test_every_ratio_keeps_words_apart_and_inside(self):
        self.assertIsNone(tc.stage('9:10'))                  # 畫不好的比例：退回一般文字卡
        self.assertIsNone(tc.stage('1:2'))
        for ratio in (*tc.STAGES, '3:4', '2:3', '300:157', '5:4', '7:3'):
            stage = tc.stage(ratio)
            w, h = stage['size']
            self.assertEqual((w, h), tc.sound.frame_size({'ratio': ratio, 'height': 1080}))
            for look, (_, extra) in tc.MENU.items():
                for big in ('字', '重點字', '八個字的重點字啊'):
                    room = stage.get('room', w - tc.SIDE * 2 - 70)
                    size = tc.biggest(big, room, 290)
                    crop = stage.get('crop', {}).get(look, 0)
                    big_y = stage['big'][look] if 'big' in stage else (tc.LEAD_Y + 60 if extra.get('top') else tc.BIG_Y) + tc.DROP.get(look, 0) - crop
                    lead_y = stage['lead'][look] if 'lead' in stage else (tc.LEAD_Y + 290 if extra.get('top') else tc.LEAD_Y) + tc.DROP.get(look, 0) - crop
                    lead = tc.box('說明文字' * 4 + '十八', w)
                    self.assertLessEqual(lead.width, w - tc.SIDE)
                    self.assertGreaterEqual(min(lead_y - lead.height / 2, big_y - size * .6), 0, (ratio, look))
                    self.assertLessEqual(max(lead_y + lead.height / 2, big_y + size * .6), h, (ratio, look))
                    self.assertGreater(abs(big_y - lead_y), size * .5 + lead.height / 2, (ratio, look, big))       # 說明框不壓到字
                card = {'look': look, 'lead': '說明', 'big': '重點字', **extra}
                page = tc.draw_card(card, 100, 120, ratio=ratio)
                self.assertEqual(page.size, (w, h) if 'big' in stage else (tc.W, tc.H))

    def test_lengths_add_up(self):
        cards = [{'seconds': s} for s in (3, 3.5, 2.51, 1.33)]
        self.assertEqual(sum(tc.lengths(cards)), round(sum(c['seconds'] for c in cards) * tc.FPS))

    def test_every_look_draws_and_repeats(self):
        for look in tc.LOOKS:
            card = {'look': look, 'lead': '說明', 'big': '重點字', 'seconds': 2}
            first, empty = tc.draw_card(card, 50, 60), tc.ground(look, 50 // 4 % 3)
            self.assertEqual(first.size, (tc.W, tc.H))
            self.assertNotEqual(first.tobytes(), empty.tobytes(), look)
            self.assertEqual(first.tobytes(), tc.draw_card(card, 50, 60).tobytes(), look)

    def test_too_many_words_refused(self):
        with self.assertRaises(ValueError):
            tc.check([{'look': 'slam', 'lead': '說明', 'big': '這樣就真的太多字了', 'seconds': 2}])
        with self.assertRaises(ValueError):
            tc.check([{'look': '沒有', 'lead': '說明', 'big': '字', 'seconds': 2}])

    def test_recorded_picture_sits_in_its_box_and_stops_at_the_end(self):
        import tempfile
        from pathlib import Path
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            for look in ('frames', 'bounce', 'swap', 'lock'):
                card = {'look': look, 'lead': '說明', 'big': '重點字', 'seconds': 2, 'screen': folder + '/' + look, 'tag': '實際操作'}
                Path(card['screen']).mkdir()
                with self.assertRaises(ValueError):
                    tc.check([card])                                   # 空夾要講清楚
                tc.shots.cache_clear()
                for n, tone in enumerate(((0, 200, 0), (200, 0, 200))):
                    Image.new('RGB', (300, 300), tone).save(f'{folder}/{look}/{n:04d}.jpg')
                tc.check([card])
                x, y, side = tc.SCREEN
                self.assertLessEqual(x + side + 14, tc.W)
                self.assertLessEqual(y + side + 14, tc.H)      # 框和陰影都在畫面裡
                for n, tone in ((0, (0, 200, 0)), (1, (200, 0, 200)), (59, (200, 0, 200))):
                    got = tc.draw_card(card, n, 60).getpixel((x + side // 2, y + side // 2))
                    self.assertTrue(all(abs(a - b) < 12 for a, b in zip(got, tone)), (look, n, got))

    def test_a_sentence_splits_where_it_reads_well(self):
        for note, want in {'這支片還沒拍，我就先剪完了。': ('這支片還沒拍', '我就先剪完了'), '漫畫特效，會自己跑到人的後面。': ('漫畫特效，會自己跑到', '人的後面'),
                           '有圖先放圖，影片好了再換上去': ('有圖先放圖，影片好了', '再換上去'), '一行就是｜一顆鏡頭': ('一行就是', '一顆鏡頭'),
                           '第一行\n第二行': ('第一行', '第二行'), '開門': ('', '開門')}.items():
            self.assertEqual(tc.split(note), want)
            self.assertLessEqual(len(want[1]), tc.BIG_MOST)
        for bad in ('', '。', '說明｜重點字真的太多太多了', '很長的說明' * 10):
            with self.assertRaises(ValueError):
                tc.split(bad)

    def test_every_menu_card_has_sounds_that_fit(self):
        import sfxkit
        for look, (_, extra) in tc.MENU.items():
            rows = tc.hits({'look': look, 'lead': '說明', 'big': '一二三四五六七八', **extra})
            self.assertGreater(len(rows), 1, look)
            for at, name, _ in rows:
                self.assertTrue(sfxkit.path(name).is_file())
                self.assertGreaterEqual(at, sfxkit.lead(name), (look, name))              # 放得下前段，撞點才準
                self.assertLess(at, tc.MOVE, (look, name))                                # 畫面停了就不再響

    def test_page_and_program_offer_the_same_cards(self):
        import re
        from pathlib import Path
        page = Path(tc.__file__).with_name('ui.html').read_text(encoding='utf-8')
        row = re.search(r'^const CARDS = \{(.*?)\};', page, re.M).group(1)
        self.assertEqual(dict(re.findall(r"(\w+): '(.*?)'", row)), {k: v[0] for k, v in tc.MENU.items()})


if __name__ == '__main__':
    unittest.main()
