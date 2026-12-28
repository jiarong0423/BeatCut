"""模板的素材欄位：存模板時把疊加素材的位置記成欄位（補畫面 1、圖卡 2…），套用時照角色把這支片的素材填進去。
純函式，不讀專案、不改任何東西。

欄位＝{'role': 'cover'（補畫面，要影片）或 'card'（圖卡，要圖片）, 'label': 白話名字, 'from': 從片頭算第幾秒,
       'dur': 長度, 'mode': 擺法, …樣子（去背、透明度、小窗大小外形位置）}；整支都蓋著的另外標 'whole'。
填欄位的規則（素材長短不合怎麼辦，寫死在這裡、套用時逐條回報）：
  1. 欄位照時間順序填；同一個角色的素材照素材庫的順序拿，一個素材只用一次，已經放在片子上的不再拿。
  2. 欄位的起點已經超過片尾（或離片尾不到 MIN 秒）→ 不放。
  3. 欄位比片子剩下的長 → 截到片尾；標 whole 的一律蓋到片尾。
  4. 影片素材比欄位短 → 欄位縮成素材的長度（不重播、不放慢）；比欄位長 → 只用開頭那一段。圖片沒有長短，填滿欄位。
  5. 縮完不到 MIN 秒 → 不放；本身不到 MIN 秒的影片素材不拿來填。
  6. 那個時間片子上已經有滿版的畫面 → 不放（不蓋掉你自己放的）。
  7. 這個角色的素材不夠 → 欄位空著。
不變量（test_slots.py）：放進去的每一項都在片長內、至少 MIN 秒、不比欄位長（whole 例外）、影片不比素材長；素材不重複、不拿已經放上去的；
  每個欄位不是放了就是有一句說明（縮短的兩個都有）；不跟片子上原有的滿版畫面重疊；同一支片存了馬上套回去＝原來的位置和長度；
  同輸入同輸出、不改傳進來的東西。
"""
import math

MIN = 0.5
ROLE_OF = {'video': 'cover', 'image': 'card'}
NAMES = {'cover': '補畫面', 'card': '圖卡'}
LOOK = ('chroma', 'opacity', 'scale', 'shape', 'border', 'x', 'y')
MODES = ('full', 'corner', 'broll', 'split', 'cutout')
MAX_SLOTS = 60


def capture(overlays, kinds, dur):
    """目前的疊加素材 → 欄位。kinds＝{素材名: 'video' 或 'image'}；dur＝片長（秒）。認不得的素材跳過。"""
    out, count = [], {}
    for item in sorted(overlays, key=lambda o: (o['at'], o['dur'])):
        role = ROLE_OF.get(kinds.get(item['asset']))
        if role is None or item.get('mode') not in MODES:
            continue
        count[role] = count.get(role, 0) + 1
        slot = {'role': role, 'label': f'{NAMES[role]} {count[role]}', 'from': round(item['at'], 2), 'dur': round(item['dur'], 2), 'mode': item['mode']}
        slot.update({k: item[k] for k in LOOK if k in item})
        if item['at'] <= 0.05 and item['at'] + item['dur'] >= dur - 0.05:
            slot['whole'] = True
        out.append(slot)
    return out[:MAX_SLOTS]


def clean(slots):
    """檢查要存進模板的欄位；格式不對就說哪裡不對。"""
    if not isinstance(slots, list) or len(slots) > MAX_SLOTS:
        raise ValueError(f'素材欄位不對（最多 {MAX_SLOTS} 個）')
    out = []
    for slot in slots:
        if not isinstance(slot, dict) or slot.get('role') not in NAMES or slot.get('mode') not in MODES:
            raise ValueError('素材欄位的角色或擺法不對')
        start, long = slot.get('from'), slot.get('dur')
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (start, long)) or not (0 <= start <= 1e6 and 0.2 <= long <= 1e6):
            raise ValueError('素材欄位的時間不對')
        row = {'role': slot['role'], 'label': str(slot.get('label') or NAMES[slot['role']])[:20], 'from': round(start, 2), 'dur': round(long, 2), 'mode': slot['mode']}
        row.update({k: slot[k] for k in LOOK if k in slot})
        if slot.get('whole'):
            row['whole'] = True
        out.append(row)
    return out


def summary(slots):
    """「補畫面 2、圖卡 1」。"""
    count = {}
    for slot in slots:
        count[slot['role']] = count.get(slot['role'], 0) + 1
    return '、'.join(f'{NAMES[r]} {count[r]}' for r in NAMES if r in count)


