#!/usr/bin/env python3
"""剪輯台的 MCP（stdio、不需安裝套件）。接本機跑著的剪輯台（STUDIO_URL，預設 http://127.0.0.1:8765），
所以助理改的內容會直接出現在使用者開著的頁面上（頁面 ⌘Z 可退回）。
只有四個工具，細項走路由表 ROUTES：studio_read（看）、studio_edit（改，action 路由）、studio_render（出片）、studio_check（健檢）。
做法照其他剪輯 MCP：先讀再改、每次改完回傳落定後的紀錄、拒絕時說原因、出片是工作＋查狀態。
註冊（使用者自己決定要不要）：claude mcp add studio -- python3 -B <本檔絕對路徑>
"""
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import beatfit  # noqa: E402
import checkup  # noqa: E402
import core  # noqa: E402
import machine  # noqa: E402
import sound  # noqa: E402

URL = os.environ.get('STUDIO_URL', 'http://127.0.0.1:8765')
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # 本機連線不走代理
undo_stack = []

OVERLAY_FIELDS = ('asset', 'at', 'dur', 'mode', 'x', 'y', 'scale', 'opacity', 'shape', 'border', 'chroma',
                  'rotate', 'flip', 'shadow', 'blend', 'anim_in', 'anim_out', 'anim_dur', 'move', 'move_power', 'follow', 'keys', 'keep',
                  'track', 'from', 'volume', 'off')
AUDIO_FIELDS = ('asset', 'at', 'dur', 'volume', 'fade_in', 'fade_out', 'duck', 'keep')


def request(path, body=None, since=None):
    """since＝這份內容是看哪一版改的：有帶，伺服器才能和頁面上剛改的合併，不會整份蓋掉。"""
    headers = {} if body is None else {'X-Studio': '1', **({'X-Rev': str(since)} if since else {})}
    req = urllib.request.Request(URL + path, data=None if body is None else json.dumps(body).encode('utf-8'),
                                 headers=headers, method='GET' if body is None else 'POST')
    try:
        with OPENER.open(req, timeout=120) as res:
            data = res.read()
            ctype = res.headers.get_content_maintype()
            if ctype in ('image', 'application') and res.headers.get_content_subtype() != 'json':
                return data
            if ctype == 'text':
                return data.decode('utf-8')
            return json.loads(data)
    except urllib.error.HTTPError as error:
        raise ValueError(json.loads(error.read() or b'{}').get('error', str(error))) from error
    except OSError as error:
        raise ValueError(f'連不到剪輯台 {URL}（先啟動 app/studio/server.py）：{error}') from error


def project():
    return request('/api/project')


# ── 剪接（跟頁面同一套規則） ────────────────────
def clips_of(data, state):
    return [list(c) for c in core.resolve_clips(data['units'], state['clips'])]


def pick(clips, unit):
    found = [i for i, c in enumerate(clips) if c[0] == unit]
    if not found:
        raise ValueError(f'時間軸上沒有這一段：{unit}')
    return found


def edit_subtitle(data, state, args):
    shot = args['shot']
    original = next((s['sub'] for s in data['shots'] if s['id'] == shot), None)
    if original is None:
        raise ValueError(f'沒有這一鏡：{shot}')
    if args.get('text') is None or args['text'] == original:
        state['titles'].pop(shot, None)
    else:
        state['titles'][shot] = args['text']


def edit_card(data, state, args):
    edits = dict(state['card'].get(args['shot'], {}))
    if args.get('value') is None:
        edits.pop(args['path'], None)
    else:
        edits[args['path']] = args['value']
    state['card'].pop(args['shot'], None)
    if edits:
        state['card'][args['shot']] = edits


def edit_motion(data, state, args):
    state['motion'].pop(args['shot'], None)
    if args.get('motion') is not None:
        state['motion'][args['shot']] = args['motion']


def edit_sfx(data, state, args):
    state['sfx'].pop(args['shot'], None)
    if args.get('sfx') is not None:
        state['sfx'][args['shot']] = args['sfx']


def edit_burn(data, state, args):
    state['burn'] = bool(args['on'])


def adjust_set(data, state, args):
    """unit 省略或 *＝整支；values 只給要改的欄位（0＝歸零）；reset＝true 先清掉。"""
    unit = args.get('unit', '*')
    if unit != '*' and unit not in {u['u'] for u in data['units']}:
        raise ValueError(f'沒有這一段：{unit}')
    values = args.get('values', {})
    fields = {a['key'] for a in data['adjustments']}
    if not isinstance(values, dict) or set(values) - fields:
        raise ValueError(f'values 要是 {{欄位: 值}}，欄位有 {", ".join(sorted(fields))}')
    current = state['adjust'].get(unit, state['adjust'].get('*', {}))
    now = {} if args.get('reset') else dict(current)
    now.update(values)
    now = {k: v for k, v in now.items() if v}
    if unit == '*':
        state['adjust'] = {'*': now} if now else {}
    else:
        state['adjust'][unit] = now


def moves_of(item):
    return {k: v for k, v in item.items() if k in ('anim_in', 'anim_dur', 'move', 'move_power')}


def overlay_add(data, state, args):
    item = {'asset': args['asset'], 'at': args['at'], 'dur': args.get('dur', 3), 'mode': args.get('mode', 'corner')}
    for key in OVERLAY_FIELDS:
        if key in args and key not in ('asset', 'at', 'dur', 'mode'):
            item[key] = args[key]
    if 'track' not in item and item['mode'] in ('broll', 'corner'):       # 和頁面一樣：補畫面放 B-roll 軌（第 1 軌），小窗放它上面
        item['track'] = 1 if item['mode'] == 'broll' else 2
    if item['mode'] == 'corner' and not {'x', 'y', 'scale'} & set(args) and Path(item['asset']).suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp'):
        spot = request('/api/place', {**{k: item[k] for k in ('asset', 'at', 'dur')}, 'moving': moves_of(item)})
        item.update({k: spot[k] for k in ('scale', 'x', 'y')})
    state['overlays'].append(item)


