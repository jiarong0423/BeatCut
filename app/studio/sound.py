"""聲音工具與出片格式：變聲、降噪、響度、音軌淡入淡出、節拍偵測、比例與解析度。全部用 ffmpeg 與 numpy。"""
import math
import re
import subprocess

import numpy as np

import beatfit

VOICES = {   # 代號: (名稱, ffmpeg 濾鏡)。變調後用 atempo 補回原長度
    'chipmunk': ('花栗鼠', 'asetrate=62400,aresample=48000,atempo=0.769231'),
    'high': ('尖細', 'asetrate=55200,aresample=48000,atempo=0.869565'),
    'deep': ('低沉', 'asetrate=40800,aresample=48000,atempo=1.176471'),
    'monster': ('怪獸', 'asetrate=33600,aresample=48000,atempo=1.428571'),
    'phone': ('電話音', 'highpass=f=300,lowpass=f=3400,volume=3dB'),
    'radio': ('廣播', 'highpass=f=150,lowpass=f=5200,acompressor=threshold=-18dB:ratio=4:makeup=3'),
    'echo': ('回音', 'aecho=0.8:0.75:130:0.32'),
    'hall': ('大廳', 'aecho=0.8:0.85:42|73:0.4|0.25'),
    'robot': ('機器人', "afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512:overlap=0.75"),
}
DEFAULT_VOICE = {'effect': '', 'denoise': False, 'loudnorm': False, 'gain': {}}      # gain＝{主畫面的影片檔名: 原本的聲音加減幾 dB}
GAIN = (-40.0, 20.0)
RATIOS = {'16:9': (16, 9), '9:16': (9, 16), '1:1': (1, 1), '4:5': (4, 5), '3:4': (3, 4)}      # 選單上的；其他的是自己填的尺寸
HEIGHTS = (2160, 1080, 720)               # 選單上的短邊
SHORTEST, LONGEST, SLIMMEST = 360, 3840, 2.5      # 自訂尺寸：短邊至少、長邊最多幾像素，長邊最多是短邊的幾倍
DEFAULT_OUTPUT = {'ratio': '16:9', 'height': 1080, 'fill': 'auto', 'theme': '', 'person': 'ring', 'accent': '#48d6e8'}
THEMES = ('', 'console')                  # ''＝原版面
PERSONS = ('ring', 'white', 'sticker')    # 人物樣式（person.STYLES）


def clean_voice(values):
    out = {**DEFAULT_VOICE, **(values or {})}
    if set(out) - set(DEFAULT_VOICE) or (out['effect'] and out['effect'] not in VOICES):
        raise ValueError(f'變聲只有：{"、".join(VOICES)}')
    if not isinstance(out['denoise'], bool) or not isinstance(out['loudnorm'], bool):
        raise ValueError('降噪、響度只能是 true 或 false')
    if not isinstance(out['gain'], dict) or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not GAIN[0] <= v <= GAIN[1] for v in out['gain'].values()):
        raise ValueError(f'gain 要是 {{影片檔名: 加減幾 dB}}，在 {GAIN[0]:.0f} 到 {GAIN[1]:.0f} 之間')
    out['gain'] = {str(k): round(float(v), 1) for k, v in sorted(out['gain'].items()) if round(float(v), 1)}
    return {} if out == DEFAULT_VOICE else out


def lift(gain, spans):
    """每支影片原本的聲音各加減幾 dB。spans＝[(影片檔名, 起秒, 迄秒)]，成片上的順序。回傳濾鏡清單。"""
    rows = []
    for name, a, b in spans:
        db = gain.get(name, 0.0)
        if rows and rows[-1][0] == db and abs(rows[-1][2] - a) < 0.001:
            rows[-1][2] = b
        else:
            rows.append([db, a, b])
    levels = {db for db, _, _ in rows}
    if not levels - {0.0}:
        return []
    if len(levels) == 1:
        out = [f'volume={rows[0][0]}dB']
    else:                                              # 一小塊一小塊換音量，接縫才準
        out = ['asetnsamples=n=240:p=0']
        for db in sorted(levels - {0.0}):
            when = '+'.join(f'gte(t,{a:.3f})*lt(t,{b:.3f})' for d, a, b in rows if d == db)
            out.append(f"volume={db}dB:enable='{when}'")
    return out + (['alimiter=limit=0.89:level=false'] if max(levels) > 0 else [])      # 調大的話最大聲的地方壓一下，不破音


def voice_chain(values, spans=()):
    """主聲道要套的濾鏡（空字串＝不動）。spans 見 lift。"""
    if not values:
        return ''
    chain = lift(values.get('gain') or {}, spans)
    if values.get('denoise'):
        chain.append('afftdn=nr=18:nf=-35')
    if values.get('effect'):
        chain.append('aresample=48000')
        chain.append(VOICES[values['effect']][1])
    if values.get('loudnorm'):
        chain.append('loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000')
    return ','.join(chain)


def shape(ratio):
    """'4:5' → (4, 5)，約到最簡；不是「寬:高」就報錯。"""
    got = re.fullmatch(r'([1-9]\d{0,3}):([1-9]\d{0,3})', str(ratio))
    if not got:
        raise ValueError(f'比例要寫成「寬:高」，例如 {"、".join(RATIOS)}')
    w, h = int(got[1]), int(got[2])
    return w // math.gcd(w, h), h // math.gcd(w, h)


