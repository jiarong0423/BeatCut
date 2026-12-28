#!/usr/bin/env python3
"""自製音效：全部用程式合成，沒有授權問題。

slot 吃角子老虎機轉輪聲＋兩聲叮（星星數字出現時用這個）；
swish 換卡輕掃、tick 數字落定輕敲、thump 名次揭曉低頻一下，路由表沒指定就不出聲。
每種回傳 (波形 float32 單聲道 48 kHz, 對齊點秒數)；對齊點壓在拍格上。音量寫在 PEAK，刻意比口白小很多。
"""
import math
from functools import lru_cache

import numpy as np

SR = 48000
PEAK = {'swish': 0.07, 'tick': 0.09, 'thump': 0.22, 'slot': 0.16, 'chime': 0.16,
        'cork': 0.3, 'snap': 0.3, 'scratch': 0.22, 'crickets': 0.12, 'siren': 0.16}
SPIN = 0.96                                  # 轉輪轉多久才停（秒）


def _time(seconds):
    return np.arange(int(seconds * SR)) / SR


def _smooth(signal, width):
    return np.convolve(signal, np.ones(width) / width, mode='same')


def _swish():
    """濾過的風聲：由悶到亮再收掉，最響處是對齊點。"""
    seconds, peak_at = 0.34, 0.20
    t = _time(seconds)
    noise = np.random.default_rng(5).standard_normal(len(t))
    bright = np.where(t < peak_at, (t / peak_at) ** 2, 1.0)
    body = _smooth(noise, 40) * (1 - bright) + _smooth(noise, 9) * bright * 0.6
    rise = np.sin(0.5 * math.pi * np.clip(t / peak_at, 0, 1)) ** 3
    fall = np.cos(0.5 * math.pi * np.clip((t - peak_at) / (seconds - peak_at), 0, 1)) ** 2
    return body * rise * fall, peak_at


def _tick():
    """木質輕敲：短、不帶尾音。"""
    t = _time(0.09)
    tone = np.sin(2 * math.pi * 660 * t) * np.exp(-t * 70) + 0.25 * np.sin(2 * math.pi * 1320 * t) * np.exp(-t * 110)
    knock = np.random.default_rng(7).standard_normal(len(t)) * np.exp(-t * 600) * 0.2
    attack = np.minimum(t / 0.002, 1.0)
    release = np.minimum((t[-1] - t) / 0.01, 1.0)
    return (tone + knock) * attack * release, 0.002


def _thump():
    """低頻下墜一下，前面一小段吸氣。"""
    lead = 0.22
    rise = _time(lead)
    intake = _smooth(np.random.default_rng(3).standard_normal(len(rise)), 14) * (rise / lead) ** 3 * 0.16
    t = _time(0.55)
    phase = 2 * math.pi * np.cumsum(46 + 74 * np.exp(-t * 14)) / SR
    drop = np.sin(phase) * np.exp(-t * 6.5) * np.minimum((t[-1] - t) / 0.05, 1.0) * 0.46
    return np.concatenate([intake, drop]), lead


def _slot():
    """轉輪喀喀聲由快到慢，停下那一刻兩聲「叮叮」；對齊點是第一聲叮。"""
    ding, gap = 0.55, 0.11
    out = np.zeros(int((SPIN + gap + ding) * SR))
    rng = np.random.default_rng(11)
    moment, step, n = 0.0, 0.045, 0
    while moment < SPIN - 0.07:
        t = _time(0.025)
        pitch = 1800 if n % 2 == 0 else 1500
        click = (np.sin(2 * math.pi * pitch * t) * np.exp(-t * 220)
                 + _smooth(rng.standard_normal(len(t)), 4) * np.exp(-t * 450) * 0.8)
        click *= np.minimum(t / 0.001, 1.0) * np.minimum((t[-1] - t) / 0.004, 1.0)
        i = int(moment * SR)
        out[i:i + len(t)] += click * 0.4
        moment, step, n = moment + step, step * 1.09, n + 1
    for start, note in ((SPIN, 1319.0), (SPIN + gap, 1760.0)):
        t = _time(ding)
        bell = sum(level * np.sin(2 * math.pi * note * k * t) * np.exp(-t * (7 * k))
                   for k, level in ((1.0, 1.0), (2.0, 0.35), (3.0, 0.15)))
        bell *= np.minimum(t / 0.002, 1.0) * np.minimum((t[-1] - t) / 0.05, 1.0)
        i = int(start * SR)
        out[i:i + len(t)] += bell[:len(out) - i] * 0.7
    return out, SPIN


def _chime():
    """上揚三聲鐘音，前面四下越來越快的輕敲（沒有低頻）；對齊點是第三聲。"""
    out = np.zeros(int(1.4 * SR))

    def add(start, piece):
        i = int(start * SR)
        out[i:i + len(piece)] += piece[:len(out) - i]

    for k, start in enumerate((0.0, 0.11, 0.20, 0.27)):
        t = _time(0.03)
        add(start, np.sin(2 * math.pi * (1500 + 150 * k) * t) * np.exp(-t * 200) * np.minimum(t / 0.001, 1.0) * 0.35)
    for start, note, level in ((0.34, 1047.0, 0.6), (0.43, 1319.0, 0.7), (0.52, 1568.0, 1.0)):
        t = _time(0.8)
        bell = sum(a * np.sin(2 * math.pi * note * n * t) * np.exp(-t * 6 * n) for n, a in ((1, 1.0), (2, 0.3), (3, 0.12)))
        add(start, bell * np.minimum(t / 0.002, 1.0) * np.minimum((t[-1] - t) / 0.05, 1.0) * level)
    return out, 0.52