def overlay_place(data, state, args):
    index = int(args['index'])
    item = state['overlays'][index]
    spot = request('/api/place', {**{k: item[k] for k in ('asset', 'at', 'dur')}, 'skip': index, 'moving': moves_of(item)})
    item.update({k: spot[k] for k in ('mode', 'scale', 'x', 'y')})


def overlay_update(data, state, args):
    item = state['overlays'][int(args['index'])]
    item.update({k: v for k, v in args.items() if k in OVERLAY_FIELDS})


def overlay_remove(data, state, args):
    state['overlays'].pop(int(args['index']))


def audio_add(data, state, args):
    name = str(args['asset'])
    volume = core.sfxkit.default_volume(name[4:]) if name.startswith('kit:') else 0
    item = {'asset': name, 'at': args['at'], 'volume': args.get('volume', volume)}
    for key in AUDIO_FIELDS:
        if key in args and key not in ('asset', 'at', 'volume'):
            item[key] = args[key]
    state['audio'].append(item)


def audio_update(data, state, args):
    item = state['audio'][int(args['index'])]
    item.update({k: v for k, v in args.items() if k in AUDIO_FIELDS})


def audio_remove(data, state, args):
    state['audio'].pop(int(args['index']))


def field_values(info, args):
    """項目自己宣告的參數（文字、貼紙的字、位置、大小…）。fields 裡給沒宣告的鍵就拒絕。"""
    extra = args.get('fields') or {}
    keys = {f['key'] for f in info.get('fields', [])}
    if set(extra) - keys:
        raise ValueError(f"{info['key']} 可調的參數只有：{', '.join(sorted(keys)) or '無'}")
    return extra


def effect_add(data, state, args):
    name = args['name']
    info = next((e for e in data['effects'] if name in (e['key'], e['name'])), None)
    if info is None:
        raise ValueError(f'沒有這個特效：{name}（studio_read what=effects 看清單）')
    if info['kind'] == 'transition':
        clips = clips_of(data, state)
        unit = args['unit']
        if not pick(clips, unit)[0]:
            raise ValueError('第一段前面沒有東西可以轉')
        a = clips[pick(clips, unit)[0]][1]
        state['fx'] = [x for x in state['fx'] if x.get('on', [None])[0] != unit]
        state['fx'].append({'name': info['key'], 'on': [unit, a], 'dur': args.get('dur', info['dur'])})
    else:
        at = args.get('at')
        if at is None:                                          # 給單元就放在那一段開頭
            clips, frames = clips_of(data, state), 0
            for u, a, b, v in clips[:pick(clips, args['unit'])[0]]:
                frames += core.assemble.out_frames(a, b, v)
            at = round(frames / data['fps'], 3)
        state['fx'].append({'name': info['key'], 'at': at, 'dur': args.get('dur', info['dur']),
                            'strength': args.get('strength', 1.0), **({'keys': args['keys']} if args.get('keys') else {}), **field_values(info, args)})


def effect_update(data, state, args):
    item = state['fx'][int(args['index'])]
    if item.get('keys') and 'keys' not in args:              # 換特效、或指定固定值：那個欄位就不再隨時間變
        fixed = set(args.get('fields') or {})
        left = [] if args.get('name', item['name']) != item['name'] else [{k: v for k, v in key.items() if k not in fixed} for key in item['keys']]
        item['keys'] = [key for key in left if len(key) > 1]
    item.update({k: v for k, v in args.items() if k in ('name', 'at', 'dur', 'strength', 'keys')})
    info = next((e for e in data['effects'] if e['key'] == item['name']), None)
    if info is not None:
        item.update(field_values(info, args))


def effect_remove(data, state, args):
    state['fx'].pop(int(args['index']))


def template_add(data, state, args):
    """在 at 秒（或 unit 開頭）套一整組；套完每一項都是獨立的。"""
    name = args['name']
    template = next((t for t in data['templates'] if name in (t['key'], t['name'])), None)
    if template is None:
        raise ValueError(f"沒有這個模板：{name}（有 {'、'.join(t['key'] + ' ' + t['name'] for t in data['templates'])}）")
    clips = clips_of(data, state)
    starts, frames = [], 0
    for u, a, b, v in clips:
        starts.append(frames / data['fps'])
        frames += core.assemble.out_frames(a, b, v)
    total = frames / data['fps']
    at = args['at'] if 'at' in args else starts[pick(clips, args['unit'])[0]]
    index = max(i for i, start in enumerate(starts) if start <= at + 1e-6)
    infos = {e['key']: e for e in data['effects']}
    for item in template['items']:
        if 'sound' in item:
            if at + item.get('from', 0) < total - 0.2:
                state['audio'].append({'asset': item['sound'], 'at': round(at + item.get('from', 0), 2), 'volume': item.get('db', -10),
                                       **({'dur': item['dur']} if item.get('dur') else {})})
            continue
        info = infos[item['name']]
        if item.get('join'):
            if index:
                unit, a = clips[index][0], clips[index][1]
                state['fx'] = [x for x in state['fx'] if x.get('on') != [unit, a]]
                state['fx'].append({'name': info['key'], 'on': [unit, a], 'dur': info['dur']})
            continue
        start = at + item.get('from', 0)
        if start < total - 0.2:
            params = {k: v for k, v in item.items() if k not in ('name', 'from', 'dur', 'join')}
            state['fx'].append({'name': info['key'], 'at': round(start, 2), 'strength': 1.0,
                                'dur': round(max(0.2, min(item.get('dur', info['dur']), total - start)), 2), **params})


