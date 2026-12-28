#!/usr/bin/env python3
"""人物佔位影片：還沒拍之前先拿它套模板看版面。全部自己畫（剪影＋會動的嘴），沒有任何真人或他人素材。
用法：python3 -B placeholder.py <talking|vlog> <輸出.mp4> [秒]。成功印 PLACEHOLDER_OK。
talking＝坐定口播：固定機位、人置中。vlog＝網美生活：每 6 秒換場景和遠近。
"""
import math
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

W, H, FPS, SECONDS = 720, 1280, 30, 24
SKIN, HAIR, DARK = (232, 196, 170), (58, 44, 40), (44, 32, 30)
# 場景＝(牆色上, 牆色下, 衣服色, 人物中心 x, 頭中心 y, 縮放)
SCENES = {
    'talking': [((44, 52, 68), (24, 28, 38), (96, 118, 160), 0.5, 0.40, 1.0)],
    'vlog': [((250, 226, 206), (232, 186, 170), (240, 240, 236), 0.5, 0.40, 1.0),
             ((206, 228, 214), (150, 186, 168), (214, 120, 132), 0.36, 0.45, 0.72),
             ((204, 222, 244), (160, 180, 214), (70, 84, 110), 0.64, 0.38, 1.18),
             ((250, 200, 150), (190, 110, 120), (246, 238, 220), 0.5, 0.48, 0.82)],
}


def backdrop(kind, index):
    top, bottom = SCENES[kind][index][:2]
    strip = Image.new('RGB', (1, H))
    for y in range(H):
        strip.putpixel((0, y), tuple(round(a + (b - a) * y / H) for a, b in zip(top, bottom)))
    image = strip.resize((W, H))
    draw = ImageDraw.Draw(image)
    shade = tuple(max(c - 22, 0) for c in top)
    if kind == 'talking':                                   # 層架和燈，讓畫面有深度
        draw.rounded_rectangle((60, 250, 230, 268), 6, fill=shade)
        draw.rounded_rectangle((90, 190, 130, 250), 8, fill=(120, 100, 90))
        draw.ellipse((560, 170, 650, 260), fill=(255, 214, 150))
    else:                                                   # 每個場景不同的大色塊
        for i in range(3):
            x = 40 + (index * 137 + i * 250) % 560
            draw.rounded_rectangle((x, 130 + i * 90, x + 150, 330 + i * 90), 26, fill=shade)
    return image


def person(image, kind, index, n):
    cloth, cx, cy, scale = SCENES[kind][index][2:]
    draw = ImageDraw.Draw(image)
    t = n / FPS
    x = cx * W + math.sin(t * 1.3) * 6 * scale
    y = cy * H + math.sin(t * 2.1) * 4 * scale
    r = 150 * scale                                         # 頭半徑
    draw.rounded_rectangle((x - r * 2.0, y + r * 1.25, x + r * 2.0, H + r), int(r), fill=cloth)        # 肩膀
    draw.rectangle((x - r * 0.34, y + r * 0.8, x + r * 0.34, y + r * 1.5), fill=SKIN)                  # 脖子
    draw.ellipse((x - r * 1.12, y - r * 1.28, x + r * 1.12, y + r * 0.9), fill=HAIR)
    draw.ellipse((x - r * 0.9, y - r * 0.92, x + r * 0.9, y + r * 1.1), fill=SKIN)                     # 臉
    draw.pieslice((x - r * 0.95, y - r * 1.15, x + r * 0.95, y + r * 0.2), 180, 360, fill=HAIR)        # 瀏海
    blink = (n % 96) < 4
    for side in (-1, 1):
        ex, ey = x + side * r * 0.36, y - r * 0.02
        if blink:
            draw.line((ex - r * 0.12, ey, ex + r * 0.12, ey), fill=DARK, width=max(int(r * 0.04), 3))
        else:
            draw.ellipse((ex - r * 0.085, ey - r * 0.11, ex + r * 0.085, ey + r * 0.11), fill=DARK)
    talk = abs(math.sin(t * 9.0)) * (0.35 + 0.65 * abs(math.sin(t * 2.3)))     # 嘴照音節節奏開合
    open_ = r * (0.03 + 0.17 * talk)
    draw.ellipse((x - r * 0.22, y + r * 0.5 - open_ / 2, x + r * 0.22, y + r * 0.5 + open_), fill=(150, 72, 76))


def render(kind, out, seconds=SECONDS):
    if kind not in SCENES:
        raise ValueError(f'佔位只有：{"、".join(SCENES)}')
    out = Path(out)
    temp = out.with_suffix('.part.mp4')
    encoder = subprocess.Popen(
        ['ffmpeg', '-nostdin', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', 'pipe:0',
         '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-shortest', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '22',
         '-pix_fmt', 'yuv420p', '-threads', '2', '-c:a', 'aac', '-movflags', '+faststart', str(temp)], stdin=subprocess.PIPE)
    backs = [backdrop(kind, i) for i in range(len(SCENES[kind]))]
    for n in range(int(seconds * FPS)):
        index = int(n / FPS // 6) % len(backs)
        image = backs[index].copy()
        person(image, kind, index, n)
        encoder.stdin.write(image.tobytes())
    encoder.stdin.close()
    if encoder.wait(timeout=600):
        raise RuntimeError('佔位影片編碼失敗')
    os.replace(temp, out)


if __name__ == '__main__':
    if len(sys.argv) not in (3, 4):
        sys.exit('ERROR 用法：placeholder.py <talking|vlog> <輸出.mp4> [秒]')
    try:
        render(sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) == 4 else SECONDS)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f'ERROR 佔位影片做不出來 {type(error).__name__}: {error}')
    print(f'PLACEHOLDER_OK {sys.argv[2]}')
