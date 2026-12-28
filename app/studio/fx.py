"""剪輯台的特效引擎：只負責逐格套用與避開人，特效本身都在 plugins/（登記表見 registry.py）。

特效項目 {name, f0, f1, strength, ...參數}：第 f0..f1-1 格套用（可超出本段，進度仍照整個區間算）。
  轉場：從進場前那一格（anchor）過到目前畫面。
人像：畫面是自己拍的影片、或偵測到臉時，「避開整個人」的畫面特效只套背景（IS-Net 細邊＋PP-HumanSeg 認出每一個人＋臉框）；
  例外是使用者自己點的臉部特效（凸透鏡、搞怪、打碼、好氣色…，cover＝face／matte），它們本來就是要改臉或改人；
  鏡頭動作整個畫面一起動，會讓臉出畫面就自動降幅度；文字與貼紙不蓋臉。沒有人的字卡整個畫面套。
"""
import importlib.util
import os
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'effects'))
sys.path.insert(0, str(HERE.parent / 'canvas'))   # 有些外掛直接用畫布那邊的畫法
import fxlib  # noqa: E402
import inorder  # noqa: E402
import machine  # noqa: E402
import registry  # noqa: E402
from registry import FPS, H, W, Ctx  # noqa: E402,F401

registry.load()

YUNET = (os.environ.get('BEATCUT_YUNET'), str(HERE.parent / 'models' / 'face_detection_yunet_2023mar.onnx'))
ISNET = os.environ.get('BEATCUT_FINE_MODEL', '~/.u2net/isnet-general-use.onnx')      # 選用：邊緣更細、比較慢；沒有就用附的小模型
HUMANSEG = (os.environ.get('BEATCUT_HUMANSEG'), str(HERE.parent / 'models' / 'human_segmentation_pphumanseg_2023mar.onnx'))
ORTSESS = HERE.parent / 'core' / 'ortsess.py'


def kind(name):
    return registry.ENTRIES[name]['kind']


def catalog():
    return registry.catalog()


def templates():
    return [{**t, 'detail': registry.describe(t)} for t in registry.TEMPLATES.values()]


