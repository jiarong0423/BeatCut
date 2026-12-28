"""照一般人的做法真的裝一次、打開、匯入影片、套特效、出片。給 GitHub 自動測試和發新版前用；會下載東西。
用法：python3 tools/try_install.py <空資料夾> [captions]。成功印 TRY_OK。
加 captions：再裝自動上字幕，聽一段知道內容的中文（tools/trial，電腦合成的），比對字和時間，成功印 CAPTIONS_TRY_OK。"""
import difflib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app' / 'studio'))
import machine  # noqa: E402

PORT = '8899'


def ask(path, body=None, raw=False):
    data = body if raw or body is None else json.dumps(body).encode('utf-8')
    with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{PORT}{path}', data=data, headers={'X-Studio': '1'}), timeout=120) as got:
        return json.loads(got.read())


def wait(what, ready, seconds):
    until = time.time() + seconds
    while time.time() < until:
        try:
            got = ready()
        except OSError:
            got = None
        if got:
            return got
        time.sleep(2)
    raise SystemExit(f'ERROR 等太久：{what}')


def idle():
    return wait('預覽片', lambda: not ask('/api/status')['running'], 300)


def export():
    ask('/api/render', {})
    done = wait('出片', lambda: (lambda s: s if not s['running'] and s['ok'] is not None else None)(ask('/api/status')), 900)
    if not done['ok']:
        raise SystemExit(f"ERROR 出片失敗：{done['message']}")
    return done['message']


def tool(run, name):
    own = run / 'bin' / (name + ('.exe' if machine.WINDOWS else ''))
    return str(own) if own.is_file() else name


def opened(env, work):
    """像使用者一樣點開，做完 work 就關掉。"""
    command = ['cmd', '/c', str(ROOT / 'start.bat')] if machine.WINDOWS else ['bash', str(ROOT / 'start.sh')]
    process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL)

    def up():
        if process.poll() is not None:
            raise SystemExit(f'ERROR 沒有打開（結束碼 {process.returncode}）')
        return ask('/api/status')
    try:
        wait('安裝和打開', up, 1200)
        work()
    finally:
        machine.stop(process)
        process.wait(30)


def basic(folder, run):
    clip = folder / '試片.mp4'
    subprocess.run([tool(run, 'ffmpeg'), '-y', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=720x1280:r=30:d=3', '-f', 'lavfi', '-i', 'sine=440:d=3',
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(clip)], check=True)
    ask('/api/upload?name=clip.mp4', clip.read_bytes(), raw=True)
    ask('/api/footage', {'name': 'clip.mp4', 'index': 0})
    idle()
    state = ask('/api/state')
    state = state.get('state', state)
    ask('/api/state', {**state, 'fx': [{'name': 'comic_rays', 'at': 0.0, 'dur': 2.0, 'strength': 1.0}]})
    idle()
    print('TRY_OK', export(), flush=True)


DIGITS = str.maketrans('0123456789', '〇一二三四五六七八九')


def compare(want, got):
    """want＝[[起秒, 迄秒, 句]]，got＝工作台的字幕 [[起格, 迄格, 字]]。回（字對幾成、每句開頭差幾秒）。"""
    plain = lambda text: re.sub(r'[^\w]', '', text).translate(DIGITS)          # noqa: E731
    said, heard = ''.join(plain(row[2]) for row in want), ''.join(plain(row[2]) for row in got)
    same = sum(m.size for m in difflib.SequenceMatcher(None, said, heard, autojunk=False).get_matching_blocks())
    return same / max(len(said), len(heard), 1), [min(abs(row[0] - g[0] / 30) for g in got) if got else 99.0 for row in want]


def speech(folder, run):
    clip, here = folder / '講話.mp4', ROOT / 'tools' / 'trial'
    subprocess.run([tool(run, 'ffmpeg'), '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=0x335577:s=720x1280:r=30', '-i', str(here / 'speech.m4a'), '-shortest',
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(clip)], check=True)
    ask('/api/upload?name=talk.mp4', clip.read_bytes(), raw=True)
    ask('/api/footage', {'name': 'talk.mp4', 'index': 0})
    idle()
    began = time.time()
    ask('/api/captions', {'name': 'talk.mp4', 'role': 'sub_auto'})         # 加裝時下載的就是這個模型
    done = wait('聽寫', lambda: (lambda s: s if not s['running'] and not s['listening'] and s['ok'] is not None else None)(ask('/api/status')), 900)
    took = time.time() - began
    if not done['ok']:
        raise SystemExit(f"ERROR 聽寫失敗：{done['message']}")
    state = ask('/api/state')
    rows = state.get('state', state)['captions'].get('talk.mp4', [])
    right, late = compare(json.loads((here / 'speech.json').read_text(encoding='utf-8'))['lines'], rows)
    for start, end, text in rows:
        print(f'  {start / 30:6.2f}～{end / 30:.2f}  {text}')
    print(f'聽寫 {took:.0f} 秒；字對 {right:.0%}；每句開頭差 {max(late):.2f} 秒以內', flush=True)
    if right < 0.85 or max(late) > 0.6:
        raise SystemExit('ERROR 字幕和講的對不起來')
    print('CAPTIONS_TRY_OK', export(), flush=True)


def main(folder, captions=False):
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    run = folder / 'runtime'
    env = {**os.environ, 'BEATCUT_RUNTIME': str(run), 'BEATCUT_HOME': str(folder / '我的影片'), 'BEATCUT_YES': '1', 'BEATCUT_NO_OPEN': '1', 'BEATCUT_PORT': PORT,
           'BEATCUT_START_FREE': '10', 'BEATCUT_PAUSE_FREE': '8', 'BEATCUT_KILL_FREE': '4', 'BEATCUT_START_LOAD': '50'}
    opened(env, lambda: basic(folder, run))
    if captions:
        command = ['cmd', '/c', str(ROOT / 'start.bat'), 'captions'] if machine.WINDOWS else ['bash', str(ROOT / 'tools' / 'setup.sh'), 'captions']
        if subprocess.run(command, env=env, stdin=subprocess.DEVNULL).returncode:
            raise SystemExit('ERROR 自動上字幕裝不起來')
        opened(env, lambda: speech(folder, run))


if __name__ == '__main__':
    if len(sys.argv) not in (2, 3) or sys.argv[2:] not in ([], ['captions']):
        raise SystemExit(__doc__)
    machine.speak_utf8()
    main(sys.argv[1], bool(sys.argv[2:]))
