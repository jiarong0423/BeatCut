#!/usr/bin/env python3
"""剪輯台伺服器（只聽本機 127.0.0.1）。用法（repo 根目錄，一般終端機）：
  server.py [--work <專案資料夾；省略＝影片資料夾的 BeatCut 底下最近改過的專案，沒有就開新的>] [--port 8765]
瀏覽器開 http://127.0.0.1:8765 。Ctrl-C 結束。
寫入只限 <工作夾>/studio/；POST 要帶 X-Studio 標頭且 Host 是本機，擋掉別的網頁偷送請求。
"""
import argparse
import base64
import filecmp
import json
import logging
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import adjust  # noqa: E402
import blank  # noqa: E402
import board  # noqa: E402
import checkup  # noqa: E402
import clipfx  # noqa: E402
import core
import dub  # noqa: E402
import fx  # noqa: E402
import i18n  # noqa: E402
import routing  # noqa: E402
import segments  # noqa: E402
import teardown  # noqa: E402
import library  # noqa: E402
import machine  # noqa: E402
import sound  # noqa: E402
import objects  # noqa: E402
import live  # noqa: E402

LOADSHED = HERE.parent / 'pipeline' / 'loadshed.py'
log = logging.getLogger('studio')
loadshed = core.captions.sibling(LOADSHED.parent, 'loadshed')


def adjusted_jpeg(data, values):
    import cv2
    import numpy as np
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError('抓不到這一格')
    ok, out = cv2.imencode('.jpg', adjust.apply(image[..., ::-1], values)[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 92])
    if not ok:
        raise ValueError('這一格編碼失敗')
    return out.tobytes()


def plain_failure(error):
    """出片、聽寫、配音沒成功時給人看的那一句：被降載擋下的講白話（原句是給終端機看的），其餘照舊帶錯誤種類。"""
    text = str(error)
    busy = re.search(r'一分鐘負載 ([\d.]+) > ([\d.]+)', text)
    if busy:
        return f'電腦現在太忙（負載 {busy[1]}，要降到 {busy[2]} 以下才開工），等一下再按一次'
    low = re.search(r'可用記憶體 (\d+)% < (\d+)%', text)
    if low:
        return f'記憶體不夠（可用 {low[1]}%，要 {low[2]}% 以上），先關掉一些程式再試'
    if text.startswith('記憶體不夠'):
        return text
    return f'{type(error).__name__}: {text}'


def clock(seconds):
    return f'{int(seconds // 60)}:{int(seconds % 60):02d}'


def short_reason(message):
    """只有「記憶體不夠」「電腦太忙」這兩種等一下就會好的才回原因，其他失敗回空字串。"""
    return re.split('，(?:先關|等一下)', message)[0] if message.startswith(('記憶體不夠', '電腦現在太忙')) else ''


