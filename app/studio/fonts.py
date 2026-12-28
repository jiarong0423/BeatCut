#!/usr/bin/env python3
"""字幕與特效字用的開源字型（全部 SIL OFL 1.1，來自 github.com/google/fonts）。
隨附 7 套；其他的放在專案資料夾的 font/，要用才自己下載。

  fonts.py --check          列出有哪些、缺哪些
  fonts.py --get 代號 …     下載指定的字型和授權檔（只在你自己執行時才連網）
某個字型沒有的字，自動用 Noto Sans TC 補。
"""
import logging
import sys
import urllib.request
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

import machine

HERE = Path(__file__).resolve().parent
BUNDLED = {'noto': 'NotoSansTC.ttf', 'huninn': 'Huninn-Regular.ttf', 'dela': 'DelaGothicOne-Regular.ttf', 'marker': 'LXGWMarkerGothic-Regular.ttf',
           'lubri': 'WDXLLubrifontTC-Regular.ttf', 'classic': 'ChocolateClassicalSans-Regular.ttf', 'wenkai': 'LXGWWenKaiTC-Bold.ttf'}      # 預設樣式會用到的都隨附，不用下載
ROOT = machine.films()
RAW = 'https://raw.githubusercontent.com/google/fonts/main/ofl/'
PAGE = 'https://github.com/google/fonts/tree/main/ofl/'
log = logging.getLogger('studio.fonts')

