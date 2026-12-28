"""安裝的後半段，三種系統共用：ffmpeg、套件、聽寫。由 setup.sh（Mac、Linux）或 windows.ps1 叫，不用自己跑。
每個下載都要對上 sha256，對不上就不用；裝到一半斷線，再點一次會接著裝。"""
import hashlib
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = Path(os.environ.get('BEATCUT_RUNTIME') or ROOT / '.runtime')
LIST = Path(os.environ.get('BEATCUT_RUNTIME_LIST') or ROOT / 'tools' / 'runtime.txt')
LOCK = ROOT / 'requirements.lock'
CAPTIONS = ROOT / 'requirements-captions.lock'
EXE = '.exe' if os.name == 'nt' else ''
UV = RUN / 'bin' / f'uv{EXE}'
PYTHON = RUN / 'venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


class Stop(Exception):
    """裝不下去，訊息直接給人看。"""


def run(command, why):
    if subprocess.run([str(c) for c in command]).returncode:
        raise Stop(why)


def matches(path, want):
    if not path.is_file():
        return False
    with open(path, 'rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest() == want


def download(url, part, want, tries=5, rest=3):
    """斷在一半就從斷的地方接著下載。回傳內容對不對；一直連不上才停。"""
    for turn in range(tries):
        had = part.stat().st_size if part.is_file() else 0
        done = subprocess.run([shutil.which('curl') or 'curl', '-fL', '-C', '-', '--progress-bar', '-o', str(part), url]).returncode == 0
        if matches(part, want):
            return True
        if done and not had:                                  # 從頭完整下載還是不對：來源換過了
            return False
        if had and (done or part.stat().st_size == had):      # 接不下去，或接起來不對：丟掉重來
            part.unlink()
        if turn + 1 < tries:
            print('下載斷了，再接一次', flush=True)
            time.sleep(rest)
    raise Stop('下載失敗，先看網路')


def fetch(name, chip):
    row = next((r for r in (line.split() for line in LIST.read_text(encoding='utf-8').splitlines()) if r[:2] == [name, chip]), None)
    if row is None:
        raise Stop(f'{name} 沒有這種電腦（{chip}）的版本')
    size, want, url = row[2:]
    got = RUN / 'cache' / f'{name}-{want}'
    if got.is_file():
        return got
    print(f'下載 {name}（約 {size} MB）', flush=True)
    got.parent.mkdir(parents=True, exist_ok=True)
    part = got.with_suffix('.part')
    if not download(url, part, want):
        part.replace(got.with_name(f'{name}.wrong'))
        raise Stop(f'{name} 的內容和預期的不一樣，不使用')
    part.replace(got)
    return got


def ffmpeg(chip):
    tools = [RUN / 'bin' / f'{name}{EXE}' for name in ('ffmpeg', 'ffprobe')]
    if not all(t.is_file() for t in tools):
        with zipfile.ZipFile(fetch('ffmpeg', chip)) as box:
            for tool in tools:
                inside = next((n for n in box.namelist() if n.rsplit('/', 1)[-1] == tool.name), None)
                if inside is None:
                    raise Stop(f'下載的檔案裡沒有 {tool.name}')
                half = tool.with_name(tool.name + '.part')
                with box.open(inside) as source, open(half, 'wb') as out:
                    shutil.copyfileobj(source, out)
                half.chmod(0o755)
                half.replace(tool)
    if subprocess.run([str(tools[0]), '-version'], capture_output=True).returncode:
        raise Stop('ffmpeg 在這台電腦跑不起來')


def base(chip):
    ffmpeg(chip)
    if not PYTHON.exists():
        run([UV, 'venv', '--managed-python', '--python', '3.12', RUN / 'venv'], 'Python 裝不起來')
    run([UV, 'pip', 'install', '--python', PYTHON, '--require-hashes', '--only-binary', ':all:', '-r', LOCK], '套件裝不起來，先看網路')
    (RUN / 'ready').write_text(hashlib.sha256(LOCK.read_bytes()).hexdigest(), encoding='ascii')
    print('\n裝好了。', flush=True)


def captions():
    if not PYTHON.exists():
        raise Stop('先點兩下打開一次工作台，裝好基本的')
    run([UV, 'pip', 'install', '--python', PYTHON, '--require-hashes', '--only-binary', ':all:', '-r', CAPTIONS], 'faster-whisper 裝不起來，先看網路')
    run([PYTHON, '-c', "from faster_whisper import download_model; download_model('small')"], '聽寫模型下載失敗，先看網路')
    print('\n好了，重開工作台就能自動上字幕。', flush=True)


if __name__ == '__main__':
    try:
        if sys.argv[1] == 'ffmpeg':                    # 只要 ffmpeg：GitHub 上跑測試用，和使用者拿到的同一份
            (RUN / 'bin').mkdir(parents=True, exist_ok=True)
            ffmpeg(sys.argv[2])
        elif sys.argv[1] == 'captions':
            captions()
        else:
            base(sys.argv[2])
    except (Stop, OSError, zipfile.BadZipFile) as error:
        print(f'\n沒有裝完：{error}\n已經裝好的會留著，再點一次會接著裝。', flush=True)
        sys.exit(1)