def look_set(data, state, args):
    unit = args['unit']
    if unit not in {u['u'] for u in data['units']}:
        raise ValueError(f'沒有這一段：{unit}')
    now = {} if args.get('reset') else dict(state['look'].get(unit, {}))
    now.update(args.get('values') or {})
    state['look'].pop(unit, None)
    if now:
        state['look'][unit] = now


def voice_set(data, state, args):
    state['voice'] = {**state.get('voice', {}), **args}


def sound_level(data, state, args):
    got = request('/api/loudness/fix', {})
    state['audio'], state['voice'] = got['audio'], got['voice']
    now = got['loudness']
    return {'said': got['say'], 'loudness': {k: now[k] for k in ('voice', 'whole', 'music_under_voice', 'music_alone', 'say')}}


def output_set(data, state, args):
    args, size = dict(args), args.get('size')
    if size is not None:
        got = re.fullmatch(r'\s*(\d{1,5})\s*[x×*]\s*(\d{1,5})\s*', str(size))
        if not got:
            raise ValueError('size 要寫成「寬x高」，例如 1200x628')
        args.pop('size')
        args.update(sound.from_size(int(got[1]), int(got[2])))
    old = state.get('output', {})
    state['output'] = {**(sound.turned(old, args['ratio']) if 'ratio' in args else old), **args}


def substyle_set(data, state, args):
    state['substyle'] = {'style': args['style'], 'font': args.get('font', 'noto')} if args.get('style') else {}


def caption_edit(data, state, args):
    rows = [list(r) for r in state['captions'].get(args['asset'], [])]
    if not 0 <= args['index'] < len(rows):
        raise ValueError(f"{args['asset']} 沒有第 {args['index']} 句（有 {len(rows)} 句）")
    if args.get('text'):
        rows[args['index']][2] = args['text']
    else:
        del rows[args['index']]
    state['captions'][args['asset']] = rows


def _apply_clips_ripple(data, state, new_clips):
    """套用新的主軌片段並連動非轉場特效、疊加素材與音軌。"""
    was = [tuple(c) for c in clips_of(data, state)]
    state['clips'] = new_clips
    units_now = [u for u in data['units'] if not u.get('freeze') or u['u'] in state.get('freeze', [])]
    now = core.resolve_clips(units_now, state['clips'])
    core.ripple_state(state, was, now, data['fps'])


def only_clip(data, state, args):
    clips = clips_of(data, state)
    _apply_clips_ripple(data, state, [clips[i] for i in pick(clips, args['unit'])])


def clip_edit(change):
    def run(data, state, args):
        clips = clips_of(data, state)
        change(data, clips, args)
        _apply_clips_ripple(data, state, [[u, a, b, v] for u, a, b, v in clips])
    return run


def split(data, clips, args):
    at = int(args['frame'])
    for i in pick(clips, args['unit']):
        u, a, b, v = clips[i]
        if a + 3 <= at <= b - 3:
            clips[i:i + 1] = [[u, a, at, v], [u, at, b, v]]
            return
    raise ValueError('切點離段落邊緣太近，或不在這一段裡')


def delete(data, clips, args):
    found = pick(clips, args['unit'])
    clips.pop(found[min(int(args.get('piece', 0)), len(found) - 1)])


def move(data, clips, args):
    clip = clips.pop(pick(clips, args['unit'])[0])
    clips.insert(pick(clips, args['before'])[0] if args.get('before') else len(clips), clip)


def speed(data, clips, args):
    targets = range(len(clips)) if args.get('unit') in (None, '*') else pick(clips, args['unit'])
    for i in targets:
        clips[i][3] = float(args['speed'])


def trim_silence(data, clips, args):
    cards = {u['u'] for u in data['units'] if u['card']}
    out = []
    for u, a, b, v in clips:
        at = a
        for x, y in ([] if u in cards else data['quiet'].get(u, [])):
            x, y = max(x, a), min(y, b)
            if y - x >= 3:
                if x - at >= 3:
                    out.append([u, at, x, v])
                at = max(at, y)
        if b - at >= 3:
            out.append([u, at, b, v])
    clips[:] = out


def freeze_beat(data, state, args):
    """每個定格的開頭都落在音樂的拍子上：調定格長度，再把音樂的起點對到第一個定格。"""
    row = next((a for a in state['audio'] if a['asset'] == args['asset']), None)
    if row is None:
        raise ValueError('這首音樂還沒放上音軌，先用 audio_add')
    got = request('/api/beats?' + urllib.parse.urlencode({'asset': args['asset']}))['tempo']
    if not got:
        raise ValueError('這首聽不出固定的拍子，換一首鼓點清楚的')
    clips, most = clips_of(data, state), {u['u']: u['len'] for u in data['units'] if u.get('freeze')}
    fps, beat = data['fps'], 60 / got['bpm'] * data['fps']
    rows = [[core.assemble.out_frames(a, b, v), u in most, most.get(u, 0)] for u, a, b, v in clips]
    out, first = beatfit.fit(rows, beat, round(float(args.get('least', 1.0)) * fps))
    if first is None:
        raise ValueError('主軌上沒有定格，先用 freeze')
    _apply_clips_ripple(data, state, [[u, a, a + new if u in most else b, 1 if u in most else v] for (u, a, b, v), new in zip(clips, out)])
    row['at'] = round((first / fps - got['first']) % (60 / got['bpm']), 3)


def reset_clips(data, state, args):
    was = [tuple(c) for c in clips_of(data, state)]
    state['clips'] = []
    state['freeze'] = []
    units_now = [u for u in data['units'] if not u.get('freeze')]
    now = core.resolve_clips(units_now, [])
    core.ripple_state(state, was, now, data['fps'])


def word_cut(data, state, args):
    got = request('/api/words/cut', {'unit': args['unit'], 'from': args['from'], 'to': args['to'], 'clips': state['clips']})
    _apply_clips_ripple(data, state, got['clips'])


