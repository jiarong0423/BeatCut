"""空白新專案：放一段 1 秒黑底當佔位，匯入第一支影片上主軌時佔位自動拿掉。"""
import json
import re
import subprocess
import wave
from pathlib import Path

from PIL import Image

import machine

FRAMES, FPS = 30, 30
NAME = re.compile(r'[\w一-鿿][\w一-鿿 \-]{0,39}')


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def create(root, name):
    """在 root 底下開一個叫 name 的空白專案，回傳資料夾。同名已存在就拒絕，不覆蓋。"""
    name = str(name or '').strip()
    if not NAME.fullmatch(name):
        raise ValueError('專案名稱只能用中英文、數字、空格、底線和減號，最長 40 字')
    if machine.reserved(name):
        raise ValueError(f'「{name}」是系統保留的名字，換一個')
    work = Path(root) / name
    if work.exists():
        raise ValueError(f'已經有叫「{name}」的專案了，換一個名字')
    film = work / 'full_cards'
    for folder in (film, work / 'voice', work / 'work' / 'director'):
        folder.mkdir(parents=True, exist_ok=True)
    shot = {'id': 's01', 'chapter': 0, 'type': 'vo', 'say': '', 'sub': '', 'hit': '', 'note': '', 'voiced': [], 'evidence': '', 'visual': {'kind': 'canvas'}, 'zoom': [[0, 1.0], [1, 1.0]], 'punch': False,
            'start_beat': 0, 'frame0': 0, 'frames': FRAMES, 'seconds': FRAMES / FPS, 'card_frames': 0, 'card_beats': 0,
            'speech': 0.0, 'accent_frame': 0}
    cards = work / 'work' / 'director' / 'cards.json'
    write(cards, {'s01': {'tag': '重點', 'title': '', 'big': ' ', 'sfx': ''}})
    spec = {'beat': 0.5, 'chapters': ['開場'], 'shots': [shot]}
    write(work / 'work' / 'director' / 'film_script.json', spec)
    write(film / 'full.spec.json', spec)
    write(film / 'full.job.json', {'voice': str(work / 'voice'), 'music': '', 'music_start': 0.0, 'music_tempo': 1.0,
                                   'theme': 'paper', 'dynamic': False, 'sfx': False, 'music_segments': [], 'cards': str(cards),
                                   'beat': 0.5, 'blank': 's01'})
    write(film / 'rank_full_cards.timeline.json', [shot])
    with wave.open(str(work / 'voice' / 's01.wav'), 'wb') as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(48000)
        out.writeframes(bytes(2 * 48000))
    black = film / 'black.png'
    Image.new('RGB', (1920, 1080), (0, 0, 0)).save(black)
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-loop', '1', '-framerate', str(FPS), '-i', str(black), '-f', 'lavfi', '-i',
                    'anullsrc=r=48000:cl=stereo', '-t', str(FRAMES / FPS), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-g', '15',
                    '-c:a', 'aac', str(film / 'rank_full_cards.mp4')], check=True, timeout=60)
    black.unlink()
    return work