def run_on(session, image, side, scale):
    import cv2
    x = (cv2.resize(image, (side, side)).astype(np.float32) / 255 - 0.5) / scale
    return session.run(None, {session.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0][0]


class People:
    """臉框與整個人的遮罩。模型第一次用到才載入；缺模型就失敗，不默默不避開。"""

    def __init__(self):
        self.detector, self.session, self.humans = None, None, None
        self.points = []                                    # 最近一次偵測的每張臉 5 個點：兩眼、鼻尖、兩嘴角
        self.light, self.light_size = None, None            # 小模型（沒有 IS-Net 才會用到）
        self.lock = threading.Lock()                        # 伺服器同時有好幾個請求：偵測器一次只能給一個人用

    def faces(self, frame):
        with self.lock:
            return self._faces(frame)

    def small(self, frame):
        """沒有 IS-Net 時用隨附的小模型，邊緣再用 OpenCV 沿著畫面本身的線修一次。"""
        with self.lock:
            if self.light is None:
                import smallmodel
                self.light = smallmodel.People()
            if self.light_size not in (None, frame.shape):          # 換了畫面大小：前一格的遮罩不能沿用
                self.light.follow = type(self.light.follow)()
            self.light_size = frame.shape
            return self.light.matte(frame)

    def _faces(self, frame):
        import cv2
        if self.detector is None:
            model = next((p for p in (Path(c).expanduser() for c in YUNET if c) if p.is_file()), None)
            if model is None:
                raise RuntimeError('缺人臉偵測模型 face_detection_yunet_2023mar.onnx')
            self.detector = machine.face_finder(model, (640, 360), 0.8)
        height, width = frame.shape[:2]
        k = 640 / max(width, height)                        # 照原比例縮（16:9＝640×360）；直式硬壓成橫的會認不出臉
        size = (round(width * k), round(height * k))
        self.detector.setInputSize(size)
        found = self.detector.detect(cv2.resize(frame[..., ::-1], size))[1]
        sx, sy = width / size[0], height / size[1]
        self.points = [] if found is None else [[(float(f[4 + 2 * k]) * sx, float(f[5 + 2 * k]) * sy) for k in range(5)]
                                                for f in found]
        return [] if found is None else [(float(f[0]) * sx, float(f[1]) * sy, float(f[0] + f[2]) * sx, float(f[1] + f[3]) * sy)
                                         for f in found]

    def matte(self, frame):
        """整個人的遮罩 0..1：主角用 IS-Net（邊緣細），其他人用 PP-HumanSeg（每個人都認），兩者取大再收緊邊緣。"""
        import cv2
        import backdrop
        plain = backdrop.Backdrop.find(frame)
        if plain is not None and not plain.white:                   # 綠幕、藍幕、粉紅底：直接照底色去背，比模型準
            return plain.alpha(frame)
        if self.session is None and not (Path(ISNET).expanduser().is_file() and importlib.util.find_spec('onnxruntime')):
            return self.small(frame)
        if self.session is None:
            fine = Path(ISNET).expanduser()
            people = next((p for p in (Path(c).expanduser() for c in HUMANSEG if c) if p.is_file()), None)
            if not fine.is_file() or people is None:
                raise RuntimeError(f'缺去背模型 {fine.name} 或 human_segmentation_pphumanseg_2023mar.onnx')
            spec = importlib.util.spec_from_file_location('ortsess', ORTSESS)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.session, self.humans = module.session(str(fine)), module.session(str(people))
        size = (frame.shape[1], frame.shape[0])

        main = run_on(self.session, frame, 1024, 1.0)[0]
        main = (main - main.min()) / (main.max() - main.min() + 1e-8)
        mask = cv2.resize(main, size).astype(np.float32)
        height, width = frame.shape[:2]
        side = min(height, width)
        long = max(height, width)
        for at in sorted({0, (long - side) // 2, long - side}):         # 沿長邊分三塊各認一次，邊上切一半的人才認得
            tall = height > width
            region = (slice(at, at + side), slice(0, side)) if tall else (slice(0, side), slice(at, at + side))
            every = run_on(self.humans, frame[region], 192, 0.5)
            if every.min() < 0 or every.max() > 1:
                every = np.exp(every) / np.exp(every).sum(axis=0)
            part = cv2.resize(every[1].astype(np.float32), (side, side))
            ramp = np.clip(np.arange(side, dtype=np.float32) / 120, 0, 1)    # 分區的內側邊界淡入，免得出現直角缺口
            if tall:
                part = part.copy()
            if at > 0:
                part *= ramp[:, None] if tall else ramp
            if at + side < long:
                part *= ramp[::-1][:, None] if tall else ramp[::-1]
            mask[region] = np.maximum(mask[region], part)
        return np.clip((mask - 0.15) / 0.45, 0, 1)


class Track:
    """臉的位置逐格平滑；偵測閃掉幾格就沿用上一次，免得變形跟著抖、打碼忽然露出來。
    有給畫面時，先看臉上的紋理往哪裡動了多少（光流），照那個移動，偵測只負責慢慢校正：妝貼在臉上，不抖也不慢半拍。"""

    HOLD = 8
    SIDE, TRUST = 640, 0.2                                  # 看紋理用的畫面長邊；偵測每格校正多少

    def __init__(self):
        self.faces, self.gap, self.before = [], 0, None

    def carried(self, frame):
        """上一格的每張臉照紋理移動後在哪；看不出來的是 None。"""
        import cv2
        k = min(self.SIDE / max(frame.shape[:2]), 1.0)
        now = cv2.cvtColor(cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else np.ascontiguousarray(frame), cv2.COLOR_RGB2GRAY)
        old, self.before, out = self.before, now, []
        for face in self.faces:
            out.append(None)
            if old is None or old.shape != now.shape:
                continue
            x0, y0, x1, y1 = (int(v * k) for v in face[:4])
            x0, y0 = max(x0, 0), max(y0, 0)
            patch = old[y0:y1, x0:x1]
            if min(patch.shape) < 16:
                continue
            start = cv2.goodFeaturesToTrack(patch, 80, 0.01, 4)
            if start is None or len(start) < 8:
                continue
            start = start + np.float32((x0, y0))
            moved, ok, _ = cv2.calcOpticalFlowPyrLK(old, now, start, None, winSize=(15, 15), maxLevel=3)
            ok = ok.ravel() == 1
            if ok.sum() < 8:
                continue
            shift, good = cv2.estimateAffinePartial2D(start[ok], moved[ok], method=cv2.RANSAC, ransacReprojThreshold=1.0)
            if shift is None or good.sum() < max(8, 0.4 * ok.sum()) or not 0.8 < np.hypot(shift[0, 0], shift[1, 0]) < 1.25:
                continue
            turn = lambda p: p @ shift[:, :2].T + shift[:, 2] / k
            middle, half = turn((face[:2] + face[2:4]) / 2), (face[2:4] - face[:2]) / 2 * np.hypot(shift[0, 0], shift[1, 0])
            out[-1] = np.concatenate([middle - half, middle + half, turn(face[4:].reshape(5, 2)).ravel()]).astype(np.float32)
        return out

    def update(self, boxes, points, frame=None):
        found = [np.array([*box, *(v for p in pts for v in p)], np.float32) for box, pts in zip(boxes, points)]
        carried = self.carried(frame) if frame is not None and (self.faces or found) else [None] * len(self.faces)
        if not found and self.faces and self.gap < self.HOLD:
            self.gap += 1
            self.faces = [face if new is None else new for face, new in zip(self.faces, carried)]
        else:
            self.gap = 0
            smooth = []
            for now in found:
                middle, width = (now[:2] + now[2:4]) / 2, now[2] - now[0]
                old = [face if new is None else new for face, new in zip(self.faces, carried)]
                far = [float(np.hypot(*((f[:2] + f[2:4]) / 2 - middle))) for f in old]
                n = int(np.argmin(far)) if far else -1
                if n >= 0 and far[n] < width * 0.3:
                    sure = carried[n] is not None and far[n] < width * 0.12
                    now = old[n] + (now - old[n]) * (self.TRUST if sure else 0.5)
                smooth.append(now)
            self.faces = smooth
        return [{'box': tuple(float(v) for v in f[:4]), 'points': f[4:].reshape(5, 2).copy()} for f in self.faces]


def safe_strength(entry, strength, faces, size):
    """鏡頭動作不能讓臉出畫面：超出就逐步降幅度，降到底還不行就回 0（不套）。"""
    for _ in range(8):
        if not faces or entry['safe'](faces, strength, size):
            return strength
        strength *= 0.6
    return 0.0


CONTENT = ('face', 'matte', 'person')        # 改臉、改人背後的效果：要照原畫面的臉做，之後的動作帶著它走


def stage(name):
    """套用順序：改臉改人（打碼最先）→ 轉場 → 鏡頭動作與畫面特效（照清單）→ 文字貼紙。"""
    entry = registry.ENTRIES[name]
    if entry['kind'] == 'transition':
        return 1
    if entry['kind'] == 'element':
        return 3
    if entry.get('scene'):                              # 整個場景重畫（漫畫）：跟鏡頭動作同一層，看裁好的畫面
        return 2
    if entry['cover'] in CONTENT and entry['tab'] != 'motion':          # 追臉推近（motion 分頁）是動作，不算
        return -1 if name == 'face_mosaic' else 0
    return 2


def rest_layer(entry, item, size):
    """文字／貼紙停住時的圖層（讓位和頁面預覽都用這一張，位置才會一樣）。"""
    c = Ctx(dict(item, f0=0, f1=90, anim='none'), 60, 90)          # 停住＝不動的樣子，循環動畫不影響位置
    c.w, c.h = size
    return entry['fn'](c)


def swept_layer(entry, item, size):
    """動作會掃到的整個範圍（避臉、貼邊都用它）：停住的圖層加上進場後每個時間點的透明度取聯集。"""
    shots = [rest_layer(entry, item, size)]
    for i in range(15, 90, 4):
        c = Ctx(dict(item, f0=0, f1=90, tempo=1.0), i, 90)          # 用原速掃完整個循環
        c.w, c.h = size
        shots.append(entry['fn'](c))
    left = min(x for _, x, _ in shots)
    top = min(y for _, _, y in shots)
    right = max(x + layer.shape[1] for layer, x, _ in shots)
    bottom = max(y + layer.shape[0] for layer, _, y in shots)
    swept = np.zeros((bottom - top, right - left, 4), np.uint8)
    for layer, x, y in shots:
        part = swept[y - top:y - top + layer.shape[0], x - left:x - left + layer.shape[1]]
        np.maximum(part, layer, out=part)
    return swept, left, top


def overlap(alpha, face, x, y):
    """圖層放在 (x, y) 時，有多少比例壓在臉上或跑出畫面。"""
    height, width = face.shape
    h, w = alpha.shape
    left, top, right, bottom = max(x, 0), max(y, 0), min(x + w, width), min(y + h, height)
    total = float(alpha.sum()) or 1.0
    if right <= left or bottom <= top:
        return 1.0
    part = alpha[top - y:bottom - y, left - x:right - x]
    return (total - float(part.sum()) + float((part * face[top:bottom, left:right]).sum())) / total


def step_aside(layer, x0, y0, faces, size):
    """文字／貼紙壓到臉就整個挪到臉旁邊（不是挖洞）：回傳位移 (dx, dy)；四周都放不下才留在最不擋的地方。"""
    width, height = size
    alpha = layer[..., 3].astype(np.float32) / 255
    face = fxlib.face_mask((height, width), faces, 1.0, 0.15)
    ys, xs = np.nonzero(face > 0)
    ay, ax = np.nonzero(alpha > 0.02)
    if not len(ys) or not len(ay) or overlap(alpha, face, x0, y0) - overlap(alpha, np.zeros_like(face), x0, y0) <= 0.005:
        return 0, 0
    h, w = alpha.shape
    edge_x = [x0, xs.min() - ax.max() - 1, xs.max() + 1 - ax.min(), -ax.min(), width - 1 - ax.max()]     # 臉左、臉右、貼邊
    edge_y = [y0, ys.min() - ay.max() - 1, ys.max() + 1 - ay.min(), -ay.min(), height - 1 - ay.max()]     # 臉上、臉下、貼邊
    spots = [(int(x), int(y)) for x in edge_x for y in edge_y]
    scored = [(overlap(alpha, face, x, y), np.hypot(x - x0, y - y0), x, y) for x, y in spots]
    clear = [s for s in scored if s[0] <= 0.005]
    best = min(clear, key=lambda s: s[1]) if clear else min(scored)
    return best[2] - x0, best[3] - y0


SPOT_EVERY, SPOT_MOST = 15, 20          # 定位時每半秒看一格，最多看 20 格


def sample_frames(f0, f1):
    """文字／貼紙定位要看哪幾格（出片和頁面預覽要用同一套）。"""
    step = max(SPOT_EVERY, -(-(f1 - f0) // SPOT_MOST))
    return list(range(f0, max(f1, f0 + 1), step))


def spot_for(name, item, faces, size=None, title_y=None):
    """整段期間出現過的臉一起避開，回傳整段固定的位移 [dx, dy]。"""
    if not faces:
        return [0, 0]
    size = size or (W, H)
    entry = registry.ENTRIES[name]
    layer, x0, y0 = swept_layer(entry, item, size)
    if size[1] > size[0] and title_y and entry['tab'] == 'text':      # 直式的字壓到臉：放到使用者在面板上存的高度
        face = fxlib.face_mask((size[1], size[0]), faces, 1.0, 0.15)
        alpha = layer[..., 3].astype(np.float32) / 255
        rows = np.nonzero(alpha.max(axis=1) > 0.15)[0]
        if len(rows) and overlap(alpha, face, x0, y0) - overlap(alpha, np.zeros_like(face), x0, y0) > 0.005:
            y = int(round(title_y * size[1] - (rows[0] + rows[-1]) / 2))
            if overlap(alpha, face, x0, y) - overlap(alpha, np.zeros_like(face), x0, y) <= 0.005:
                return [0, y - y0]                                   # 放不下（臉更高）才退回自己找位置
        else:
            return [0, 0]                                            # 本來就沒壓到臉：照使用者擺的
    if size[1] > size[0]:                               # 直式臉大、上方有留空：連頭髮一起讓開，字不貼著頭
        faces = [(a, b - 0.3 * (d - b), c, d) for a, b, c, d in faces]
    return [int(v) for v in step_aside(layer, x0, y0, list(faces), size)]


def composite(frame, layer, x0, y0, strength, face_mask):
    """把 RGBA 圖層蓋到畫面上（超出畫面的部分裁掉）；臉的地方不蓋。"""
    height, width = frame.shape[:2]
    h, w = layer.shape[:2]
    left, top, right, bottom = max(x0, 0), max(y0, 0), min(x0 + w, width), min(y0 + h, height)
    if right <= left or bottom <= top:
        return frame
    piece = layer[top - y0:bottom - y0, left - x0:right - x0]
    alpha = piece[..., 3].astype(np.float32) / 255 * strength
    if face_mask is not None:
        alpha *= 1 - face_mask[top:bottom, left:right]
    out = frame.copy()
    base = out[top:bottom, left:right].astype(np.float32)
    out[top:bottom, left:right] = np.clip(base + (piece[..., :3] - base) * alpha[..., None], 0, 255).astype(np.uint8)
    return out


def apply_item(frame, item, index, anchor, mask, faces, cache, person=False, marks=()):
    """第 index 格套一個項目。mask＝人的遮罩（None＝畫面裡沒有人要避開）。"""
    entry = registry.ENTRIES[item['name']]
    f0, f1 = item['f0'], item['f1']
    strength = float(item.get('strength', 1.0))
    if entry['kind'] == 'transition':
        t = (index - f0 + 1) / (f1 - f0 + 1)
        return entry['fn'](anchor, frame, t, Ctx(item, index - f0, f1 - f0, t))
    c = Ctx(item, index - f0, f1 - f0)
    c.item = registry.at_time(entry, item, c.t)
    c.w, c.h = frame.shape[1], frame.shape[0]
    if entry['kind'] == 'element':
        layer, x0, y0 = entry['fn'](c)
        spot = item.get('spot')                                     # 出片時分段算圖前就定好的位置
        if spot is None and faces:                                  # 沒先定位：第一次看到臉就定，之後不動
            key = ('spot', id(item))
            if key not in cache:
                cache[key] = spot_for(item['name'], item, faces, (c.w, c.h))
            spot = cache[key]
        if spot:
            x0, y0 = x0 + spot[0], y0 + spot[1]
        face = fxlib.face_mask(frame.shape[:2], faces, 1.0, 0.15) if faces else None
        return composite(frame, layer, x0, y0, strength, face)
    if entry['kind'] == 'motion':
        key = id(item)
        if key not in cache:                                        # 整段用同一個幅度，免得忽大忽小
            cache[key] = safe_strength(entry, strength, faces, (frame.shape[1], frame.shape[0]))
        return entry['fn'](frame, c, cache[key]) if cache[key] else frame
    if entry['cover'] in ('face', 'matte'):     # 效果自己決定改哪裡；強度當幅度用，做半透明混合會讓變形出現疊影
        c.faces, c.mask, c.strength = list(marks), mask, strength
        return entry['fn'](frame, c)
    if entry['cover'] == 'person' and not person:                   # 只動背景的特效：沒有人就不套
        return frame
    out = entry['fn'](frame, c)
    if out is frame:
        return frame
    if mask is None or entry['cover'] == 'whole':
        if strength >= 1:
            return out
        weight = strength
    else:
        weight = (strength * (1 - mask))[..., None]
    return np.clip(frame + (out.astype(np.float32) - frame) * weight, 0, 255).astype(np.uint8)


def needs_mask(entry, item):
    """要不要算整個人的遮罩（IS-Net 慢，只在用得到時算）。"""
    if entry['cover'] == 'face':
        return item.get('target') == 'back'
    return entry['kind'] == 'overlay' and entry['cover'] != 'whole'


def person_mask(matte, frame, faces):
    return np.maximum(matte, fxlib.face_mask(frame.shape[:2], faces, 1.0, 0.15)) if faces else matte


def on_canvas(name):
    """鏡頭動作、畫面特效、文字貼紙：是「畫面上的東西」，換直式／方形時要在裁好的畫面上做，不能先做在 16:9 再裁掉。"""
    return stage(name) >= 2


def content_only(name):
    """改臉、改人背後的效果：畫在原片上（取景要看沒做這些之前的畫面）。"""
    return stage(name) <= 0


def alone(items, active):
    """這一格的特效都不用再看別格或重新認臉：漫畫特效，加上已經定好位置的文字貼紙。這種可以好幾格同時算。"""
    entries = [(registry.ENTRIES[items[i]['name']], items[i]) for i in active]
    return any(e.get('scene') for e, _ in entries) and all(
        e['kind'] == 'element' and item.get('spot') is not None
        or e.get('scene') and e['kind'] == 'overlay' and e['cover'] == 'matte' and e['tab'] != 'motion' for e, item in entries)


def process(frames_in, items, anchors, footage, people=None, start=0, known=None):
    """逐格套用，照順序交出每一格。認臉與去背一格接一格，畫的部分幾格同時算。"""
    return inorder.run(plan_frames(frames_in, items, anchors, footage, people, start, known))


def plan_frames(frames_in, items, anchors, footage, people=None, start=0, known=None):
    """逐格套用。frames_in：畫面的產生器；anchors：{項目索引: 轉場前那一格}。footage＝整段是自己拍的影片。
    順序見 stage()：改臉改人的先做（轉場前那一格也要做），動作和轉場再帶著它走，文字貼紙永遠在最上面。
    只套背景的特效和文字貼紙排在動作之後，臉的位置要照動過的畫面重新認。known＝從中間看起時，先定好的幅度。"""
    people = people or People()
    ordered = sorted(range(len(items)), key=lambda i: stage(items[i]['name']))
    cache, matte, track, before = known if known is not None else {}, None, Track(), {}

    def anchor_for(t, active):
        """轉場前那一格也套上改臉改人的效果（打碼不能在轉場裡露出原臉）。"""
        dress = [i for i in ordered if stage(items[i]['name']) <= 0
                 and (i in active or items[i]['f0'] <= items[t]['f0'] - 1 < items[i]['f1'])]
        out = anchors.get(t)
        if out is None or not dress:
            return out
        if t not in before:
            faces = people.faces(out)
            marks = [{'box': box, 'points': np.array(pts, np.float32)} for box, pts in zip(faces, getattr(people, 'points', []))]
            person = bool(footage or faces)
            mask = person_mask(people.matte(out), out, faces) if person and any(
                needs_mask(registry.ENTRIES[items[i]['name']], items[i]) for i in dress) else None
            before[t] = (faces, marks, mask, person)
        faces, marks, mask, person = before[t]
        for i in dress:
            out = apply_item(out, items[i], items[t]['f0'] - 1, None, mask, faces, cache, person, marks)
        return out

    for index, frame in enumerate(frames_in, start):          # start＝第一張是成片第幾格（版面試看只送一張）
        active = [i for i in ordered if items[i]['f0'] <= index < items[i]['f1']]
        if not active:
            matte, track = None, Track()
            yield frame
            continue
        entries = [registry.ENTRIES[items[i]['name']] for i in active]
        faces = people.faces(frame) if any(e['kind'] != 'transition' for e in entries) else []
        shot = footage(index) if callable(footage) else footage      # 這一格是不是自己拍的影片
        person = bool(shot or faces)
        marks = []
        if any(e['cover'] in ('face', 'matte') for e in entries):
            marks = track.update(faces, getattr(people, 'points', []), frame)
            person = person or bool(marks)
        mask = None
        if person and any(needs_mask(registry.ENTRIES[items[i]['name']], items[i]) for i in active):
            if matte is None or index % 2 == 0 or any(e.get('scene') for e in entries):      # 去背每兩格算一次；漫畫把人剪下來，差一格就露出舊背景，每格都算
                matte = people.matte(frame)
            mask = person_mask(matte, frame, faces)
        if alone(items, active):
            fixed = [dict(m, points=np.array(m['points'], np.float32)) for m in marks]

            def draw(out=frame, index=index, active=active, mask=mask, faces=faces, person=person, marks=fixed):
                for i in active:
                    out = apply_item(out, items[i], index, None, mask, faces, cache, person, marks)
                return out
            yield draw
            continue
        out, moved = frame, False                                   # moved＝畫面裡的人已經不在原來的位置
        now_faces, now_mask, now_person = faces, mask, person
        for i in active:
            name = items[i]['name']
            entry = registry.ENTRIES[name]
            if moved and (entry['kind'] == 'element' or entry.get('scene') or (entry['kind'] == 'overlay' and entry['cover'] == 'background')):
                now_faces = people.faces(out)
                now_person = bool(shot or now_faces)
                now_mask = person_mask(people.matte(out), out, now_faces) if now_person and needs_mask(entry, items[i]) else None
                if entry.get('scene'):
                    marks = [{'box': box, 'points': np.array(pts, np.float32)} for box, pts in zip(now_faces, getattr(people, 'points', []))]
                moved = False
            anchor = anchor_for(i, active) if entry['kind'] == 'transition' else None
            was = out
            out = apply_item(out, items[i], index, anchor, now_mask, now_faces, cache, now_person, marks)
            if out is not was and (entry['kind'] in ('motion', 'transition') or entry['tab'] == 'motion' or entry['cover'] == 'whole'
                                   and entry['kind'] == 'overlay'):
                moved = True
        yield out


THUMB_FRAMES = 16


def sample_face():
    """臉部特效縮圖用的自畫人像：回傳 (圖, 人的遮罩, 臉的位置)。"""
    import cv2
    img = sample_picture()
    mask = np.zeros(img.shape[:2], np.uint8)
    for target, skin, shirt in ((img, (236, 190, 160), (60, 70, 110)), (mask, 255, 255)):
        cv2.ellipse(target, (320, 372), (170, 130), 0, 0, 360, shirt, -1, cv2.LINE_AA)
        cv2.ellipse(target, (320, 165), (82, 106), 0, 0, 360, skin, -1, cv2.LINE_AA)
    cv2.ellipse(img, (320, 98), (90, 52), 0, 180, 360, (60, 40, 34), -1, cv2.LINE_AA)
    for x in (292, 348):
        cv2.ellipse(img, (x, 150), (16, 9), 0, 0, 360, (255, 255, 255), -1, cv2.LINE_AA)
        cv2.circle(img, (x, 150), 7, (40, 30, 30), -1, cv2.LINE_AA)
        cv2.ellipse(img, (x, 133), (18, 5), 0, 180, 360, (70, 46, 40), 3, cv2.LINE_AA)
    cv2.ellipse(img, (320, 188), (9, 6), 0, 0, 180, (190, 130, 110), 3, cv2.LINE_AA)
    cv2.ellipse(img, (320, 220), (26, 11), 0, 0, 180, (170, 60, 70), -1, cv2.LINE_AA)
    points = np.array([(292, 150), (348, 150), (320, 186), (295, 221), (345, 221)], np.float32)
    return img, mask.astype(np.float32) / 255, [{'box': (240.0, 62.0, 400.0, 268.0), 'points': points}]


def sample_picture(second=False):
    """縮圖用的自畫風景（不用任何外來素材）。second＝轉場要換過去的那一張。"""
    import cv2
    sky = ((30, 60, 130), (120, 180, 230)) if not second else ((120, 40, 60), (245, 170, 90))
    ramp = np.linspace(0, 1, 360, dtype=np.float32)[:, None, None]
    img = np.ascontiguousarray((np.array(sky[0]) * (1 - ramp) + np.array(sky[1]) * ramp).astype(np.uint8).repeat(640, axis=1))
    cv2.circle(img, (470 if not second else 170, 110), 58, (255, 244, 200), -1, cv2.LINE_AA)
    hills = [[0, 300], [150, 170], [290, 290], [420, 150], [640, 300], [640, 360], [0, 360]]
    if second:
        hills = [[0, 250], [180, 290], [360, 180], [520, 280], [640, 210], [640, 360], [0, 360]]
    cv2.fillPoly(img, [np.array(hills, np.int32)], (38, 96, 72) if not second else (80, 40, 90), cv2.LINE_AA)
    for x in range(0, 641, 64):
        cv2.line(img, (x, 318), (x * 2 - 320, 360), (190, 230, 200), 2, cv2.LINE_AA)
    cv2.line(img, (0, 318), (640, 318), (190, 230, 200), 2, cv2.LINE_AA)
    cv2.putText(img, 'B' if second else 'A', (250, 245), cv2.FONT_HERSHEY_DUPLEX, 5.0, (255, 255, 255), 12, cv2.LINE_AA)
    return img


def thumb_frames(name):
    """縮圖的 THUMB_FRAMES 格。"""
    entry = registry.ENTRIES[name]
    a, b = sample_picture(), sample_picture(True)
    n, frames = THUMB_FRAMES, []
    for i in range(n):
        if entry['kind'] == 'transition':
            t = min(max((i - 2) / (n - 5), 0.0), 1.0)
            frames.append(entry['fn'](a, b, t, Ctx({'name': name}, i, n, t)))
            continue
        item = dict(entry['thumb_fields'], name=name, f0=0, f1=n * 3 if entry['hold'] else n * 2, strength=1.0)
        if entry['kind'] == 'element':
            item.update(f0=0, f1=n * 2)
        elif entry['hold'] and i < n // 4:                      # 持續型先給原圖，再出現效果
            frames.append(a)
            continue
        step = i * (item['f1'] - 1) // (n - 1)
        frames.append(apply_item(a, item, step, None, None, [], {}, True))
    return a, frames


@lru_cache(maxsize=None)
def thumb(name):
    """特效的動態縮圖：橫向長條 JPEG，第 0 格是靜止封面，後面 THUMB_FRAMES 格是動畫。"""
    import cv2
    if name not in registry.ENTRIES:
        raise ValueError(f'沒有這個特效：{name}')
    entry = registry.ENTRIES[name]
    if entry['cover'] in ('face', 'matte'):
        a, mask, marks = sample_face()
        item = dict(entry['thumb_fields'], name=name, f0=0, f1=THUMB_FRAMES * 2, strength=1.0)
        frames = [a if i < 3 else apply_item(a, item, i * 2, None, mask, [], {}, True, marks) for i in range(THUMB_FRAMES)]
    elif entry['cover'] == 'person':                            # 只動背景：用中間一塊當「人」示範
        a = sample_picture()
        mask = np.zeros(a.shape[:2], np.float32)
        cv2.ellipse(mask, (320, 250), (95, 140), 0, 0, 360, 1.0, -1)
        item = {'name': name, 'f0': 0, 'f1': THUMB_FRAMES, 'strength': 1.0}
        frames = [a if i < 4 else apply_item(a, item, i, None, mask, [], {}, True) for i in range(THUMB_FRAMES)]
    else:
        a, frames = thumb_frames(name)
    change = [float(np.abs(f.astype(np.int16) - a).mean()) for f in frames]
    middle = entry['kind'] in ('transition', 'element') or max(change) > 90      # 整片黑白的（淡入淡出）封面用中間那格
    poster = frames[len(frames) // 2] if middle else frames[int(np.argmax(change))]
    strip = np.hstack([cv2.resize(f, (160, 90), interpolation=cv2.INTER_AREA) for f in [poster, *frames]])
    ok, data = cv2.imencode('.jpg', strip[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 82])
    if not ok:
        raise RuntimeError('縮圖編碼失敗')
    return data.tobytes()


_watcher = People()


@lru_cache(maxsize=200)
def faces_at(path, mtime, seconds, size=None):
    """那支影片第 seconds 秒畫面上的臉（頁面預覽文字讓位用）；mtime 只為了影片重建後不拿舊結果。"""
    w, h = size or (W, H)
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{max(seconds - 0.004, 0):.3f}', '-i', path, '-frames:v', '1',
                          '-vf', f'scale={w}:{h}', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True, timeout=30).stdout
    if len(raw) < w * h * 3:
        return ()
    return tuple(_watcher.faces(np.frombuffer(raw, np.uint8, w * h * 3).reshape(h, w, 3)))


def on_page(box, size):
    """畫布上的框換成頁面用的座標（頁面一律把預覽框當 1920×1080）。"""
    kx, ky = W / size[0], H / size[1]
    return box if kx == ky == 1 else [round(box[0] * kx), round(box[1] * ky), round(box[2] * kx), round(box[3] * ky)]


def element_image(name, item, faces=(), size=None, title_y=None):
    """文字／貼紙停住時的樣子（頁面即時預覽、拖位置用）：回傳 (PNG 位元組, [x0, y0, x1, y1])。
    faces＝那一格畫面上的臉：和出片用同一套讓位，看到哪裡就出在哪裡。size＝出片的畫布（直式的字比較大、位置也不同）。"""
    import cv2
    size = size or (W, H)
    entry = registry.ENTRIES.get(name)
    if entry is None or entry['kind'] != 'element':
        raise ValueError(f'這個不是文字或貼紙：{name}')
    item = dict(registry.clean_fields(entry, item), name=name, f0=0, f1=90)
    layer, x0, y0 = rest_layer(entry, item, size)
    dx, dy = spot_for(name, item, faces, size, title_y)
    x0, y0 = x0 + dx, y0 + dy
    ok, data = cv2.imencode('.png', cv2.cvtColor(layer, cv2.COLOR_RGBA2BGRA))
    if not ok:
        raise RuntimeError('圖層編碼失敗')
    return data.tobytes(), on_page([x0, y0, x0 + layer.shape[1], y0 + layer.shape[0]], size)


PLAY_FPS, PLAY_SECONDS, PLAY_SCALE, PLAY_COLS = 15, 4.0, 0.5, 6


def element_strip(name, item, seconds, faces=(), size=None, title_y=None):
    """文字／貼紙動起來的樣子（頁面播放時逐格換）：和出片同一個畫法，前 PLAY_SECONDS 秒、每秒 PLAY_FPS 格排成一張圖。
    回傳 (PNG 位元組, {box, cols, rows, frames, fps})。"""
    import cv2
    entry = registry.ENTRIES.get(name)
    if entry is None or entry['kind'] != 'element':
        raise ValueError(f'這個不是文字或貼紙：{name}')
    canvas_size = size or (W, H)
    length = max(int(round(float(seconds) * FPS)), 2)
    item = dict(registry.clean_fields(entry, item), name=name, f0=0, f1=length)
    dx, dy = spot_for(name, item, faces, canvas_size, title_y)
    count = max(int(min(length / FPS, PLAY_SECONDS) * PLAY_FPS), 1)
    shots = []
    for i in range(count):
        c = Ctx(item, min(int(round(i * FPS / PLAY_FPS)), length - 1), length)
        c.w, c.h = canvas_size
        shots.append(entry['fn'](c))
    left = min(x for _, x, _ in shots)
    top = min(y for _, _, y in shots)
    right = max(x + layer.shape[1] for layer, x, _ in shots)
    bottom = max(y + layer.shape[0] for layer, _, y in shots)
    wide, tall = right - left, bottom - top
    size = (max(int(wide * PLAY_SCALE), 2), max(int(tall * PLAY_SCALE), 2))
    cols = min(PLAY_COLS, count)
    rows = (count + cols - 1) // cols
    sheet = np.zeros((rows * size[1], cols * size[0], 4), np.uint8)
    for i, (layer, x, y) in enumerate(shots):
        canvas = np.zeros((tall, wide, 4), np.uint8)
        canvas[y - top:y - top + layer.shape[0], x - left:x - left + layer.shape[1]] = layer
        r, c = divmod(i, cols)
        sheet[r * size[1]:(r + 1) * size[1], c * size[0]:(c + 1) * size[0]] = cv2.resize(canvas, size, interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode('.png', cv2.cvtColor(sheet, cv2.COLOR_RGBA2BGRA))
    if not ok:
        raise RuntimeError('動畫圖層編碼失敗')
    box = on_page([left + dx, top + dy, right + dx, bottom + dy], canvas_size)
    return data.tobytes(), {'box': box, 'cols': cols, 'rows': rows, 'frames': count, 'fps': PLAY_FPS}


def element_shift(name, item, faces, size=None, title_y=None):
    """讓位挪了多少（畫面比例）：頁面拖曳要從看到的位置算起。"""
    entry = registry.ENTRIES[name]
    size = size or (W, H)
    dx, dy = spot_for(name, dict(registry.clean_fields(entry, item), name=name), faces, size, title_y)
    return [dx / size[0], dy / size[1]]


def use_canvas(width, height):
    """分段出片的畫布大小（segments.py 開工時設一次）。沒設＝1920×1080。"""
    global W, H
    W, H = int(width), int(height)


def read_frames(path, count=None, start=0):
    """影片的第 start 格起，逐格給 RGB 陣列。"""
    command = ['ffmpeg', '-v', 'error', '-i', str(path)]
    if start:
        command += ['-vf', f'select=gte(n\\,{start}),setpts=N/{FPS}/TB']
    if count is not None:
        command += ['-frames:v', str(count)]
    command += ['-fps_mode', 'passthrough', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']          # 有幾格給幾格，不照格率補或丟
    process_ = subprocess.Popen(command, stdout=subprocess.PIPE)
    size, seen = W * H * 3, 0
    try:
        while count is None or seen < count:
            raw = process_.stdout.read(size)
            if len(raw) < size:
                break
            seen += 1
            yield np.frombuffer(raw, np.uint8).reshape(H, W, 3)
    finally:
        process_.stdout.close()
        process_.kill()
        process_.wait()


def grab(path, index):
    frame = next(read_frames(path, 1, index), None)
    if frame is None:
        raise RuntimeError(f'{Path(path).name} 沒有第 {index} 格')
    return frame


def render(source, out, items, anchors, footage, encode):
    """source（畫布大小、30fps）逐格套特效，寫成 out（只有畫面）。"""
    encoder = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
                                '-r', str(FPS), '-i', '-', *encode, str(out)], stdin=subprocess.PIPE)
    try:
        for frame in process(read_frames(source), items, anchors, footage):
            encoder.stdin.write(np.ascontiguousarray(frame).tobytes())
        encoder.stdin.close()
        if encoder.wait(timeout=1800):
            raise RuntimeError('特效編碼失敗')
    finally:
        if encoder.poll() is None:
            encoder.kill()