def cut_restore(data, state, args):
    got = request('/api/cuts/restore', {'rows': args['rows'], 'clips': state['clips']})
    _apply_clips_ripple(data, state, got['clips'])


def highlight_keep(data, state, args):
    got = request('/api/highlights/keep', {'unit': args['unit'], 'a': args['a'], 'b': args['b'], 'clips': state['clips']})
    _apply_clips_ripple(data, state, got['clips'])


def roughcut_apply(data, state, args):
    qs = urllib.parse.urlencode({'name': args['asset'], 'kinds': args.get('kinds', 'filler,retake')})
    got = request('/api/roughcut?' + qs)
    unit = f"v:{args['asset']}"
    drops = [(int(r['a']), int(r['b'])) for r in got.get('ranges', [])]
    if not drops:
        return
    clips = clips_of(data, state)
    out = []
    for u, a, b, v in clips:
        if u != unit:
            out.append([u, a, b, v])
            continue
        at = a
        for x, y in sorted(drops):
            x, y = max(x, a), min(y, b)
            if y - x >= core.MIN_CLIP:
                if x - at >= core.MIN_CLIP:
                    out.append([u, at, x, v])
                at = max(at, y)
        if b - at >= core.MIN_CLIP:
            out.append([u, at, b, v])
    if not out:
        raise ValueError('剪完一段都不剩')
    _apply_clips_ripple(data, state, out)


def caption_op(data, state, args):
    name = args['asset']
    got = request('/api/captions/edit', {'name': name, 'op': args['op'], 'index': args['index'],
                                         'at': args.get('at'), 'rows': state['captions'].get(name)})
    state['captions'][name] = got['rows']


def glossary_apply(data, state, args):
    got = request('/api/glossary/apply', {'captions': state['captions']})
    state['captions'] = got['captions']


def brand_apply(data, state, args):
    got = request('/api/brand/apply', {'key': args['key'], 'overlays': state['overlays'],
                                       'clips': state['clips'], 'output': state['output']})
    if 'overlays' in got:
        state['overlays'] = got['overlays']
    if got.get('audio'):
        state['audio'].append(got['audio'])
    if got.get('substyle'):
        state['substyle'] = got['substyle']
    if got.get('output'):
        state['output'] = got['output']


def template_fill(data, state, args):
    got = request('/api/template/fill', {'slots': args['slots'], 'clips': state['clips'],
                                         'overlays': state['overlays'], 'at': args.get('at', 0)})
    state['overlays'].extend(got.get('overlays', []))


def auto_cover(data, state, args):
    got = request('/api/cover/auto', {'clips': state['clips'], 'overlays': state['overlays'],
                                      'captions': state['captions']})
    state['overlays'].extend(got.get('overlays', []))