def _edges(piece, lead=0.001, tail=0.008):
    """頭尾各收一小段，不出爆音。"""
    n = len(piece)
    t = np.arange(n) / SR
    return piece * np.minimum(t / lead, 1.0) * np.minimum((t[-1] - t) / tail, 1.0)


def _cork():
    """開瓶的「啵」：音高往上竄的短共鳴，後面一小撮氣泡嘶聲。"""
    t = _time(0.07)
    pitch = 380 + 900 * np.clip(t / 0.03, 0, 1) ** 1.5
    body = np.sin(2 * math.pi * np.cumsum(pitch) / SR) * np.exp(-t * 55)
    body += np.random.default_rng(13).standard_normal(len(t)) * np.exp(-t * 900) * 0.5
    fizz_t = _time(0.3)
    noise = np.random.default_rng(14).standard_normal(len(fizz_t))
    fizz = (noise - _smooth(noise, 8)) * np.exp(-fizz_t * 14) * 0.09
    out = np.zeros(int(0.34 * SR))
    out[:len(t)] += _edges(body)
    start = int(0.03 * SR)
    out[start:start + len(fizz_t)] += _edges(fizz)[:len(out) - start]
    return out, 0.02


def _snap():
    """打響指：一聲很脆的中高頻爆點，帶兩下很短的房間反射。"""
    t = _time(0.06)
    noise = np.random.default_rng(17).standard_normal(len(t))
    band = _smooth(noise, 6) - _smooth(noise, 24)
    crack = (band * 2.2 * np.exp(-t * 140) + np.sin(2 * math.pi * 2300 * t) * np.exp(-t * 190) * 0.8)
    crack = _edges(crack, 0.0004)
    out = np.zeros(int(0.22 * SR))
    for delay, level in ((0.0, 1.0), (0.019, 0.28), (0.043, 0.14)):
        i = int(delay * SR)
        out[i:i + len(crack)] += crack * level
    return out, 0.002


def _scratch():
    """唱片刮停：同一段聲音被來回拉兩次，最後轉速掉到零。"""
    seconds = 0.85
    t = _time(seconds)
    speed = np.piecewise(t, [t < 0.16, (t >= 0.16) & (t < 0.3), (t >= 0.3) & (t < 0.44), t >= 0.44],
                         [lambda x: 2.6 * np.sin(math.pi * x / 0.16), lambda x: -2.2 * np.sin(math.pi * (x - 0.16) / 0.14),
                          lambda x: 2.0 * np.sin(math.pi * (x - 0.3) / 0.14), lambda x: 1.4 * (1 - (x - 0.44) / (seconds - 0.44)) ** 2])
    where = np.cumsum(speed) / SR                                    # 針在唱片上走到哪（可以倒退）
    groove = sum(np.sin(2 * math.pi * 190 * k * where) / k for k in range(1, 14))
    grain = np.random.default_rng(19).standard_normal(SR * 3)
    rasp = np.interp(where + 1.0, np.arange(len(grain)) / SR, _smooth(grain, 5))
    body = (groove * 0.6 + rasp * 1.6) * np.clip(np.abs(speed) / 1.2, 0, 1)
    return _edges(body, 0.002, 0.03), 0.02


def _crickets():
    """蟲鳴（冷場用）：兩隻蟋蟀一陣一陣叫。"""
    out = np.zeros(int(2.4 * SR))
    for pitch, first, every, level in ((4300.0, 0.05, 0.56, 1.0), (3850.0, 0.33, 0.71, 0.55)):
        moment = first
        while moment < 2.25:
            for pulse in range(4):
                t = _time(0.017)
                piece = np.sin(2 * math.pi * pitch * t) * np.sin(math.pi * np.arange(len(t)) / len(t)) ** 2
                i = int((moment + pulse * 0.028) * SR)
                out[i:i + len(t)] += piece[:len(out) - i] * level
            moment += every
    return out, 0.05


def _siren():
    """警報：高低兩音交替四輪。"""
    step = 0.2
    pieces = []
    for k in range(8):
        t = _time(step)
        note = 988.0 if k % 2 == 0 else 740.0
        tone = sum(a * np.sin(2 * math.pi * note * n * t) for n, a in ((1, 1.0), (3, 0.28), (5, 0.1)))
        pieces.append(_edges(tone, 0.006, 0.012))
    return np.concatenate(pieces), 0.01


MAKERS = {'swish': _swish, 'tick': _tick, 'thump': _thump, 'slot': _slot, 'chime': _chime,
          'cork': _cork, 'snap': _snap, 'scratch': _scratch, 'crickets': _crickets, 'siren': _siren}


@lru_cache(maxsize=len(MAKERS))
def load(name):
    """(峰值已定好的波形, 對齊點秒數)。名稱打錯就丟例外，不默默少一個音。"""
    if name not in MAKERS:
        raise KeyError(f'沒有這個自製音效：{name}')
    wave, at = MAKERS[name]()
    wave = (wave * (PEAK[name] / float(np.abs(wave).max()))).astype(np.float32)
    wave.setflags(write=False)
    return wave, at


def render(items, total):
    """items＝[(音效名, 要對到的秒數, 增益 dB)]，混成一軌。"""
    track = np.zeros(int(total * SR), dtype=np.float32)
    for name, moment, gain_db in items:
        wave, at = load(name)
        start = int(round((moment - at) * SR))
        skip = max(-start, 0)
        start = max(start, 0)
        length = min(len(wave) - skip, len(track) - start)
        if length > 0:
            track[start:start + length] += wave[skip:skip + length] * 10 ** (gain_db / 20)
    return track
