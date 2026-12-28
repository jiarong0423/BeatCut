#!/usr/bin/env python3
"""字卡影片：一句一張卡。從逐鏡稿算出時間軸，畫出每一格，配上口白和音效。

畫面是 1920×1080；別的比例由 app/studio/reframe.py 重新排版。
哪一種句子用哪一種卡、怎麼進場、出什麼聲音，都寫在 rank_data/routes.json。

用法：film_cards.py remix <spec.json> <job.json> <原片> <輸出.mp4>     只重做聲音，畫面原封不動
"""
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'effects'))
import fxlib  # noqa: E402
import own_fx  # noqa: E402
import own_sfx  # noqa: E402
import rank_cards as rc  # noqa: E402
from film_kit import FPS, H, PAPER, W, Pen, clamp, ease, font  # noqa: E402

SR = 48000
LEAD, TAIL = 0.10, 0.20  # 口白比畫面晚開始、早結束幾秒
MIN_SECONDS = 2.4        # 一張卡最少停多久
END_HOLD = 2.4           # 最後一張多停多久
CENTER = (960, 498)      # 推近的中心點
VOICE_DB = -18.0
FADE_FRAMES = 8
SOUND_BEATS = 4          # 次要音效彼此至少相隔幾拍
COUNT_BEATS = 3          # 數字往上跳幾拍後定住
LAND_BEATS = 2           # 名次卡出現後幾拍定住（重拍、撞擊音、閃光都在這一拍）
ZOOM_CAP = {'pan': 1.055}  # 加上拍點推一下之後的倍率上限（其餘 1.06），字不出框
FLASH_FRAMES = 5
SUB_TOP, BAR = 900, 8    # 轉場只動中間畫面區：下面的字幕帶、上面的進度線保持當前這一鏡
SUB_Y, NOTE_Y, SUB_SIZE, SUB_LIMIT = 956, 1044, 62, 1700


# ---------- 時間軸 ----------

def read_audio(path, tempo=1.0):
    command = ['ffmpeg', '-v', 'error', '-i', str(path)]
    if tempo != 1.0:
        command += ['-af', f'atempo={tempo:.4f}']
    command += ['-ac', '1', '-ar', str(SR), '-f', 'f32le', '-']
    raw = subprocess.run(command, capture_output=True, check=True, timeout=300).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def trim(piece, floor=0.008, pad=0.03):
    loud = np.flatnonzero(np.abs(piece) > floor)
    if not len(loud):
        return piece
    margin = int(pad * SR)
    return piece[max(loud[0] - margin, 0):loud[-1] + margin]


def build_timeline(spec, job, fake=False):
    """每一鏡的長度＝口白長度進位到整拍。fake＝還沒有口白時當成 0 秒。回傳 (逐鏡表, {鏡號: 口白})。"""
    beat = spec['beat']
    shots, voices, start = [], {}, 0
    for shot in spec['shots']:
        path, length = Path(job['voice']) / f"{shot['id']}.wav", 0.0
        if path.exists():
            voices[shot['id']] = trim(read_audio(path, tempo=job.get('voice_tempo', 1.0)))
            length = len(voices[shot['id']]) / SR
        elif not fake:
            raise ValueError(f'缺口白 {path}')
        beats = max(math.ceil((LEAD + length + TAIL) / beat - 1e-6), math.ceil(MIN_SECONDS / beat - 0.3)) + shot.get('hold', 0)
        card = rc.table()['music']['bar'] if shots and shots[-1]['chapter'] != shot['chapter'] else 0
        start += card                               # 章節卡走完，這一鏡的畫面、口白才開始
        shots.append({**shot, 'start_beat': start, 'beats': beats, 'speech': length, 'card_beats': card})
        start += beats
    shots[-1]['beats'] += math.ceil(END_HOLD / beat - 0.3)
    for shot in shots:
        shot['frame0'] = round(shot['start_beat'] * beat * FPS)
        shot['frames'] = round((shot['start_beat'] + shot['beats']) * beat * FPS) - shot['frame0']
        shot['seconds'] = shot['frames'] / FPS
        shot['card_frames'] = shot['frame0'] - round((shot['start_beat'] - shot['card_beats']) * beat * FPS)
        shot['accent_frame'] = accent(shot, beat)
        shot['zoom'], shot['punch'] = [(0, 1.0), (1, 1.0)], False      # 推近在畫面層做（routes.json 的 camera）
    return shots, voices


