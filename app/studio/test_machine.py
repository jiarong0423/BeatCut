"""各種電腦：Windows 沒有的東西先拿掉，看程式還會不會動。這是替身，不能代替真的 Windows（那個在 GitHub 上跑）。"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import machine

HERE = Path(__file__).resolve().parent
PRETEND = r"""
import asyncio, concurrent.futures.process, ctypes, http.server, logging, multiprocessing, os, shutil, signal, subprocess, sys, tempfile, time, types, wave
import ssl; ssl.enum_certificates = lambda store: []
import cv2, numpy, PIL.Image, PIL.ImageFont, fontTools.ttLib                     # 別人的套件照真的系統載入
sys.path.insert(0, sys.argv[1])
killed = []
class Kernel:
    t = 0
    def GlobalMemoryStatusEx(self, at): at._obj.free, at._obj.total = 6 * 2 ** 30, 16 * 2 ** 30; return 1
    def GetSystemTimes(self, idle, kernel, user):
        self.t += 1; idle._obj.value, kernel._obj.value, user._obj.value = 50 * self.t, 80 * self.t, 20 * self.t; return 1
    def __getattr__(self, name):
        class Call:
            def __call__(self, *a): return 0
        call = Call(); setattr(self, name, call); return call
ctypes.windll = types.SimpleNamespace(kernel32=Kernel())
Real = subprocess.Popen
class Popen(Real):
    def __init__(self, command, creationflags=0, **k): super().__init__(command, **k)
subprocess.Popen = Popen
real_run = subprocess.run
def run(command, *a, **k):
    if command[0] == 'taskkill': killed.append(command[-1]); os.kill(int(command[-1]), 9); return None
    return real_run(command, *a, **k)
