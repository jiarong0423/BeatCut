"""健檢：這台電腦缺什麼、專案裡的影片能不能用。只看下面固定的清單，不安裝、不下載、不上傳；要裝什麼由使用者自己決定。"""
import importlib.util
import os
import shutil
import sys
from pathlib import Path

import machine

HERE = Path(__file__).resolve().parent
PACKAGES = (('numpy', 'numpy', True, '算畫面'), ('cv2', 'opencv-python', True, '認人臉、去背、畫特效'), ('PIL', 'pillow', True, '畫字'),
            ('fontTools', 'fonttools', True, '查字型有沒有這個字'), ('faster_whisper', 'faster-whisper', False, '自動上字幕'),
            ('opencc', 'opencc', False, '聽寫出來是簡體時換成繁體'),
            ('onnxruntime', 'onnxruntime', False, '更細的去背'))


CLICKED = '.runtime' in Path(sys.prefix).parts          # 點兩下 start.command 裝起來的：裡面沒有 pip，加裝走安裝檔
CAPTIONS = 'start.bat captions' if machine.WINDOWS else 'bash tools/setup.sh captions'


def free_gb():
    """現在還能用的記憶體（GB）；這台電腦量不到就回 None，不擋人。"""
    now = machine.memory()
    return now[0] / 1e9 if now else None


def row(name, ok, needed, why, fix='', link=''):
    return {'name': name, 'ok': bool(ok), 'needed': needed, 'why': why, **({} if ok else {'fix': fix, 'link': link})}


def computer():
    out = [row('Python 3.10 以上', sys.version_info >= (3, 10), True, '執行工作台', '安裝新版 Python', 'https://www.python.org/downloads/')]
    for tool in ('ffmpeg', 'ffprobe'):
        out.append(row(tool, shutil.which(tool), True, '讀寫影片', '安裝 ffmpeg（ffprobe 會一起裝好）', 'https://ffmpeg.org/download.html'))
    for module, package, needed, why in PACKAGES:
        out.append(row(package, importlib.util.find_spec(module), needed, why, CAPTIONS if CLICKED and package in ('faster-whisper', 'opencc') else f'pip install {package}', f'https://pypi.org/project/{package}/'))
    listen = any((Path(os.environ.get('HF_HUB_CACHE') or Path(os.environ.get('HF_HOME', '~/.cache/huggingface')).expanduser() / 'hub')).glob('models--Systran--faster-whisper-*')) \
        or Path('~/models/breeze-asr-25-int8-ct2/model.bin').expanduser().is_file()
    out.append(row('聽寫模型', listen, False, '自動上字幕', CAPTIONS if CLICKED else '先裝 faster-whisper，再執行 python3 -c "from faster_whisper import download_model; download_model(\'small\')"',
                   'https://github.com/SYSTRAN/faster-whisper'))
    out.append(row('人臉與人像模型', len(list((HERE.parent / 'models').glob('*.onnx'))) >= 2, True, '不讓特效蓋到臉', '重新下載工作台'))
    out.append(row('素材包', (HERE.parents[1] / 'packs').is_dir(), False, '漫畫背景、大字、貼紙、音效', '重新下載工作台'))
    room, memory = shutil.disk_usage(Path.home()).free / 1e9, free_gb()
    out.append(row('硬碟空間 5 GB 以上', room >= 5, True, '放影片', f'目前剩 {room:.1f} GB，先清出空間'))
    if memory is not None:
        out.append(row('可用記憶體 3 GB 以上', memory >= 3, False, '出片', f'目前剩 {memory:.1f} GB，出片前先關掉一些程式'))
    return out


def report():
    rows = computer()
    return {'rows': rows, 'ready': all(r['ok'] for r in rows if r['needed'])}


def words(found):
    lines = []
    for r in found['rows']:
        lines.append(f"{'○' if r['ok'] else '✕' if r['needed'] else '△'} {r['name']}：{r['why']}")
        if not r['ok']:
            lines.append(f"    {'缺，' if r['needed'] else '可不裝，'}{r['fix']}" + (f"\n    官方頁面：{r['link']}" if r['link'] else ''))
    lines.append(('可以開始用了。' if found['ready'] else '補齊標 ✕ 的再開始。') + '不會自動安裝，也不會上傳任何東西。')
    return '\n'.join(lines)


if __name__ == '__main__':
    found = report()
    print(words(found))
    sys.exit(0 if found['ready'] else 1)
