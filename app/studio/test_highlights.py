#!/usr/bin/env python3
"""挑精華的不變量（純函式，不讀專案、不出片）。"""
import copy
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import highlights as h
import roughcut


def talk(lines, gap=0.2, pause=0.9, per=0.25, start=0.5):
    """[句子] → 聽寫段落：每個字 per 秒、字間 gap 的一小部分、句間停 pause 秒。句子＝(字串, 句後停頓或 None)。"""
    words, at = [], start
    for line in lines:
        text, after = (line, pause) if isinstance(line, str) else line
        chunks = [text[k:k + 2] for k in range(0, len(text), 2)]
        for k, chunk in enumerate(chunks):
            words.append([round(at, 3), round(at + per * len(chunk), 3), chunk])
            at += per * len(chunk) + (0.02 if k + 1 < len(chunks) else after)
    return [{'s': words[0][0], 'e': words[-1][1], 'text': ''.join(w[2] for w in words), 'words': words}]


LONG = ['大家好今天來聊剪片。', '然後我們先看素材。', '你知道為什麼影片沒人看嗎？', '因為前三秒沒有鉤子。', '第一招是把結論放最前面。',
        '第二招是每五秒換一個畫面。', '所以節奏要快。', '第三招是字幕要大。', ('嗯', 3.0), '最後記得加上音樂。', '這樣完播率會高很多。', '我們下次見。']


