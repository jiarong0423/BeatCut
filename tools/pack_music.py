#!/usr/bin/env python3
"""把 FreePD 的配樂收進素材包 packs/music。曲子都是別人做好的，CC0，這裡只調大小聲、太長的收尾、轉成 m4a。
用法：python3 tools/pack_music.py <放 mp3 的資料夾>（檔名＝下表的 md5；從 https://archive.org/download/freepd/<路徑> 下載）
FreePD.com 已在 2025 年關站；當時的授權說明：https://web.archive.org/web/2024/https://freepd.com/（All licensed CC0 1.0）"""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app' / 'studio'))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import sound  # noqa: E402

LOUD, LONGEST, SOFT = -16.0, 150, 3.0          # 每首一樣大聲（LUFS）；最長 2 分 30 秒，超過的最後 3 秒淡出
SONGS = (          # 代號、中文名、原曲名、作者、archive.org 裡的路徑、md5、什麼時候用、搜尋用的字
    ('whistle', '吹口哨逛街', 'Happy Whistling Ukulele', 'Rafael Krux', 'upbeat/Happy Whistling Ukulele.mp3', '8e166e5be6ab2516dc91409c612e0448', '日常、開箱、逛街', '烏克麗麗 口哨 輕快 開心 vlog 開箱'),
    ('ukulele', '陽光烏克麗麗', 'Ukulele Song', 'Rafael Krux', 'upbeat/Ukulele Song.mp3', 'a1540852fe3bc13f88fbd9e0563f8253', '旅行、寵物、小孩', '烏克麗麗 輕快 可愛 旅行 寵物'),
    ('advert', '清爽廣告', 'Advertime', 'Rafael Krux', 'upbeat/Advertime.mp3', '17a03182a57db6cd3320a65e6de17080', '商品介紹、教學', '廣告 商品 吉他 鋼琴 正面'),
    ('inspire', '出發吧', 'Inspiration', 'Rafael Krux', 'upbeat/Inspiration.mp3', 'd14e64aac84a34cc317e533429fcbd32', '勵志、成果、品牌', '勵志 激勵 正面 品牌'),
    ('citysun', '城市早晨', 'City Sunshine', 'Kevin MacLeod', 'upbeat/City Sunshine.mp3', '4f813c6c17191bb09eecb1173c80e367', '日常、工作、教學', '日常 早上 輕鬆 工作 vlog'),
    ('justlike', '亮晶晶', 'And Just Like That', 'Bryan Teoh', 'upbeat/And Just Like That.mp3', '7246bf886f311af603403b085ed7ba96', '小孩、寵物、驚喜', '可愛 開心 小孩 寵物'),
    ('mischief', '偷偷摸摸', 'Managing Mischief', 'Bryan Teoh', 'comedy/Managing Mischief.mp3', '422b95df8260fde543c436a54fe30992', '惡作劇、偷吃、整人', '搞笑 綜藝 偷偷 惡作劇 整人'),
    ('bananas', '海邊瘋一下', 'Going Bananas', 'Bryan Teoh', 'comedy/Going Bananas.mp3', 'd0861836af475e2fa7f8d588eb2a0a01', '搞笑、派對、遊戲', '搞笑 綜藝 開心 派對'),
    ('sax', '追逐薩克斯風', 'Wakka Wakka', 'Bryan Teoh', 'comedy/Wakka Wakka.mp3', 'dec522c5b475f74af7732c089e5b6ec1', '追逐、出糗、快轉', '搞笑 綜藝 追逐 快轉 薩克斯風'),
    ('bandits', '小賊出動', 'Comic Game Loop - Mischief', 'Kevin MacLeod', 'comedy/Comic Game Loop - Mischief.mp3', '406262b6e400e600df0b2aa4447e643c', '計畫、偷偷摸摸、短片段', '搞笑 綜藝 計畫 遊戲'),
    ('silly', '傻呼呼', 'Silly Boy', 'Rafael Krux', 'comedy/Silly Boy.mp3', '93b061ca9df8fe016e06125e0796f02c', '耍笨、出糗', '搞笑 綜藝 耍笨 可愛'),
    ('llama', '羊駝睡衣', 'Llama in Pajama', 'Rafael Krux', 'comedy/Llama in Pajama.mp3', '5d3c8894e9dc7993c33e53f10163c392', '搞笑、動物、街訪', '搞笑 綜藝 動物 寵物 薩克斯風'),
    ('rush', '手忙腳亂', 'Rush', 'Rafael Krux', 'comedy/Rush.mp3', '91164f8766fac04c76e56122c3de0b9c', '趕時間、做菜、快剪', '搞笑 綜藝 趕 快剪 做菜'),
    ('odd', '怪怪的喔', 'Creepy Comedy', 'Rafael Krux', 'comedy/Creepy Comedy.mp3', 'c12455e0da72518185539691225bd096', '疑惑、搞笑懸疑', '搞笑 懸疑 疑惑 綜藝 萬聖節'),
    ('bitbit', '像素派對', 'Bit Bit Loop', 'Kevin MacLeod', 'electronic/Bit Bit Loop.mp3', '541dadf6766a682a39c075d1215412eb', '遊戲、挑戰、快節奏', '8bit 電玩 遊戲 復古'),
    ('beatone', '黑色跑道', 'Beat One', 'Kevin MacLeod', 'electronic/Beat One.mp3', '1a068ec590ebc360a5357e539f8a9764', '卡點、穿搭、車', '電子 帥 卡點 穿搭 車'),
    ('goodnight', '低音解說', 'Goodnightmare', 'Kevin MacLeod', 'electronic/Goodnightmare.mp3', '197b28aae16e36c5ac41a3e0f3e73124', '解說、科技、數據', '電子 解說 科技 低音'),
    ('arpent', '科技新品', 'Arpent', 'Kevin MacLeod', 'electronic/Arpent.mp3', 'b1a53b51752ca0b3dc92c6f83bbd99c1', '科技、新品、進步', '電子 科技 新品 正面'),
    ('study', '讀書放鬆', 'Study and Relax', 'Kevin MacLeod', 'featured/Study and Relax.mp3', '2c6f64b4065f2e71f09a7337e2880872', '口白底下、讀書、日常', 'lofi 放鬆 安靜 口白 讀書'),
    ('wisdom', '午後吉他', 'Wisdom in the Sun', 'Kevin MacLeod', 'misc/Wisdom in the Sun.mp3', 'd25354069c214908557da83151f88f1c', '感性、風景、口白底下', '吉他 放鬆 療癒 風景 口白'),
    ('westend', '凌晨三點', '3 am West End', 'statusq', 'electronic/3 am West End.mp3', '183931c3bf03b7c1506ee4511cd806bf', '夜景、心情、慢節奏', '夜晚 放鬆 小號 lofi 心情'),
    ('holdon', '老派放克', 'Hold on a Sec', 'Bryan Teoh', 'misc/Hold on a Sec.mp3', 'f4a0c3b68551c0482524729936164fc3', '街訪、穿搭、開場', '放克 帥 街訪 跳舞'),
    ('martini', '夕陽小酒館', 'Martini Sunset', 'Anonymous', 'misc/Martini Sunset.mp3', '315e1afc91130bf741a13caaafd86fe1', '美食、咖啡、餐廳', '爵士 咖啡 美食 餐廳 放鬆'),
    ('boogie', '市區扭扭', 'Downtown Boogie', 'Bryan Teoh', 'misc/Downtown Boogie.mp3', '974f1f0e45c874c3ca712e2bb9897c30', '美妝、逛街、派對', '復古 跳舞 美妝 派對'),
    ('blockbuster', '大片登場', 'Video Game Blockbuster', 'Rafael Krux', 'epic/Video Game Blockbuster.mp3', 'a8ca067c53d1a29439e1611d44bd3255', '預告、比賽、大場面', '史詩 磅礴 預告 比賽'),
    ('boss', '魔王來了', 'Epic Boss Battle', 'Rafael Krux', 'epic/Epic Boss Battle.mp3', '8f4b1b12bf7bf681d8236b326a52b13d', '對決、挑戰、倒數', '史詩 對決 挑戰 遊戲 緊張'),
    ('hero', '英雄出場', 'Heroic Adventure', 'Rafael Krux', 'epic/Heroic Adventure.mp3', '8dd1550f144b5f3acc76d1cfd762e938', '頒獎、完成、旅行', '史詩 勝利 頒獎 勵志'),
    ('specops', '潛入任務', 'Spec Ops', 'Rafael Krux', 'misc/Spec Ops.mp3', '8717af687dfb71427febfbf09da95e4e', '揭密、案件、賣關子', '懸疑 緊張 揭密 案件'),
    ('concern', '事情不單純', 'Driving Concern', 'Kevin MacLeod', 'scoring/Driving Concern.mp3', 'd2eade201497c865bc25bb6e08ab64ea', '提醒、踩雷、調查', '懸疑 提醒 踩雷 調查 口白'),
    ('motions', '一路走來', 'Motions', 'Rafael Krux', 'upbeat/Motions.mp3', 'eb162f1186aef7040b1dfc531695a3a7', '回憶、感謝、故事', '感人 回憶 鋼琴 故事 溫柔'),
)