FONTS = {   # 代號: (顯示名稱, google/fonts 資料夾, 檔名, 可變字型要用的字重或 None)
    'noto': ('黑體（思源）', 'notosanstc', 'NotoSansTC[wght].ttf', 'Black'),
    'serif': ('明體（思源宋）', 'notoseriftc', 'NotoSerifTC[wght].ttf', 'Black'),
    'huninn': ('粉圓', 'huninn', 'Huninn-Regular.ttf', None),
    'marker': ('麥克筆', 'lxgwmarkergothic', 'LXGWMarkerGothic-Regular.ttf', None),
    'wenkai': ('文楷', 'lxgwwenkaitc', 'LXGWWenKaiTC-Bold.ttf', None),
    'iansui': ('芫荽手寫', 'iansui', 'Iansui-Regular.ttf', None),
    'classic': ('復古黑', 'chocolateclassicalsans', 'ChocolateClassicalSans-Regular.ttf', None),
    'lubri': ('機能黑', 'wdxllubrifonttc', 'WDXLLubrifontTC-Regular.ttf', None),
    'dela': ('超粗標題', 'delagothicone', 'DelaGothicOne-Regular.ttf', None),
    'pixel': ('點陣', 'dotgothic16', 'DotGothic16-Regular.ttf', None),
    # 以下也全部是 SIL OFL 1.1（可商用、可嵌入影片），來源同上；檔名都先對過 google/fonts 的清單
    'noto_hk': ('黑體 HK（思源）', 'notosanshk', 'NotoSansHK[wght].ttf', 'Bold'),
    'serif_hk': ('明體 HK（思源宋）', 'notoserifhk', 'NotoSerifHK[wght].ttf', 'Bold'),
    'cactus': ('仙人掌明體', 'cactusclassicalserif', 'CactusClassicalSerif-Regular.ttf', None),
    'chiron_hei': ('昭源黑體 HK', 'chironheihk', 'ChironHeiHK[wght].ttf', 'Bold'),
    'wenkai_mono': ('文楷等寬', 'lxgwwenkaimonotc', 'LXGWWenKaiMonoTC-Bold.ttf', None),
    'bpmf_huninn': ('粉圓注音', 'bpmfhuninn', 'BpmfHuninn-Regular.ttf', None),
    'bpmf_iansui': ('芫荽注音', 'bpmfiansui', 'BpmfIansui-Regular.ttf', None),
    'zen_maru': ('Zen 圓體', 'zenmarugothic', 'ZenMaruGothic-Bold.ttf', None),
    'kiwi': ('Kiwi 圓體', 'kiwimaru', 'KiwiMaru-Regular.ttf', None),
    'rampart': ('立體鏤空', 'rampartone', 'RampartOne-Regular.ttf', None),
    'reggae': ('雷鬼粗黑', 'reggaeone', 'ReggaeOne-Regular.ttf', None),
    'hachi': ('八丸波普', 'hachimarupop', 'HachiMaruPop-Regular.ttf', None),
    'yusei': ('悠世魔法', 'yuseimagic', 'YuseiMagic-Regular.ttf', None),
    'kurenaido': ('紅藍手寫', 'zenkurenaido', 'ZenKurenaido-Regular.ttf', None),
    'zen_antique': ('Zen 古典明', 'zenantique', 'ZenAntique-Regular.ttf', None),
    'shippori': ('Shippori 明體', 'shipporimincho', 'ShipporiMincho-Bold.ttf', None),
    'klee': ('Klee 教科書手寫', 'kleeone', 'KleeOne-SemiBold.ttf', None),
    'mochiy': ('Mochiy 波普', 'mochiypopone', 'MochiyPopOne-Regular.ttf', None),
    'mplus': ('M+ 黑體', 'mplus1p', 'MPLUS1p-Bold.ttf', None),
    'zen_kaku': ('Zen 角黑', 'zenkakugothicnew', 'ZenKakuGothicNew-Bold.ttf', None),
    'zen_old': ('Zen 老明體', 'zenoldmincho', 'ZenOldMincho-Bold.ttf', None),
    'yuji_syuku': ('悠字 肅', 'yujisyuku', 'YujiSyuku-Regular.ttf', None),
    'yuji_mai': ('悠字 舞', 'yujimai', 'YujiMai-Regular.ttf', None),
    'kaisei_tokumin': ('Kaisei 特明', 'kaiseitokumin', 'KaiseiTokumin-Bold.ttf', None),
    'kaisei_opti': ('Kaisei 光學', 'kaiseiopti', 'KaiseiOpti-Bold.ttf', None),
    'kaisei_decol': ('Kaisei 裝飾', 'kaiseidecol', 'KaiseiDecol-Bold.ttf', None),
    'stick': ('火柴棒', 'stick', 'Stick-Regular.ttf', None),
    'train': ('列車', 'trainone', 'TrainOne-Regular.ttf', None),
    'tegomin': ('Tegomin 明體', 'newtegomin', 'NewTegomin-Regular.ttf', None),
    'noto_jp': ('黑體 JP（思源）', 'notosansjp', 'NotoSansJP[wght].ttf', 'Bold'),
    'serif_jp': ('明體 JP（思源宋）', 'notoserifjp', 'NotoSerifJP[wght].ttf', 'Bold'),
    'anton': ('Anton 窄粗', 'anton', 'Anton-Regular.ttf', None),
    'bebas': ('Bebas Neue', 'bebasneue', 'BebasNeue-Regular.ttf', None),
    'oswald': ('Oswald', 'oswald', 'Oswald[wght].ttf', 'Bold'),
    'montserrat': ('Montserrat', 'montserrat', 'Montserrat[wght].ttf', 'Bold'),
    'poppins': ('Poppins', 'poppins', 'Poppins-Bold.ttf', None),
    'inter': ('Inter', 'inter', 'Inter[opsz,wght].ttf', 'Bold'),
    'playfair': ('Playfair Display', 'playfairdisplay', 'PlayfairDisplay[wght].ttf', 'Bold'),
    'lobster': ('Lobster', 'lobster', 'Lobster-Regular.ttf', None),
    'pacifico': ('Pacifico', 'pacifico', 'Pacifico-Regular.ttf', None),
    'bangers': ('Bangers 漫畫', 'bangers', 'Bangers-Regular.ttf', None),
    'righteous': ('Righteous', 'righteous', 'Righteous-Regular.ttf', None),
    'caveat': ('Caveat 手寫', 'caveat', 'Caveat[wght].ttf', 'Bold'),
    'dancing': ('Dancing Script', 'dancingscript', 'DancingScript[wght].ttf', 'Bold'),
    'abril': ('Abril Fatface', 'abrilfatface', 'AbrilFatface-Regular.ttf', None),
    'archivo_black': ('Archivo Black', 'archivoblack', 'ArchivoBlack-Regular.ttf', None),
    'bungee': ('Bungee 招牌', 'bungee', 'Bungee-Regular.ttf', None),
    'fredoka': ('Fredoka 圓', 'fredoka', 'Fredoka[wdth,wght].ttf', 'Bold'),
    'baloo': ('Baloo 2', 'baloo2', 'Baloo2[wght].ttf', 'Bold'),
    'comfortaa': ('Comfortaa', 'comfortaa', 'Comfortaa[wght].ttf', 'Bold'),
    'space_grotesk': ('Space Grotesk', 'spacegrotesk', 'SpaceGrotesk[wght].ttf', 'Bold'),
    'dm_serif': ('DM Serif Display', 'dmserifdisplay', 'DMSerifDisplay-Regular.ttf', None),
    'press_start': ('Press Start 2P', 'pressstart2p', 'PressStart2P-Regular.ttf', None),
    'orbitron': ('Orbitron 科技', 'orbitron', 'Orbitron[wght].ttf', 'Bold'),
    'audiowide': ('Audiowide', 'audiowide', 'Audiowide-Regular.ttf', None),
    'rubik': ('Rubik', 'rubik', 'Rubik[wght].ttf', 'Bold'),
    'sora': ('Sora', 'sora', 'Sora[wght].ttf', 'Bold'),
    'manrope': ('Manrope', 'manrope', 'Manrope[wght].ttf', 'Bold'),
    'lexend': ('Lexend', 'lexend', 'Lexend[wght].ttf', 'Bold'),
    'outfit': ('Outfit', 'outfit', 'Outfit[wght].ttf', 'Bold'),
}