class Render:
    """一次只跑一個工作；忙的時候要出片就排隊，要更新預覽就做完再補一次。"""
    def __init__(self, project):
        self.project, self.lock = project, threading.Lock()
        self.live = live.Live(project, lambda: self.status['running'] and not self.preview_only, checkup.free_gb)
        self.status = {'running': False, 'stage': '', 'message': '', 'ok': None}
        self.preview_only, self.again, self.queued = False, False, False
        self.pending = None                    # 排在後面的聽寫（影片名）
        self.added = False                     # 這次的字幕是接在後面，還是整份換掉
        self.heard = {}                        # {影片名: {'n': 第幾次, 'ok', 'message'}}，頁面靠 n 知道有新結果
        self.roles = {}                        # {影片名: 選的辨識模型}
        self.timer = None
        self.retry, self.tries, self.closed = None, 0, False       # 預覽片被記憶體擋下：等空出來自己補做
        self.process, self.halt = None, ''     # 正在跑的工作；halt＝叫它停的原因（listen：先讓聽寫做，stop：使用者按停）
        self.files = threading.Lock()          # 出片和特效預覽不能同時寫分段快取

    def refresh(self):
        """編輯改到畫面就在背景更新預覽片。"""
        with self.lock:
            if self.status['running']:
                self.again = True
                return
        if self.timer:
            self.timer.cancel()
        if self.live.watching():                       # 即時預覽已經看得到了：手停下來再重做預覽片，不跟它搶電腦
            self.timer = threading.Timer(self.PAUSE, self.catch_up)
            self.timer.daemon = True
            self.timer.start()
        elif self.project.stale():
            self.start(True)

    PAUSE = 2.5                                        # 最後一次編輯之後幾秒才重做預覽片

    def catch_up(self):
        with self.lock:
            if self.status['running']:
                self.again = True
                return
        try:
            if self.project.stale():
                self.start(True)
        except ValueError as error:                    # 剛好開始出片了
            log.info('預覽片晚點再做：%s', error)

    RETRY, MOST = 15, 3                                # 幾秒看一次記憶體；真的開工又失敗幾次就不再自己試

    def wait_room(self):
        self.retry = threading.Timer(self.RETRY, self.try_again)
        self.retry.daemon = True
        self.retry.start()

    def try_again(self):
        """預覽片因為記憶體不夠（或電腦太忙）沒做成：空出來就自己補做，不用人回來再按。"""
        if self.closed or self.status['running'] or not self.status.get('waiting'):
            return
        try:
            if not self.wants():                       # 這段時間已經不需要了
                self.status.update(waiting='')
                return
            loadshed.start_gate()
            self.check_memory()
            self.start(True, again=True)
        except (loadshed.Shed, RuntimeError) as error:
            with self.lock:
                if not self.status['running']:
                    self.status.update(waiting=short_reason(plain_failure(error)))
            self.wait_room()
        except ValueError as error:                    # 剛好開始出片了
            log.info('預覽片晚點再做：%s', error)

    def wants(self):
        return not self.project.built()['clean'] or self.project.stale()

    def close(self):
        self.closed = True
        if self.retry:
            self.retry.cancel()
        self.live.close()

    def start(self, prepare=False, again=False):
        with self.lock:
            if self.status['running']:
                if not prepare and self.preview_only:        # 預覽更新中按出片：排在後面
                    self.queued = True
                    return
                raise ValueError('已經在出片了')
            self.status = {'running': True, 'stage': '準備', 'message': '', 'ok': None}
            self.preview_only = prepare
            self.tries = self.tries + 1 if again else 0
        if not prepare:
            self.live.hold(True)                       # 出片時即時預覽先停手
        threading.Thread(target=self.run, args=(prepare,), daemon=True).start()

    def listen(self, name, role='source'):
        """自動字幕：和出片同一個佇列。預覽片更新中就排在後面；出片或別支聽寫中就拒絕。"""
        self.project.plan_captions(sys.executable, name, role)
        self.roles[name] = role
        with self.lock:
            if self.status['running']:
                if self.pending or not self.preview_only or self.status.get('listening'):
                    raise ValueError('出片或聽寫中，做完再按')
                self.pending = name
                if self.process:                       # 預覽片可以晚點再做，人在等的是字幕：先讓出來，聽完自動補做
                    self.again = True
                    self.stop('listen')
                return
            self.status = {'running': True, 'stage': '準備', 'message': '', 'ok': None, 'listening': name}
            self.preview_only = True                       # 聽寫中按出片：排在後面
        threading.Thread(target=self.run, args=(False, name), daemon=True).start()

    def stop(self, why):
        self.halt = why
        if self.process:
            machine.stop(self.process)

    def stop_listening(self):
        """聽寫先停：已經聽好的留著，再按一次從那裡接著聽。"""
        with self.lock:
            if self.pending:
                self.pending = None
            elif self.status.get('listening'):
                self.stop('stop')
            else:
                raise ValueError('現在沒有在聽寫')

    def dub(self, voice):
        """照字幕配音（本機 Kokoro）。配好放進素材、換掉上一次的配音軌。"""
        job = dub.plan(self.project, voice)            # 先檢查：聲音、字幕、只收英文
        with self.lock:
            if self.status['running']:
                raise ValueError('出片或聽寫中，做完再按')
            self.status = {'running': True, 'stage': '配音中', 'message': '', 'ok': None, 'listening': None}
            self.preview_only = False
        threading.Thread(target=self.run_dub, args=(job,), daemon=True).start()

    def run_dub(self, job):
        self.halt = ''
        try:
            self.check_memory(1500)
            self.shed(job['command'], self.project.studio / 'dub.log', job['env'])
            with self.project.lock:
                state = self.project.state()
                first = not any(core.sound_kind(self.project, a) == 'voice' for a in state['audio'])
                songs = [a for a in state['audio'] if first and core.sound_kind(self.project, a) == 'music']
                for a in songs:                                        # 第一次配音：配樂在配音時自動變小（之後自己關掉的不再打開）
                    a['duck'] = True
                state['audio'] = [a for a in state['audio'] if not str(a['asset']).startswith('dub_')]
                state['audio'].append({'asset': job['asset'], 'at': 0, 'volume': 0})
                self.project.save(state)
                for old in self.project.assets.glob('dub_*.wav'):      # 前幾次配的收起來，清單只留現在這條
                    if old.name != job['asset']:
                        self.project.hide_asset(old.name)
            message, ok = f"配音好了：{job['lines']} 句（{job['voice']}），放在音訊軌{'，配樂在配音時會自動變小' if songs else ''}", True
        except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
            log.exception('配音失敗')
            message, ok = plain_failure(error), False
        with self.lock:
            self.status.update(running=False, ok=ok, stage='完成' if ok else '失敗', message=message)

    def run(self, prepare, name=None):
        blocked = None                             # 聽寫失敗而取消出片的原因
        while True:
            self.preview_only = prepare or name is not None
            self.status['listening'], self.halt = name, ''
            try:
                if name:
                    message, ok = self.once_captions(name), True
                else:
                    with self.files:
                        message, ok = str(self.once(prepare)), True
            except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
                log.exception('聽寫失敗' if name else '出片失敗')
                message, ok = plain_failure(error), False
            with self.lock:
                if name:
                    self.heard[name] = {'n': time.time_ns() // 1_000_000, 'ok': ok, 'message': message, 'append': ok and self.added}
                    if not ok and self.queued:     # 不要默默出一支沒字幕的片
                        self.queued, blocked = False, f'聽寫失敗，沒有出片：{message}'
                if self.pending:
                    name, self.pending = self.pending, None
                    continue
                heard, name = name, None
                if self.queued:
                    self.queued, prepare = False, False
                    continue
                again, self.again = self.again, False
                if again and (ok and self.project.stale() or heard and self.wants()):      # 為了先聽寫而停掉的預覽片：聽完補做
                    prepare = True
                    continue
                if blocked:
                    message, ok = blocked, False
                waiting = '' if ok or self.closed or self.tries >= self.MOST else short_reason(message)
                if waiting and self.wants():
                    self.wait_room()
                else:
                    waiting = ''
                self.status.update(running=False, ok=ok, stage='完成' if ok else '失敗', message=message, listening=None, waiting=waiting)
                return

    def once_captions(self, name):
        self.check_memory(4100)
        command = self.project.plan_captions(sys.executable, name, self.roles.get(name, 'source'))
        self.status.update(stage=f'聽寫字幕 {name}')
        self.added = False
        self.project.ready_to_hear(name, self.roles.get(name, 'source'))
        done = threading.Event()
        eye = threading.Thread(target=self.follow, args=(name, done), daemon=True)
        eye.start()
        try:
            self.shed(command, self.project.studio / 'captions.log', {'BEATCUT_KILL_FREE': '20'})
        except RuntimeError:
            if self.halt != 'stop':
                raise
        finally:
            done.set()
            eye.join()
            (self.project.studio / 'captions' / 'hearing.wav').unlink(missing_ok=True)       # 叫停時它來不及自己收
        far = self.project.hearing(name)
        if far and far['again']:                       # 重聽到一半叫停：原本的字幕不動
            return f'{name} 先不重聽了，原本的字幕沒動'
        if self.halt == 'stop' and not far:
            return f'{name} 還沒聽到東西就停了'
        count, self.added = self.project.set_captions(name)
        if far:
            return f"{name} 聽到 {clock(far['upto'])} 先停，已經有 {count} 句；再按一次從那裡接著聽"
        return f'{name} 字幕 {count} 句' if count else f'{name} 沒聽到講話'

    BATCH = 40                                         # 長片聽寫時，幾秒把聽好的放上去一次

    def follow(self, name, done):
        """聽寫時看它聽到哪：報進度和還要多久，聽好的先放上去，不用等整支聽完。"""
        began = first = None
        put, shown = time.time(), 0.0
        while not done.wait(1.5):
            try:
                far = self.project.hearing(name)
                if not far:
                    continue
                if began is None:
                    began, first, shown = time.time(), far['upto'], far['upto']
                    left = ''
                elif far['upto'] - first >= 45:          # 聽得夠多才估，剛開始估的會差很遠
                    rest = (far['total'] - far['upto']) * (time.time() - began) / (far['upto'] - first)
                    left = f'，大約還要 {max(round(rest / 60), 1)} 分鐘'
                self.status['stage'] = f"聽寫字幕 {name}（{far['upto'] / far['total'] * 100:.0f}%{left}）"
                if not far['again'] and far['upto'] > shown and time.time() - put > self.BATCH:
                    count, added = self.project.set_captions(name)
                    put, shown = time.time(), far['upto']
                    self.heard[name] = {'n': time.time_ns() // 1_000_000, 'ok': True, 'append': added, 'more': True, 'message': f"先聽好 {clock(far['upto'])}，{count} 句"}
            except (OSError, ValueError, KeyError):    # 剛好在換檔：下一輪再看
                log.info('聽寫進度晚點再看', exc_info=True)

    def shed(self, command, logs, env=None):
        """重工作一律走降載包裝（開跑門檻＋跑中看門狗）。"""
        self.wait_quiet()
        wrapped = [sys.executable, '-I', '-X', 'utf8', '-B', str(LOADSHED), '--log-dir', str(self.project.studio / 'shed'), '--']
        self.stream(wrapped + command, logs, env)

    PATIENT = 300                                      # 電腦正忙時最多等幾秒

    def wait_quiet(self):
        """剛做完別的重工作，負載會高一陣子：自己等它降下來，不要叫人再按一次。記憶體不夠不等，照原本的門檻擋。"""
        stage, until = self.status.get('stage', ''), time.time() + self.PATIENT
        while not self.halt and time.time() < until:
            try:
                loadshed.start_gate()
                break
            except loadshed.Shed as busy:
                if '一分鐘負載' not in str(busy):
                    break
                self.status['stage'] = f'{stage}（電腦正忙，等它空下來就開始）'
                time.sleep(3)
        self.status['stage'] = stage

    def once(self, prepare):
        self.check_memory()
        steps, state = self.project.plan_render(sys.executable, prepare)
        if self.project.plans.get('peak'):
            self.check_memory(self.project.plans['peak'])
        logs = self.project.studio / 'render.log'
        for stage, command, before in steps:
            self.status.update(stage=stage)
            if before:
                before()
            self.shed(command, logs)
        out = self.project.finish_render(state, prepare)
        kept = self.project.plans.get('kept')
        return f'{out}（{kept} 段圖卡上有你加的特效或調色，保留原畫面）' if kept else out

    def check_memory(self, peak_mb=2500):
        need, free = peak_mb / 1024, checkup.free_gb()
        if free is not None and free < need:
            raise RuntimeError(f'記憶體不夠（要 {need:.1f} GB，現在剩 {free:.1f} GB），先關掉一些程式再試')

    def stream(self, command, logs, env=None):
        tail = []
        with logs.open('a', encoding='utf-8') as sink, machine.fits(command) as command:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace',
                                       cwd=str(HERE.parents[1]), env={**os.environ, **env} if env else None)
            self.process = process
            if self.halt:                              # 剛要開跑就被叫停
                machine.stop(process)
            for line in process.stdout:
                sink.write(line)
                tail = (tail + [line.strip()])[-4:]
            code, self.process = process.wait(timeout=3600), None
            if code:
                raise RuntimeError(' / '.join(t for t in tail if t)[-400:])


class Handler(BaseHTTPRequestHandler):
    project = render = viewer = None

    def log_message(self, *args):
        log.debug(args)

    def local(self):
        port = self.server.server_address[1]
        return self.headers.get('Host') in (f'127.0.0.1:{port}', f'localhost:{port}')

    def lang(self):
        return i18n.choose(self.headers.get('Cookie'), self.headers.get('Accept-Language'))

    def send(self, code, body, kind='application/json; charset=utf-8', extra=()):
        if not isinstance(body, bytes):
            body = i18n.reply(self.lang(), urlparse(self.path).path, body)          # 只換給人看的欄位；中文介面原樣送
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    @classmethod
    def switch(cls, work):
        """換一個專案（出片或聽寫中不換，免得寫到別的專案）。"""
        if cls.render.status['running']:
            raise ValueError('還在出片或聽寫，做完再換專案')
        project = core.Project(work)
        project.studio.mkdir(parents=True, exist_ok=True)
        cls.render.close()
        cls.project, cls.render, cls.viewer = project, Render(project), objects.Viewer(project)

    def projects(self):
        """工作夾旁邊的每一個專案，最近改過的排前面。"""
        root = self.project.work.parent
        found = [p for p in root.iterdir() if not p.name.startswith('.') and (p / 'full_cards' / 'full.job.json').is_file()]
        stamp = lambda p: max((q.stat().st_mtime for q in (p / 'studio' / 'edits.json', p / 'full_cards') if q.exists()), default=0)
        return [{'name': p.name, 'current': p == self.project.work} for p in sorted(found, key=stamp, reverse=True)]

    def upload(self, url, size):
        """匯入素材：一塊一塊寫到旁邊，讀得出來才收進素材夾；撞名往後編號，不蓋掉別的素材。"""
        if not 0 < size <= core.MAX_MEDIA:
            raise ValueError('檔案是空的或太大（上限 4 GB）')
        name = core.safe_name(parse_qs(url.query)['name'][0])
        project = self.project
        project.assets.mkdir(parents=True, exist_ok=True)
        trial = project.studio / 'incoming' / f'{threading.get_ident()}_{name}'
        trial.parent.mkdir(parents=True, exist_ok=True)
        try:
            left = size
            with open(trial, 'wb') as out:
                while left:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        raise ValueError('傳到一半斷了，再匯入一次')
                    out.write(chunk)
                    left -= len(chunk)
            target = project.assets / name
            stem, number = target.stem, 1
            while target.exists() and not filecmp.cmp(target, trial, shallow=False):
                number += 1
                target = target.with_name(f'{stem}_{number}{target.suffix}')
            if not target.exists():
                core.check_media(trial)
                trial.replace(target)
        finally:
            trial.unlink(missing_ok=True)
        project.hide_asset(target.name, False)                      # 移除過又匯入＝加回來
        if core.KINDS[target.suffix.lower()] == 'audio':      # 一放進來就聽是不是口白：素材分類馬上就對
            core.is_voice(project, target)
        return self.send(200, {'name': target.name, 'assets': project.asset_list()})

    def send_file(self, path):
        """支援 Range，影片才能拖曳時間。"""
        size = path.stat().st_size
        start, end, code = 0, size - 1, 200
        found = re.fullmatch(r'bytes=(\d*)-(\d*)', self.headers.get('Range', '') or '')
        if found and (found[1] or found[2]):
            if found[1]:
                start, end = int(found[1]), min(int(found[2]) if found[2] else size - 1, size - 1)
            else:
                start = max(size - int(found[2]), 0)
            code = 206
            if start > end:
                return self.send(416, {'error': 'range'})
        self.send_response(code)
        self.send_header('Content-Type', mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(end - start + 1))
        if code == 206:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.end_headers()
        with path.open('rb') as handle:
            handle.seek(start)
            left = end - start + 1
            while left > 0:
                piece = handle.read(min(left, 1 << 20))
                if not piece:
                    break
                self.wfile.write(piece)
                left -= len(piece)

    def fx_clip(self, index):
        """某個特效的預覽小片（疊素材＋特效，沒有字幕）。出片中就先不做。"""
        project, render = self.project, self.render      # 中途換專案時，鎖要還給當初借的那一個
        if render.status['running'] or not render.files.acquire(timeout=120):
            raise ValueError('出片或聽寫中，等一下再看特效預覽')
        try:
            plan, out = project.plan_window(index)
            if not out.is_file():
                done = subprocess.run([sys.executable, '-B', str(HERE / 'segments.py'), str(plan)], capture_output=True,
                                      text=True, timeout=1800)
                if done.returncode or not out.is_file():
                    raise ValueError('特效預覽失敗：' + (done.stdout + done.stderr).strip()[-300:])
            return out
        finally:
            render.files.release()

    def sub_strip(self, query):
        import cv2
        import burn
        look = {'style': query['style'][0], 'font': query.get('font', ['noto'])[0]}
        words = [w for w in query.get('words', [''])[0].split('|') if w]
        band = burn.styled(query['text'][0][:core.MAX_TITLE], words, look)
        ok, data = cv2.imencode('.png', cv2.cvtColor(band, cv2.COLOR_RGBA2BGRA))
        if not ok:
            raise ValueError('字幕預覽編碼失敗')
        return data.tobytes()

    still_lock = threading.Lock()                # 試看一次只算一張

    def place(self, ask):
        """自動擺位：看這段時間人在哪，回傳 {mode, scale, x, y, seen}。"""
        until = time.time() + 90                             # 剛放上影片時預覽片還在做：等它，不要叫人自己重按
        waiting = lambda: self.render.status['running'] or bool(self.project.state()['footage'] and not (self.project.studio / 'preview.mp4').is_file())
        if waiting() and not self.render.status['running']:      # 沒開頁面、只走助理時，沒有人叫它做預覽片
            self.render.start(True)
        while waiting() and time.time() < until:
            time.sleep(0.4)
            if not self.render.status['running'] and self.render.status['ok'] is False:
                break                                        # 預覽片做失敗：不要白等
        if waiting():
            raise ValueError('正在算片，做完再自動擺位')
        with self.still_lock:
            plan = self.project.plan_place(ask['asset'], float(ask['at']), float(ask['dur']), ask.get('skip'), ask.get('moving'))
            done = subprocess.run([sys.executable, '-B', str(core.HERE / 'autoplace.py'), str(plan)], capture_output=True, text=True, timeout=120)
            if done.returncode:
                log.error('自動擺位失敗\n%s', done.stderr[-2000:])
                raise ValueError('自動擺位失敗：' + (done.stderr.strip().splitlines() or ['沒有訊息'])[-1][:200])
            return json.loads(done.stdout.strip().splitlines()[-1])

    def layout_still(self, frame):
        with self.still_lock:
            plan, out, peak = self.project.plan_still(frame)
            if not out.is_file():
                if peak:                             # 白邊去背要先確認記憶體
                    if self.render.status['running']:
                        raise ValueError('出片中，做完再試看白邊去背')
                    self.render.check_memory(peak)
                done = subprocess.run([sys.executable, '-B', str(core.HERE / 'reframe.py'), str(plan)], capture_output=True,
                                      text=True, timeout=300)
                if done.returncode or not out.is_file():
                    log.error('版面試看失敗\n%s', done.stderr[-2000:])
                    raise ValueError('版面試看失敗：' + (done.stderr.strip().splitlines() or ['沒有訊息'])[-1][:200])
            return out.read_bytes()

    def graded_still(self, name, frame):
        """某個單元第 frame 格套上調節（從沒調過的來源抓，不會套兩次）。"""
        state = self.project.state()
        units = self.project.units_now(state, self.project.timeline())
        unit = next((u for u in units if u['u'] == name), None)
        if unit is None:
            raise ValueError(f'沒有這一段：{name}')
        frame = max(0, min(frame, unit['len'] - 1))
        look = state['look'].get(name, {})
        values = adjust.effective(state['adjust'], name)
        if look.get('reverse'):
            frame = unit['len'] - 1 - frame
        if unit.get('freeze'):                              # 定格＝來源那一格（來源自己的畫面工具也算進去）
            of = unit['freeze']['of']
            base = state['look'].get(of, {})
            unit, frame = next(u for u in units if u['u'] == of), unit['freeze']['frame']
            if base.get('reverse'):
                frame = unit['len'] - 1 - frame
            look = {**base, **{k: v for k, v in look.items() if k != 'reverse'}}
            values = {**adjust.effective(state['adjust'], of), **values}
        if look and not unit.get('footage') and not unit['card']:       # 字卡鏡頭：原片有燒字幕，改用引擎畫的乾淨畫面
            data = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'mjpeg', '-i', '-', '-vf', clipfx.filters(look), '-q:v', '2', '-f',
                                   'image2pipe', '-c:v', 'mjpeg', '-'], input=self.viewer.still(unit['shot'], frame),
                                  capture_output=True, check=True, timeout=60).stdout
            return adjusted_jpeg(data, values) if values else data
        if unit.get('footage'):
            source, seek, (w, h) = unit['path'], frame / core.FPS, self.project.canvas(state)
            shape = segments.place_filter((w, h), path=source, fit=unit.get('fit', ''))
        else:
            source, seek, shape = self.project.base_film(), (unit['base'] + frame) / core.FPS, 'scale=1920:1080'
        if look:
            shape += ',' + clipfx.filters(look, tuple(self.project.canvas(state)))
        seek = max(seek - 0.004, 0)                         # 往前一點點：四捨五入後剛好超過最後一格的時間，會一格都拿不到
        data = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{seek:.4f}', '-i', str(source), '-frames:v', '1', '-vf', shape,
                               '-q:v', '2', '-f', 'image2pipe', '-c:v', 'mjpeg', '-'], capture_output=True, check=True,
                              timeout=60).stdout
        return adjusted_jpeg(data, values) if values else data

    def do_GET(self):
        if not self.local():
            return self.send(403, {'error': '只接受本機'})
        url = urlparse(self.path)
        path, query = unquote(url.path), parse_qs(url.query)
        try:
            if path == '/':
                return self.send(200, i18n.page(self.lang(), (HERE / 'ui.html').read_text(encoding='utf-8')).encode('utf-8'), 'text/html; charset=utf-8')
            if path == '/api/checkup':
                return self.send(200, checkup.report())
            if path == '/api/library':
                return self.send(200, {'sources': library.listing(self.project)})
            if path == '/api/library/file':
                return self.send_file(library.locate(query['source'][0], query['id'][0], 'small' in query))
            if path == '/api/voice':                                  # 配音聲音試聽：配音台做好的 5 秒樣本
                return self.send_file(dub.sample(query['name'][0]))
            if path == '/api/projects':
                return self.send(200, {'projects': self.projects()})
            if path == '/api/project':
                return self.send(200, self.project.payload())
            if path == '/api/status':
                rev, preview = self.project.stamps()
                return self.send(200, dict(self.render.status, rev=rev, preview=preview, heard=self.render.heard, half=self.project.half_heard()))
            if path == '/api/state':
                return self.send(200, {'state': self.project.state(), 'rev': self.project.stamps()[0]})
            if path == '/api/preview':
                gif = self.project.preview_gif(query['shot'][0], query.get('motion', [''])[0])
                return self.send(200, gif, 'image/gif')
            if path == '/api/substrip':                             # 字幕樣式的即時預覽
                return self.send(200, self.sub_strip(query), 'image/png')
            if path == '/api/captions':                             # 聽寫好的字幕（頁面套用用）
                return self.send(200, {'lines': self.project.caption_lines(query['name'][0])})
            if path == '/api/roughcut':                             # 依逐詞稿找贅字、口吃、重講（只給建議）
                kinds = tuple(k for k in query.get('kinds', ['filler,retake'])[0].split(',') if k in ('filler', 'retake'))
                return self.send(200, self.project.roughcut(query['name'][0], kinds or ('filler', 'retake')))
            if path == '/api/cuts':                                 # 剪了什麼：逐刀清單（只算不改）
                return self.send(200, self.project.cut_list())
            if path == '/api/captions/parts':                       # 被剪到只剩一部分的字幕現在顯示什麼（只算不改）
                return self.send(200, {'parts': self.project.caption_parts()})
            if path == '/api/words':                                # 逐詞稿現在的樣子（只算不改）
                return self.send(200, self.project.word_view())
            if path == '/api/highlights':                           # 挑精華（只算不改）
                return self.send(200, self.project.highlight_picks(float(query.get('want', ['30'])[0]), int(query.get('count', ['3'])[0])))
            if path == '/api/textfile':                             # 字幕檔、逐字稿、章節：照現在的剪接算，不用出片
                name, body = self.project.text_file(query.get('kind', ['srt'])[0])
                if query.get('kind') == ['notes']:                  # 剪輯說明是工作台寫的句子，跟著介面換；字幕和逐字稿是內容，不換
                    body = '\n'.join(i18n.text(self.lang(), line) for line in body.split('\n'))
                return self.send(200, body.encode('utf-8'), 'text/plain; charset=utf-8', [('Content-Disposition', f'attachment; filename="{name}"')])
            if path == '/api/safezone':                             # 安全框（只算不改）
                return self.send(200, self.project.safe_zone())
            if path == '/api/density':                              # 疊太滿提醒（只算不改）
                return self.send(200, self.project.density())
            if path == '/api/loudness':                             # 上次出片量到的說話、配樂、音效大小
                return self.send(200, self.project.loudness())
            if path == '/api/polish':                               # 潤稿：口白、字幕、拍點對齊表
                return self.send(200, self.project.polish_table())
            if path == '/api/beats':
                path = self.project.asset_path(query['asset'][0])
                return self.send(200, {'beats': sound.beats(path), 'tempo': sound.tempo(path)})
            if path == '/api/fxthumb':
                return self.send(200, fx.thumb(query.get('name', [''])[0]), 'image/jpeg')
            if path == '/api/fxclip':
                return self.send_file(self.fx_clip(int(query.get('i', ['-1'])[0])))
            if path == '/media/base.mp4':
                return self.send_file(self.project.view_film())
            if path == '/media/final.mp4':
                return self.send_file(self.project.studio / 'final.mp4')
            if path == '/media/final.m4a':                          # 只要聲音：從成片取出來
                return self.send_file(self.project.final_audio())
            if path == '/media/final.srt':
                return self.send_file(self.project.studio / 'final.srt')
            if path == '/api/live':                                # 即時預覽：第一行說明，後面接一張張 JPEG
                ask = {k: int(query.get(k, ['0'])[0]) for k in ('at', 'from', 'count', 'play', 'wait')}
                head, shots = self.render.live.frames(max(ask['at'], 0), max(ask['from'], 0), min(max(ask['count'], 1), 60),
                                                      bool(ask['play']), min(ask['wait'], 2000) / 1000)
                return self.send(200, json.dumps(i18n.reply(self.lang(), path, head), ensure_ascii=False).encode('utf-8') + b'\n' + b''.join(shots), 'application/octet-stream')
            if path == '/api/layout':                              # 版面試看：成片這一格照版型排出來
                return self.send(200, self.layout_still(int(query.get('frame', ['0'])[0])), 'image/jpeg')
            if path == '/api/still' and 'unit' in query:            # 章節卡、自己的影片：暫停時看調節
                return self.send(200, self.graded_still(query['unit'][0], int(query.get('frame', ['0'])[0])), 'image/jpeg')
            if path in ('/api/objects', '/api/still'):
                shot, frame = query.get('shot', [''])[0], int(query.get('frame', ['0'])[0])
                if path == '/api/objects':
                    return self.send(200, {'objects': self.viewer.draw(shot, frame)[1]})
                values = adjust.effective(self.project.state()['adjust'], shot)
                data = self.viewer.still(shot, frame)
                return self.send(200, adjusted_jpeg(data, values) if values else data, 'image/jpeg')
            if path.startswith('/media/exports/'):
                return self.send_file(self.project.studio / 'exports' / core.safe_name(unquote(path[15:])))
            if path.startswith('/icon/'):
                return self.send_file(core.ICONS / core.safe_name(unquote(path[6:])))
            if path == '/font.ttf':
                return self.send_file(next(p for p in core.burn.film_cards_font() if p.is_file()))
            if path.startswith('/asset/'):
                return self.send_file(self.project.asset_path(path[7:]))
            if path.startswith('/sfx/'):
                return self.send_file(core.sfx_file(self.project.studio, path[5:])[0])
            if path.startswith('/kit/'):
                return self.send_file(core.sfxkit.path(path[5:]))
            return self.send(404, {'error': '沒有這個路徑'})
        except (BrokenPipeError, ConnectionResetError):
            return None
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
            log.warning('GET %s 失敗 %s', path, error)
            try:
                return self.send(400, {'error': str(error)})
            except (BrokenPipeError, ConnectionResetError):          # 對方已經不等了（換了預覽、離開頁面）
                return None

    def do_POST(self):
        if not self.local() or self.headers.get('X-Studio') != '1':
            return self.send(403, {'error': '拒絕'})
        url = urlparse(self.path)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            owner = unquote(self.headers.get('X-Project', ''))
            if owner and owner != self.project.work.name:          # 另一個分頁已經換了專案：這一步不能寫進去
                self.close_connection = True
                return self.send(409, {'error': '剪輯台已經換到別的專案，請重新整理這一頁'})
            if url.path == '/api/upload':
                return self.upload(url, size)
            if not 0 <= size <= core.MAX_UPLOAD:
                raise ValueError('檔案太大（上限 300 MB）')
            body = self.rfile.read(size)
            if url.path == '/api/project/new':
                work = blank.create(self.project.work.parent, json.loads(body).get('name'))
                self.switch(work)
                return self.send(200, {'name': work.name})
            if url.path == '/api/project/open':
                name = str(json.loads(body).get('name'))
                if name not in [p['name'] for p in self.projects()]:
                    raise ValueError(f'沒有這個專案：{name}')
                self.switch(self.project.work.parent / name)
                return self.send(200, {'name': name})
            if url.path == '/api/state':
                try:
                    done = self.project.commit(json.loads(body), self.headers.get('X-Rev'), self.headers.get('X-Fit') == '1')
                except core.Conflict as error:
                    return self.send(409, {'error': str(error)})
                self.render.refresh()
                return self.send(200, done)
            if url.path == '/api/element':                          # 文字／貼紙停住時的樣子
                ask = json.loads(body)
                faces, preview = (), self.project.studio / 'preview.mp4'
                size, same, title_y = self.project.page_canvas()
                at_size = (size,) if size else ()
                if ask.get('at') is not None and preview.is_file() and same:          # 和出片同一套讓位
                    try:
                        stamp = preview.stat().st_mtime
                        faces = tuple(face for at in list(ask['at'])[:fx.SPOT_MOST]
                                      for face in fx.faces_at(str(preview), stamp, int(round(float(at) * core.FPS)) / core.FPS, *at_size))
                    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
                        print(f'WARN 預覽找不到臉：{error}', file=sys.stderr)
                if ask.get('play') is not None:                     # 動起來的版本（逐格圖）
                    data, info = fx.element_strip(ask.get('name'), ask, min(max(float(ask['play']), 0.1), 600), faces, size, title_y)
                    return self.send(200, {'png': base64.b64encode(data).decode('ascii'), **info})
                data, box = fx.element_image(ask.get('name'), ask, faces, size, title_y)
                return self.send(200, {'png': base64.b64encode(data).decode('ascii'), 'box': box,
                                       'shift': fx.element_shift(ask.get('name'), ask, faces, size, title_y)})
            if url.path == '/api/library/take':
                ask = json.loads(body)
                name = library.take(self.project, ask.get('source'), ask.get('id'))
                self.project.hide_asset(name, False)
                return self.send(200, {'name': name, 'assets': self.project.asset_list()})
            if url.path == '/api/music':                            # 模板的配樂：從曲庫複製進專案
                name = self.project.add_music(json.loads(body).get('track'))
                return self.send(200, {'name': name, 'assets': self.project.asset_list()})
            if url.path == '/api/polish':
                with self.project.lock:
                    return self.send(200, self.project.polish_table(json.loads(body)['drafts']))
            if url.path == '/api/polish/export':
                with self.project.lock:
                    return self.send(200, self.project.polish_export())
            if url.path == '/api/freeze':
                ask = json.loads(body)
                with self.project.lock:
                    saved = self.project.add_freeze(ask['unit'], ask['frame'], ask.get('seconds', 2), ask.get('index'))
                rev = self.project.stamps()[0]
                self.render.refresh()
                return self.send(200, {'state': saved, 'rev': rev})
            if url.path == '/api/place':                              # 大字、貼紙自動擺位（只算，不改專案）
                return self.send(200, self.place(json.loads(body)))
            if url.path == '/api/board':                              # 分鏡板：改鏡頭＝改時間軸
                with self.project.lock:
                    saved, said = board.edit(self.project, json.loads(body))
                    rows = board.view(self.project, saved)
                rev = self.project.stamps()[0]
                self.render.refresh()
                return self.send(200, {'state': saved, 'rev': rev, 'said': said, 'board': rows})
            if url.path == '/api/footage':
                ask = json.loads(body)
                with self.project.lock:
                    saved = self.project.add_footage(ask['name'], ask.get('index'))
                rev = self.project.stamps()[0]
                self.render.refresh()
                return self.send(200, {'state': saved, 'rev': rev})
            if url.path in ('/api/render', '/api/prepare'):
                self.render.start(url.path == '/api/prepare')
                return self.send(200, self.render.status)
            if url.path == '/api/captions':
                ask = json.loads(body)
                self.render.listen(core.safe_name(ask['name']), str(ask.get('role') or 'source'))
                return self.send(200, self.render.status)
            if url.path == '/api/captions/stop':
                self.render.stop_listening()
                return self.send(200, self.render.status)
            if url.path == '/api/placeholder':                        # 人物佔位：畫一支放上主軌
                kind = str(json.loads(body).get('kind'))
                if kind not in ('talking', 'vlog'):
                    raise ValueError('佔位只有 talking、vlog')
                self.project.assets.mkdir(parents=True, exist_ok=True)
                out = self.project.assets / f'佔位人物_{kind}.mp4'
                if not out.is_file():
                    if machine.load() > 8.0:
                        raise ValueError('降載：一分鐘負載偏高，等一下再畫佔位')
                    made = subprocess.run([sys.executable, '-B', str(core.HERE / 'placeholder.py'), kind, str(out)],
                                          capture_output=True, text=True, timeout=600)
                    if made.returncode:
                        raise ValueError((made.stderr or made.stdout).strip()[-200:])
                self.project.hide_asset(out.name, False)
                return self.send(200, {'name': out.name})
            if url.path == '/api/template':                           # 自己存的模板：存／刪
                ask = json.loads(body)
                key, skipped = None, []
                if ask.get('delete'):
                    self.project.delete_template(str(ask['delete']))
                else:
                    key, skipped = self.project.save_template(ask.get('name'), ask.get('items'), ask.get('music'), ask.get('substyle'), ask.get('cuts'),
                                                              ask.get('overlays'), ask.get('total'), ask.get('ratio'))
                return self.send(200, {'key': key, 'skipped': skipped, 'templates': fx.templates() + self.project.saved_templates()})
            if url.path == '/api/brand':                              # 品牌包：存／刪
                ask = json.loads(body)
                key = None
                if ask.get('delete'):
                    self.project.delete_brand(str(ask['delete']))
                else:
                    key = self.project.save_brand(ask.get('name'), ask.get('overlays'), ask.get('audio'), ask.get('substyle'), ask.get('output'), ask.get('total'))
                return self.send(200, {'key': key, 'brands': self.project.saved_brands()})
            if url.path == '/api/brand/apply':                        # 套品牌包（只算，由頁面存）
                ask = json.loads(body)
                got = self.project.brand_apply(str(ask.get('key')), ask.get('overlays'), ask.get('clips'), ask.get('output'))
                return self.send(200, {**got, 'assets': self.project.asset_list()})
            if url.path == '/api/cover/auto':                         # 自動補畫面（只算，由頁面存）
                ask = json.loads(body)
                return self.send(200, self.project.auto_cover(ask.get('clips'), ask.get('overlays'), ask.get('captions')))
            if url.path == '/api/template/fill':                      # 套模板：把這支片的素材填進模板的素材欄位（只算，由頁面存）
                ask = json.loads(body)
                return self.send(200, self.project.template_fill(ask.get('slots'), ask.get('clips'), ask.get('overlays'), ask.get('at', 0)))
            if url.path == '/api/route':                              # 依這次素材判斷該用哪個模板；chosen＝實際套了哪個（只記錄）
                ask = json.loads(body)
                feats = {k: ask.get('features', {}).get(k) for k in routing.KNOWN}
                got = routing.route(feats, ask.get('want') or None)
                self.project.route_log(feats, ask.get('want') or None, got, ask.get('chosen'))
                return self.send(200, got)
            if url.path == '/api/teardown':                           # 拆解模板工具箱：量自己的影片的切法與畫面層，回傳可勾選的零件
                ask = json.loads(body)
                path = self.project.asset_path(ask.get('name'))
                if core.KINDS[path.suffix.lower()] != 'video':
                    raise ValueError('只能拆影片')
                if machine.load() > 8.0:
                    raise ValueError('降載：一分鐘負載偏高，等一下再拆')
                an = teardown.analyze(path)
                lay = teardown.layers(path) if ask.get('layers', True) else None
                return self.send(200, {'analysis': an, 'parts': teardown.parts(an), 'layers': lay})
            if url.path == '/api/asset':                              # 素材清單：移除／加回
                ask = json.loads(body)
                self.project.hide_asset(str(ask.get('name')), bool(ask.get('hidden', True)))
                return self.send(200, {'assets': self.project.asset_list()})
            if url.path == '/api/pin':                                  # 固定素材：清空時不動它
                ask = json.loads(body)
                self.project.pin_asset(str(ask.get('name')), bool(ask.get('on', True)))
                return self.send(200, {'assets': self.project.asset_list()})
            if url.path == '/api/loudness/fix':                        # 音量一鍵調好：只回傳新的音軌與聲音設定，由頁面存（⌘Z 可復原）
                return self.send(200, self.project.level_sound())
            if url.path == '/api/cuts/restore':                         # 救回其中幾刀：只回傳新的片段清單，由頁面存（⌘Z 可復原）
                ask = json.loads(body)
                return self.send(200, {'clips': self.project.cut_restore(ask.get('rows'), ask.get('clips'))})
            if url.path == '/api/words/cut':                            # 刪字等於剪片：只回傳新的片段清單，由頁面存（⌘Z 可復原）
                ask = json.loads(body)
                return self.send(200, self.project.word_cut(str(ask.get('unit')), ask.get('from'), ask.get('to'), ask.get('clips')))
            if url.path == '/api/highlights/keep':                      # 只留這段精華：只回傳新的片段清單，由頁面存（⌘Z 可復原）
                ask = json.loads(body)
                return self.send(200, self.project.highlight_keep(str(ask.get('unit')), ask.get('a'), ask.get('b'), ask.get('clips')))
            if url.path == '/api/glossary':                             # 詞庫：存
                return self.send(200, {'glossary': self.project.save_glossary(json.loads(body).get('text'))})
            if url.path == '/api/glossary/apply':                       # 照詞庫修字幕（只算，由頁面存）
                return self.send(200, self.project.glossary_apply(json.loads(body).get('captions')))
            if url.path == '/api/captions/edit':                        # 字幕細修（分行、合併、挪詞）：只回傳新的字幕，由頁面存（⌘Z 可復原）
                ask = json.loads(body)
                return self.send(200, self.project.caption_edit(str(ask.get('name')), str(ask.get('op')), ask.get('index'), ask.get('at'), ask.get('rows')))
            if url.path == '/api/role':                                 # 素材分類：主畫面／補畫面、音樂／音效
                ask = json.loads(body)
                self.project.set_role(str(ask.get('name')), ask.get('role'))
                return self.send(200, {'assets': self.project.asset_list()})
            if url.path == '/api/dub':
                self.render.dub(str(json.loads(body).get('voice')))
                return self.send(200, self.render.status)
            return self.send(404, {'error': '沒有這個路徑'})
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
            log.warning('POST %s 失敗 %s', url.path, error)
            return self.send(400, {'error': str(error)})