subprocess.run = run
for name in ('getloadavg', 'killpg', 'nice', 'sysconf', 'getuid', 'fork', 'setsid', 'getpgid'): delattr(os, name) if hasattr(os, name) else None
del signal.SIGSTOP, signal.SIGCONT, signal.SIGKILL
sys.modules['resource'] = sys.modules['fcntl'] = sys.modules['pwd'] = None
shutil.which = lambda name, *a, **k: next((os.path.join(p, name) for p in os.environ['PATH'].split(':') if os.path.isfile(os.path.join(p, name))), None)
sys.platform = 'win32'
"""


def pretend(code):
    with tempfile.TemporaryDirectory() as home:
        done = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', PRETEND + code, str(HERE)], capture_output=True, text=True, timeout=120,
                              env={**os.environ, 'BEATCUT_HOME': home, 'BEATCUT_POLL': '0.2'})
    return done.stdout + done.stderr[-1500:]


@unittest.skipIf(machine.WINDOWS, '真的 Windows 不用替身')
class PretendWindows(unittest.TestCase):
    def test_every_program_opens_without_mac_or_linux_calls(self):
        out = pretend("import machine, checkup, core, server, segments, reframe, captions, live, mcp_server, balance, teardown, placeholder, autoplace, talk\n"
                      "sys.path.insert(0, str(core.COVER.parent)); import cover_gate\n"
                      "print('OPEN', machine.WINDOWS, os.environ['PYTHONUTF8'], hasattr(os.replace, 'patient'), checkup.free_gb(), round(machine.load() / os.cpu_count(), 2), machine.peak_mb())")
        self.assertIn('OPEN True 1 True 6.44', out)
        self.assertIn(' 0.5 0', out)

    def test_heavy_work_runs_and_is_stopped_with_its_children(self):
        out = pretend("import machine, captions\n"
                      "shed = captions.sibling(captions.HERE.parent / 'pipeline', 'loadshed')\n"
                      "print('GATE', shed.start_gate(load=1)[0])\n"
                      "print('RUN', shed.run([sys.executable, '-c', 'print(5)']).stdout.strip())\n"
                      "low = iter([50, 20, 20, 10, 10, 10])\n"
                      "try: shed.run([sys.executable, '-c', 'import time; time.sleep(30)'], label='x', probe=lambda: next(low))\n"
                      "except shed.Shed as e: print('SHED', len(killed), e)")
        self.assertIn('GATE 38', out)
        self.assertIn('RUN 5', out)
        self.assertIn('再低就會停止', out)
        self.assertRegex(out, 'SHED 1 .*10%')


class Machine(unittest.TestCase):
    def test_a_file_someone_is_playing_is_replaced_once_they_let_go(self):
        tries = []

        def busy(a, b):
            tries.append(a)
            if len(tries) < 3:
                raise PermissionError
            return 'done'
        self.assertEqual(machine.patient(busy, wait=0)(1, 2), 'done')
        with self.assertRaises(PermissionError):
            machine.patient(mock.Mock(side_effect=PermissionError), tries=2, wait=0)()

    @unittest.skipUnless(shutil.which('ffmpeg'), '沒有 ffmpeg')
    def test_a_very_long_filter_goes_through_a_file(self):
        version = re.search(r'version n?(\d+)', subprocess.run(['ffmpeg', '-version'], capture_output=True, text=True).stdout)
        if version and int(version[1]) < 7:
            self.skipTest('這個寫法要 ffmpeg 7 以上；只有 Windows 會用到，安裝檔附的是 8')
        chain = ','.join(['volume=1'] * 400)
        command = ['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'anullsrc=d=0.1', '-filter_complex', f'[0:a]{chain}[a]', '-map', '[a]', '-f', 'null', '-']
        with machine.fits(command, 2000) as short:
            self.assertLess(len(' '.join(short)), 500)
            subprocess.run(short, check=True, timeout=30)
        with machine.fits(command) as same:
            self.assertEqual(same == command, not machine.WINDOWS or len(subprocess.list2cmdline(command)) < machine.LONGEST)

    def test_a_quote_in_the_folder_name_does_not_break_joining(self):
        self.assertEqual(machine.concat_line("/a/O'Neil/1.mp4"), "file '/a/O'\\''Neil/1.mp4'\n")

    def test_names_windows_forbids_are_refused_everywhere(self):
        self.assertTrue(all(machine.reserved(n) for n in ('CON', 'nul', 'Com1')))
        self.assertFalse(any(machine.reserved(n) for n in ('COM', 'console', '我的影片')))

    def test_models_and_pictures_open_from_a_chinese_folder(self):
        import cv2
        import numpy as np
        with tempfile.TemporaryDirectory() as box:
            folder = Path(box) / '我的 影片'
            folder.mkdir()
            for model in (HERE.parent / 'models').glob('*.onnx'):
                shutil.copy(model, folder)
            machine.face_finder(folder / 'face_detection_yunet_2023mar.onnx', (64, 64), 0.8)
            machine.net(folder / 'human_segmentation_pphumanseg_2023mar.onnx')
            (folder / '圖.png').write_bytes(cv2.imencode('.png', np.zeros((4, 6, 4), np.uint8))[1].tobytes())
            self.assertEqual(machine.picture(folder / '圖.png').shape, (4, 6, 4))
            self.assertIsNone(machine.picture(folder / '沒有.png'))

    def test_only_this_file_knows_about_systems(self):
        """分系統的寫法只能在 machine.py；不然改一處漏一處。"""
        bad = re.compile(r"os\.(getloadavg|killpg|getppid|sysconf|link|nice)\b|import (resource|fcntl|pwd)\b|signal\.SIG(STOP|CONT|KILL)|/usr/bin/(?!env)|"
                         r"cv2\.imread\(|readNet\(|FaceDetectorYN\.create")
        for folder in ('studio', 'pipeline', 'cover', 'core'):
            for path in (HERE.parent / folder).glob('*.py'):
                if path.name != 'machine.py' and not path.name.startswith('test_'):
                    found = bad.search(path.read_text(encoding='utf-8'))
                    self.assertIsNone(found, f'{path.name}: {found and found[0]}')

    def test_memory_and_load_are_measured_here(self):
        free, total = machine.memory()
        self.assertTrue(0 < free <= total)
        self.assertGreaterEqual(machine.load(), 0)
        self.assertGreater(machine.peak_mb(), 1)

    def test_stopping_takes_the_whole_group(self):
        code = "import subprocess, sys, time; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); print(p.pid, flush=True); time.sleep(60)"
        process = machine.start_low([sys.executable, '-c', code], stdout=subprocess.PIPE, text=True)
        child = int(process.stdout.readline())
        machine.stop(process, group=True)
        process.wait(timeout=10)
        process.stdout.close()
        if not machine.WINDOWS:
            for _ in range(50):
                try:
                    os.kill(child, 0)
                except ProcessLookupError:
                    return
                time.sleep(0.1)
            self.fail('底下叫出來的程式還在跑')


if __name__ == '__main__':
    unittest.main()
