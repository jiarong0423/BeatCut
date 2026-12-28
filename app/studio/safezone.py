"""字的安全框：直式短片的字放在畫面哪個範圍裡才不容易被平台的按鈕、說明文字蓋到。純函式，不讀專案、不改任何東西。

數字是自己量的：參考片每秒抽一格、找出畫面上所有的字框（只留座標不留畫面），
四個邊各往內找「只有極少數字框會超出去」的那條線。不是平台公布的數字（平台介面本身的座標沒查證）。
字框＝[上, 下, 左, 右]，都是 0～1 的畫面比例。安全框＝[左, 上, 右, 下]。
不變量（test_safezone.py）：框在畫面內、左<右、上<下；每一邊超出去的字框比例 ≤ rare；rare 越小框越大；
  同輸入同輸出；沒有資料或不是量過的比例就回傳沒有框，不硬給。
"""
import math

STEP = 0.01                # 邊線取到畫面的 1%
RARE = 0.01                # 每一邊最多容許多少比例的字框超出去
MEASURED = '9:16'          # 參考片都是直式 9:16；其他比例沒量過
MIN_BOXES = 200            # 字框太少不算數


def flatten(data):
    """量測檔 {影片代號: {'boxes': [[上, 下, 左, 右]]}} → 所有字框。壞掉的列跳過。"""
    out = []
    for item in (data or {}).values():
        for box in (item or {}).get('boxes', []):
            if isinstance(box, (list, tuple)) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box):
                top, bottom, left, right = box
                if 0 <= top < bottom <= 1 and 0 <= left < right <= 1:
                    out.append((top, bottom, left, right))
    return out


def low_edge(values, rare):
    """最大的那條線 t（STEP 的倍數）：比 t 小的值不超過 rare 的比例。"""
    limit = math.floor(rare * len(values) + 1e-9)
    ordered = sorted(values)
    t = math.floor(ordered[limit] / STEP + 1e-9) * STEP if limit < len(ordered) else 1.0
    return round(max(0.0, t), 2)


def high_edge(values, rare):
    """最小的那條線 t：比 t 大的值不超過 rare 的比例。"""
    return round(1 - low_edge([1 - v for v in values], rare), 2)


def box(boxes, rare=RARE):
    """[左, 上, 右, 下]：字框的上緣、下緣、左緣、右緣各自只有 rare 的比例會超出去。"""
    return [low_edge([b[2] for b in boxes], rare), low_edge([b[0] for b in boxes], rare),
            high_edge([b[3] for b in boxes], rare), high_edge([b[1] for b in boxes], rare)]


def inside(boxes, frame):
    """整個落在安全框裡的字框比例。"""
    left, top, right, bottom = frame
    return sum(1 for t, b, l, r in boxes if t >= top and b <= bottom and l >= left and r <= right) / len(boxes)


def report(data, ratio, rare=RARE):
    """頁面要的：{'box': [左, 上, 右, 下] 或 None, 'note': 白話說明, …}。"""
    if ratio != MEASURED:
        return {'ratio': ratio, 'box': None, 'note': f'安全框只量過直式 {MEASURED} 的參考片，{ratio} 沒有數字'}
    boxes = flatten(data)
    if len(boxes) < MIN_BOXES:
        return {'ratio': ratio, 'box': None, 'note': '沒有量測資料，畫不出安全框'}
    frame = box(boxes, rare)
    share = inside(boxes, frame)
    videos = sum(1 for item in data.values() if (item or {}).get('boxes'))
    return {'ratio': ratio, 'box': frame, 'videos': videos, 'boxes': len(boxes), 'inside': round(share, 3),
            'note': f'字放在虛線框裡：參考片 {videos} 支、{len(boxes)} 個字框，{share:.0%} 整個在框內（自己量的，不是平台公布的數字）'}


def check_items(frame, overlays=None, fx=None):
    """檢查疊加素材（corner 小窗）與文字／貼紙特效是否超出安全框 [左, 上, 右, 下]。純函式。"""
    if not frame or len(frame) != 4:
        return []
    left, top, right, bottom = frame
    warnings = []
    for idx, item in enumerate(overlays or []):
        if item.get('mode') != 'corner':
            continue
        x = float(item.get('x', 0.65))
        y = float(item.get('y', 0.05))
        scale = float(item.get('scale', 0.3))
        sides = []
        if x < left:
            sides.append('左')
        if x + scale > right:
            sides.append('右')
        if y < top:
            sides.append('上')
        if y + scale * 0.6 > bottom:
            sides.append('下')
        if sides:
            label = str(item.get('asset') or f'素材#{idx + 1}')
            warnings.append({'kind': 'overlay', 'index': idx, 'label': label, 'at': item.get('at', 0),
                             'sides': sides, 'why': f'{label}（{item.get("at", 0)}s）超出安全框{"、".join(sides)}邊'})
    for idx, item in enumerate(fx or []):
        if 'on' in item or ('x' not in item and 'y' not in item):
            continue
        x = float(item.get('x', 0.5))
        y = float(item.get('y', 0.5))
        sides = []
        if x < left:
            sides.append('左')
        if x > right:
            sides.append('右')
        if y < top:
            sides.append('上')
        if y > bottom:
            sides.append('下')
        if sides:
            label = str(item.get('text') or item.get('name') or f'特效#{idx + 1}')[:20]
            warnings.append({'kind': 'fx', 'index': idx, 'label': label, 'at': item.get('at', 0),
                             'sides': sides, 'why': f'{label}（{item.get("at", 0)}s）超出安全框{"、".join(sides)}邊'})
    return warnings
