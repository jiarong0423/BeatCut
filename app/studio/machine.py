"""Mac、Linux、Windows 不一樣的地方全部放這裡：記憶體、負載、收掉整組程式、檔案被占用、中文路徑的模型。別的檔案不要自己分系統。"""
import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

WINDOWS = sys.platform == 'win32'
LONGEST = 30000                                                     # Windows 一行指令最多 32767 個字
NICE = '10'


# ---------- 記憶體與負載 ----------
def _windows_memory():
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [('size', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in (
            'total', 'free', 'total_page', 'free_page', 'total_virtual', 'free_virtual', 'free_extended')]
    now = Status()
    now.size = ctypes.sizeof(Status)
    return (now.free, now.total) if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(now)) else None


def memory():
    """（還能用, 全部）位元組；量不到回 None。"""
    try:
        if sys.platform == 'win32':
            return _windows_memory()
        if sys.platform.startswith('linux'):
            with open('/proc/meminfo', encoding='ascii') as handle:
                rows = {line.split(':')[0]: int(line.split()[1]) for line in handle if len(line.split()) > 1}
            return rows['MemAvailable'] * 1024, rows['MemTotal'] * 1024
        text = subprocess.run(['/usr/bin/memory_pressure'], capture_output=True, text=True, timeout=20).stdout
        share = re.findall(r'free percentage:\s*(\d+)%', text)
        total = os.sysconf('SC_PHYS_PAGES') * os.sysconf('SC_PAGE_SIZE')
        return (int(share[-1]) * total // 100, total) if share else None
    except (OSError, KeyError, ValueError, AttributeError, subprocess.SubprocessError) as error:
        print(f'WARN 量不到記憶體：{type(error).__name__}', file=sys.stderr)
        return None


def _windows_busy(span=0.3):
    """這段時間 CPU 忙的比例 × 核心數，和其他系統的一分鐘負載同一種意思。"""
    import ctypes

    def read():
        rows = [ctypes.c_ulonglong() for _ in range(3)]
        ctypes.windll.kernel32.GetSystemTimes(*(ctypes.byref(r) for r in rows))
        return [r.value for r in rows]                              # 閒置、核心（含閒置）、使用者
    a = read()
    time.sleep(span)
    idle, kernel, user = (y - x for x, y in zip(a, read()))
    return (1 - idle / max(kernel + user, 1)) * (os.cpu_count() or 1)


def load():
    return _windows_busy() if WINDOWS else os.getloadavg()[0]


def peak_mb():
    """這個程序用過最多多少記憶體（MB）；量不到回 0。"""
    if not WINDOWS:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (2 ** 20 if sys.platform == 'darwin' else 2 ** 10)      # Mac 給位元組，Linux 給 KB
    import ctypes

    class Counters(ctypes.Structure):
        _fields_ = [('size', ctypes.c_ulong), ('faults', ctypes.c_ulong)] + [(n, ctypes.c_size_t) for n in (
            'peak', 'now', 'peak_paged', 'paged', 'peak_nonpaged', 'nonpaged', 'pagefile', 'peak_pagefile')]
    now = Counters()
    now.size = ctypes.sizeof(Counters)
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    return now.peak / 2 ** 20 if kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(now), now.size) else 0.0


# ---------- 開程式、停程式 ----------
def start_low(command, **options):
    """用低優先權開一整組程式，之後可以整組暫停、整組收掉。"""
    if WINDOWS:
        return subprocess.Popen(command, creationflags=0x4000 | 0x200, **options)       # 低於標準的優先權、自己一組
    return subprocess.Popen([shutil.which('nice') or '/usr/bin/nice', '-n', NICE, *command], start_new_session=True, **options)


def stop(process, group=False):
    """請它停：Windows 不會連它叫出來的程式一起停，要整棵收。group＝start_low 開的那一組，直接收掉。"""
    if WINDOWS:
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)], capture_output=True, timeout=30)
    elif group:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    else:
        process.terminate()


def pause(process, on=True):
    """整組暫停／繼續；這個系統做不到就回 False。"""
    if WINDOWS:
        return False
    os.killpg(process.pid, signal.SIGSTOP if on else signal.SIGCONT)
    return True