def accent(shot, beat):
    """重點詞落在這一鏡的第幾格（吸到拍點）。"""
    at = shot['sub'].find(shot['hit']) if shot['hit'] else -1
    fraction = at / max(len(shot['sub']), 1) if at >= 0 else 0.5
    number = min(max(int(round((LEAD + shot['speech'] * fraction) / beat)), 2), shot['beats'] - 2)
    return round((shot['start_beat'] + number) * beat * FPS) - shot['frame0']


# ---------- 畫面 ----------

def zoom_at(shot, index):
    u = index / max(shot['frames'] - 1, 1)
    points = shot['zoom']
    value = points[0][1]
    for (a, za), (b, zb) in zip(points, points[1:]):
        if u >= a:
            value = zb if b <= a else za + (zb - za) * clamp((u - a) / (b - a))
    return value


def camera(image, scale, z):
    """整個舞台以 CENTER 為軸縮放 z（≤1，不裁到任何字）。回傳 1920×1080。"""
    cx, cy = CENTER
    box = [cx - cx / z, cy - cy / z, cx + (W - cx) / z, cy + (H - cy) / z]
    padx = math.ceil(max(0.0, -box[0], box[2] - W))
    pady = math.ceil(max(0.0, -box[1], box[3] - H))
    if padx or pady:
        canvas = Image.new('RGB', ((W + 2 * padx) * scale, (H + 2 * pady) * scale), PAPER)
        canvas.paste(image, (padx * scale, pady * scale))
        image = canvas
    return image.resize((W, H), Image.BICUBIC, box=((box[0] + padx) * scale, (box[1] + pady) * scale,
                                                    (box[2] + padx) * scale, (box[3] + pady) * scale))


def zoomed(box, z):
    cx, cy = CENTER
    return (cx + (box[0] - cx) * z, cy + (box[1] - cy) * z, cx + (box[2] - cx) * z, cy + (box[3] - cy) * z)


def times_of(data, shot, beat):
    """這一鏡每一項出現的鏡內秒數（吸到拍點）。"""
    return rc.beats(data[shot['id']], shot['seconds'], shot['sub'], shot['speech'], beat, shot['start_beat'] * beat,
                    shot.get('voiced'))


def mood_of(card):
    return rc.table()['moods'][rc.route(card)['mood']]


def pulse(z, seconds, beat, mood, move):
    """在拍上推一下再彈回（seconds＝整片時間）；「緊」不推。"""
    if not mood['pulse']:
        return z
    period = beat * mood['every']
    since = (seconds + 0.5 / FPS) % period
    return min(z * (1 + mood['pulse'] * math.exp(-since * FPS / 4)), max(ZOOM_CAP.get(move, 1.06), z))


def effects(image, names, ages, beat, seed=0):
    """照標籤套特效（專案的 fxlib）；ages＝各特效距離起點幾秒，超過長度就不動畫面。"""
    frame = None
    for name, age in zip(names, ages):
        spec = rc.table()['fx'][name]
        length = spec['beats'] * beat
        if not 0 <= age < length:
            continue
        if frame is None:
            frame = np.asarray(image).copy()
        params = {key: tuple(value) if isinstance(value, list) else value for key, value in spec['params'].items()}
        if name == 'particles':
            params['seed'] = seed
        frame = fxlib.apply(name, frame, age / length, params)
    return image if frame is None else Image.fromarray(frame)


def fx_ages(card, t, times, beat):
    """每個特效的起點：數字卡的光條等數字定住才亮，其他從第一項出現算起。"""
    names = rc.route(card)['fx']
    landed = times[0] + COUNT_BEATS * beat if card.get('count') else times[0]
    return names, [t - (landed if name == 'light_streak' else times[0]) for name in names]