def auto(spoken, dur, count, every=8.0, lead=3.0, tail=2.0, least=1.5, most=4.0):
    """自動補畫面的位置（只算位置，素材由 fill 照規則填）：片頭 lead 秒、片尾 tail 秒留給人；每放一段，至少隔 every 秒再放下一段；
    有人講話的地方，一段從一句話的開頭開始、長度＝那句話（夾在 least～most 秒），不從句子中間開始；
    沒有字幕的空檔（整支沒字幕也算）照固定間隔放，整段落在空檔裡。最多 count 段。
    spoken＝[[起秒, 迄秒, 字]]（成片時間）。回傳素材欄位（補畫面、蓋住畫面、人聲照走）。"""
    slots, free, limit = [], lead, dur - tail
    lines = sorted([a, b] for a, b, _ in spoken or [])
    starts, quiet = list(lines), 0.0
    for a, b in lines + [[dur, dur]]:                       # 句子之間（和片尾）沒字幕的空檔
        at = max(quiet, lead)
        while at + least <= a:
            starts.append([at, min(at + most, a)])
            at += most + every
        quiet = max(quiet, b)
    for a, b in sorted(starts):
        if len(slots) >= min(count, MAX_SLOTS):
            break
        long = min(max(b - a, least), most, limit - a)
        if a < free or long < least:
            continue
        slots.append({'role': 'cover', 'label': f'{NAMES["cover"]} {len(slots) + 1}', 'from': round(a, 2), 'dur': math.floor(long * 100 + 1e-6) / 100, 'mode': 'broll'})
        free = a + long + every
    return slots


def blocking(mode):
    return mode != 'corner'                  # 小窗可以疊在別的畫面上，其他擺法都佔滿畫面


def fill(slots, assets, dur, busy=(), at=0.0):
    """把素材填進欄位。assets＝[{'name', 'kind', 'seconds', 'role'}]（素材庫的順序）；busy＝片子上已經有的疊加素材
    [{'asset', 'at', 'dur', 'mode'}]；at＝模板從第幾秒套。回傳 {'placed': [可以直接放上疊加軌的項目], 'notes': [白話說明]}。"""
    taken = {b['asset'] for b in busy}
    usable = lambda a: a.get('kind') != 'video' or not a.get('seconds') or a['seconds'] >= MIN      # 不到 MIN 秒的影片放哪都太短，不拿
    pools = {role: [a for a in assets if a.get('role') == role and ROLE_OF.get(a.get('kind')) == role and a['name'] not in taken and usable(a)] for role in NAMES}
    walls = [(b['at'], b['at'] + b['dur']) for b in busy if blocking(b.get('mode'))]
    placed, notes = [], []
    for slot in sorted(slots, key=lambda s: (s['from'], s['dur'])):
        label, start = slot['label'], round(at + slot['from'], 2)
        if start >= dur - MIN:
            notes.append(f'{label}：片子只有 {dur:.1f} 秒，放不到 {start:.1f} 秒那裡')
            continue
        room = math.floor((dur - start) * 100 + 1e-6) / 100          # 往下取到 0.01 秒：不會比片子長
        long = room if slot.get('whole') else min(slot['dur'], room)
        pool = pools[slot['role']]
        if not pool:
            notes.append(f'{label}：沒有素材可放（素材庫裡分到「{NAMES[slot["role"]]}」的不夠）')
            continue
        asset = pool[0]
        note = ''
        if long < slot['dur'] - 0.05 and not slot.get('whole'):
            note = f'{label}：片子不夠長，從 {slot["dur"]:.1f} 秒截成 {long:.1f} 秒'
        if asset['kind'] == 'video' and asset.get('seconds') and asset['seconds'] < long - 0.05:
            long = round(asset['seconds'], 2)
            note = f'{label}：{asset["name"]} 只有 {long:.1f} 秒，比欄位的 {slot["dur"]:.1f} 秒短，照素材的長度放'
        long = round(long, 2)
        if long < MIN:
            notes.append(f'{label}：只放得下 {max(long, 0):.1f} 秒，太短不放')
            continue
        if blocking(slot['mode']) and any(start < b - 0.05 and start + long > a + 0.05 for a, b in walls):
            notes.append(f'{label}：{start:.1f} 秒那裡已經有滿版的畫面，沒有蓋掉它')
            continue
        pool.pop(0)
        item = {'asset': asset['name'], 'at': start, 'dur': long, 'mode': slot['mode']}
        item.update({k: slot[k] for k in LOOK if k in slot})
        placed.append(item)
        if blocking(slot['mode']):
            walls.append((start, start + long))
        if note:
            notes.append(note)
    return {'placed': placed, 'notes': notes}