def group_mb(process):
    """那一組現在用多少記憶體（MB）；量不到回 0。"""
    if WINDOWS:
        return 0.0
    try:
        out = subprocess.run(['ps', '-A', '-o', 'pgid=,rss='], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return 0.0
    return sum(int(rss) for group, rss in (line.split()[:2] for line in out.splitlines() if len(line.split()) >= 2) if group == str(process.pid)) / 1024


def orphaned():
    """回傳一個函式：叫我做事的程式關掉了沒有。"""
    parent = os.getppid()
    if not WINDOWS:
        return lambda: os.getppid() != parent
    import ctypes
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    handle = kernel.OpenProcess(0x100000, False, parent)            # 先握著，編號被別的程式拿去用也不會認錯
    return lambda: bool(handle) and kernel.WaitForSingleObject(handle, 0) == 0


# ---------- 指令與檔案 ----------
def concat_line(path):
    """ffmpeg 串接清單的一行；路徑裡有單引號也不會斷掉。"""
    return "file '" + (str(path).replace('\\', '/') if WINDOWS else str(path)).replace("'", "'\\''") + "'\n"


@contextlib.contextmanager
def fits(command, longest=None):
    """太長的 ffmpeg 濾鏡改放進檔案：Windows 一行指令裝不下幾百段的剪接。"""
    command, longest = [str(c) for c in command], longest or (LONGEST if WINDOWS else None)
    if longest is None or len(subprocess.list2cmdline(command)) < longest or '-filter_complex' not in command:
        yield command
        return
    at = command.index('-filter_complex')
    with tempfile.TemporaryDirectory(prefix='filter_') as folder:
        path = Path(folder) / 'filter.txt'
        path.write_text(command[at + 1], encoding='utf-8')
        yield [*command[:at], '-/filter_complex', str(path), *command[at + 2:]]


def reserved(name):
    """Windows 不准用的檔名（CON、NUL、COM1…）：所有系統都不用，專案才搬得過去。"""
    return bool(re.fullmatch(r'(?i)con|prn|aux|nul|(com|lpt)[1-9]', name))


def copy_or_link(source, target):
    """同一顆磁碟用硬連結（不佔空間），做不到就複製。"""
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def patient(act, tries=25, wait=0.2):
    """Windows：檔案還有人在讀（瀏覽器正在播預覽）就不能換掉，等它放手，最多約 5 秒。"""
    def again(*args, **kwargs):
        for left in range(tries, -1, -1):
            try:
                return act(*args, **kwargs)
            except PermissionError:
                if not left:
                    raise
                time.sleep(wait)
    again.patient = True
    return again


def settle():
    """每個程式一開始都會經過這裡（import 就做）。只有 Windows 要調。"""
    if not WINDOWS:
        return
    os.environ['PYTHONUTF8'] = '1'                                  # 叫出來的程式都用 UTF-8 說話
    for name in ('replace', 'unlink', 'remove'):
        if not hasattr(getattr(os, name), 'patient'):
            setattr(os, name, patient(getattr(os, name)))


def speak_utf8():
    """Windows 的 Python 預設用系統編碼，中文會亂碼：自己用 UTF-8 重開一次。放在程式入口。"""
    if WINDOWS and not sys.flags.utf8_mode:
        sys.exit(subprocess.call([sys.executable, '-X', 'utf8', '-B', *sys.argv]))


def films():
    """影片放哪裡：BEATCUT_HOME；沒設就放系統的影片資料夾。"""
    return Path(os.environ.get('BEATCUT_HOME') or ('~/Movies/BeatCut' if sys.platform == 'darwin' else '~/Videos/BeatCut')).expanduser()


# ---------- 模型與圖：OpenCV 在 Windows 打不開中文路徑，先自己讀進來 ----------
def _bytes(path):
    import numpy as np
    return np.fromfile(str(path), np.uint8)


def net(path):
    import cv2
    return cv2.dnn.readNetFromONNX(_bytes(path))


def face_finder(path, size, score):
    import cv2
    import numpy as np
    return cv2.FaceDetectorYN.create('onnx', _bytes(path), np.empty(0, np.uint8), size, score)


def picture(path):
    """讀圖（保留透明）；讀不到回 None。"""
    import cv2
    data = _bytes(path) if os.path.isfile(path) else ()
    return cv2.imdecode(data, cv2.IMREAD_UNCHANGED) if len(data) else None


settle()