def gold_words(data, shot, seconds, beat):
    """這一刻字幕裡該亮金色的詞：對應素材已經出現的 cue。回傳 None＝這張卡沒有任何 cue（沿用原本的重點詞）。"""
    card = data[shot['id']]
    items = rc.items_of(card)
    cues = [item.get('cue') if isinstance(item, dict) else (card.get('cue') if i == 0 else None) for i, item in enumerate(items)]
    if not any(cues):
        return None
    return [cue for cue, at in zip(cues, times_of(data, shot, beat)) if cue and seconds + 1e-9 >= at]


class Painter:
    """畫每一格。job['cards'] 是卡片資料的路徑；burn_sub=False 時不畫字幕（字幕另外燒）。"""

    def __init__(self, job):
        self.data = json.loads(Path(job['cards']).read_text(encoding='utf-8'))
        self.beat, self.burn = job['beat'], job.get('burn_sub', True)
        rc.validate(self.data)

    def stage(self, shot, index):
        """這一鏡第 index 格的卡片（還沒加字幕）。"""
        if shot['id'] not in self.data:
            raise ValueError(f"{shot['id']} 沒有卡片資料")
        card = self.data[shot['id']]
        times = times_of(self.data, shot, self.beat)
        pen = rc.draw(card, index / FPS, shot['seconds'], times, COUNT_BEATS * self.beat)
        move = rc.route(card)['camera']
        z, dx = rc.camera(move, index / max(shot['frames'] - 1, 1), index >= shot['accent_frame'])
        z = pulse(z, (shot['frame0'] + index) / FPS, self.beat, mood_of(card), move)
        box = rc.view(z, dx)
        names, ages = fx_ages(card, index / FPS, times, self.beat)
        pen.image = effects(pen.image.resize((W, H), Image.BICUBIC, box=box), names, ages, self.beat, shot['frame0'])
        pen.boxes = [(string, ((a - box[0]) * z, (b - box[1]) * z, (c - box[0]) * z, (d - box[1]) * z))
                     for string, (a, b, c, d) in pen.boxes]
        return pen

    def chapter(self, spec, chapter, seconds):
        """章節卡出現 seconds 秒時的樣子。"""
        title = spec['chapters'][chapter]
        ranked = rc.ranked(title)
        return rc.rank_reveal(*ranked, seconds, LAND_BEATS * self.beat) if ranked else rc.chapter_title(title.strip())


def compose(painter, spec, shot, index, total_frames):
    """成品的一格：卡片＋推近＋字幕、出處、進度線。"""
    pen = painter.stage(shot, index)
    frame = camera(pen.image, pen.s, zoom_at(shot, index))
    words_layer(painter, frame, shot, index, total_frames)
    return frame


def words_layer(painter, frame, shot, index, total_frames):
    """底部單行粗白字，講到哪個詞、對應素材出現時那個詞轉金色（只換色、字不動）；出處小字；頂端進度線。"""
    pen = Pen(1)
    pen.image, pen.draw = frame, ImageDraw.Draw(frame)
    pen.draw.rectangle([0, 0, W * (shot['frame0'] + index) / total_frames, 7], fill=rc.GOLD)
    if painter.burn:
        draw_subtitle(pen, shot['sub'], words_at(painter.data, shot, index, painter.beat))
    pen.text(W / 2, NOTE_Y, shot['note'], 24, 'Regular', rc.GREY, 'mm')
    return pen.boxes


def words_at(data, shot, index, beat):
    """這一格字幕裡該亮金色的詞。"""
    words = gold_words(data, shot, index / FPS, beat) if shot.get('id') in data else None
    if words is None:
        words = [shot['hit']] if shot['hit'] else []
    return words


def sub_size(pen, text):
    size = SUB_SIZE
    while size > 36 and pen.width_of(text, size, 'Bold') > SUB_LIMIT:
        size -= 2
    return size


def draw_subtitle(pen, text, words):
    """底部那一行字幕（原片與剪輯台燒錄共用，樣子才一致）。"""
    size = sub_size(pen, text)
    y = SUB_Y
    x = (W - pen.width_of(text, size, 'Bold')) / 2
    pen.boxes.append((text, pen.measure(W / 2, SUB_Y, text, size, 'Bold', 'mm')))
    pen.draw.text((x, y), text, font=font(size, 'Bold'), fill=rc.WHITE, anchor='lm', stroke_width=5, stroke_fill=rc.INK)
    for word in words:                                  # 整行位置固定，金色只蓋在原字上面
        at = text.find(word)
        if at >= 0:
            pen.draw.text((x + pen.width_of(text[:at], size, 'Bold'), y), word, font=font(size, 'Bold'), fill=rc.GOLD,
                          anchor='lm')


