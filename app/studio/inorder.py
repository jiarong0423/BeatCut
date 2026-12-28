"""幾格同時算、照順序交出來。畫面合成大多是「這一格算好就好、不看別格」，一次一格太慢。

jobs 逐一給：不是函式就直接是結果；是函式就交給別的執行緒算。先後順序不變，手上最多 hands + 1 格，記憶體不會隨片長增加。
要看前一格的事（追臉、跟著動作走的去背）留在產生 jobs 的那一邊做，那邊仍然一格接一格。
"""
import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor


def hands():
    """同時算幾格：約用掉一半的核心，留給編碼和其他程式。BEATCUT_HANDS 可以改，1＝一格一格來。"""
    return max(int(os.environ.get('BEATCUT_HANDS') or min((os.cpu_count() or 2) // 3, 3)), 1)


def run(jobs, count=None):
    count = count or hands()
    if count == 1:
        for job in jobs:
            yield job() if callable(job) else job
        return
    waiting = deque()
    take = lambda x: x.result() if hasattr(x, 'result') else x
    pool = ThreadPoolExecutor(count)
    try:
        for job in jobs:
            waiting.append(pool.submit(job) if callable(job) else job)
            if len(waiting) > count:
                yield take(waiting.popleft())
        while waiting:
            yield take(waiting.popleft())
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