def measure(path, chain=''):
    """（整體大小聲 LUFS、最尖的地方 dB）"""
    said = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', str(path), '-vn', '-af', f'{chain}ebur128=peak=true', '-f', 'null', '-'], capture_output=True, encoding='utf-8', errors='replace', check=True).stderr
    end = said[said.rindex('Summary:'):]
    return float(re.search(r'I:\s+(-?[\d.]+)', end)[1]), float(re.search(r'Peak:\s+(-?[\d.]+)', end)[1])


def picture(path, x):
    """縮圖：這首歌的波形。"""
    img = np.full((360, 360, 3), (92, 34, 28), np.uint8)
    loud = [np.abs(part).max() for part in np.array_split(x, 30)]
    for k, one in enumerate(loud):
        tall = max(int(one / max(loud) * 230), 6)
        cv2.rectangle(img, (15 + k * 11, 180 - tall // 2), (21 + k * 11, 180 + tall // 2), (60, 206, 255) if k % 4 else (240, 252, 255), -1)
    cv2.imwrite(str(path), img)


def one(row, folder, out):
    key, zh, en, maker, place, md5, use, find = row
    raw = (folder / f'{md5}.mp3').read_bytes()
    if hashlib.md5(raw).hexdigest() != md5:
        raise SystemExit(f'ERROR {en} 的內容和表上的不一樣')
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / 'a.mp3'
        source.write_bytes(raw)
        long = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(source)], capture_output=True, text=True, check=True).stdout)
        chain = f'atrim=0:{LONGEST},afade=t=out:st={LONGEST - SOFT}:d={SOFT},' if long > LONGEST + 5 else ''
        loud, peak = measure(source, chain)
        gain = min(LOUD - loud, -1.5 - peak)                       # 只調整體音量，不壓；最尖的地方留 1.5 dB
        song, shot = f'songs/{key}.m4a', f'previews/{key}.png'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(source), '-vn', '-map_metadata', '-1', '-af', f'{chain}volume={gain:.2f}dB,aresample=48000', '-c:a', 'aac', '-b:a', '128k',
                        '-movflags', '+faststart', '-fflags', '+bitexact', str(out / song)], check=True)
    picture(out / shot, sound.listen(out / song, LONGEST + 10))
    beat, data = sound.tempo(out / song), (out / song).read_bytes()
    seconds = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(out / song)], capture_output=True, text=True, check=True).stdout)
    print(key, zh, f'{seconds:.0f} 秒', beat, f'{loud:.1f} → {loud + gain:.1f} LUFS', f'{len(data) / 1e6:.1f} MB', flush=True)
    return {'id': key, 'kind': 'music', 'zh': zh, 'en': en, 'style': 'freepd', 'use': use, 'find': find, 'bpm': round(beat['bpm']) if beat.get('sure') else None, 'file': song, 'preview': shot, 'width': 1, 'height': 1,
            'seconds': round(seconds, 2), 'licence': 'CC0-1.0', 'maker': maker, 'source': 'https://archive.org/download/freepd/' + quote(place), 'fonts': [], 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    out = ROOT / 'packs' / 'music'
    for name in ('songs', 'previews'):
        (out / name).mkdir(parents=True, exist_ok=True)
        for old in (out / name).iterdir():                         # 整包重做：表上沒有的不留
            if old.stem not in {row[0] for row in SONGS}:
                old.unlink()
    with ThreadPoolExecutor(4) as pool:
        cards = list(pool.map(lambda row: one(row, Path(sys.argv[1]), out), SONGS))
    (out / 'catalog.json').write_text(json.dumps({'version': 1, 'licence': 'CC0-1.0', 'items': cards}, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
