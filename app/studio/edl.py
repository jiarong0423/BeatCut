"""匯出時間軸給專業剪輯軟體：CMX3600 EDL（Premiere、DaVinci Resolve、Final Cut 經轉檔都收的純文字格式）。純函式。

帶得過去的：主軌每一段用哪支影片、從哪一格到哪一格、排在成片的哪裡、變速（M2 行）。
帶不過去的（EDL 這個格式本來就沒有）：字幕（另外下載 SRT）、特效、轉場、疊加素材、音軌上的配樂音效、版型、濾鏡。
剪輯台自己算出來的畫面（章節卡、圖卡）不是影片檔，在 EDL 裡留黑（BL），位置和長度照樣佔著，時間軸不會跑掉。
時間碼：每秒 FPS 格、不丟格（NON-DROP）；來源影片當作從 00:00:00:00 開始（手機、螢幕錄影一般是這樣；檔案自帶時間碼的要在軟體裡對一下）。
不變量（test_edl.py）：每一段的成片位置首尾相接、總長＝成片長；來源長度÷速度＝成片長度（四捨五入到格）；寫出去再讀回來＝原來的每一段；
  同輸入同輸出。沒在 Premiere／Resolve 實際匯入驗過，只驗了格式自己前後一致。
"""
import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

LOST = '字幕（另外下載 SRT）、特效、轉場、疊加素材、配樂音效、版型、濾鏡'


def code(frame, fps=30):
    frame = int(frame)
    return f'{frame // (3600 * fps):02d}:{frame // (60 * fps) % 60:02d}:{frame // fps % 60:02d}:{frame % fps:02d}'


def frames(text, fps=30):
    h, m, s, f = (int(x) for x in text.split(':'))
    return ((h * 60 + m) * 60 + s) * fps + f


def build(title, rows, fps=30):
    """rows＝[{'name': 影片檔名或 None（剪輯台算的畫面）, 'label': 白話名字, 'a': 來源起格, 'b': 來源迄格, 'speed': 速度, 'len': 在成片佔幾格}]。"""
    title = re.sub(r'[\r\n]+', ' ', str(title or 'BeatCut')).strip()[:60] or 'BeatCut'
    out, at = [f'TITLE: {title}', 'FCM: NON-DROP FRAME', f'* 帶不過去：{LOST}', ''], 0
    for n, row in enumerate(rows, 1):
        reel, track = ('AX', 'AA/V') if row['name'] else ('BL', 'V')
        a, b = (row['a'], row['b']) if row['name'] else (0, row['len'])
        out.append(f'{n:03d}  {reel:<8} {track:<5} C        {code(a, fps)} {code(b, fps)} {code(at, fps)} {code(at + row["len"], fps)}')
        if row['name']:
            out.append(f'* FROM CLIP NAME: {row["name"]}')
            if row['speed'] != 1:
                out.append(f'M2   AX       {fps * row["speed"]:05.1f}                {code(a, fps)}')
        else:
            out.append(f'* 剪輯台算的畫面（{row.get("label") or "卡"}），不是影片檔：這裡留黑')
        at += row['len']
    return '\n'.join(out) + '\n'


def parse(text, fps=30):
    """讀回來（只讀 build 寫出去的樣子）：[{'name', 'a', 'b', 'speed', 'len', 'at'}]。"""
    rows = []
    for line in text.splitlines():
        event = re.match(r'^(\d{3})\s+(\S+)\s+(\S+)\s+C\s+(\S+) (\S+) (\S+) (\S+)$', line)
        if event:
            a, b, at, end = (frames(event[k], fps) for k in (4, 5, 6, 7))
            rows.append({'name': None, 'a': a, 'b': b, 'speed': 1, 'len': end - at, 'at': at, 'black': event[2] == 'BL'})
        elif line.startswith('* FROM CLIP NAME: ') and rows:
            rows[-1]['name'] = line[len('* FROM CLIP NAME: '):]
        elif line.startswith('M2 ') and rows:
            rows[-1]['speed'] = round(float(line.split()[2]) / fps, 4)
    return rows


def _frac(frames_count, fps=30):
    return f'{int(frames_count)}/{int(fps)}s' if int(frames_count) else '0s'


def _parse_frac(text, fps=30):
    text = str(text or '0s').strip()
    if text.endswith('s'):
        text = text[:-1]
    if '/' in text:
        num, den = text.split('/', 1)
        return int(round(int(num) * fps / int(den)))
    return int(round(float(text) * fps))


