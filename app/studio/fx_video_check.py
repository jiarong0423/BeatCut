"""每一個特效、轉場、文字貼紙、鏡頭動作都實際套到一支影片上，逐格檢查，再把結果編成一支影片讀回來驗。

走的是出片同一條路：ffmpeg 解碼（fx.read_frames）→ fx.process 逐格套 → ffmpeg 編碼 → ffprobe 讀回格數。
預設來源＝自己畫的兩個鏡頭（A 有一個自畫人像，B 是另一個景），人的位置直接給（不靠模型，結果每次一樣）。
--source 換成真的影片時，臉與去背用真的模型（慢很多、吃記憶體，照重工作規則先評估）。

每個項目一小段 CLIP 格：前 LEAD 格不套、中間套、後面不套。檢查：
  1 不出錯；2 每格大小與型別不變；3 沒套的那幾格和來源一模一樣；4 套的那幾格看得到變化；
  5 套完不是整片同一個顏色（轉場除外：閃白、淡黑本來就會）；6 文字貼紙不蓋臉；7 沒改到傳進去的畫面。
用法：python3 -B fx_video_check.py --out <資料夾> [--kind overlay|motion|transition|element] [--only 代號,代號] [--limit N]
結束碼：0＝全過；1＝有項目沒過（清單在 report_<kind>.json）。
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fx  # noqa: E402
import registry  # noqa: E402

W, H, FPS = registry.W, registry.H, registry.FPS
CLIP, LEAD, TAIL = 24, 6, 6                 # 每個項目 24 格：6 格原樣、12 格套用、6 格原樣
CUT = 12                                    # 來源在第 12 格換鏡頭（轉場從這裡開始）
SEEN = 0.2                                  # 平均每個像素差這麼多才算「看得到」
SPOTS = 0.0005                              # 或者有這個比例的像素差超過 12（光塵、火花這種只有幾個亮點的）
FLAT = 1.0                                  # 整格的標準差低於這個＝整片同一個顏色
FACE_PAD = 0.0


def scenes():
    """兩個自畫鏡頭（1920×1080）、A 的人像遮罩、臉框與五個點。"""
    import cv2
    small, mask, marks = fx.sample_face()
    k = W / small.shape[1]
    a = cv2.resize(small, (W, H), interpolation=cv2.INTER_CUBIC)
    b = cv2.resize(fx.sample_picture(True), (W, H), interpolation=cv2.INTER_CUBIC)
    matte = cv2.resize(mask, (W, H))
    box = tuple(float(v * k) for v in marks[0]['box'])
    points = [(float(x * k), float(y * k)) for x, y in marks[0]['points']]
    return a, b, matte, box, points


class Drawn:
    """自畫來源的人：位置是畫的時候就知道的，不用模型認。B 鏡頭沒有人。"""

    def __init__(self, a, matte, box, points):
        self.a, self.mask, self.box, self.pts = a, matte, box, points
        self.points = []

    def has_person(self, frame):
        x0, y0, x1, y1 = (int(v) for v in self.box)
        return float(np.abs(frame[y0:y1:8, x0:x1:8].astype(int) - self.a[y0:y1:8, x0:x1:8]).mean()) < 12

    def faces(self, frame):
        seen = self.has_person(frame)
        self.points = [self.pts] if seen else []
        return [self.box] if seen else []

    def matte(self, frame):
        return self.mask if self.has_person(frame) else np.zeros((H, W), np.float32)


def write_source(path, a, b):
    """來源影片：前 CUT 格是 A、後面是 B；每格右上角有一條會動的橫條，確定格與格不一樣。"""
    encoder = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS),
                                '-i', '-', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '12', '-pix_fmt', 'yuv420p', str(path)],
                               stdin=subprocess.PIPE)
    for i in range(CLIP):
        frame = (a if i < CUT else b).copy()
        frame[40:60, 1500 + i * 12:1560 + i * 12] = (255, 255, 255)
        encoder.stdin.write(frame.tobytes())
    encoder.stdin.close()
    if encoder.wait():
        raise RuntimeError('來源影片編碼失敗')


def item_for(key, entry):
    if entry['kind'] == 'transition':
        return {'name': key, 'f0': CUT, 'f1': CLIP - TAIL, 'strength': 1.0}
    return {'name': key, 'f0': LEAD, 'f1': CLIP - TAIL, 'strength': 1.0}


def needs_person(entry):
    return entry['cover'] in ('face', 'matte', 'person')


def check_one(key, entry, source, people, drawn, face_box):
    """回傳 (問題清單, 輸出的畫面們, 量到的數字)。"""
    item = item_for(key, entry)
    frames = [f.copy() for f in fx.read_frames(source, CLIP)]
    if len(frames) != CLIP:
        return [f'來源只讀到 {len(frames)} 格'], [], {}
    for f in frames:
        f.setflags(write=False)
    keep = [f.copy() for f in frames]
    anchors = {0: frames[item['f0'] - 1]} if entry['kind'] == 'transition' else {}
    problems, outs = [], []
    try:
        outs = list(fx.process(iter(frames), [item], anchors, lambda i: i < CUT if drawn else True, people))
    except Exception as error:  # 任何外掛錯都要記下來，不能讓整批停掉
        return [f'出錯 {type(error).__name__}: {error}'], [], {}
    if len(outs) != CLIP:
        problems.append(f'輸出 {len(outs)} 格，應該 {CLIP} 格')
        return problems, outs, {}
    inside, flat, spots = [], 0, 0.0
    for i, (out, src) in enumerate(zip(outs, keep)):
        if out.shape != (H, W, 3) or out.dtype != np.uint8:
            problems.append(f'第 {i} 格大小或型別不對 {out.shape} {out.dtype}')
            return problems, outs, {}
        if not np.array_equal(frames[i], src):
            problems.append(f'第 {i} 格的來源被改掉了')
        gap = np.abs(out[::4, ::4].astype(np.int16) - src[::4, ::4])
        diff = float(gap.mean())
        if item['f0'] <= i < item['f1']:
            inside.append(diff)
            spots = max(spots, float((gap.max(axis=2) > 12).mean()))
            if float(out[::4, ::4].std()) < FLAT:
                flat += 1
            if entry['kind'] == 'element' and face_box and i < CUT:
                x0, y0, x1, y1 = (int(v) for v in face_box)
                cx, cy, rx, ry = (x0 + x1) // 2, (y0 + y1) // 2, (x1 - x0) // 4, (y1 - y0) // 4     # 臉的正中間一塊
                if np.abs(out[cy - ry:cy + ry, cx - rx:cx + rx].astype(np.int16) - src[cy - ry:cy + ry, cx - rx:cx + rx]).max() > 1:
                    problems.append(f'第 {i} 格蓋到臉')
        elif diff > 0:
            problems.append(f'第 {i} 格不該套卻變了（差 {diff:.3f}）')
    seen = max(inside) if inside else 0.0
    if seen < SEEN and spots < SPOTS:
        problems.append(f'套了看不出變化（最大差 {seen:.3f}、亮點比例 {spots:.5f}）')
    if entry['kind'] != 'transition' and flat == len(inside):
        problems.append('套用的每一格都是整片同一個顏色')
    return problems, outs, {'seen': round(seen, 2), 'spots': round(spots, 5), 'flat': flat}


def label(frame, text, ok):
    import cv2
    small = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)
    cv2.rectangle(small, (0, 500), (960, 540), (0, 0, 0), -1)
    cv2.putText(small, text, (12, 528), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (120, 255, 140) if ok else (255, 90, 90), 2, cv2.LINE_AA)
    return small


def probe_frames(path):
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_frames', '-show_entries',
                          'stream=nb_read_frames,width,height', '-of', 'json', str(path)], capture_output=True, text=True, check=True)
    stream = json.loads(out.stdout)['streams'][0]
    return int(stream['nb_read_frames']), stream['width'], stream['height']


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--out', required=True)
    parser.add_argument('--kind', choices=registry.KINDS)
    parser.add_argument('--only', default='')
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--source', help='換成真的影片（1920×1080／30fps，至少 24 格）；臉與去背用真的模型')
    args = parser.parse_args()
    out = Path(args.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    if registry.FAILED:
        print('ERROR 外掛載入失敗：', registry.FAILED)
        return 1
    a, b, matte, box, points = scenes()
    if args.source:
        source, people, drawn, face_box = Path(args.source).expanduser(), fx.People(), False, None
    else:
        source = out / 'source.mp4'
        write_source(source, a, b)
        first = next(fx.read_frames(source, 1))
        people, drawn, face_box = Drawn(first, matte, box, points), True, box
    only = [k for k in args.only.split(',') if k]
    keys = [k for k, e in registry.ENTRIES.items() if (not args.kind or e['kind'] == args.kind) and (not only or k in only)]
    if args.limit:
        keys = keys[:args.limit]
    tag = args.kind or 'all'
    reel = out / f'reel_{tag}.mp4'
    encoder = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '960x540', '-r', str(FPS),
                                '-i', '-', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p', str(reel)],
                               stdin=subprocess.PIPE)
    rows, written, began = [], 0, time.time()
    for n, key in enumerate(keys):
        entry = registry.ENTRIES[key]
        problems, outs, numbers = check_one(key, entry, source, people, drawn, face_box)
        ok = not problems
        rows.append({'key': key, 'name': entry['name'], 'kind': entry['kind'], 'tab': entry['tab'], 'group': entry['group'],
                     'cover': entry['cover'], 'ok': ok, 'problems': problems, 'at': round(written / FPS, 2), **numbers})
        for frame in outs if len(outs) == CLIP else []:
            encoder.stdin.write(label(frame, f'{n + 1}/{len(keys)} {key}', ok).tobytes())
            written += 1
        if not ok:
            print('FAIL', key, entry['name'], '；'.join(problems), flush=True)
    encoder.stdin.close()
    encoded = encoder.wait() == 0
    got = probe_frames(reel) if encoded and written else (0, 0, 0)
    video_ok = encoded and got == (written, 960, 540)
    bad = [r for r in rows if not r['ok']]
    report = {'kind': tag, 'source': 'drawn' if drawn else str(source), 'total': len(rows), 'passed': len(rows) - len(bad),
              'failed': [r['key'] for r in bad], 'reel': reel.name, 'reel_frames_written': written, 'reel_frames_read_back': got[0],
              'reel_ok': video_ok, 'seconds': round(time.time() - began, 1), 'rows': rows}
    (out / f'report_{tag}.json').write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(f"FX_VIDEO_CHECK {tag} total={len(rows)} passed={len(rows) - len(bad)} failed={len(bad)} "
          f"reel={written}/{got[0]} reel_ok={video_ok} seconds={report['seconds']}")
    return 0 if not bad and video_ok else 1


if __name__ == '__main__':
    sys.exit(main())
