"""點兩下安裝：用假的下載檔走一遍，不連網、不碰這台電腦的 Python。"""
import hashlib
import os
import re
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

HOME = Path(__file__).resolve().parents[2]
UV = """#!/bin/bash
echo "uv $*" >> "$FAKE_LOG"
if [ "$1" = run ]; then
    while [ "${1##*/}" != install.py ]; do shift; done
    exec "$FAKE_PYTHON" -B "$@"
fi
if [ "$1" = venv ]; then
    for last; do :; done
    mkdir -p "$last/bin"
    printf '#!/bin/bash\\necho "python $*" >> "$FAKE_LOG"\\n' > "$last/bin/python"
    chmod +x "$last/bin/python"
fi
"""


KEY = f"{'mac' if sys.platform == 'darwin' else 'linux'}-{'arm64' if platform.machine() in ('arm64', 'aarch64') else 'x86_64'}"


@unittest.skipUnless(os.name == 'posix' and shutil.which('curl') and (HOME / 'tools/setup.sh').is_file(), '這份程式沒有附安裝檔')
class Setup(unittest.TestCase):
    def setUp(self):
        self.box = tempfile.TemporaryDirectory()
        self.root = Path(self.box.name) / '我的 工作台'                      # 有中文也有空格
        (self.root / 'tools').mkdir(parents=True)
        for name in ('start.command', 'start.sh', 'requirements.lock', 'tools/setup.sh', 'tools/install.py', 'tools/first_time.txt'):
            shutil.copy(HOME / name, self.root / name)
        away = Path(self.box.name) / 'net'
        (away / 'uv-x').mkdir(parents=True)
        (away / 'uv-x/uv').write_text(UV)
        (away / 'uv-x/uv').chmod(0o755)
        with tarfile.open(away / 'uv.tar.gz', 'w:gz') as tar:
            tar.add(away / 'uv-x', 'uv-x')
        with zipfile.ZipFile(away / 'ffmpeg.zip', 'w') as z:
            for tool in ('ffmpeg', 'ffprobe'):
                z.writestr(f'mac/{tool}', '#!/bin/bash\nexit 0\n')
        self.net, self.log = away, Path(self.box.name) / 'log'
        self.log.write_text('')
        self.write_list()

    def tearDown(self):
        self.box.cleanup()

    def write_list(self, wrong=()):
        rows = []
        for name, file in (('uv', 'uv.tar.gz'), ('ffmpeg', 'ffmpeg.zip')):
            path = self.net / file
            rows.append(f"{name} {KEY} 1 {'0' * 64 if name in wrong else hashlib.sha256(path.read_bytes()).hexdigest()} {path.as_uri()}\n")
        (self.root / 'tools/runtime.txt').write_text(''.join(rows))

    def start(self, answer):
        env = {**os.environ, 'BEATCUT_RUNTIME': str(self.root / '.runtime'), 'BEATCUT_RUNTIME_LIST': str(self.root / 'tools/runtime.txt'), 'BEATCUT_NO_OPEN': '1', 'FAKE_LOG': str(self.log), 'FAKE_PYTHON': sys.executable}
        for name in ('BEATCUT_PYTHON', 'BEATCUT_YES', 'BEATCUT_PORT'):
            env.pop(name, None)
        return subprocess.run(['bash', str(self.root / 'start.sh')], input=answer, text=True, capture_output=True, env=env, timeout=60)

    def test_saying_no_downloads_nothing(self):
        got = self.start('n\n\n')
        self.assertIn('沒有下載任何東西', got.stdout)
        self.assertFalse((self.root / '.runtime').exists())
        self.assertEqual(self.log.read_text(), '')

    def test_first_time_installs_and_the_second_time_just_opens(self):
        got = self.start('\n')
        self.assertIn('裝好了', got.stdout, got.stderr)
        log = self.log.read_text()
        self.assertIn('--managed-python', log)
        self.assertIn('--require-hashes', log)                      # 套件也要對雜湊
        self.assertIn('python -B app/studio/server.py --port 8765', log)
        self.log.write_text('')
        again = self.start('')
        self.assertNotIn('要下載嗎', again.stdout)
        self.assertNotIn('uv ', self.log.read_text())
        self.assertIn('server.py', self.log.read_text())
        (self.root / 'requirements.lock').write_text('numpy==9\n')     # 換了新版的工作台：要重新裝
        self.assertIn('要下載嗎', self.start('n\n\n').stdout)

    def test_a_swapped_download_is_not_used(self):
        self.write_list(wrong=('ffmpeg',))
        got = self.start('\n\n')
        self.assertIn('和預期的不一樣', got.stdout)
        self.assertFalse((self.root / '.runtime/bin/ffmpeg').exists())
        self.assertFalse((self.root / '.runtime/ready').exists())
        self.assertNotIn('server.py', self.log.read_text())
        self.write_list()                                           # 網路好了再點一次：接著裝完
        self.assertIn('裝好了', self.start('\n').stdout)

    def test_a_swapped_installer_is_not_used(self):
        self.write_list(wrong=('uv',))
        self.assertIn('uv 的內容和預期的不一樣', self.start('\n\n').stdout)
        self.assertFalse((self.root / '.runtime/bin/uv').exists())

    def test_captions_can_be_added_later(self):
        self.start('\n')
        self.log.write_text('')
        env = {**os.environ, 'BEATCUT_RUNTIME': str(self.root / '.runtime'), 'FAKE_LOG': str(self.log), 'FAKE_PYTHON': sys.executable, 'BEATCUT_YES': '1'}
        done = subprocess.run(['bash', str(self.root / 'tools/setup.sh'), 'captions'], text=True, capture_output=True, env=env, timeout=60)
        self.assertIn('就能自動上字幕', done.stdout, done.stderr)
        self.assertIn('requirements-captions.lock', self.log.read_text())
        self.assertIn('download_model', self.log.read_text())