# 路由表：action → (處理函式, 參數, 說明)
ROUTES = {
    'subtitle': (edit_subtitle, 'shot, text（null＝改回原文，""＝不顯示）', '改一鏡的字幕'),
    'card': (edit_card, 'shot, path, value（null＝改回原本）', '改畫面上的字／圖示／顏色；path 由 studio_read shot 取得'),
    'motion': (edit_motion, 'shot, motion（null＝原本）', '換這一鏡的動法'),
    'sfx': (edit_sfx, 'shot, sfx（""＝靜音，null＝原本）', '換這一鏡的卡片音效'),
    'burn': (edit_burn, 'on', '字幕要不要燒進畫面'),
    'overlay_place': (overlay_place, 'index', '重新偵測人的位置，把這張圖擺到不擋人的地方'),
    'overlay_add': (overlay_add, 'asset, at(秒), dur, mode(broll|full|corner|split|cutout|chroma), x, y(左上角在畫面的 0-1；圖片省略＝自動偵測人的位置再擺), scale(寬佔畫面 0-1，省略＝自動), opacity, shape, border, chroma, rotate, flip, shadow, blend, anim_in, anim_out, anim_dur, move(一直動：shake|jump|beat|swing|float|jelly|turn|blink), move_power(0.2-2), follow, keys, keep, track(第幾軌：1 最下面，大的蓋住小的；省略＝自動疊在最上面), from(影片從第幾秒開始), volume(影片自己的聲音 dB；省略＝不出聲), off(true＝先藏起來)', '疊圖片或影片；broll＝滿版蓋住、人聲照走'),
    'overlay_update': (overlay_update, 'index, 以及要改的 overlay 欄位（at, dur, mode, x, y, scale, opacity, shape, border, chroma, rotate, flip, shadow, blend, anim_in, anim_out, anim_dur, move, move_power, follow, keys, keep, track, from, volume, off）', '改疊加素材'),
    'overlay_remove': (overlay_remove, 'index', '拿掉疊加素材'),
    'audio_add': (audio_add, 'asset(檔名、sfx:名稱，或音效包 kit:代號), at(秒), volume(dB，-40..20), dur(只放幾秒，從 at 算；不給＝整個放完), fade_in, fade_out, duck, keep', '加音軌'),
    'audio_update': (audio_update, 'index, 以及要改的 audio 欄位（at, dur, volume, fade_in, fade_out, duck, keep）', '改音軌'),
    'audio_remove': (audio_remove, 'index', '拿掉音軌'),
    'split': (clip_edit(split), 'unit, frame(單元內第幾格)', '把一段切開（會連動特效/素材/音軌）'),
    'delete': (clip_edit(delete), 'unit, piece', '刪掉一段（會連動）'),
    'move': (clip_edit(move), 'unit, before(省略＝移到最後)', '換順序（會連動）'),
    'speed': (clip_edit(speed), 'unit(省略或 *＝全部), speed(0.5-2)', '變速（會連動）'),
    'trim_silence': (clip_edit(trim_silence), '無', '剪掉所有空白（會連動）'),
    'reset_clips': (reset_clips, '無', '還原剪接（會連動）'),
    'only': (only_clip, 'unit', '只留這一段（會連動）'),
    'word_cut': (word_cut, 'unit, from, to（逐詞稿起迄字索引）', '逐詞稿刪字＝剪片（會連動）'),
    'cut_restore': (cut_restore, 'rows([[unit, a, b], ...])', '救回被剪掉的刀（會連動）'),
    'highlight_keep': (highlight_keep, 'unit, a, b（格數）', '只留精華片段（會連動）'),
    'roughcut_apply': (roughcut_apply, 'asset(影片檔名), kinds(預設 filler,retake)', '依逐詞稿自動剪贅字／重講（會連動）'),
    'fx_add': (effect_add, 'name, at(秒) 或 unit, dur, strength(0.1-1), fields{該項目的參數}, keys[{t:0-1, 欄位:值}]（數值隨時間變，只有 number 欄位）；轉場給 unit（放在那段開頭）',
               '加特效、濾鏡、鏡頭動作、轉場、文字、貼紙'),
    'fx_update': (effect_update, 'index, name, at, dur, strength, fields{該項目的參數}, keys[{t:0-1, 欄位:值}]（給 [] 就取消變化）', '改特效、轉場、文字、貼紙'),
    'fx_remove': (effect_remove, 'index', '拿掉特效或轉場'),
    'adjust': (adjust_set, 'unit(省略或 *＝整支), values{brightness,contrast,saturation,exposure,temperature,tint,highlights,shadows,vibrance: -100..100, sharpen: 0..100}, reset', '調亮度對比色溫等'),
    'asset_add': (None, 'path(這台電腦上的檔案完整路徑)', '把影片、照片、聲音收進素材夾，回傳檔名；再用 video_add、overlay_add、audio_add 或 board 的 swap 放上去。只收使用者指定的檔'),
    'video_add': (None, 'asset(素材夾裡的影片), index(第幾段前面，省略＝最後)', '自己的影片放上主軌（會連動）'),
    'freeze': (None, 'unit, frame(單元內第幾格), seconds(0.2-10，省略＝2), index(第幾段前面，省略＝當場切開插入)', '定格某一格（會連動）'),
    'freeze_beat': (freeze_beat, 'asset(音軌上的音樂), least(定格最短幾秒，省略＝1)', '卡點：微調每個定格的長度，讓定格都落在這首音樂的拍子上（說話的段落不動）'),
    'template': (template_add, 'name, at(秒) 或 unit', '在那個時間套一整組模板'),
    'template_fill': (template_fill, 'slots, at(省略＝0)', '把本片素材自動填進模板的素材欄位'),
    'auto_cover': (auto_cover, '無', '自動補畫面（依字幕間隔疊 B-roll）'),
    'brand_save': (None, 'name, overlays, audio, substyle, output, total（或 delete: key）', '存／刪品牌包'),
    'brand_apply': (brand_apply, 'key', '套用品牌包'),
    'glossary_save': (None, 'text（每行 錯字=正字）', '存共用詞庫'),
    'glossary_apply': (glossary_apply, '無', '照詞庫修目前字幕'),
    'look': (look_set, 'unit, values{flip,vflip: true|false, rotate: 0|90|180|270, zoom: 1-3, panx,pany: -1..1, reverse: true|false}, reset',
             '鏡像、旋轉、裁切放大、倒放'),
    'voice': (voice_set, 'effect(""|chipmunk|high|deep|monster|phone|radio|echo|hall|robot), denoise, loudnorm, gain{主軌影片檔名: 原本的聲音加減幾 dB，-40..20}（整份換掉）', '整支聲音效果、每支影片原本的聲音大小（出片時套）'),
    'sound_level': (sound_level, '無', '音量一鍵調好：照現在的剪接量說話、配樂、音效，自動調到合適（不用先出片，約幾秒）；配樂和音效都放好了再用'),
    'output': (output_set, 'ratio(16:9|9:16|1:1|4:5|3:4), height(2160|1080|720), size(自訂尺寸「寬x高」像素，例如 1200x628；用了就不用 ratio、height), fill(auto 跟臉裁|blur|black|crop|window 直播小窗：人放在圓角框裡、上面留給標題)', '出片比例與解析度'),
    'captions': (None, 'asset(主軌上自己的影片), role(省略＝source)', '自動字幕：本機聽寫那支影片。長片一邊聽一邊放上聽好的，進度看 studio_read what=status'),
    'captions_stop': (None, '無', '聽寫先停下來：聽好的留著，再用 captions 從那裡接著聽'),
    'caption_edit': (caption_edit, 'asset, index(第幾句，從 0), text（""＝刪掉這句）', '改自動字幕的一句'),
    'caption_op': (caption_op, 'asset, op(split|merge|shift_left|shift_right), index, at(split 位置，可省)', '字幕細修：分行、合併、挪詞'),
    'substyle': (substyle_set, 'style(花字樣式代號，省略＝原版面), font', '整支字幕的樣式'),
    'role_set': (None, 'name, role(main|cover|card|music|sfx|voice|null)', '設定素材分類；voice＝配音（算說話，配樂會讓開）'),
    'asset_pin': (None, 'name, on(true|false)', '固定或取消固定素材'),
    'asset_hide': (None, 'name, hidden(true|false)', '從素材清單隱藏或顯示'),
    'dub': (None, 'voice', '執行配音'),
    'board': (None, 'op(add|set|swap|move|remove|ratio|cards)；add: rows[{note, seconds, image(素材檔名，可省), card(特效字卡，可省：slam|bounce|lock|behind|burst|auto，note 用｜分開說明和重點字)}], index(可省), ratio(第一次可帶)；set: id, note, seconds, image, card, sound(字卡音效 true|false), from(影片從第幾秒)；cards: card(全部文字卡一起換，auto＝輪流、null＝一般), sound(全部字卡音效開關，可只帶這個)；swap: rows[{id, video(素材檔名；null＝退回圖)}]；move: id, to；remove: id；ratio: ratio',
              '分鏡板：先排每顆鏡頭的圖和秒數，直接變成時間軸，影片做好再一顆一顆換上去'),
    'placeholder': (None, 'kind(talking|vlog)', '產生佔位人物影片'),
    'teardown': (None, 'name(影片檔名), layers(預設 true)', '拆解參考影片的切法與畫面層'),
    'route': (None, 'features, want(可省), chosen(可省)', '依素材特徵推薦模板路由'),
    'library_take': (None, 'source, id（studio_read what=library 查）', '把免費素材收進這個專案，回傳檔名'),
    'project_new': (None, 'name', '建立空白專案並切換過去'),
    'project_open': (None, 'name', '切換到指定專案'),
}


