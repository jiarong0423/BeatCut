#!/usr/bin/env python3
"""跑全部測試：一組一個程序，同時跑幾組（照電腦核心數，最多 4），最後列出沒過的。
用法：python3 tools/run_tests.py [只跑名字裡有這個字的…]。全過結束碼 0。"""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[1] / 'app' / 'studio'
BIG = 6             # 一組超過這麼多項就拆開，才不會最後只剩一組在跑；慢的電腦也不會一組就超過上限
LIMIT = 600         # 一組最多跑幾秒（平常最久三分鐘）


def groups():
    sys.path.insert(0, str(STUDIO))
    os.chdir(STUDIO)
    found = {}

    def walk(suite):
        for test in suite:
            if isinstance(test, unittest.TestSuite):
                walk(test)
            else:
                found.setdefault('.'.join(test.id().split('.')[:-1]), []).append(test.id())
    walk(unittest.defaultTestLoader.discover('.'))
    out = []
    for name, tests in found.items():
        if name.startswith('unittest.loader'):
            raise SystemExit(f'ERROR 測試檔打不開：{tests}')
        size = BIG if len(tests) > BIG else len(tests)
        out += [tests[k:k + size] for k in range(0, len(tests), size)]
    return sorted(out, key=len, reverse=True)


def run(tests):
    """輸出寫到檔案再讀：卡住時也看得到卡在哪一項（孫程序握著管子的話，讀管子會一起卡住）。"""
    start, late = time.time(), False
    with tempfile.TemporaryFile() as out:
        one = subprocess.Popen([sys.executable, '-X', 'utf8', '-B', '-m', 'unittest', '-v', *tests], cwd=STUDIO, stdout=out, stderr=subprocess.STDOUT)
        try:
            code = one.wait(LIMIT)
        except subprocess.TimeoutExpired:
            late, code = True, 1
            if os.name == 'nt':
                subprocess.run(['taskkill', '/F', '/T', '/PID', str(one.pid)], capture_output=True)
            one.kill()
            one.wait()
        out.seek(0)
        said = out.read().decode('utf-8', 'replace') + (f'\n超過 {LIMIT // 60} 分鐘，停在上面最後一項' if late else '')
    print('過' if code == 0 else '沒過', f'{time.time() - start:.0f} 秒', tests[0], f'等 {len(tests)} 項', flush=True)
    return code, said


if __name__ == '__main__':
    picked = [g for g in ([t for t in g if not sys.argv[1:] or any(w in t for w in sys.argv[1:])] for g in groups()) if g]
    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        results = list(pool.map(run, picked))
    bad = [said for code, said in results if code]
    for said in bad:
        print('\n' + '=' * 70 + '\n' + said[-6000:])
    print(f'\n{sum(map(len, picked))} 項，{len(picked)} 組，{len(bad)} 組沒過')
    sys.exit(bool(bad) or not picked)