def chapter_flip(painter, spec, first, last, shot, index):
    """章節時段：淡入名次卡 → 定住那一拍放大、金圈、閃一下 → 停住 → 淡到下一鏡。"""
    total = shot['card_frames']
    card = painter.chapter(spec, shot['chapter'], index / FPS).image
    since = index - round(LAND_BEATS * painter.beat * FPS)
    if rc.ranked(spec['chapters'][shot['chapter']]):
        names = rc.table()['reveal_fx']
        card = own_fx.gold_burst(effects(card, names, [since / FPS] * len(names), painter.beat, shot['chapter']),
                     since / FPS)
        if 0 <= since < FLASH_FRAMES:          # 淡金白、薄薄一層：原本 0.22 的金色在深底上會發灰
            card = Image.blend(card, Image.new('RGB', (W, H), (255, 236, 180)), 0.14 * (1 - since / FLASH_FRAMES))
    if index < FADE_FRAMES:
        return Image.blend(last, card, (index + 1) / (FADE_FRAMES + 1))
    if index >= total - FADE_FRAMES:
        return Image.blend(card, first, (index - (total - FADE_FRAMES) + 1) / (FADE_FRAMES + 1))
    return card


def blend(kind, last, frame, index):
    """第 index 格（0 起）的轉場畫面。"""
    k = ease((index + 1) / (FADE_FRAMES + 1))
    if kind == 'fade':
        return Image.blend(last, frame, k)
    if kind == 'slide':
        shift = round(W * k)
        canvas = Image.new('RGB', (W, H), rc.BG_EDGE)
        canvas.paste(last, (-shift, 0))
        canvas.paste(frame, (W - shift, 0))
        return canvas
    if kind == 'zoom':
        z = 1.0 + 0.16 * (1 - k)
        return Image.blend(last, frame.resize((W, H), Image.BICUBIC, box=rc.view(z, 0.0, (960, 540))), k)
    if kind == 'flash':
        half = k < 0.5
        return Image.blend(last if half else frame, Image.new('RGB', (W, H), rc.RED),
                           0.55 * (2 * k if half else 2 * (1 - k)))
    raise ValueError(f'沒有這種轉場：{kind}')


def transition(painter, spec, frame, last, shot, previous, index):
    """同章的句與句之間，依這一句的標籤轉場。"""
    if previous is None or last is None or shot['chapter'] != previous['chapter'] or index >= FADE_FRAMES:
        return frame
    out = blend(rc.route(painter.data[shot['id']])['transition'], last, frame, index)
    for box in ((0, 0, W, BAR), (0, SUB_TOP, W, H)):
        out.paste(frame.crop(box), box[:2])
    return out


# ---------- 聲音 ----------

def level(piece, target_db):
    active = piece[np.abs(piece) > 0.01]
    if not len(active):
        return piece
    gain = 10 ** (target_db / 20) / max(float(np.sqrt(np.mean(active ** 2))), 1e-6)
    out = piece * gain
    peak = float(np.max(np.abs(out)))
    return out * (0.95 / peak) if peak > 0.95 else out


