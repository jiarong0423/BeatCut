"""即時預覽：頁面上看到的就是出片會算的那一格，不用先出片。

一個常駐的小行程（引擎）拿著模型和讀好的畫面，用小一號的畫布、出片同一套程式（reframe.Composer、fx.process）
從播放頭往後一格一格先算好；伺服器這邊只負責存畫面、交給頁面。
改了一個東西，只有被它碰到的那幾格重算：每一格的指紋＝這一格用到的來源畫面、素材、特效、字幕。
去背和認臉照「畫面內容」記住，所以改字、換特效都不用重做最慢的那一步。
"""
import atexit
import bisect
import hashlib
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path

HERE = Path(__file__).resolve().parent
log = logging.getLogger('studio.live')
sys.path.insert(0, str(HERE))
from core import NotReady  # noqa: E402
AHEAD = 240                     # 播放頭後面先算好幾格（8 秒）
AROUND = 600                    # 停著沒事時，前後各再補到幾格（20 秒）
KEEP = 160_000_000              # 算好的畫面最多留多少（位元組）
IDLE = 300                      # 頁面多久沒來要，就把引擎關掉還記憶體（秒）
NEED_GB = 1.5


# ── 伺服器這一邊 ──────────────────────────────────────
class Live:
    """管引擎的開關，存引擎交回來的畫面。"""

    def __init__(self, project, busy=lambda: False, free=lambda: None):
        self.project, self.busy, self.free = project, busy, free
        self.lock, self.news = threading.Lock(), threading.Condition()
        self.process, self.stamp, self.version, self.edition = None, None, 0, 0       # edition＝畫面換過幾次，頁面靠它丟掉舊的
        self.keys, self.store, self.info, self.note, self.error = [], {}, {}, '', ''
        self.used, self.held, self.told, self.off, self.subs = 0.0, False, None, False, True
        self.rough = False                                          # 人的位置是換算的，引擎正在重新看一次
        atexit.register(self.close)

    def tell(self, **message):
        try:
            self.process.stdin.write((json.dumps(message, ensure_ascii=False) + '\n').encode('utf-8'))
            self.process.stdin.flush()
        except (OSError, ValueError, AttributeError):               # 引擎剛好收掉：下一次來要會重開
            self.stamp = None

    def open(self):
        free = self.free()
        if free is not None and free < NEED_GB:
            raise RuntimeError(f'記憶體不夠做即時預覽（要 {NEED_GB} GB，現在剩 {free:.1f} GB）')
        with open(self.project.studio / 'live.log', 'w', encoding='utf-8') as sink:
            self.process = subprocess.Popen([sys.executable, '-B', str(HERE / 'live.py')], stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, stderr=sink)
        self.stamp, self.keys, self.store, self.told, self.held = None, [], {}, None, False
        threading.Thread(target=self.listen, args=(self.process,), daemon=True).start()
        threading.Thread(target=self.watch, args=(self.process,), daemon=True).start()

    def listen(self, process):
        while True:
            line = process.stdout.readline()
            if not line:
                break
            head = json.loads(line)
            data = process.stdout.read(head.get('size', 0))
            with self.news:
                if process is not self.process:
                    return
                if 'key' in head:
                    self.store[head['key']] = data
                for key in head.get('drop', ()):
                    self.store.pop(key, None)
                if head.get('version') == self.version:
                    if 'keys' in head:
                        self.edition += 1
                        self.rough = head.get('rough', False)
                        self.keys, self.info = head['keys'], {'width': head['width'], 'height': head['height'], 'places': head.get('places', {})}
                    self.note, self.error = head.get('note', self.note), head.get('error', self.error)
                self.news.notify_all()
        with self.news:
            if process is self.process:
                self.process, self.stamp = None, None
                self.news.notify_all()

    def watch(self, process):
        while process.poll() is None:
            if time.time() - self.used > IDLE:
                return self.close()
            time.sleep(2)

    def close(self):
        process, self.process, self.stamp = self.process, None, None
        if process and process.poll() is None:
            process.kill()
            process.wait(timeout=20)

    def hold(self, on):
        """出片時先停手，把電腦讓給出片；算好的照樣看得到。"""
        if self.process and self.held != on:
            self.held = on
            self.tell(hold=on)

    def watching(self):
        """頁面這幾秒正在看即時預覽，而且引擎算得出來。"""
        return self.process is not None and not self.error and time.time() - self.used < 8

    def ready(self):
        """編輯或預覽片變了就重新交代一次。回傳空字串＝可以要畫面，不然是現在不能看的原因。"""
        project = self.project
        stamp = project.stamps()
        if self.off and stamp == self.stamp:
            return 'off'
        if self.process is None or self.process.poll() is not None:
            self.open()
        if stamp != self.stamp:
            try:
                plan = project.plan_live()
            except NotReady:
                return '預覽片更新中'
            with self.news:
                self.version += 1
                self.edition += 1
                self.keys, self.note, self.error, self.stamp = [], '', '', stamp
            self.info, self.off = {}, plan is None
            if plan:
                self.subs = plan.pop('subs')
                self.tell(plan=plan, version=self.version)
        return 'off' if self.off else ''

    def frames(self, at, start, count, playing, wait):
        """頁面要成片第 start 格起的 count 格：手上有的都給；一格都沒有就等一下。回傳 (說明, [畫面])。"""
        self.used = time.time()
        with self.lock:
            why = self.ready()
            if why:
                return {'version': self.edition, 'off': why == 'off', 'note': '' if why == 'off' else why, 'frames': []}, []
            self.hold(self.busy())
            told = (self.version, at, playing)
            if told != self.told:
                self.told = told
                self.tell(at=at, playing=playing)
        until = time.time() + wait
        with self.news:
            version = self.version
            while True:
                found = [(n, self.store[k]) for n, k in enumerate(self.keys[start:start + count], start) if k in self.store]
                left = until - time.time()
                if found or left <= 0 or self.keys and start >= len(self.keys) or self.error or version != self.version or self.process is None:
                    break
                self.news.wait(left)
            return {'version': self.edition, 'rough': self.rough, 'total': len(self.keys), 'note': self.note, 'error': self.error, 'subs': self.subs,
                    'frames': [[n, len(data)] for n, data in found], **self.info}, [data for _, data in found]


