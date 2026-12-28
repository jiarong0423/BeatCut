#!/usr/bin/env python3
"""剪接用的基本運算（30 fps）：格數換算、數格、聲音按取樣點剪接與變速不變調。分段出片（segments.py）共用。"""
import subprocess

import numpy as np

import machine

FPS, SR = 30, 48000
PER_FRAME = SR // FPS
FADE = int(0.005 * SR)


def run(command, timeout=1800, **kwargs):
    with machine.fits(command) as command:
        done = subprocess.run(command, capture_output=True, timeout=timeout, **kwargs)
    if done.returncode:
        raise RuntimeError(done.stderr.decode('utf-8', 'replace')[-300:])
    return done.stdout


def frame_count(path):
    out = run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_packets', '-show_entries',
               'stream=nb_read_packets', '-of', 'csv=p=0', str(path)])
    return int(out.decode().strip().rstrip(','))


def out_frames(start, end, speed=1.0):
    return max(1, round((end - start) / speed))


def retime(piece, speed):
    """聲音變速、音高不變。"""
    raw = run(['ffmpeg', '-v', 'error', '-f', 's16le', '-ar', str(SR), '-ac', '2', '-i', 'pipe:0', '-af',
               f'atempo={speed}', '-f', 's16le', 'pipe:1'], input=piece.tobytes())
    return np.frombuffer(raw, dtype='<i2').reshape(-1, 2)


def cut_audio(samples, runs):
    """samples：(n, 2) int16。回傳接好的聲音；不相連的接縫各淡 5 ms。"""
    pieces = []
    for index, (start, end, speed) in enumerate(runs):
        piece = np.array(samples[start * PER_FRAME:end * PER_FRAME])
        if speed != 1:
            piece = np.array(retime(piece, speed))
        want = out_frames(start, end, speed) * PER_FRAME
        piece = piece[:want]
        if len(piece) < want:
            piece = np.concatenate([piece, np.zeros((want - len(piece), 2), dtype=piece.dtype)])
        if len(piece) > 2 * FADE:
            ramp = np.linspace(0.0, 1.0, FADE)[:, None]
            if index and runs[index - 1][1] != start:
                piece[:FADE] = piece[:FADE] * ramp
            if index + 1 < len(runs) and runs[index + 1][0] != end:
                piece[-FADE:] = piece[-FADE:] * ramp[::-1]
        pieces.append(piece)
    return np.concatenate(pieces)