@unittest.skipUnless(shutil.which('curl') and (HOME / 'tools/install.py').is_file(), '這份程式沒有附安裝檔')
class Dropped(unittest.TestCase):
    """下載斷在一半：接著下載，最後內容一定要對。"""
    BODY = bytes(range(256)) * 4000

    def get(self, cuts, resume=True, body=None):
        import http.server
        import importlib.util
        import threading
        body, asked, left = body or self.BODY, [], [cuts]

        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                start = int((self.headers.get('Range') or 'bytes=0-')[6:].split('-')[0]) if resume else 0
                asked.append(start)
                rest = body[start:]
                self.send_response(206 if start else 200)
                if start:
                    self.send_header('Content-Range', f'bytes {start}-{len(body) - 1}/{len(body)}')
                self.send_header('Content-Length', str(len(rest)))
                self.end_headers()
                if left[0]:
                    left[0] -= 1
                    rest = rest[:len(rest) // 2]
                self.wfile.write(rest)

            def log_message(self, *a):
                pass
        spec = importlib.util.spec_from_file_location('install_under_test', HOME / 'tools/install.py')
        install = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(install)
        with http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site) as site, tempfile.TemporaryDirectory() as box:
            threading.Thread(target=site.serve_forever, daemon=True).start()
            part = Path(box) / 'x.part'
            try:
                good = install.download(f'http://127.0.0.1:{site.server_port}/x', part, hashlib.sha256(self.BODY).hexdigest(), rest=0)
                return good, asked, part.read_bytes()
            except install.Stop as stop:
                return str(stop), asked, b''
            finally:
                site.shutdown()

    def test_it_continues_where_it_stopped(self):
        good, asked, got = self.get(2)
        self.assertTrue(good is True and got == self.BODY)
        self.assertEqual(len(asked), 3)
        self.assertTrue(0 == asked[0] < asked[1] < asked[2])

    def test_a_site_that_cannot_continue_starts_over(self):
        good, _, got = self.get(1, resume=False)
        self.assertTrue(good is True and got == self.BODY)

    def test_wrong_content_is_refused_and_a_dead_line_stops(self):
        self.assertIs(self.get(0, body=b'x' * 5000)[0], False)
        self.assertIn('下載失敗', self.get(99)[0])


class Pinned(unittest.TestCase):
    def test_every_download_is_pinned(self):
        seen = {}
        for line in (HOME / 'tools/runtime.txt').read_text(encoding='utf-8').splitlines()[1:]:
            name, chip, size, want, url = line.split()
            seen.setdefault(chip, set()).add(name)
            if name == 'python':
                continue
            self.assertRegex(want, '^[0-9a-f]{64}$', name)
            self.assertTrue(url.startswith('https://') and int(size) > 0, name)
        lock = (HOME / 'requirements.lock').read_text(encoding='utf-8')
        self.assertEqual(lock.count('=='), 4)
        self.assertGreaterEqual(lock.count('--hash=sha256:'), 8)
        extra = (HOME / 'requirements-captions.lock').read_text(encoding='utf-8')
        for row in ('faster-whisper==1.2.1 ', "onnxruntime==1.23.2 ; sys_platform == 'darwin' "):       # 新版 onnxruntime 沒有 Intel Mac 用的
            self.assertIn('\n' + row, extra)
        for block in extra.split('\n', 1)[1].strip().replace('\n    ', ' ').splitlines():
            self.assertIn('--hash=sha256:', block)
        self.assertEqual(re.search(r'^numpy==\S+', extra, re.M)[0], re.search(r'^numpy==\S+', lock, re.M)[0])
        self.assertEqual(seen, {k: {'uv', 'ffmpeg', 'python'} for k in ('mac-arm64', 'mac-x86_64', 'linux-x86_64', 'linux-arm64', 'windows-x86_64')})

    def test_the_windows_files_can_be_read_by_windows(self):
        """start.bat 只能有英文、每行 CRLF；windows.ps1 要有 BOM，不然內建的 PowerShell 會把中文讀成亂碼。"""
        bat, ps = (HOME / 'start.bat').read_bytes(), (HOME / 'tools/windows.ps1').read_bytes()
        bat.decode('ascii')
        self.assertTrue(ps.startswith(b'\xef\xbb\xbf'))
        for text in (bat, ps):
            self.assertEqual(text.count(b'\n'), text.count(b'\r\n'))
        words = ps.decode('utf-8-sig')
        for a, b in ('{}', '()'):
            self.assertEqual(words.count(a), words.count(b), a)
        for path in ('tools\\install.py', 'tools\\first_time.txt', 'tools\\runtime.txt', 'app\\studio\\server.py', 'app\\studio\\checkup.py'):
            self.assertIn(path, words)
            self.assertTrue((HOME / path.replace('\\', '/')).is_file(), path)


if __name__ == '__main__':
    unittest.main()