# ── 引擎這一邊 ────────────────────────────────────────
def digest(array):
    return hashlib.sha1(array).digest()


class Known:
    """認臉、去背照畫面內容記住（fx.People 的樣子，直接交給 Composer 和 fx.process 用）。"""

    def __init__(self, people):
        self.people, self.points, self.faces_of, self.masks, self.broken = people, [], {}, {}, True

    def faces(self, frame):
        key = digest(frame)
        if key not in self.faces_of:
            boxes = self.people.faces(frame)
            self.faces_of[key] = boxes, self.people.points
        boxes, self.points = self.faces_of[key]
        return boxes

    def jump(self):
        """接下來的畫面和剛剛的不相連：不能拿剛剛的遮罩沿著動作搬過來。"""
        self.broken = True

    def matte(self, frame):
        import cv2
        import numpy as np
        key = digest(frame)
        if key in self.masks:
            self.broken = True
            return cv2.imdecode(self.masks[key], cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255
        if self.broken:
            self.people.light_size = (0,)                            # 尺寸對不上＝小模型重新開始跟
            self.broken = False
        mask = self.people.matte(frame)
        self.masks[key] = cv2.imencode('.png', (np.clip(mask, 0, 1) * 255 + 0.5).astype(np.uint8), [cv2.IMWRITE_PNG_COMPRESSION, 1])[1]
        return mask


def runs(frames, far):
    """把一堆格號分成幾群：相鄰隔不到 far 格的在同一群。"""
    out = []
    for n in sorted(frames):
        if out and n - out[-1][-1] <= far:
            out[-1].append(n)
        else:
            out.append([n])
    return out


class Film:
    """一支影片檔的任何一格。往後看就接著讀，跳太遠才重新找位置；最近看過的留在手上。"""

    def __init__(self, path, size, fit=None, keep=60_000_000):
        self.path, self.size, self.process, self.next = str(path), size, None, 0
        self.fit = fit or f'scale={size[0]}:{size[1]}'
        self.near, self.most = OrderedDict(), max(keep // (size[0] * size[1] * 3), 4)

    def close(self):
        if self.process:
            self.process.stdout.close()
            self.process.kill()
            self.process.wait(timeout=20)
            self.process = None

    def get(self, index, back=False):
        """back＝倒著看：一次往前讀一小段，不用每一格都重新找位置。"""
        import numpy as np
        if index in self.near:
            self.near.move_to_end(index)
            return self.near[index]
        width, height = self.size
        if self.process is None or not self.next <= index <= self.next + 40:
            self.close()
            first = max(index - min(self.most - 2, 30), 0) if back else index
            self.process = subprocess.Popen(['ffmpeg', '-v', 'error', '-threads', '2', '-ss', f'{max(first / 30 - 0.004, 0):.3f}', '-i', self.path,
                                             '-vf', self.fit, '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
            self.next = first
        while self.next <= index:
            raw = self.process.stdout.read(width * height * 3)
            if len(raw) < width * height * 3:
                self.close()
                raise RuntimeError(f'{Path(self.path).name} 沒有第 {index} 格')
            self.near[self.next] = np.frombuffer(raw, np.uint8).reshape(height, width, 3)
            self.next += 1
        while len(self.near) > self.most:
            self.near.popitem(last=False)
        return self.near[index]


class Reel:
    """主畫面：把每一段的原檔接起來看成一支片，調色和畫面工具當場套上去。第幾格的算法和預覽片一樣。"""
    OPEN = 3                                                         # 同時開著幾支影片

    def __init__(self, plan, size, films):
        self.rows, self.canvas, self.size, self.films = plan['units'], tuple(plan['canvas']), size, films
        self.bases = [r['base'] for r in self.rows]
        self.tables = {}

    def where(self, index):
        """第 index 格：(原檔那一段, 原檔第幾格, [要依序套的那幾段])。定格要先套來源那段的，再套自己的。"""
        import clipfx
        row = self.rows[bisect.bisect_right(self.bases, index) - 1]
        n = clipfx.source_frame(row['look'], min(index - row['base'], row['len'] - 1), row['len'])
        if 'of' not in row:
            return row, n, [row]
        source = self.rows[row['of'][0]]
        return source, clipfx.source_frame(source['look'], row['of'][1], source['len']), [source, row]

    def film(self, row, size):
        import segments
        key = row['path'], size, row.get('fit', '')
        if key not in self.films:
            self.films[key] = Film(row['path'], size, None if row['made'] else segments.footage_filter(self.canvas, size, row['path'], row.get('fit', '')))
        self.films.move_to_end(key)
        while len(self.films) > self.OPEN:
            self.films.popitem(last=False)[1].close()
        return self.films[key]

    def get(self, index):
        import adjust
        import clipfx
        row, n, chain = self.where(index)
        zoom = max(r['look'].get('zoom', 1.0) for r in chain)        # 放大過的要讀大一點，不然會糊
        k = min(self.size[0] * (1 if zoom == 1 else 1.5 if zoom <= 1.5 else 2), self.canvas[0]) / self.size[0]
        size = tuple(max(round(v * k / 2) * 2, 2) for v in self.size)
        frame = self.film(row, size).get(n, any(r['look'].get('reverse') for r in chain))
        for r in chain:
            if r['look']:
                frame = clipfx.apply(frame, r['look'], self.size if r is chain[-1] else size)
            if r['adjust']:
                key = json.dumps(r['adjust'], sort_keys=True)
                if key not in self.tables:
                    self.tables[key] = adjust.tables(r['adjust'])
                frame = adjust.apply(frame, r['adjust'], self.tables[key], frame.shape[1] / self.canvas[0])
        if frame.shape[1::-1] != self.size:
            frame = clipfx.apply(frame, {}, self.size)
        return frame

    def mark(self, index):
        """這一格長什麼樣子的指紋：預覽片在背景重做時，沒改到的格不用重算。"""
        row, n, chain = self.where(index)
        return [row['key'], row['made'], n, [[r['adjust'], {k: v for k, v in r['look'].items() if k not in ('reverse', 'marks')}] for r in chain]]


def active(items, n):
    return [e for e in items if e['f0'] <= n < e['f1']]


class View:
    """照一份編輯算畫面。"""

    def __init__(self, plan, engine, old=None, spans=None):
        """old＝上一份，沒改到的東西直接拿來用。spans＝和 old 只差這幾段的字和小圖換了位置：不用重新取景，只重算那幾格的指紋。"""
        import fx
        import reframe
        self.plan, self.engine, self.people, self.fx, self.reframe = plan, engine, engine.people, fx, reframe
        self.runs, self.total = plan['runs'], plan['total']
        self.starts, at = [], 0
        for a, b, speed, count in self.runs:
            self.starts.append(at)
            at += count
        size = engine.size(plan)
        self.film = engine.reel(plan, size)
        segments = [list(s) for s in plan['segments']]
        width, height = reframe.sound.frame_size({'ratio': plan['ratio'], 'height': plan['height']})
        if spans is not None:
            routes = old.composer.routes
        elif plan.get('theme') or width / height < size[0] / size[1] - 0.01:
            routes = reframe.route_segments(None, size, segments, engine.look_faces, engine.look_body,
                                            frames=engine.looks(self.index(n) for n in range(self.total)), find_columns=engine.look_columns)
        else:                                                        # 影片和出片同形狀：整張照放，不用先找人
            routes = [{'who': 'none', 'samples': [], 'range': None, 'faces': 0.0, 'bodies': 0.0} for _ in segments]
        self.composer = reframe.Composer(plan, size, self.total, segments, routes, self.people.matte)
        if old:                                                      # 沒改到的素材不用重新讀檔
            spare = [o for o in old.composer.overlays if o.size]
            for i, new in enumerate(self.composer.overlays):
                same = next((o for o in spare if o.item == new.item and (o.l.w, o.l.h) == (new.l.w, new.l.h)), None)
                if same:
                    self.composer.overlays[i] = same
                    spare.remove(same)
            old.composer.overlays = spare
            old.composer.close()
        before = plan.get('before') or []
        self.moves = [e for e in before if fx.kind(e['name']) == 'transition']
        self.content = [e for e in before if fx.kind(e['name']) != 'transition']
        self.items, self.spotted, self.seeded = [dict(e) for e in plan.get('fx') or []], set(), {}
        if spans is None:
            self.keys = [self.key(n) for n in range(self.total)]
        else:
            self.keys = list(old.keys)
            for a, b in spans:
                self.keys[a:b] = [self.key(n) for n in range(a, min(b, self.total))]

    def index(self, n):
        """成片第 n 格＝預覽片第幾格。"""
        k = max(k for k, at in enumerate(self.starts) if at <= n) if n > 0 else 0
        a, b, speed, _ = self.runs[k]
        return min(a + int((n - self.starts[k]) * speed), b - 1)

    def bare(self, n):
        """第 n 格還沒放字、小圖、特效之前長什麼樣子。"""
        plan, composer = self.plan, self.composer
        index, i = self.index(n), self.reframe.segment_of(composer.segments, n)
        path = composer.paths.get(i)
        return [self.film.mark(index), composer.segments[i][2], round(float(path[min(n - composer.segments[i][0], len(path) - 1)]), 2) if path is not None else None,
                composer.scales.get(i), round(composer.tops.get(i, 0.0), 3), plan['ratio'], plan['height'], plan['fill']]

    def coming(self, n):
        """第 n 格有哪些轉場，和轉場前那一格長什麼樣子。"""
        return [[e, self.film.mark(self.index(max(e['f0'] - 1, 0)))] for e in active(self.moves, n)]

    def stamp(self, n, look):
        if self.plan.get('theme'):
            look = look + [n, self.plan['theme'], routes_of(self.composer.routes[self.reframe.segment_of(self.composer.segments, n)])]
        return hashlib.sha1(json.dumps(look, ensure_ascii=False, default=str).encode('utf-8')).hexdigest()[:20]

    def key(self, n):
        plan, composer, look = self.plan, self.composer, self.bare(n)
        said = [k for k, e in enumerate(composer.events) if e[0] <= n < e[1]]
        use = [o.item for o in composer.overlays if o.first <= n < o.last], active(self.items, n), active(self.content, n), self.coming(n), \
            [composer.events[k] for k in said]
        if any(use):
            look += [n, use, [composer.caption_at.get(k) for k in said], plan.get('substyle'), plan.get('title_y')]
        return self.stamp(n, look)

    def plain(self):
        return bool((self.plan.get('gate') or {}).get('plain'))

    def clean_key(self, n):
        """clean(n) 的指紋：一樣就不用再看一次人。"""
        use = [e for e in active(self.items, n) if self.fx.kind(e['name']) == 'motion'] if self.plain() else [active(self.content, n), self.coming(n)]
        return self.stamp(n, self.bare(n) + ['clean', *([n, use] if any(use) else [])])

    def clean(self, n):
        """第 n 格給遮擋閘門量人用的樣子，和出片的乾淨小片一樣：沒有字、小圖；原版面多了鏡頭動作，排版型多了轉場和改臉。"""
        if not self.plain():
            return self.composer.under(n, next(iter(self.dressed(n, n + 1))))
        frame, motions = self.picture(n), [e for e in active(self.items, n) if self.fx.kind(e['name']) == 'motion']
        if not motions:
            return frame
        for item in motions:
            self.steady(item)
        return list(self.fx.process(iter([frame]), motions, {}, self.video, self.people, n, self.seeded))[0]

    def track(self, item, first, last):
        """跟著東西走的小圖在 first～last 之間跟到哪裡：{成片第幾格: 中心（0～1）}，取樣和出片的閘門一樣密。"""
        import numpy as np
        import places
        import tracking
        spots = [n for n in range(0, last, places.STEP) if n >= first]
        marks = json.dumps([item['follow'], [self.clean_key(n) for n in spots]], sort_keys=True)

        def walk():
            out, follower, f = {}, None, item['follow']
            for n in spots:
                frame = np.ascontiguousarray(places.shrink(self.clean(n))[..., ::-1])
                h, w = frame.shape[:2]
                if follower is None:
                    x, y, side = f['x'] * w, f['y'] * h, f['size'] * w
                    follower = tracking.Follower(frame, (x - side / 2, y - side / 2, x + side / 2, y + side / 2))
                else:
                    x, y = follower.update(frame)[:2]
                out[n] = x / w, y / h
            return out
        return self.engine.remember(('track', marks), walk)

    def picture(self, n):
        """第 n 格裁好的畫面（還沒放素材），給定位、定幅度看臉用。"""
        return self.composer.under(n, self.film.get(self.index(n)))

    def prepare(self, start, stop):
        """這一段用到的文字貼紙先定位、鏡頭動作先定幅度：和出片一樣看整段，不是看現在這一格。"""
        size = self.composer.width, self.composer.height
        for item in self.items:
            if id(item) in self.spotted or item['f1'] <= start or item['f0'] >= stop:
                continue
            self.spotted.add(id(item))
            entry = self.fx.registry.ENTRIES[item['name']]
            if entry['kind'] == 'element':
                item['spot'] = self.engine.remember(('spot', self.engine.span_key(self, item)), lambda: self.fx.spot_for(
                    item['name'], item, [face for f in self.fx.sample_frames(item['f0'], min(item['f1'], self.total))
                                         for face in self.people.faces(self.picture(f))], size, self.plan.get('title_y')))
            elif entry['kind'] == 'motion':
                self.steady(item)

    def steady(self, item):
        """鏡頭動作的幅度：看它開始那一格的臉，整段用同一個。"""
        if id(item) not in self.seeded:
            self.seeded[id(item)] = self.fx.safe_strength(self.fx.registry.ENTRIES[item['name']], float(item.get('strength', 1.0)),
                                                          self.people.faces(self.picture(item['f0'])), (self.composer.width, self.composer.height))

    def video(self, n):
        return self.composer.segments[self.reframe.segment_of(self.composer.segments, n)][2] == 'video'

    def dressed(self, start, stop):
        """原片第 start～stop-1 格，畫好轉場和改臉改人（取景裁切之前）。"""
        fx = self.fx
        frames = (self.film.get(self.index(n)) for n in range(start, stop))
        if any(active(self.moves, n) for n in range(start, stop)):
            anchors = {k: self.film.get(self.index(max(e['f0'] - 1, 0))) for k, e in enumerate(self.moves) if e['f0'] < stop and e['f1'] > start}
            frames = fx.process(frames, self.moves, anchors, self.video, self.people, start)
        if any(active(self.content, n) for n in range(start, stop)):
            frames = fx.process(frames, self.content, {}, self.video, self.people, start)
        return frames

    def run(self, start, stop):
        """逐格交出第 start～stop-1 格。"""
        fx, composer = self.fx, self.composer
        self.prepare(start, stop)
        composer.seek(start)
        pictures = composer.pictures(self.dressed(start, stop), start)
        if any(active(self.items, n) for n in range(start, stop)):
            pictures = fx.process(pictures, self.items, {}, self.video, self.people, start, self.seeded)
        try:
            for n, canvas in enumerate(pictures, start):
                yield n, composer.finish(n, canvas)
        finally:
            if hasattr(pictures, 'close'):
                pictures.close()

    def first_of(self, n):
        """從哪一格開始算才對：跟著東西走的素材要從它出現那一格開始跟。"""
        return min([n, *(o.first for o in self.composer.overlays if o.item.get('follow') and o.first <= n < o.last)])


def routes_of(route):
    return [route['who'], route['range']]


class Engine:
    CALM = 0.5                                                       # 編輯停下來多久才往後算（秒）
    FAR = 300                                                        # 要看的格隔超過這麼多，就分兩次跳著讀
    LOOK = 5                                                         # 每幾格找一次人（和出片的取樣一樣密）
    MANY = 300                                                       # 粗看之後還剩這麼多格以內，就先看仔細再往後算
    SOON = 45                                                        # 字要避開的人：還沒看過的格數在這以內就直接看完，再多就先粗看、停著時再看仔細

    def __init__(self, send):
        import fx
        import person
        self.send, self.people, self.body = send, Known(fx.People()), person.body_finder()
        self.films, self.now, self.view, self.version = OrderedDict(), None, None, 0
        self.at, self.playing, self.held, self.done, self.last = 0, False, False, OrderedDict(), None
        self.seen, self.memory, self.box, self.rough, self.fresh = {}, {}, queue.Queue(), [], 0.0
        self.plan, self.places, self.stood, self.eye = None, None, {}, None
        self.said = False                                           # 上次有沒有跟頁面說「還會再看仔細」；stood＝字要避開的人站在哪，照畫面內容記住

    def remember(self, key, make):
        if key not in self.memory:
            self.memory[key] = make()
        return self.memory[key]

    def span_key(self, view, item):
        spots = [view.film.mark(view.index(f)) for f in self.view_samples(view, item)]
        return json.dumps([{k: v for k, v in item.items() if k not in ('f0', 'f1', 'spot')}, spots, view.plan['ratio'],
                           view.plan.get('title_y')], ensure_ascii=False, sort_keys=True)

    @staticmethod
    def view_samples(view, item):
        return view.fx.sample_frames(item['f0'], min(item['f1'], view.total))

    def size(self, plan):
        """讀片的大小：裁完剛好夠畫布用就好。"""
        import reframe
        sw, sh = plan['canvas']
        width, height = reframe.sound.frame_size({'ratio': plan['ratio'], 'height': plan['height']})
        scale = min(max(width / sw, height / sh), 1.0)
        return max(round(sw * scale / 2) * 2, 2), max(round(sh * scale / 2) * 2, 2)

    def reel(self, plan, size):
        self.now = Reel(plan, size, self.films)
        return self.now

    # 找人：在原檔上取樣、記住，剪接、換比例、鏡像都不用重看，把框搬到新位置就好
    def looks(self, indexes, exact=False):
        """這些格的人都看過了嗎？沒看過的現在看。exact＝放大過的也要在放大後的畫面上真的看一次（出片就是這樣看的）。"""
        indexes, want, self.rough = list(indexes), {}, []
        for index in sorted(set(indexes)):
            row, n, chain = self.now.where(index)
            n, tag = n // self.LOOK * self.LOOK, self.tag(chain)
            if (row['key'], tag, n) in self.seen:
                continue
            if tag and not exact and not self.turned(chain):         # 放大：先換算，畫面馬上出來，等一下再看仔細
                self.rough.append(index)
                chain, tag = [], ''
            if (row['key'], tag, n) not in self.seen:
                want.setdefault((row['key'], tag), (row, chain if tag else [], set()))[2].add(n)
        if want and not exact:
            self.send({'version': self.version, 'note': '第一次看：找人物位置…'})
        done = all([self.scan(row, need, tag, chain, exact) for (_, tag), (row, chain, need) in want.items()])
        if want and not exact:
            self.send({'version': self.version, 'note': ''})
        return done if exact else list(enumerate(indexes))

    def refine(self):
        """換算的先給人看了，現在照出片的方法重新看一次；位置真的不一樣才換掉。中途有新的編輯就放下。"""
        view, rough = self.view, self.rough
        if not self.looks(rough, True):
            self.rough = rough
            return
        self.arrange(view)
        self.last = None
        if self.view.keys != view.keys:
            self.people.jump()
        self.tell()

    def tell(self, **more):
        """告訴伺服器每一格的指紋，還有哪些字和小圖被挪過。"""
        import places
        view, self.said = self.view, bool(self.rough or self.loose())
        self.send({'version': self.version, 'rough': self.said, 'keys': view.keys, 'width': view.composer.width, 'height': view.composer.height,
                   'places': places.moved(self.plan, view.plan), **more})

    # 字、小圖的位置：和出片一樣先過遮擋閘門
    def arrange(self, old=None):
        """照現在這份編輯排好；要避開的人都看過了，字和小圖就直接放到出片會放的位置。"""
        import places
        self.places = None
        self.view = View(self.plan, self, old)
        if self.plan.get('gate'):
            try:
                self.places = places.Places(self.plan, self.view.track)
            except Exception:                                        # 位置算不出來：照編輯裡寫的放，出片時閘門會說原因
                log.exception('字的位置算不出來')
        self.settle(known=True)

    def loose(self):
        """先粗看過、還要再看仔細的那幾組。"""
        return [p for p in self.places.parts if p.state == 'few'] if self.places else []

    def settle(self, start=None, stop=None, known=False, rest=False):
        """start～stop 碰到的字和小圖，放到出片會放的位置。known＝只處理人已經看過的；rest＝把粗看過的看仔細。
        回傳 (看完了嗎, 有沒有換位置)；中途有新消息就先停。"""
        import places
        view = self.view
        now, spans, done = view.plan, [], True
        for part in self.places.parts if self.places else ():
            a, b = part.span()
            if part.state == 'all' or part.state == 'few' and not (known or rest) or rest and part.state != 'few' or start is not None and (b <= start or a >= stop):
                continue
            frames = part.frames(view.total)
            keys = {n: view.clean_key(n) for n in frames}
            new = sum(k not in self.stood for k in keys.values())
            if known and new:
                continue
            state = 'all'
            if new > self.SOON and not rest:
                frames, state = part.frames(view.total, few=True), 'few'
            try:
                if not self.stand(view, frames, keys, rest):
                    done = False
                    break
                size = places.clean_size(view.composer.width, view.composer.height, view.plain())
                window = view.plan['fill'] == 'window' and [view.plan['segments'], view.plan['fx']]
                report = self.remember(('place', json.dumps([part.items, size, window, [[n, keys[n]] for n in frames]], default=str)),
                                       lambda: self.places.judge(part, [{'t': round(n / 30, 3), **self.stood[keys[n]]} for n in frames], size))
            except Exception:                                        # 這一組算不出來：照編輯裡寫的放
                log.exception('字的位置算不出來')
                report = None
            part.state, part.left, fresh = state, new, self.places.put(now, part, report)
            if any(fresh.get(k) != now.get(k) for k in ('fx', 'overlays')) or fresh['caption_y'] != (now.get('caption_y') or {}):
                now = fresh
                spans.append((a, b))
        if spans:
            self.view, self.last = View(now, self, view, spans), None
        return done, bool(spans)

    def stand(self, view, frames, keys, quiet=False):
        """看這幾格的人站在哪裡。有新消息就先停（回 False），看過的都記著。"""
        import places
        want = [n for n in frames if keys[n] not in self.stood]
        if len(want) > 10 and not quiet:
            self.send({'version': self.version, 'note': '看字會不會蓋到人…'})
        for k, n in enumerate(want):
            if k and not self.box.empty():
                return False
            self.eye = self.eye or places.cover_gate.watcher()
            self.stood[keys[n]] = self.eye(places.shrink(view.clean(n), view.plain()))
        if len(want) > 10 and not quiet:
            self.send({'version': self.version, 'note': ''})
        return True

    @staticmethod
    def turned(chain):
        """轉過或上下顛倒的人，偵測器多半認不出來：不能拿正的位置去換算。"""
        return any(r['look'].get('rotate') or r['look'].get('vflip') for r in chain)

    @staticmethod
    def tag(chain):
        """畫面工具會改變「看不看得到人」的部分；只有鏡像的不算，換算就準。"""
        looks = [{k: v for k, v in r['look'].items() if k not in ('reverse', 'marks')} for r in chain]
        return json.dumps(looks, sort_keys=True) if any(set(x) - {'flip'} for x in looks) else ''

    def scan(self, row, need, tag, chain, yielding=False):
        """在這支原檔上看 need 那幾格。yielding＝有新消息就先停（回 False）。隔得遠的分開看，直接跳到那裡，不從片頭讀起（長片才不會等）。"""
        return all(self.scan_run(row, run, tag, chain, yielding) for run in runs(need, self.FAR))

    def scan_run(self, row, need, tag, chain, yielding):
        import clipfx
        import numpy as np
        import reframe
        import segments
        sw, sh = self.now.canvas
        k = min(640 / max(sw, sh), 1.0)
        width, height = round(sw * k / 2) * 2, round(sh * k / 2) * 2
        first, last = min(need), max(need)
        fit = f'scale={width}:{height}' if row['made'] else segments.footage_filter(self.now.canvas, (width, height), row['path'], row.get('fit', ''))
        process = subprocess.Popen(['ffmpeg', '-v', 'error', '-ss', f'{max(first / 30 - 0.004, 0):.3f}', '-i', row['path'], '-vf',
                                    f"{fit},select='not(mod(n\\,{self.LOOK}))'", '-fps_mode', 'passthrough',
                                    '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
        part = lambda box: (box[0] / width, box[1] / height, box[2] / width, box[3] / height)
        try:
            index = first
            while index <= last:
                if yielding and not self.box.empty():
                    return False
                raw = process.stdout.read(width * height * 3)
                if len(raw) < width * height * 3:
                    break
                if index in need:
                    frame = np.frombuffer(raw, np.uint8).reshape(height, width, 3)
                    for step in chain:
                        frame = clipfx.apply(frame, step['look'], (width, height))
                    body = self.body(frame)
                    self.seen[row['key'], tag, index] = [part(box) for box in self.people.people.faces(frame)], part(body) if body else None, reframe.columns(frame)
                index += self.LOOK
        finally:
            process.stdout.close()
            process.kill()
            process.wait(timeout=20)
        return True

    def spotted(self, index):
        """第 index 格的（臉, 身體），套過畫面工具之後的位置。"""
        import clipfx
        row, n, chain = self.now.where(index)
        n = n // self.LOOK * self.LOOK
        exact = self.seen.get((row['key'], self.tag(chain), n))
        faces, body, _ = exact or self.seen.get((row['key'], '', n), ([], None, None))
        w, h = self.now.size
        for r in chain:
            if r['look'] and not (exact and self.tag(chain)):
                faces = [box for box in (clipfx.carry(f, r['look'], w / h) for f in faces) if box]
                body = body and clipfx.carry(body, r['look'], w / h)
        real = lambda box: (box[0] * w, box[1] * h, box[2] * w, box[3] * h)
        return [real(f) for f in faces], tuple(int(v) for v in real(body)) if body else None

    def look_faces(self, index):
        return self.spotted(index)[0]

    def look_body(self, index):
        return self.spotted(index)[1]

    def look_columns(self, index):
        """第 index 格每一直行最亮到多少（認左右補的黑邊）。放大過、還沒重看的先當沒有黑邊。"""
        import numpy as np
        row, n, chain = self.now.where(index)
        seen, width = self.seen.get((row['key'], self.tag(chain), n // self.LOOK * self.LOOK)), self.now.size[0]
        return seen[2][np.arange(width) * len(seen[2]) // width] if seen else np.full(width, 255, np.uint8)

    def take(self, message):
        if 'plan' in message:
            self.version, plan, self.fresh = message['version'], message['plan'], time.time()
            try:
                self.plan = plan
                self.arrange(self.view)
            except Exception as error:                              # 這份編輯看不了：說明原因，等下一份
                log.exception('即時預覽開不起來')
                self.view = None
                return self.send({'version': self.version, 'error': f'{type(error).__name__}: {error}'[:200], 'keys': [], 'width': 0, 'height': 0})
            self.last = None
            self.tell(error='', note='')
        self.at, self.playing = message.get('at', self.at), message.get('playing', self.playing)
        self.held = message.get('hold', self.held)

    def store(self, n, canvas):
        import cv2
        import numpy as np
        ok, data = cv2.imencode('.jpg', np.ascontiguousarray(canvas)[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 86])
        key = self.view.keys[n]
        self.done[key] = len(data)
        drop = []
        while sum(self.done.values()) > KEEP:
            drop.append(self.done.popitem(last=False)[0])
        self.send({'key': key, 'size': len(data), 'drop': drop}, data.tobytes())

    def missing(self):
        """接下來該算哪一段：播放頭起第一個還沒有的；都有了就回 None。"""
        view = self.view
        if view is None or self.held:
            return None
        first, stop = min(self.at, view.total - 1), min(self.at + AHEAD, view.total)
        if self.playing and view.keys[first] not in self.done:      # 播放追上來了：從前面一點開始算，算好時剛好播到
            first = min(first + 10, view.total - 1)
        start = next((n for n in range(first, stop) if view.keys[n] not in self.done), None)
        if start is None and not self.playing:                       # 前面都好了又停著：把附近的也先算好，倒回去播就不用等
            stop = min(self.at + AROUND, view.total)
            start = next((n for n in range(max(self.at - AROUND, 0), stop) if view.keys[n] not in self.done), None)
        if start is None:
            return None
        near = start == self.at and self.last != start - 1           # 剛跳到這裡：先交這一格，馬上看得到
        if self.last == start - 1 and not near:
            return start, min(start + 24, stop)
        begin = view.first_of(start)
        return begin, start + 1 if near else min(start + 24, stop)

    def elsewhere(self, n, stop):
        """播放頭跳到別的地方，而且那裡還沒算好：手上這段先放下。"""
        at = min(self.at, self.view.total - 1)
        return not n - 2 <= at <= stop and self.view.keys[at] not in self.done

    def drain(self, block, wait=None):
        """收頁面的新消息；連續好幾份編輯只算最後一份。wait＝最多等幾秒。"""
        got = []
        try:
            got.append(self.box.get(block=block, timeout=wait))
            while True:
                got.append(self.box.get_nowait())
        except queue.Empty:
            pass
        last = max((i for i, m in enumerate(got) if 'plan' in m), default=-1)
        for i, message in enumerate(got):
            self.take(message if i >= last or 'plan' not in message else {k: v for k, v in message.items() if k not in ('plan', 'version')})
        return bool(got)

    def loop(self):
        while True:
            if self.rough and self.last is not None and self.view and not self.held and not self.playing and self.box.empty():
                self.refine()
            elif self.view and not self.held and not self.playing and self.box.empty() and self.loose() and \
                    self.view.keys[min(self.at, self.view.total - 1)] in self.done and \
                    (sum(p.left for p in self.loose()) <= self.MANY or self.missing() is None):      # 眼前這格有了：把粗看的看仔細；要看很多格就等附近都算好
                if self.settle(rest=True)[1] or self.said != bool(self.loose()):
                    self.tell()
            span = self.missing()
            if self.drain(block=span is None):
                continue
            start, stop = span
            calm = self.fresh + self.CALM - time.time()
            if calm > 0 and not self.playing and start != self.at and self.drain(block=True, wait=calm):
                continue                                            # 正在拉數值：先只顧眼前這一格，停手了才算後面的
            done, changed = self.settle(start, stop)                 # 這幾格的字先放到出片會放的位置，再畫
            if changed or self.said != bool(self.rough or self.loose()):
                self.tell()
            if changed or not done:
                continue
            view, count, begun = self.view, 0, time.time()
            if self.last != start - 1:
                self.people.jump()
            run = view.run(start, stop)
            try:
                for n, canvas in run:
                    self.store(n, canvas)
                    self.last, count = n, count + 1
                    if self.drain(block=False) and (self.view is not view or self.held or self.elsewhere(n, stop)):
                        break
            except Exception as error:
                log.exception('第 %d 格起算不出來', start)
                self.view = None
                self.send({'version': self.version, 'error': f'{type(error).__name__}: {error}'[:200]})
            finally:
                run.close()
            log.info('LIVE %d-%d %d 格 每格 %.0f 毫秒', start, stop, count, (time.time() - begun) / max(count, 1) * 1000)


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    out = os.fdopen(os.dup(1), 'wb')
    os.dup2(2, 1)                                                   # 別的程式印的字不能混進畫面資料
    import registry
    import reframe
    reframe.use_canvas()
    registry.PEEK = True                                            # 看遮罩只在即時預覽這個程式裡有作用

    def send(head, data=b''):
        out.write(json.dumps(head).encode('utf-8') + b'\n' + data)
        out.flush()

    engine = Engine(send)

    def listen():
        for line in sys.stdin.buffer:
            engine.box.put(json.loads(line))
        os._exit(0)                                                 # 伺服器走了就跟著走
    threading.Thread(target=listen, daemon=True).start()
    engine.loop()


if __name__ == '__main__':
    main()