class Invariants(unittest.TestCase):
    def setUp(self):
        self.words = roughcut.words_of(talk(LONG))

    def check(self, words, picks, want, count):
        rows = h.lines(words)
        heads, tails = {r['first'] for r in rows}, {r['last'] for r in rows}
        self.assertLessEqual(len(picks), count)
        for p in picks:
            self.assertIn(p['first'], heads)                                                  # 從句子的第一個詞開始
            self.assertIn(p['last'], tails)                                                   # 到句子的最後一個詞結束
            self.assertLessEqual(p['s'], words[p['first']]['s'])
            self.assertGreaterEqual(p['e'], words[p['last']]['e'])
            if p['first'] > 0:
                self.assertGreaterEqual(p['s'], words[p['first'] - 1]['e'] - 1e-6)            # 不咬到前一個詞
            if p['last'] + 1 < len(words):
                self.assertLessEqual(p['e'], words[p['last'] + 1]['s'] + 1e-6)                # 不咬到後一個詞
            core = words[p['last']]['e'] - words[p['first']]['s']
            self.assertTrue(h.LOW * want - 1e-6 <= core <= h.HIGH * want + 1e-6)
            self.assertTrue(p['why'] is not None and p['text'])
        spans = sorted((p['first'], p['last']) for p in picks)
        for (a, b), (c, d) in zip(spans, spans[1:]):
            self.assertLess(b, c)                                                             # 互不重疊
        order = [(p['rude'] > 0, -p['score']) for p in picks]
        self.assertEqual(order, sorted(order))                                                # 乾淨的在前，再照分數
        for p in picks:
            self.assertEqual(p['full'], ''.join(w['raw'] for w in words[p['first']:p['last'] + 1]).strip())
            self.assertTrue(p['full'].startswith(p['text']) and p['full'].endswith(p['tail']))
            self.assertEqual(p['rude'], len(h.rude(words[p['first']:p['last'] + 1])))

    def test_picks_start_and_end_on_sentences_and_prefer_a_hook(self):
        picks = h.pick(self.words, 10.0, 3)
        self.check(self.words, picks, 10.0, 3)
        self.assertGreaterEqual(len(picks), 2)
        self.assertTrue(picks[0]['text'].startswith('你知道為什麼'))                           # 問句開頭、對著觀眾：排第一
        self.assertIn('開頭是問句', picks[0]['why'])
        self.assertFalse(h.LEAN.match(picks[0]['text']))

    def test_too_short_or_empty_gives_nothing(self):
        self.assertEqual(h.pick([], 30.0), [])
        self.assertEqual(h.pick(roughcut.words_of(talk(['只有一句話。'])), 30.0), [])           # 講話總長不夠
        self.assertEqual(h.pick(self.words, 10.0, 0), [])
        one = roughcut.words_of(talk(['字' * 200]))                                             # 一句話就比想要的長很多：不硬切
        self.assertEqual(h.pick(one, 10.0), [])

    def test_a_very_long_first_sentence_is_judged_by_how_it_opens(self):
        # 講話很密的直播：一句停頓前可以講三十秒；問句、數字、「你」藏在後面，不能算是開頭
        late = roughcut.words_of(talk([('反正這個東西就是這樣沒有別的好講了啦' + '你為什麼要買三台' + '東西' * 20, 0.9)] * 3))
        early = roughcut.words_of(talk([('你為什麼要買三台' + '反正這個東西就是這樣沒有別的好講了啦' + '東西' * 20, 0.9)] * 3))
        for words, hooked in ((late, False), (early, True)):
            why = h.pick(words, 17.0, 1)[0]['why']
            for reason in ('開頭是問句', '開頭有數字', '對著觀眾講'):
                self.assertEqual(reason in why, hooked, (reason, why))

    def test_swearing_is_found_even_when_split_into_words_and_innocent_words_are_not(self):
        for text in ('他媽的又壞了', '他媽冷氣不冷', '媽的吃到飽', '然後媽的又來', '真的很靠北', '一顆靠么貴', '車主太機歪', '幹你在幹嘛', '音響被幹走', 'what the fuck', 'this is bullshit'):
            for size in (1, 2, 3):
                words = [{'i': n, 'raw': text[k:k + size]} for n, k in enumerate(range(0, len(text), size))]
                self.assertEqual(len(h.rude(words)), 1, (text, size))
        for text in ('他媽媽來了', '他媽說不行', '我媽的車', '媽媽的味道', '你在幹嘛', '幹部開會', '很能幹', '樹幹很粗', '幹活去', '三小時', 'fish it out', '機車很多', '小心哭鬧'):
            self.assertEqual(h.rude([{'i': 0, 'raw': text}]), {}, text)

    def test_clean_parts_come_first_and_swearing_only_when_nothing_else_is_left(self):
        dirty, clean = '你知道為什麼他媽的這麼貴嗎？', '這個零件我們自己也有在用。'
        words = roughcut.words_of(talk([dirty, clean, clean, dirty]))
        first = h.pick(words, 4.0, 1)[0]
        self.assertEqual((first['rude'], '他媽' in first['full']), (0, False))                 # 問句開頭的分數高，但是有粗話
        every = h.pick(words, 4.0, 4)
        self.check(words, every, 4.0, 4)
        self.assertEqual([p['rude'] > 0 for p in every], [False, False, True, True])
        self.assertTrue(any('有粗話 1 處：他媽的' in w for w in every[-1]['why']))
        only = h.pick(roughcut.words_of(talk([dirty] * 3)), 4.0, 1)                            # 整支都有：照樣給，但是講明
        self.assertEqual([p['rude'] for p in only], [1])

    def test_starts_on_a_new_topic_and_does_not_stop_halfway(self):
        middle, fresh = '所以他就這樣把東西拿走了啦', '有人問我買車要先看哪裡比較好'
        words = roughcut.words_of(talk([middle, middle, fresh, '先看引擎再看底盤就可以了', '後來他跟我說']))
        got = h.pick(words, 7.0, 1)[0]
        self.assertTrue(got['full'].startswith('有人問我') and got['full'].endswith('可以了'), got)
        self.assertIn('開頭像新的話題', got['why'])
        for text, fresh, lean in (('有人說他不買', True, False), ('他說不買', False, True), ('為什麼', False, True), ('為什麼因為太快', False, True),
                                  ('為什麼車會抖', True, False), ('啊然後呢', False, True), ('引擎腳要換原廠', False, False)):
            row = h.lines(roughcut.words_of(talk([text])))[0]
            self.assertEqual((row['fresh'], row['lean']), (fresh, lean), text)

    def test_a_long_breath_is_split_where_the_listening_split_it(self):
        parts = ['前避震器要不要換先聽聲音', '有異音或漏油才需要換掉它', '沒有的話可以再開一陣子的']
        whole = talk([''.join(parts)], pause=0)[0]['words']                                    # 一口氣講完，中間完全沒停
        size = [0, 6, 12, len(whole)]
        segments = [{'words': whole[a:b]} for a, b in zip(size, size[1:])]
        words = roughcut.words_of(segments)
        self.assertEqual(len(roughcut.sentences(words)), 1)
        self.assertEqual([r['text'] for r in h.lines(words)], parts)
        short = roughcut.words_of([{'words': whole[:3]}, {'words': whole[3:6]}])                # 短的一句照舊不切
        self.assertEqual(len(h.lines(short)), 1)

    def test_change_of_subject_shows_where_the_words_change(self):
        cars, food = ['引擎機油煞車輪胎底盤', '煞車輪胎引擎機油檢查', '底盤引擎煞車機油更換'], ['牛肉拉麵湯頭很濃郁', '湯頭牛肉蔥花拉麵加蛋', '拉麵加蛋湯頭牛肉好吃']
        rows = h.lines(roughcut.words_of(talk(cars * 9 + food * 9)))
        turn = h.turns(rows)
        self.assertEqual(turn.index(max(turn)), 27)
        self.assertTrue(all(0 <= t <= 1 for t in turn))
        self.assertEqual(h.turns(rows[:5]), [0.0] * 5)                                         # 太短看不出來

    def test_same_input_same_output_and_inputs_untouched(self):
        frozen = copy.deepcopy(self.words)
        self.assertEqual(h.pick(self.words, 10.0), h.pick(self.words, 10.0))
        self.assertEqual(self.words, frozen)

    def test_random_talks_keep_every_invariant(self):
        rng = random.Random(7)
        pool = ['你覺得呢？', '然後就這樣。', '今天講三件事。', '這個很重要', '第一點是節奏。', '所以要剪短。', '嗯', '大家好我是小明。', '為什麼會這樣？', '記得按讚。']
        for _ in range(150):
            script = [(rng.choice(pool), rng.choice([0.1, 0.3, 0.6, 1.2, 4.0])) for _ in range(rng.randint(1, 40))]
            words = roughcut.words_of(talk(script, per=rng.choice([0.15, 0.25, 0.4])))
            want, count = rng.choice([5.0, 10.0, 15.0, 30.0]), rng.randint(1, 4)
            self.check(words, h.pick(words, want, count), want, count)


if __name__ == '__main__':
    unittest.main(verbosity=1)