# ── 三個工具 ──────────────────────────────────
def summary(data, state):
    clips = clips_of(data, state)
    seconds = sum(core.assemble.out_frames(a, b, v) for _, a, b, v in clips) / data['fps']
    return {'seconds': round(seconds, 2), 'clips': len(clips), 'clips_changed': bool(state['clips']),
            'subtitles_changed': sorted(state['titles']), 'card_changed': state['card'], 'motion': state['motion'],
            'sfx': state['sfx'], 'overlays': state['overlays'], 'audio': state['audio'], 'burn': state['burn'],
            'fx': state['fx'], 'footage': state['footage'], 'adjust': state['adjust'], 'look': state['look'], 'freeze': state['freeze'],
            'board': core.board.spots(state.get('board', []), clips), 'voice': state['voice'], 'output': state['output'], 'substyle': state['substyle'],
            'captions': {name: len(rows) for name, rows in state['captions'].items()}}


def film_still(data, state, frame, wait=12):
    """成片第 frame 格的圖：先問即時預覽（跟出片同一套算法），問不到就用版面試看，再不行就只給那一段的畫面。回傳 (JPEG, 要說明的話)。"""
    end, near = time.time() + wait, None
    while time.time() < end:
        try:
            got = request(f'/api/live?at={frame}&from={frame}&count=1&wait=1500')
        except ValueError:
            break
        head, _, rest = got.partition(b'\n')
        head = json.loads(head)
        if head.get('off') or head.get('error'):
            break
        if head.get('frames') and head['frames'][0][0] == frame:
            near = rest[:head['frames'][0][1]]
            if not head.get('rough'):
                return near, ''
        time.sleep(0.3)
    else:
        if near:
            return near, '還在把人的位置看仔細，字的位置可能會再差一點點'
    try:
        return request(f'/api/layout?frame={frame}'), '這張沒有特效'
    except ValueError:
        at = 0
        for unit, a, b, speed in clips_of(data, state):
            long = core.assemble.out_frames(a, b, speed)
            if frame < at + long:
                return request('/api/still?' + urllib.parse.urlencode({'unit': unit, 'frame': min(a + round((frame - at) * speed), b - 1)})), '這張只有主畫面，沒有字幕、疊圖和特效'
            at += long
        raise


