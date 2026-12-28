"""品牌包：把「這個頻道長什麼樣」存成一份——字幕樣式與字型、版型主色、整支都在的角落標誌（位置、大小）、曲庫配樂。
套用＝一次把這幾樣放到另一支片上。純函式，不讀檔、不改任何東西（搬標誌檔、存清單在 core.py）。

品牌包＝{'name', 'substyle'?: {'style', 'font'}, 'accent'?: '#rrggbb', 'logo'?: {'asset', 樣子…}, 'music'?: {'track', 'volume'}}
不變量（test_brand.py）：存下來的只有這四樣、沒有的就不存；套用後標誌整支都在、標成「保留」（清空時不會被清掉）、同一個標誌不會疊兩個；
  其他疊加素材原樣；套兩次和套一次一樣；同一支片存了再套回去，字幕樣式、主色、標誌的位置大小都不變；
  做不到的（標誌檔不在、沒套版型所以主色用不上）不硬做，逐條說明；同輸入同輸出、不改傳進來的東西。
"""
import math
import re

LOOK = ('x', 'y', 'scale', 'opacity', 'shape', 'border')
MIN_SHARE = 0.5            # 角落的圖要蓋住片長一半以上才算標誌
COLOR = re.compile(r'^#[0-9a-fA-F]{6}$')
MAX_NAME = 30


def capture(name, overlays, audio, substyle, output, kinds, dur, track_of):
    """從目前的片子抓出品牌包。kinds＝{素材名: 'image'／'video'／'audio'}；track_of(素材名)＝曲庫裡的路徑或 None。"""
    name = str(name or '').strip()
    if not 0 < len(name) <= MAX_NAME:
        raise ValueError(f'品牌包名稱要 1 到 {MAX_NAME} 個字')
    kit = {'name': name}
    if isinstance(substyle, dict) and substyle.get('style'):
        kit['substyle'] = {'style': substyle['style'], 'font': substyle.get('font', 'noto')}
    if isinstance(output, dict) and output.get('theme') and COLOR.match(str(output.get('accent', ''))):
        kit['accent'] = output['accent'].lower()
    marks = [o for o in overlays if o.get('mode') == 'corner' and kinds.get(o.get('asset')) == 'image' and o['dur'] >= dur * MIN_SHARE]
    if marks:
        mark = max(marks, key=lambda o: (o['dur'], -o['at']))
        kit['logo'] = {'asset': mark['asset'], **{k: mark[k] for k in LOOK if k in mark}}
    for item in audio:
        asset = str(item.get('asset', ''))
        track = None if asset.startswith(('kit:', 'sfx:', 'dub_')) else track_of(asset)
        if track:
            kit['music'] = {'track': track, 'volume': item.get('volume', -18)}
            break
    if len(kit) == 1:
        raise ValueError('這支片上沒有可以存成品牌包的東西（字幕樣式、版型主色、整支都在的角落標誌、曲庫配樂，至少要有一樣）')
    return kit


def parts(kit):
    """「字幕樣式、標誌、配樂」。"""
    names = {'substyle': '字幕樣式', 'accent': '主色', 'logo': '標誌', 'music': '配樂'}
    return '、'.join(text for key, text in names.items() if key in kit)


def apply(kit, overlays, output, dur, logo_ready=True):
    """套到一支片上：回傳 {'substyle'?, 'accent'?, 'overlays': 新的疊加素材, 'music'?, 'done': [套了什麼], 'notes': [做不到的說明]}。
    logo_ready＝標誌檔已經在這個專案的素材裡。配樂只回傳要哪一首（複製進專案、放上音軌由呼叫的人做）。"""
    out = {'overlays': [dict(o) for o in overlays], 'done': [], 'notes': []}
    if kit.get('substyle'):
        out['substyle'] = dict(kit['substyle'])
        out['done'].append('字幕樣式')
    if kit.get('accent'):
        if (output or {}).get('theme'):
            out['accent'] = kit['accent']
            out['done'].append('主色')
        else:
            out['notes'].append('主色要先選版型才看得到，這次沒套')
    logo = kit.get('logo')
    if logo:
        if not logo_ready:
            out['notes'].append(f'標誌檔 {logo["asset"]} 不見了，這次沒放')
        elif dur < 0.2:
            out['notes'].append('片子太短，標誌沒放')
        else:
            out['overlays'] = [o for o in out['overlays'] if not (o.get('asset') == logo['asset'] and o.get('mode') == 'corner')]
            out['overlays'].append({'asset': logo['asset'], 'at': 0, 'dur': math.floor(dur * 100 + 1e-6) / 100, 'mode': 'corner', 'keep': True, **{k: logo[k] for k in LOOK if k in logo}})
            out['done'].append('標誌')
    if kit.get('music'):
        out['music'] = dict(kit['music'])
        out['done'].append('配樂')
    return out
