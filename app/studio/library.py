"""素材來源表：介面照這張表畫分頁。
加一個來源＝在 SOURCES 加一筆：items(project) 列出素材，take(project, id) 收進專案素材夾並回傳素材名
（素材本來就在素材夾裡的不用 take），locate(id) 給試聽／預覽用的檔案路徑。
每筆素材：{'id', 'name', 'kind': video|image|audio, 'seconds'}。
"""
import core
import packs

def seconds(path):
    return core.duration(path)                  # 快取在 core.duration（路徑、改動時間、大小都沒變就不重量）


def mine(project):
    return [dict(item, id=item['name']) for item in project.asset_list()]


def music_path(track):
    if str(track).startswith(packs.SONG):
        return packs.locate(str(track)[len(packs.SONG):])
    root = core.MUSIC_LIBRARY.resolve()
    path = (root / str(track)).resolve()
    if root not in path.parents or core.KINDS.get(path.suffix.lower()) != 'audio' or not path.is_file():
        raise ValueError(f'曲庫裡沒有這首：{track}')
    return path


def music(project):
    """素材包附的配樂在前，使用者自己放的在後。"""
    root = core.MUSIC_LIBRARY
    if not root.is_dir():
        return packs.songs()
    return packs.songs() + [{'id': p.relative_to(root).as_posix(), 'name': p.stem, 'kind': 'audio', 'seconds': seconds(p)}
            for p in sorted(root.rglob('*')) if core.KINDS.get(p.suffix.lower()) == 'audio' and p.is_file()]


SOURCES = [
    {'key': 'mine', 'name': '我的素材', 'items': mine, 'take': None, 'locate': None},
    {'key': 'packs', 'name': '免費素材包', 'items': packs.items, 'take': packs.take, 'locate': packs.locate, 'preview': packs.preview},
    {'key': 'music', 'name': '配樂曲庫', 'items': music, 'take': lambda project, track: project.add_music(track),
     'locate': music_path},
]


def source(key):
    found = next((s for s in SOURCES if s['key'] == key), None)
    if found is None:
        raise ValueError(f'沒有這個素材來源：{key}')
    return found


def listing(project):
    return [{'key': s['key'], 'name': s['name'], 'take': s['take'] is not None, 'items': s['items'](project)} for s in SOURCES]


def take(project, key, item):
    found = source(key)
    if found['take'] is None:
        return str(item)
    return found['take'](project, item)


def locate(key, item, small=False):
    """原檔；small＝縮圖（來源有給才有）。"""
    found = source(key)
    if small and found.get('preview'):
        return found['preview'](item)
    if found['locate'] is None:
        raise ValueError('這個來源沒有可預覽的檔案')
    return found['locate'](item)