def fade(piece, seconds=0.02):
    n = min(int(seconds * SR), len(piece) // 2)
    if n:
        ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
        piece[:n] *= ramp
        piece[-n:] *= ramp[::-1]
    return piece


def put(track, piece, seconds):
    a = int(seconds * SR)
    b = min(a + len(piece), len(track))
    if b > a:
        track[a:b] += piece[:b - a]


def sounds(shots, chapters, data, beat):
    """(音效名, 秒, dB)，秒一律在格上。音效是自製的（own_sfx）；哪裡出聲全看路由表：換卡、數字落定、名次揭曉、圖示。"""
    out, entering, growing = [], [], []
    for n, shot in enumerate(shots):
        start = shot['start_beat'] * beat
        item = data[shot['id']]
        path, times = rc.route(item), times_of(data, shot, beat)
        if shot.get('card_frames'):
            begin = start - shot['card_beats'] * beat
            if rc.ranked(chapters[shot['chapter']]):
                name, at = rc.table()['reveal_sound'], begin + LAND_BEATS * beat
            else:
                name, at = path['sound_in'], begin
            if name:
                out.append((name, at, 0.0))
        elif n and path['sound_in']:
            entering.append((path['sound_in'], start, 0.0))
        if 'sfx' in item:                                # 剪輯台指定的音效蓋掉這一鏡原本的（''＝靜音）
            if item['sfx']:
                lag = COUNT_BEATS * beat if item['sfx'] == 'slot' else 0.0   # 轉輪聲的對齊點在「叮」
                out.append((item['sfx'], start + times[0] + lag, 0.0))
            continue
        icon = rc.table().get('icon_sound', {}).get(item.get('icon')) if path['template'] == 'number' else None
        if icon:                                        # 星星數字卡：轉輪聲的「叮」壓在數字出現後 COUNT_BEATS 拍
            out.append((icon, start + times[0] + COUNT_BEATS * beat, 0.0))
        names = [path['sound_item']] * len(times)
        if path.get('sound_land'):
            names[0] = path['sound_land']
        growing += [(name, start + at, -4.0 if i else 0.0) for i, (name, at) in enumerate(zip(names, times)) if name]
    for group, gap in ((growing, 1), (entering, SOUND_BEATS)):
        for sound in group:
            if all(abs(sound[1] - moment) >= gap * beat - 1e-6 for _, moment, _ in out):
                out.append(sound)
    return sorted(out, key=lambda value: value[1])


def mixdown(spec, shots, voices, job, total):
    """口白＋音效。配樂是另一條軌，在 app/studio/assemble.py 混。"""
    beat, data = spec['beat'], json.loads(Path(job['cards']).read_text(encoding='utf-8'))
    speech = np.zeros(int(total * SR), dtype=np.float32)
    for shot in shots:
        start = shot['frame0'] / FPS
        piece = fade(level(voices[shot['id']].copy(), VOICE_DB))
        if LEAD + len(piece) / SR > shot['seconds'] + 1e-3:
            raise ValueError(f"{shot['id']} 口白比鏡頭長")
        put(speech, piece, start + LEAD)
    items = sounds(shots, spec['chapters'], data, beat)
    mix = limit(speech + own_sfx.render(items, total)[:len(speech)])
    print(f'CARD_SFX count={len(items)}', flush=True)
    return mix


def limit(mix, top=0.97):
    peak = float(np.max(np.abs(mix)))
    return mix * (top / peak) if peak > top else mix


def remix(spec, job, source, out):
    """只重做聲音（音效、配樂、口白音量），畫面原封不動；鏡長必須與原片一致。"""
    shots, voices = build_timeline(spec, job)
    total = (shots[-1]['frame0'] + shots[-1]['frames']) / FPS
    probe = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(source)],
                           capture_output=True, text=True, check=True, timeout=60)
    if abs(float(probe.stdout) - total) > 0.1:
        raise ValueError(f'原片 {float(probe.stdout):.2f} 秒與時間表 {total:.2f} 秒不符，要整支重出')
    audio = out.with_suffix('.f32')
    mixdown(spec, shots, voices, job, total).astype(np.float32).tofile(audio)
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(source), '-f', 'f32le', '-ar', str(SR), '-ac', '1', '-i',
                    str(audio), '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-af',
                    'loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000', '-ac', '2', '-c:a', 'aac', '-b:a', '192k',
                    '-movflags', '+faststart', str(out)], check=True, timeout=600)
    audio.unlink()
    print(f'REMIX_OK seconds={total:.1f} out={out}')


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 5 or argv[0] != 'remix':
        print(__doc__, file=sys.stderr)
        return 2
    try:
        spec, job = (json.loads(Path(p).read_text(encoding='utf-8')) for p in argv[1:3])
        remix(spec, job, Path(argv[3]), Path(argv[4]))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'ERROR {type(error).__name__}: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