def tool_read(args):
    what = args.get('what', 'overview')
    if what == 'routes':
        return {name: {'args': params, 'does': note} for name, (_, params, note) in ROUTES.items()}
    if what == 'library':                                    # 免費素材：用中文或英文找，不給字就列分類和數量
        words, rows = str(args.get('find') or '').lower().split(), []
        for source in request('/api/library')['sources']:
            if source['key'] == 'mine':
                continue
            for item in source['items']:
                if all(w in (item.get('words') or item['name'].lower()) for w in words):
                    rows.append({'source': source['key'], **{k: item[k] for k in ('id', 'name', 'group', 'use', 'licence', 'seconds', 'kind', 'place', 'motion') if item.get(k)}})
        if words:
            return {'found': len(rows), 'items': rows[:30], 'next': 'studio_edit action=library_take args={source,id} 收進專案，再用回傳的檔名 overlay_add（place 是 auto＝不用給 x、y，會自己看人在哪；其他的直接帶進去）或 audio_add'}
        count = {}
        for r in rows:
            count[r.get('group', r['source'])] = count.get(r.get('group', r['source']), 0) + 1
        return {'groups': count, 'next': '加 find=關鍵字 找素材，例如 find=驚訝'}
    if what == 'status':
        return request('/api/status')
    if what == 'words':
        return request('/api/words')
    if what == 'cuts':
        return request('/api/cuts')
    if what == 'highlights':
        qs = urllib.parse.urlencode({'want': args.get('want', 30), 'count': args.get('count', 3)})
        return {**request('/api/highlights?' + qs), 'next': 'full 是整段的字：先讀過，挑開頭聽得懂、結尾講完、沒有粗話（rude=0）的；頭尾不對就照 what=words 的時間（秒×fps＝格）改 a、b，再 highlight_keep'}
    if what == 'density':
        return request('/api/density')
    if what == 'safezone':
        return request('/api/safezone')
    if what == 'loudness':
        return request('/api/loudness')
    if what == 'polish':
        return request('/api/polish')
    if what == 'projects':
        return request('/api/projects')
    if what == 'caption_parts':
        return request('/api/captions/parts')
    if what == 'beats':
        if not args.get('asset'):
            raise ValueError('beats 需要 asset（音訊檔名）')
        return request('/api/beats?' + urllib.parse.urlencode({'asset': args['asset']}))
    if what == 'roughcut':
        if not args.get('asset'):
            raise ValueError('roughcut 需要 asset（影片檔名）')
        return request('/api/roughcut?' + urllib.parse.urlencode({'name': args['asset'], 'kinds': args.get('kinds', 'filler,retake')}))
    if what == 'textfile':
        kind = args.get('kind', 'srt')
        return {'kind': kind, 'content': request('/api/textfile?' + urllib.parse.urlencode({'kind': kind}))}
    data = project()
    state = data['state']
    if what == 'overview':
        return dict(summary(data, state), shots=len(data['shots']), preview_built=data['built']['clean'])
    if what == 'glossary':
        return {'glossary': data.get('glossary', '')}
    if what == 'brands':
        return {'brands': data.get('brands', [])}
    if what == 'captions':
        return {name: [{'index': i, 'from': round(a / data['fps'], 2), 'to': round(b / data['fps'], 2), 'text': t}
                       for i, (a, b, t) in enumerate(rows)] for name, rows in state['captions'].items()}
    if what in ('shots', 'subtitles'):
        start = {}
        at = 0
        for u, a, b, v in clips_of(data, state):
            start.setdefault(u, round(at / data['fps'], 2))
            at += core.assemble.out_frames(a, b, v)
        return [{'shot': s['id'], 'at': start.get(s['id']), 'sub': state['titles'].get(s['id'], s['sub']),
                 **({} if what == 'subtitles' else {'tag': s['tag'], 'motion': state['motion'].get(s['id'], s['motion'])})}
                for s in data['shots']]
    if what == 'effects':                                    # 給 tab 就回那一類的完整參數；不給只回代號與名稱
        if args.get('tab'):
            return [e for e in data['effects'] if e['tab'] == args['tab']]
        out = {}
        for e in data['effects']:
            out.setdefault(e['tab'], []).append(f"{e['key']} {e['name']}")
        return out
    if what == 'templates':
        return data['templates']
    if what == 'assets':
        return {'assets': data['assets'], 'sfx': data['sfx'], 'icons': data['icons'], 'tones': data['tones']}
    if what == 'frame':                                      # 成片某一秒的樣子：分鏡板、字卡、自己的影片、特效都看得到
        rows = {r['id']: r for r in core.board.spots(state.get('board', []), clips_of(data, state))}
        total = summary(data, state)['seconds']
        at = args.get('at')
        if at is None:
            row = rows.get(str(args.get('shot')))
            if row is None:
                raise ValueError('frame 要給 at（第幾秒），或 shot（分鏡板的編號，例如 k1）')
            at = row['at'] + row['seconds'] * 0.8             # 字卡動完、還沒換下一顆
        if not 0 <= float(at) <= total:
            raise ValueError(f'這支片只有 {total} 秒')
        picture, note = film_still(data, state, max(0, min(round(float(at) * data['fps']), round(total * data['fps']) - 1)))
        return {'at': round(float(at), 2), 'seconds': total, **({'note': note} if note else {}), '_image': picture}
    if what == 'shot':
        unit = next((u for u in data['units'] if u['u'] == args.get('shot')), None)
        if unit is None:
            raise ValueError(f"沒有這一鏡：{args.get('shot')}（分鏡板和自己的影片改用 what=frame 看畫面）")
        frame = int(args.get('frame', unit['len'] - 2))
        query = f"?shot={unit['u']}&frame={frame}"
        out = {'shot': unit['u'], 'frames': unit['len'], 'objects': request('/api/objects' + query)['objects']}
        if args.get('image'):
            out['_image'] = request('/api/still' + query)
        return out
    raise ValueError('what 只能是 overview|shots|subtitles|captions|caption_parts|words|cuts|highlights|roughcut|density|safezone|glossary|brands|polish|beats|textfile|projects|frame|shot|assets|effects|templates|status|routes')


DIRECT_POST = {
    'brand_save': '/api/brand',
    'glossary_save': '/api/glossary',
    'role_set': '/api/role',
    'asset_pin': '/api/pin',
    'asset_hide': '/api/asset',
    'dub': '/api/dub',
    'placeholder': '/api/placeholder',
    'teardown': '/api/teardown',
    'route': '/api/route',
    'library_take': '/api/library/take',
    'project_new': '/api/project/new',
    'project_open': '/api/project/open',
}


def add_asset(ask):
    if not ask.get('path'):
        raise ValueError(f"asset_add 的參數不對（要 {ROUTES['asset_add'][1]}）")
    path = Path(str(ask['path'])).expanduser()
    if not path.is_file():
        raise ValueError(f'找不到這個檔：{path}')
    if path.suffix.lower() not in core.KINDS:
        raise ValueError(f'不收這種檔：{path.suffix or path.name}（只收影片、照片、聲音）')
    with open(path, 'rb') as file:
        req = urllib.request.Request(URL + '/api/upload?' + urllib.parse.urlencode({'name': path.name}), data=file, method='POST',
                                     headers={'X-Studio': '1', 'Content-Type': 'application/octet-stream', 'Content-Length': str(path.stat().st_size)})
        try:
            with OPENER.open(req, timeout=600) as res:
                done = json.loads(res.read())
        except urllib.error.HTTPError as error:
            raise ValueError(json.loads(error.read() or b'{}').get('error', str(error))) from error
        except OSError as error:
            raise ValueError(f'傳不進剪輯台 {URL}：{error}') from error
    return {'asset': done['name']}