def warm_up(project):
    """背景預熱：量素材與曲庫長度（結果記在 core.duration 的快取）。失敗只記錄，不影響開頁。"""
    try:
        project.payload()
        library.listing(project)
    except Exception as error:                  # 預熱只是加速，壞了就等第一次開頁時再量
        logging.getLogger('studio').warning('預熱失敗：%s', error)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--work', default='')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args(argv)
    if not args.work:                                              # 不綁死某個舊專案：用最近改過的
        root = core.PROJECTS
        found = [p for p in root.iterdir() if (p / 'full_cards' / 'full.job.json').is_file()] if root.is_dir() else []
        if not found:                                              # 第一次開：先幫他開一個空專案，不要卡在找不到
            root.mkdir(parents=True, exist_ok=True)
            found = [blank.create(root, next(n for n in ('我的第一支片', *(f'我的第一支片 {i}' for i in range(2, 99))) if not (root / n).exists()))]
        args.work = str(max(found, key=lambda p: max((q.stat().st_mtime for q in (p / 'studio' / 'edits.json', p / 'full_cards') if q.exists()), default=0)))
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    try:
        project = core.Project(args.work)
        project.studio.mkdir(parents=True, exist_ok=True)
        Handler.project, Handler.render, Handler.viewer = project, Render(project), objects.Viewer(project)
        ThreadingHTTPServer.allow_reuse_address = not machine.WINDOWS      # Windows 開著會讓兩個工作台搶同一個門號
        server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    except (OSError, ValueError, KeyError) as error:
        print(f'ERROR {type(error).__name__}: {error}', file=sys.stderr)
        return 1
    threading.Thread(target=warm_up, args=(project,), daemon=True).start()     # 先把素材長度量好，第一次開頁就不用等
    print(f'STUDIO_OK http://127.0.0.1:{args.port} work={project.work}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('STUDIO_STOP')
    return 0


if __name__ == '__main__':
    machine.speak_utf8()
    sys.exit(main())