def build_fcpxml(title, rows, fps=30, width=1920, height=1080):
    """匯出標準 FCPXML 1.10 時間軸（Final Cut Pro / DaVinci Resolve / Premiere）。純函式。"""
    title = re.sub(r'[\r\n]+', ' ', str(title or 'BeatCut')).strip()[:60] or 'BeatCut'
    assets, max_end = {}, {}
    for row in rows:
        name = row.get('name')
        if name:
            if name not in assets:
                assets[name] = f'r{len(assets) + 2}'
            max_end[name] = max(max_end.get(name, 0), int(row['b']))
    total = sum(int(r['len']) for r in rows)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<!DOCTYPE fcpxml>',
        '<fcpxml version="1.10">',
        f'  <!-- 帶不過去：{escape(LOST)} -->',
        '  <resources>',
        f'    <format id="r1" name="FFVideoFormat{height}p{fps}" frameDuration="1/{fps}s" width="{width}" height="{height}"/>',
    ]
    for name, rid in assets.items():
        lines.append(f'    <asset id="{rid}" name="{escape(name)}" start="0s" duration="{_frac(max_end[name], fps)}" hasVideo="1" hasAudio="1" format="r1"/>')
    lines += [
        '  </resources>',
        '  <library>',
        f'    <event name="{escape(title)}">',
        f'      <project name="{escape(title)}">',
        f'        <sequence format="r1" duration="{_frac(total, fps)}" tcStart="0s" tcFormat="NDF">',
        '          <spine>',
    ]
    at = 0
    for row in rows:
        length = int(row['len'])
        name = row.get('name')
        if name:
            rid = assets[name]
            a, b, spd = int(row['a']), int(row['b']), float(row.get('speed', 1.0))
            if spd == 1.0:
                lines.append(f'            <asset-clip ref="{rid}" offset="{_frac(at, fps)}" name="{escape(name)}" start="{_frac(a, fps)}" duration="{_frac(length, fps)}"/>')
            else:
                lines.append(f'            <asset-clip ref="{rid}" offset="{_frac(at, fps)}" name="{escape(name)}" start="{_frac(a, fps)}" duration="{_frac(length, fps)}">')
                lines.append('              <timeMap>')
                lines.append(f'                <timept time="0s" value="{_frac(a, fps)}" interp="linear"/>')
                lines.append(f'                <timept time="{_frac(length, fps)}" value="{_frac(b, fps)}" interp="linear"/>')
                lines.append('              </timeMap>')
                lines.append('            </asset-clip>')
        else:
            label = escape(str(row.get('label') or '卡'))
            lines.append(f'            <gap name="{label}" offset="{_frac(at, fps)}" duration="{_frac(length, fps)}" start="0s"/>')
        at += length
    lines += [
        '          </spine>',
        '        </sequence>',
        '      </project>',
        '    </event>',
        '  </library>',
        '</fcpxml>',
    ]
    return '\n'.join(lines) + '\n'


def parse_fcpxml(text, fps=30):
    """讀回 build_fcpxml 寫出的 FCPXML 1.10 片段清單：[{'name', 'a', 'b', 'speed', 'len', 'at', 'black'}]。"""
    root = ET.fromstring(text)
    assets = {el.attrib['id']: el.attrib.get('name') for el in root.findall('.//resources/asset')}
    rows = []
    for node in root.findall('.//spine/*'):
        at = _parse_frac(node.attrib.get('offset'), fps)
        length = _parse_frac(node.attrib.get('duration'), fps)
        if node.tag == 'gap':
            rows.append({'name': None, 'a': 0, 'b': length, 'speed': 1.0, 'len': length, 'at': at, 'black': True})
        elif node.tag == 'asset-clip':
            name = assets.get(node.attrib.get('ref')) or node.attrib.get('name')
            a = _parse_frac(node.attrib.get('start'), fps)
            tpts = node.findall('./timeMap/timept')
            if len(tpts) >= 2:
                b = _parse_frac(tpts[-1].attrib.get('value'), fps)
                speed = round((b - a) / length, 4) if length else 1.0
            else:
                b, speed = a + length, 1.0
            rows.append({'name': name, 'a': a, 'b': b, 'speed': speed, 'len': length, 'at': at, 'black': False})
    return rows