def tool_edit(args):
    action = args.get('action')
    ask = args.get('args') or {}
    if action == 'asset_add':
        return dict(add_asset(ask), done=action)
    if action in DIRECT_POST:
        if action in ('project_new', 'project_open'):
            undo_stack.clear()
        done = dict(request(DIRECT_POST[action], ask), done=action)
        if action == 'library_take':                          # 只回檔名，不把整份素材清單倒給助理
            done.pop('assets', None)
        return done
    data = project()
    state = data['state']
    before, since, told = json.loads(json.dumps(state)), data.get('rev'), None
    if action == 'undo':
        if not undo_stack:
            raise ValueError('沒有可退回的（頁面上也能按 ⌘Z）')
        state, since = undo_stack.pop()          # 以「我那次改完的版本」為起點合併：只退自己的，不動別人之後改的
    elif action == 'captions':
        try:
            name = ask['asset']
        except (KeyError, TypeError) as error:
            raise ValueError(f'captions 的參數不對（要 {ROUTES[action][1]}）：{error!r}') from error
        body = {'name': name, **({'role': ask['role']} if ask.get('role') else {})}
        return dict(request('/api/captions', body), done=action)
    elif action == 'captions_stop':
        return dict(request('/api/captions/stop', {}), done=action)
    elif action in ('video_add', 'freeze', 'board'):
        try:
            if action == 'freeze':
                done = request('/api/freeze', ask)
            elif action == 'board':
                done = request('/api/board', ask)
            else:
                done = request('/api/footage', {'name': ask['asset'], 'index': ask.get('index')})
            saved = done['state']
        except (KeyError, TypeError) as error:
            raise ValueError(f'{action} 的參數不對（要 {ROUTES[action][1]}）：{error!r}') from error
        undo_stack.append((before, done.get('rev')))
        extra = {'board': done['board'], 'said': done['said']} if action == 'board' else {}
        return dict(summary(project(), saved), done=action, **extra)
    elif action in ROUTES:
        try:
            told = ROUTES[action][0](data, state, ask)
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError(f'{action} 的參數不對（要 {ROUTES[action][1]}）：{error!r}') from error
    else:
        raise ValueError(f'沒有這個 action：{action}。可用：{", ".join(ROUTES)}, undo')
    done = request('/api/state', state, since)
    saved = done['state']
    if action != 'undo':
        undo_stack.append((before, done.get('rev')))
    return dict(summary(project() if saved['footage'] != data['state']['footage'] or saved['freeze'] != data['state']['freeze'] else data, saved), done=action, **(told if action == 'sound_level' else {}))      # 主軌的影片變了（例如退回上一步）：段落清單要重讀


def tool_check(_args):
    """健檢不用先開剪輯台；只看、只建議，不安裝。"""
    found = checkup.report()
    return dict(found, say=checkup.words(found))


def tool_render(args):
    action = args.get('action', 'status')
    if action == 'status':
        return request('/api/status')
    if action not in ('preview', 'export'):
        raise ValueError('action 只能是 preview|export|status')
    return request('/api/prepare' if action == 'preview' else '/api/render', {})


TOOLS = {
    'studio_read': (tool_read, '看剪輯台現況。what：overview（預設）、shots、subtitles、captions、caption_parts、words、cuts、highlights、roughcut、density、safezone、glossary、brands、polish、loudness（上次出片或 sound_level 量到的說話、配樂、音效各多大聲，附建議；old=true 是量完又改過）、beats、textfile（kind=srt|vtt|txt|chapters|edl|fcpxml|notes）、projects、frame（看成片某一秒的畫面：at=秒，或 shot=分鏡板編號）、shot（模板字卡的鏡頭，image=true 附畫面）、'
                    'assets、library（免費素材，find=關鍵字）、effects（tab=fx|trans|filter|motion|text|sticker）、templates、status、'
                    'routes（studio_edit 各 action 的參數）。改之前先讀。',
                    {'what': {'type': 'string'}, 'shot': {'type': 'string'}, 'frame': {'type': 'integer'}, 'at': {'type': 'number'}, 'image': {'type': 'boolean'},
                     'tab': {'type': 'string'}, 'asset': {'type': 'string'}, 'kind': {'type': 'string'}, 'kinds': {'type': 'string'},
                     'want': {'type': 'number'}, 'count': {'type': 'integer'}, 'find': {'type': 'string'}}),
    'studio_edit': (tool_edit, '改剪輯台（使用者的頁面會跟著更新）。action：' + '、'.join(ROUTES) + '、undo。參數放 args，'
                    '格式用 studio_read what=routes 查。', {'action': {'type': 'string'}, 'args': {'type': 'object'}}),
    'studio_render': (tool_render, '出片。action：preview（更新預覽片）、export（出成片）、status（查進度）。',
                      {'action': {'type': 'string'}}),
    'studio_check': (tool_check, '健檢：這台電腦缺什麼軟體，附官方頁面。不會安裝、不會下載，要不要裝由使用者決定。', {}),
}


def handle(message):
    method, ident = message.get('method'), message.get('id')
    if ident is None:
        return None
    if method == 'initialize':
        result = {'protocolVersion': message.get('params', {}).get('protocolVersion', '2025-06-18'),
                  'capabilities': {'tools': {}}, 'serverInfo': {'name': 'studio', 'version': '1.0'}}
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        result = {'tools': [{'name': name, 'description': note, 'inputSchema': {'type': 'object', 'properties': props}}
                            for name, (_, note, props) in TOOLS.items()]}
    elif method == 'tools/call':
        params = message.get('params', {})
        tool = TOOLS.get(params.get('name'))
        try:
            if tool is None:
                raise ValueError(f"沒有這個工具：{params.get('name')}")
            out = tool[0](params.get('arguments') or {})
            content = []
            if isinstance(out, dict) and '_image' in out:
                content.append({'type': 'image', 'mimeType': 'image/jpeg', 'data': base64.b64encode(out.pop('_image')).decode()})
            content.insert(0, {'type': 'text', 'text': json.dumps(out, ensure_ascii=False)})
            result = {'content': content}
        except (ValueError, KeyError, TypeError) as error:
            result = {'content': [{'type': 'text', 'text': f'ERROR {error}'}], 'isError': True}
    else:
        return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32601, 'message': f'unknown method {method}'}}
    return {'jsonrpc': '2.0', 'id': ident, 'result': result}


def main():
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            reply = handle(json.loads(line))
        except json.JSONDecodeError:
            reply = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'parse error'}}
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + '\n')
            sys.stdout.flush()
    return 0


if __name__ == '__main__':
    machine.speak_utf8()
    sys.exit(main())