def from_size(width, height):
    """自己填的寬高（像素）→ {'ratio', 'height'}；影片的邊長要是偶數，奇數就少一像素。"""
    if any(isinstance(v, bool) or not isinstance(v, int) for v in (width, height)):
        raise ValueError('寬和高要是整數（像素）')
    w, h = width // 2 * 2, height // 2 * 2
    fits(w, h)
    return {'ratio': '%d:%d' % shape(f'{w}:{h}'), 'height': min(w, h)}


def fits(w, h):
    if min(w, h) < SHORTEST or max(w, h) > LONGEST or max(w, h) > min(w, h) * SLIMMEST:
        raise ValueError(f'尺寸做不了（{w}×{h}）：短邊至少 {SHORTEST}、長邊最多 {LONGEST}，長邊不能超過短邊的 {SLIMMEST} 倍')


def custom(output):
    """是不是選單上沒有的尺寸。"""
    return output['ratio'] not in RATIOS or output['height'] not in HEIGHTS


def turned(output, ratio):
    """換成另一種比例；原本是自訂尺寸的，短邊回到 1080。"""
    output = {**output, 'ratio': ratio}
    return {**output, 'height': 1080} if output.get('height', 1080) not in HEIGHTS else output


def clean_output(values):
    out = {**DEFAULT_OUTPUT, **(values or {})}
    if set(out) == set(DEFAULT_OUTPUT):
        out['ratio'] = '%d:%d' % shape(out['ratio'])
        if isinstance(out['height'], bool) or not isinstance(out['height'], int) or out['height'] % 2:
            raise ValueError('height 是短邊的像素，要是偶數')
        fits(*frame_size(out))
    if (set(out) - set(DEFAULT_OUTPUT)
            or out['fill'] not in ('auto', 'blur', 'crop', 'black', 'window') or out['theme'] not in THEMES or out['person'] not in PERSONS
            or not re.fullmatch(r'#[0-9a-fA-F]{6}', str(out['accent']))):
        raise ValueError('出片格式：ratio 寬:高（16:9|9:16|1:1|4:5|3:4 或自訂），height 短邊像素（2160|1080|720 或自訂），fill auto|blur|crop|black|window，'
                         'theme 空白|console，person ring|white|sticker，accent #RRGGBB')
    plain = out['ratio'] == '16:9' and not out['theme'] and out['height'] == 1080      # 原樣出片，其他欄位用不到
    return {} if plain else out


def frame_size(output):
    """短邊＝height；兩邊都取偶數。"""
    rw, rh = shape(output['ratio'])
    short = output['height']
    w, h = (short * rw / rh, short) if rw >= rh else (short, short * rh / rw)
    return int(round(w / 2)) * 2, int(round(h / 2)) * 2


def format_command(source, out, output, encode):
    """成片改比例／解析度。fill＝放不滿的地方：blur 模糊底、black 黑邊、crop 直接裁掉兩側。"""
    w, h = frame_size(output)
    if output['fill'] == 'crop':
        graph = f'[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1[v]'
    elif output['fill'] == 'black':
        graph = f'[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1[v]'
    else:
        graph = (f'[0:v]split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=30:3,eq=brightness=-0.12[bg];'
                 f'[b]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]')
    return ['ffmpeg', '-y', '-v', 'error', '-i', str(source), '-filter_complex', graph, '-map', '[v]', '-map', '0:a?', *encode,
            '-c:a', 'copy', '-movflags', '+faststart', str(out)]


def tempo(path):
    """音樂速度（聽前 90 秒）：{'bpm', 'first' 第一拍在第幾秒, 'sure'}；聽不出來回 {}。"""
    got = beatfit.tempo(listen(path, 90))
    return dict(zip(('bpm', 'first', 'sure'), got)) if got else {}


def listen(path, limit):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vn', '-ac', '1', '-ar', '22050', '-t', str(limit), '-f', 's16le', '-'],
                         capture_output=True, check=True, timeout=300).stdout
    return np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768


def beats(path, limit=600):
    """聲音檔的重拍時間（秒）：能量突然變大的地方，至少隔 0.28 秒。"""
    samples = listen(path, limit)
    hop, size = 512, 1024
    if len(samples) < size * 4:
        return []
    count = 1 + (len(samples) - size) // hop
    window = np.hanning(size).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(samples, size)[::hop][:count]
    spectrum = np.concatenate([np.log1p(20 * np.abs(np.fft.rfft(frames[i:i + 2000] * window, axis=1))) for i in range(0, count, 2000)])
    flux = np.concatenate([[0], np.maximum(np.diff(spectrum, axis=0), 0).sum(axis=1)])
    span = 43                                                    # 約一秒
    local = np.convolve(flux, np.ones(span) / span, mode='same')
    spread = flux.std()
    out, last = [], -1.0
    for i in range(1, len(flux) - 1):
        t = i * hop / 22050
        if flux[i] >= flux[i - 1] and flux[i] > flux[i + 1] and flux[i] > local[i] + spread * 0.9 and t - last >= 0.28:
            out.append(round(t, 3))
            last = t
    return out
