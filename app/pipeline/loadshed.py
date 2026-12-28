"""降載：出片很吃記憶體，先看電腦撐不撐得住，跑中也盯著，不讓整台電腦當掉。

出片、聽寫、做預覽片都從這裡開跑：
- 開跑門檻：可用記憶體 ≥ START_FREE、一分鐘負載 ≤ START_LOAD，否則不啟動重工作。
- 跑中看門狗：子程序開在自己的程序組，每 POLL 秒量一次可用記憶體；低於 PAUSE_FREE 整組暫停（SIGSTOP），
  （Windows 不能暫停，只會提醒）回到 RESUME_FREE 才繼續；低於 KILL_FREE 或暫停超過 PAUSE_MAX 秒就整組砍掉，印 ERROR 並丟例外。
- 執行緒上限與低優先級：子程序環境帶 BEATCUT_THREADS 與各數學庫執行緒上限，以 nice 跑。
- 峰值紀錄：整組常駐記憶體峰值寫進工作夾 logs/00_resource.jsonl，下次能直接指出哪一步吃最多。
門檻可用環境變數覆寫（BEATCUT_START_FREE 等），測試用。
"""
import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def _machine():
    if 'machine' not in sys.modules:                                 # 出片時單獨跑（-I），看不到旁邊的資料夾：照路徑載入
        spec = importlib.util.spec_from_file_location('machine', Path(__file__).resolve().parents[1] / 'studio' / 'machine.py')
        sys.modules['machine'] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules['machine'])
    return sys.modules['machine']


machine = _machine()

THREADS = os.environ.get('BEATCUT_THREADS', '2')
START_FREE = int(os.environ.get('BEATCUT_START_FREE', '35'))
START_LOAD = float(os.environ.get('BEATCUT_START_LOAD', '8'))
PAUSE_FREE = int(os.environ.get('BEATCUT_PAUSE_FREE', '25'))
RESUME_FREE = int(os.environ.get('BEATCUT_RESUME_FREE', '30'))
KILL_FREE = int(os.environ.get('BEATCUT_KILL_FREE', '15'))
PAUSE_MAX = float(os.environ.get('BEATCUT_PAUSE_MAX', '600'))
POLL = float(os.environ.get('BEATCUT_POLL', '2'))
LOAD_WAIT = float(os.environ.get('BEATCUT_LOAD_WAIT', '1800'))   # 負載過高先排隊最多 30 分鐘，不直接失敗（記憶體不足仍立即擋）
LOAD_POLL = float(os.environ.get('BEATCUT_LOAD_POLL', '30'))


class Shed(RuntimeError):
    """降載門檻擋下或砍掉。"""


def free_pct():
    """可用記憶體百分比；量不到回 None。"""
    now = machine.memory()
    return round(now[0] / now[1] * 100) if now else None


def start_gate(free=None, load=None):
    """開跑前門檻；不過丟 Shed。free／load 給測試注入。"""
    free = free_pct() if free is None else free
    load = machine.load() if load is None else load
    if free is None:
        raise Shed('ERROR 降載：量不到可用記憶體，不啟動重工作')
    if free < START_FREE:
        raise Shed(f'ERROR 降載：可用記憶體 {free}% < {START_FREE}%，不啟動重工作（先關大型程式）')
    if load > START_LOAD:
        raise Shed(f'ERROR 降載：一分鐘負載 {load:.1f} > {START_LOAD}，不啟動重工作')
    return free, load


def wait_gate(max_wait=None, poll=None, gate=None, sleep=time.sleep, say=print):
    """開跑門檻＋排隊：只有「負載過高」會等（每 poll 秒重看，最多 max_wait 秒），等不到才丟 Shed；記憶體不足立即丟。gate／sleep／say 給測試注入。"""
    max_wait = LOAD_WAIT if max_wait is None else max_wait
    poll = LOAD_POLL if poll is None else poll
    gate = gate or start_gate
    waited = 0.0
    while True:
        try:
            return gate()
        except Shed as e:
            if '負載' not in str(e) or waited >= max_wait:
                raise Shed(f'{e}（已排隊 {waited:.0f} 秒）' if waited else str(e))
            say(f'WARN 降載排隊：{e}；{poll:.0f} 秒後重看（已等 {waited:.0f}／{max_wait:.0f} 秒）', flush=True)
            sleep(poll)
            waited += poll


def limited_env(env=None):
    base = {**os.environ, **(env or {})}
    for k in ('BEATCUT_THREADS', 'OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS',
              'NUMEXPR_NUM_THREADS', 'OPENCV_FOR_THREADS_NUM'):
        base.setdefault(k, THREADS)
    return base


