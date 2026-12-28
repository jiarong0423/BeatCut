"""簡體換繁體：只在真的是簡體時換、時間不動、沒裝也能用。"""
import importlib.util
import unittest

import hant

SWAP = dict(zip('锅热后颗鸡点谢', '鍋熱後顆雞點謝'))


def swap(text):
    return ''.join(SWAP.get(c, c) for c in text)


def line(text):
    return {'s': 0.0, 'e': 1.0, 'text': text, 'words': [[i / 10, i / 10 + 0.1, c] for i, c in enumerate(text)]}


class Hant(unittest.TestCase):
    def test_traditional_text_is_left_alone(self):
        for text in ('皇后走了三公里', '這樣就完成了', 'hello 2026'):
            self.assertFalse(hant.simplified(text), text)
            self.assertEqual(hant.Taiwan(swap)(line(text)), line(text))

    def test_once_simplified_the_rest_follows(self):
        taiwan = hant.Taiwan(swap)
        self.assertEqual(taiwan(line('以后'))['text'], '以后')                       # 還分不出來
        self.assertEqual(taiwan(line('锅子热了')), line('鍋子熱了'))
        self.assertEqual(taiwan(line('以后')), line('以後'))

    def test_without_the_package_nothing_breaks(self):
        taiwan = hant.Taiwan(swap)
        taiwan.convert = None
        self.assertEqual(taiwan(line('谢谢')), line('谢谢'))

    @unittest.skipUnless(importlib.util.find_spec('opencc'), '這台沒裝 OpenCC')
    def test_real_words(self):
        convert = hant.converter()
        for old, new in (('锅子热了以后', '鍋子熱了以後'), ('头发里面有几只皇后', '頭髮裡面有幾隻皇后'), ('这么干净的台湾面条', '這麼乾淨的台灣麵條')):
            self.assertEqual(convert(old), new)


if __name__ == '__main__':
    unittest.main()