def path_of(key):
    _, folder, name, _ = FONTS[key]
    if key in BUNDLED:
        return HERE.parent / 'fonts' / BUNDLED[key]
    return ROOT / 'font' / f'font-{folder}' / name


@lru_cache(maxsize=None)
def usable(key):
    """這台電腦沒有的字型改用隨附的黑體，並留一行紀錄；不讓整支片因為一個字型出不來。"""
    if path_of(key).is_file():
        return key
    log.warning('這台電腦沒有「%s」字型，先用黑體代替（要裝：python3 app/studio/fonts.py --get %s）', FONTS[key][0], key)
    return 'noto'


def available():
    """[(代號, 顯示名稱)]：檔案在本機的字型。"""
    return [(key, value[0]) for key, value in FONTS.items() if path_of(key).is_file()]


@lru_cache(maxsize=64)
def load(key, size):
    key = usable(key)
    path = path_of(key)
    font = ImageFont.truetype(str(path), size)
    if FONTS[key][3]:
        try:
            font.set_variation_by_name(FONTS[key][3])
        except (OSError, ValueError):
            log.warning('%s 設不了字重 %s', FONTS[key][0], FONTS[key][3])
    return font


@lru_cache(maxsize=16)
def coverage(key):
    from fontTools.ttLib import TTFont
    with TTFont(str(path_of(usable(key))), lazy=True) as font:
        return frozenset(font.getBestCmap())


def runs(key, text):
    """把文字切成 [(字型代號, 連續字串)]：這個字型沒有的字換黑體補。"""
    out = []
    covered = coverage(key)
    for ch in text:
        use = key if ord(ch) in covered or ch.isspace() else 'noto'
        if out and out[-1][0] == use:
            out[-1][1] += ch
        else:
            out.append([use, ch])
    return [(k, s) for k, s in out]


def fetch(url, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + '.tmp')
    with urllib.request.urlopen(url, timeout=600) as res, temp.open('wb') as out:
        while True:
            piece = res.read(1 << 20)
            if not piece:
                break
            out.write(piece)
    temp.replace(target)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    if argv == ['--check']:
        for key, value in FONTS.items():
            print(f"{'有  ' if path_of(key).is_file() else '缺  '}{key:14} {value[0]}")
        return 0
    if len(argv) < 2 or argv[0] != '--get' or any(key not in FONTS for key in argv[1:]):
        print(__doc__, file=sys.stderr)
        return 2
    failed = 0
    for key in argv[1:]:
        name, folder, filename, _ = FONTS[key]
        target = path_of(key)
        try:
            if not target.is_file():
                fetch(f'{RAW}{folder}/OFL.txt', target.with_name('OFL.txt'))            # 授權檔先到，字型才放進來
                fetch(f'{RAW}{folder}/{urllib.request.quote(filename)}', target)
            print(f'OK {key} {name} {target.stat().st_size / 1e6:.1f} MB')
        except (OSError, ValueError) as error:
            failed += 1
            print(f'ERROR {key} {name}: {type(error).__name__}: {error}', flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