def decide(free, paused_for):
    """看門狗純判斷：回 'kill'｜'pause'｜'resume'｜'run'。paused_for＝已暫停秒數（None＝沒暫停）。"""
    if free is None:
        return 'run' if paused_for is None else 'pause'
    if free < KILL_FREE or (paused_for is not None and paused_for > PAUSE_MAX):
        return 'kill'
    if paused_for is None:
        return 'pause' if free < PAUSE_FREE else 'run'
    return 'resume' if free >= RESUME_FREE else 'pause'


def run(cmd, env=None, label='', log_dir=None, probe=free_pct):
    """以降載條件跑子程序。回傳 subprocess.CompletedProcess（stdout／stderr 為文字）。被砍丟 Shed。"""
    out_f, err_f = (tempfile.TemporaryFile('w+', encoding='utf-8', errors='replace') for _ in range(2))
    started = time.time()
    proc = machine.start_low(cmd, stdout=out_f, stderr=err_f, env=limited_env(env), text=True)
    peak, low, paused_at, pauses, killed, told = 0.0, 101, None, 0, None, False
    gone = machine.orphaned()
    try:
        while proc.poll() is None:
            try:                                                   # 做完就走，不等滿一輪（以前每一步至少白等 POLL 秒）
                proc.wait(timeout=POLL)
                break
            except subprocess.TimeoutExpired:
                pass
            if gone():                              # 叫我做的人（工作台）已經關了：不要留一個沒人要的出片在背景跑
                raise Shed(f'ERROR 降載：{label} 工作台已關閉，停止')
            free = probe()
            if free is not None:
                low = min(low, free)
            peak = max(peak, machine.group_mb(proc))
            act = decide(free, None if paused_at is None else time.time() - paused_at)
            if act == 'kill':
                killed = f'可用記憶體 {free}%' if free is not None and free < KILL_FREE else f'暫停超過 {PAUSE_MAX:.0f} 秒'
                machine.stop(proc, group=True)
                proc.wait()
                break
            if act == 'pause' and paused_at is None:
                if not machine.pause(proc):
                    if not told:
                        print(f'WARN 降載：{label} 可用記憶體只剩 {free}%，再低就會停止', flush=True)
                    told = True
                    continue
                paused_at, pauses = time.time(), pauses + 1
                print(f'WARN 降載：{label} 可用記憶體 {free}% < {PAUSE_FREE}%，整組暫停', flush=True)
            elif act == 'resume':
                machine.pause(proc, False)
                paused_at = None
                print(f'降載：{label} 可用記憶體回到 {free}%，繼續', flush=True)
    except BaseException:
        machine.stop(proc, group=True)
        raise
    out_f.seek(0)
    err_f.seek(0)
    done = subprocess.CompletedProcess(cmd, proc.returncode, out_f.read(), err_f.read())
    out_f.close()
    err_f.close()
    row = {'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'label': label, 'seconds': round(time.time() - started, 1), 'peak_rss_mb': round(peak, 1),
           'min_free_pct': None if low == 101 else low, 'pauses': pauses, 'rc': done.returncode, 'killed': killed, 'threads': THREADS}
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, '00_resource.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    if killed:
        raise Shed(f'ERROR 降載：{label} 已整組砍掉（{killed}），峰值 {peak:.0f} MB')
    return done


def main(argv):
    """包裝任意指令：python3 -I -B loadshed.py [--log-dir 夾] -- 指令…；先過開跑門檻，跑中看門狗。結束碼沿用子程序，被擋或被砍回 6。"""
    log_dir = None
    if argv[:1] == ['--log-dir']:
        log_dir, argv = argv[1], argv[2:]
    if argv[:1] != ['--'] or len(argv) < 2:
        print('用法：loadshed.py [--log-dir 夾] -- 指令…', flush=True)
        return 2
    cmd = argv[1:]
    for stream in (sys.stdout, sys.stderr):                        # Windows 預設不是 UTF-8：印中文會當掉，後面的重工作就沒人做
        stream.reconfigure(encoding='utf-8', errors='replace')
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(6))          # 工作台叫停：連同正在跑的整組一起收掉
    try:
        free, load = start_gate()
        print(f'降載門檻通過：可用記憶體 {free}%、負載 {load:.1f}；執行緒上限 {THREADS}', flush=True)
        done = run(cmd, label=os.path.basename(cmd[min(1, len(cmd) - 1)]), log_dir=log_dir)
    except Shed as e:
        print(str(e), flush=True)
        return 6
    print(done.stdout, end='', flush=True)
    if done.stderr:
        print(done.stderr, end='', flush=True)
    return done.returncode


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
