"""介面換語言的檢查：每一段看得到的字都有英文、只換字不動程式、檔名和內容不會被換掉。"""
import ast
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import captions
import checkup
import fx
import i18n
import adjust
import fonts
import motion_lib
import packs
import sfxkit
import sound
import typeset

HERE = Path(__file__).resolve().parent
PAGE = (HERE / 'ui.html').read_text(encoding='utf-8')


def leftovers(value, skip=('key', 'id', 'words', 'more', 'default', 'fn')):
    """還留著中文的字。"""
    if isinstance(value, dict):
        return [x for k, v in value.items() if k not in skip for x in leftovers(v, skip)]
    if isinstance(value, (list, tuple)):
        return [x for v in value for x in leftovers(v, skip)]
    return [value] if isinstance(value, str) and i18n.HAN.search(value) else []


class Page(unittest.TestCase):
    def test_every_word_has_english(self):
        self.assertEqual(i18n.missing('en', PAGE), [])

    def test_chinese_page_is_untouched(self):
        self.assertEqual(i18n.page('zh', PAGE), PAGE)

    def test_only_words_change(self):
        """把兩頁的字串都挖空，剩下的程式要一模一樣。"""
        def bones(page):
            out, last = [], 0
            for a, b, _ in i18n.spots(page):
                out.append(page[last:a])
                last = b
            return ''.join(out + [page[last:]])
        english = i18n.page('en', PAGE)
        self.assertEqual(bones(english).replace('lang="en"', 'lang="zh-Hant"', 1), bones(PAGE))
        words = [english[a:b] for a, b, _ in i18n.spots(english)]
        self.assertEqual([w for w in words if i18n.HAN.search(w) and '\u4e2d\u6587' not in w], [])

    @unittest.skipUnless(shutil.which('node'), '沒有 node')
    def test_english_script_parses(self):
        english = i18n.page('en', PAGE)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'page.js'
            path.write_text(english[english.index('<script>') + 8:english.rindex('</script>')], encoding='utf-8')
            done = subprocess.run(['node', '--check', str(path)], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(done.returncode, 0, done.stderr[:800])

    def test_choice(self):
        self.assertEqual(i18n.choose(None, None), 'zh')                       # 不是瀏覽器：照舊
        self.assertEqual(i18n.choose('', 'zh-TW,zh;q=0.9,en;q=0.8'), 'zh')
        self.assertEqual(i18n.choose('', 'en-US,en;q=0.9,zh;q=0.8'), 'en')
        self.assertEqual(i18n.choose('a=1; lang=zh', 'en-US'), 'zh')          # 自己選的優先
        self.assertEqual(i18n.choose('lang=en', 'zh-TW'), 'en')


class Table(unittest.TestCase):
    def test_blanks_line_up(self):
        for chinese, english in i18n.table('en').items():
            self.assertEqual(chinese.count('{}'), english.count('{}'), chinese)
            self.assertTrue(english.strip() or not chinese.strip() or chinese == ' 個', chinese)

    def test_groups_keep_apart(self):
        """分類改成英文後不能兩類變同一類，不然清單會混在一起。"""
        for rows in ({(e['tab'], e['group']) for e in fx.catalog()}, {('t', t['group']) for t in fx.templates()}, {('p', i['group']) for i in packs.items()}):
            self.assertEqual(len({(tab, i18n.text('en', g)) for tab, g in rows}), len(rows))


class Data(unittest.TestCase):
    def test_catalogue(self):
        got = {'effects': fx.catalog(), 'templates': fx.templates(), 'adjustments': adjust.catalog(), 'motions': [{'name': '原本淡入'}] + [{'name': f"{m['no']} {m['name']}"} for m in motion_lib.MOTIONS.values()],
               'asr': captions.menu(), 'dubs': [], 'voices': [[k, v[0]] for k, v in sound.VOICES.items()], 'fonts': [[k, v] for k, v in fonts.available()] if fonts.available() else [],
               'substyles': [[k, v[0]] for k, v in typeset.STYLES.items()], 'plugin_errors': {}, 'kit': sfxkit.listing(), 'project': {'name': '影片'}, 'assets': [{'name': '字幕.mp4'}]}
        out = i18n.reply('en', '/api/project', got)
        self.assertEqual(sorted(set(leftovers({k: v for k, v in out.items() if k not in ('project', 'assets')}))), [])
        self.assertEqual((out['project'], out['assets']), (got['project'], got['assets']))       # 自己取的名字不換
        self.assertEqual([e['key'] for e in out['effects']], [e['key'] for e in got['effects']])
        first = next(f for e in out['effects'] for f in e['fields'] if f.get('starter'))
        self.assertTrue(i18n.HAN.search(first['default']) and not i18n.HAN.search(first['starter']))

    def test_packs(self):
        got = {'sources': [{'key': 'mine', 'name': '我的素材', 'items': [{'name': '音效.wav', 'group': '音效'}]}, {'key': 'packs', 'name': '免費素材包', 'items': packs.items()}, {'key': 'music', 'name': '配樂曲庫', 'items': packs.songs()}]}
        out = i18n.reply('en', '/api/library', got)['sources']
        self.assertEqual(sorted(set(leftovers(out[1:]))), [])
        self.assertEqual(out[0]['items'], got['sources'][0]['items'])

    def test_checkup(self):
        self.assertEqual(leftovers(i18n.reply('en', '/api/checkup', checkup.report())), [])

    def test_every_refusal_has_english(self):
        """程式裡每一句 raise 的話都要在表裡：英文介面不會突然跳出中文。"""
        known, bad = i18n.table('en'), []
        for path in sorted(HERE.glob('*.py')) + sorted((HERE / 'plugins').glob('*.py')):
            if path.name.startswith('test_') or path.name in ('mcp_server.py', 'fx_video_check.py'):      # 給 AI 助理和開發用的，不在頁面上
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                for part in ast.walk(node.exc) if isinstance(node, ast.Raise) and node.exc else ():
                    if isinstance(part, ast.JoinedStr):
                        words = ''.join(v.value if isinstance(v, ast.Constant) else '{}' for v in part.values)
                        if i18n.HAN.search(words) and words not in known and i18n.HAN.search(i18n.text('en', words.replace('{}', '7'))):
                            bad.append((path.name, words))
        self.assertEqual(bad, [])

    def test_sentences(self):
        say = lambda words: i18n.text('en', words)
        self.assertEqual(say('電腦現在太忙（負載 9.1，要降到 8 以下才開工），等一下再按一次'), 'The computer is busy (load 9.1, must drop below 8 to start); press again in a moment')
        self.assertEqual(say('自動擺位失敗：抓不到這一格'), "Automatic placing failed: Can't get this frame")
        self.assertEqual(say('貓.png 不是圖'), '貓.png is not an image')
        self.assertEqual(say('放鬆的一天'), '放鬆的一天')

    def test_content_is_left_alone(self):
        words = {'cuts': [{'why': '贅字', 'text': '音量'}], 'rows': [{'say': '音量', 'issues': ['字幕和口白的字不一樣']}]}
        out = i18n.reply('en', '/api/cuts', words)
        self.assertEqual(out, {'cuts': [{'why': 'Fillers', 'text': '音量'}], 'rows': [{'say': '音量', 'issues': ['The caption and narration use different words']}]})
        state = {'state': {'note': '音量'}}
        self.assertIs(i18n.reply('en', '/api/state', state), state)


if __name__ == '__main__':
    unittest.main()
