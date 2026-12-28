"""風格模板：一套 24 秒的剪法（切點＋轉場＋疊圖＋音效），套在自己的影片（或人物佔位）上。
節奏數字是量公開短影音得來的（只量數字，不用他人素材）：
- 口播：固定機位、約每 6 秒一個疊圖、字幕固定在下方、整支有底部橫幅；切鏡很少（量到 1 支 36 秒只切 1 次）。
- 網美生活：開頭約 1.5 秒一切（溶接），之後約 3 秒一切；標題只在開頭；切點跟著句子，不跟拍點（拍點對齊率 0.24，隨機水準 0.19）。
- 旅行拍點：約每 1.5 秒一個疊化，切點落在拍點上（量到 0.89，隨機水準 0.21；週期 0.75 秒＝每兩拍一切）。
- 一鏡到底：不切，靠音樂與節拍放大撐；量到 38 秒只在尾端有一個溶接。
- 字卡風：約每 1 秒換一張大色塊字卡、無聲（量到 7 秒 6 次換，全是溶接）。
- 口播＋B-roll 快剪：約每 2.4 秒一切，切點 44% 落在停頓、78% 落在聲音起頭；溶接為主、少量閃白、一次閃黑；近半數是同一人的跳切（用推近遮）。
注意：溶接數是上限（快速移動也可能被算成溶接），樣本只有幾支。
直式畫面臉在中間，疊圖一律放上方或字幕上面，不壓臉。"""
import registry


def sound(name, at, db=-12):
    return {'sound': 'kit:' + name, 'from': at, 'db': db}


def words(key, said, at, dur, size, y, **more):
    return {'name': key, 'from': at, 'dur': dur, 'text': said, 'size': size, 'y': y, **more}


def joins(times, kinds):
    """每個切點掛一個轉場；kinds 是一個名稱，或照順序用的名稱表。"""
    kinds = [kinds] if isinstance(kinds, str) else list(kinds)
    return [{'name': kinds[i % len(kinds)], 'from': t, 'join': True, 'dur': 0.5} for i, t in enumerate(times)]


def every(step, first, last):
    out, t = [], first
    while t <= last + 1e-9:
        out.append(round(t, 2))
        t += step
    return out


registry.template('style_talking', '口播知識型', '風格模板', '固定機位講重點：底部橫幅、開場大字、名詞條、清單、結論；中段切一刀', [
    words('text_black_box', '一句話講重點', 0.0, 24.0, 42, 0.84, anim='none'),
    words('text_in_stamp', '這支只講一件事', 0.0, 2.8, 100, 0.14), sound('impact-medium-soft', 0.2),
    words('text_gold_box', '名詞＝一句白話講完', 6.0, 4.5, 62, 0.66), sound('click-button-medium', 6.05),
    {'name': 'push_in', 'from': 6.0, 'dur': 3.0},
    words('text_gold_box', '關鍵字', 9.5, 2.0, 84, 0.2), sound('click-button-medium', 9.55, -16),
    words('text_black_box', '① 第一個重點', 12.0, 6.0, 68, 0.11), sound('tone-ding-high', 12.1, -14),
    words('text_black_box', '② 第二個重點', 14.0, 4.0, 68, 0.19), sound('tone-ding-high', 14.1, -14),
    words('text_in_stamp', '結論一句話', 18.5, 3.5, 110, 0.14), sound('impact-medium-soft', 18.7),
    {'name': 'push_in', 'from': 18.5, 'dur': 3.5},
], cuts=[12.0])

_vlog_cuts = every(1.5, 1.5, 6.0) + every(3.0, 9.0, 21.0)
registry.template('style_vlog', '網美生活型', '風格模板', '生活紀錄：標題只在開頭、開頭 1.5 秒一切、之後約 3 秒一切（溶接）、小字時間戳、暖色', [
    words('text_white_edge', '今天跟我過一天', 0.0, 3.0, 70, 0.07, anim='none'),
    {'name': 'warm_sun', 'from': 0.0, 'dur': 24.0},
    {'name': 'sticker_new', 'from': 0.2, 'dur': 1.8, 'x': 0.82, 'y': 0.18, 'size': 200},
    *joins(_vlog_cuts, 'dissolve'),
    sound('mechanical-shutter-light', 3.0), sound('mechanical-shutter-light', 6.0),
    words('text_black_box', '09:30　出門', 9.0, 3.0, 50, 0.74), sound('whoosh-fast-soft', 9.0),
    words('text_black_box', '13:00　午餐', 15.0, 3.0, 50, 0.74), sound('whoosh-fast-soft', 15.0),
    {'name': 'sticker_heart', 'from': 15.2, 'dur': 2.2, 'x': 0.84, 'y': 0.2, 'size': 220},
    words('text_black_box', '18:30　收工', 21.0, 3.0, 50, 0.74), sound('whoosh-fast-soft', 21.0),
], cuts=_vlog_cuts)

_beat_cuts = every(1.5, 1.5, 22.5)
registry.template('style_beat', '旅行拍點型', '風格模板', '每 1.5 秒一個疊化，切點對在拍點（配每分鐘 80 拍的歌）；日系色、只放小地名', [
    {'name': 'japanese', 'from': 0.0, 'dur': 24.0},
    words('text_soft', '京都　2026', 0.3, 2.4, 46, 0.08),
    *joins(_beat_cuts, 'dissolve'),
    *[sound('whoosh-fast-soft', t, -22) for t in _beat_cuts[2::4]],
    {'name': 'fade_out', 'from': 22.5, 'dur': 1.5},
], cuts=_beat_cuts)

registry.template('style_oneshot', '一鏡到底型', '風格模板', '不切鏡：靠音樂節拍放大與開頭小標、尾端淡出；適合舞蹈、健身、開箱整段', [
    {'name': 'teal_orange', 'from': 0.0, 'dur': 24.0},
    words('text_white_edge', 'DAY 1', 0.4, 2.6, 56, 0.08, anim='none'),
    {'name': 'beat_zoom', 'from': 4.0, 'dur': 16.0},
    {'name': 'fade_out', 'from': 22.5, 'dur': 1.5},
])

_cards = ['text_block_red', 'text_block_gold', 'text_black_box', 'text_in_stamp']
_card_words = ['停', '重點來了', '第一', '第二', '第三', '注意', '別再', '直接', '這樣做', '結果', '看這裡', '記住']
registry.template('style_cards', '字卡風', '風格模板', '約每 1 秒換一張大色塊字卡、無聲；字改成自己的、卡的顏色輪流', [
    words(_cards[i % 4], _card_words[i], i * 1.2, 1.2, 130, 0.42)
    for i in range(12)
])

_broll_cuts = [2.0, 4.5, 6.0, 8.5, 10.5, 12.5, 14.0, 16.5, 19.0, 21.0, 22.8]
_broll_kinds = ['dissolve', 'dissolve', 'flash_cut', 'dissolve', 'dissolve', 'dissolve', 'flash_cut', 'dissolve', 'fade_black', 'dissolve', 'dissolve']
registry.template('style_broll', '口播＋B-roll 快剪', '風格模板', '約 2.4 秒一切：溶接為主、兩次閃白、一次閃黑；同一人的跳切用推近遮；底部橫幅＋關鍵字', [
    words('text_black_box', '這支片是這樣剪的', 0.0, 24.0, 42, 0.84, anim='none'),
    *joins(_broll_cuts, _broll_kinds),
    {'name': 'push_in', 'from': 2.0, 'dur': 2.4}, {'name': 'push_in', 'from': 8.5, 'dur': 2.0},
    {'name': 'push_in', 'from': 12.5, 'dur': 1.5}, {'name': 'push_in', 'from': 16.5, 'dur': 2.4},
    words('text_gold_box', '重點一', 4.6, 1.6, 84, 0.2), words('text_gold_box', '重點二', 10.6, 1.6, 84, 0.2),
    words('text_gold_box', '重點三', 16.6, 1.6, 84, 0.2),
    sound('whoosh-fast-soft', 2.0, -18), sound('impact-medium-soft', 6.0, -16), sound('impact-medium-soft', 14.0, -16),
], cuts=_broll_cuts)

# 量過 27 支公開短影片，依剪速分三群：快剪 0.55 刀/秒以上（鏡長約 1.5 秒）、
# 中速 0.35–0.55（約 2.4 秒）、慢剪 0.35 以下（約 4.5 秒）；三群都是疊化約七成、硬切約兩成半，閃白／閃黑只占 0–3%。
# 中速、慢剪的切點中位 58–59% 是同一場景的跳切（用推近遮）；快剪只有 27%。首刀中位 1.2／1.4／2.1 秒。
# 全體 17／27 支切點對拍超出隨機 0.15 以上；切在停頓裡的中位數是 0（切點多落在聲音起頭，不是句間停頓）。
_steady_cuts = every(2.4, 1.4, 23.0)
_steady_hard = {3, 7}   # 約 26% 硬切：不掛轉場
registry.template('style_steady', '中速敘事型', '風格模板', '約 2.4 秒一切：疊化七成、硬切兩成半；同場景跳切用推近遮；首刀 1.4 秒；小標只在開頭', [
    words('text_white_edge', '我的一天', 0.0, 2.6, 64, 0.08, anim='none'),
    *[j for i, j in enumerate(joins(_steady_cuts, 'dissolve')) if i not in _steady_hard],
    *[{'name': 'push_in', 'from': t, 'dur': 2.0} for i, t in enumerate(_steady_cuts) if i % 2 == 0],
    *[sound('whoosh-fast-soft', t, -22) for i, t in enumerate(_steady_cuts) if i in _steady_hard],
    {'name': 'fade_out', 'from': 22.5, 'dur': 1.5},
], cuts=_steady_cuts)

_slow_cuts = every(4.5, 2.1, 20.1)
registry.template('style_slow', '慢剪氛圍型', '風格模板', '約 4.5 秒一切：幾乎全是疊化；首刀 2.1 秒；開頭小標、尾端淡出；配慢歌', [
    {'name': 'warm_sun', 'from': 0.0, 'dur': 24.0},
    words('text_soft', '慢慢來', 0.4, 2.6, 52, 0.08),
    *[j for i, j in enumerate(joins(_slow_cuts, 'dissolve')) if i != 2],
    *[{'name': 'push_in', 'from': t, 'dur': 3.0} for t in _slow_cuts[1::2]],
    {'name': 'fade_out', 'from': 22.0, 'dur': 2.0},
], cuts=_slow_cuts)

# 教學型帳號（Reels 15 支裡量 9 支＋逐格看 2 支的轉場）：這類片是「剪輯腳本」而不是單一風格——
# 一支片是固定的步驟：①開場鉤子（約 2 秒內一個撕紙／翻頁類的揭開轉場＋大字）→ ②示範步驟（每步一張步驟標籤字、
# 步驟內約每 1.6 秒一刀、疊化 0.4–0.6 秒）→ ③結尾淡出。量到 0.59–0.72 刀/秒、疊化 0.36–0.64 秒；
# 逐格看到：撕紙揭開（開場）、步驟標籤字（如「teleport effect」「film」）、標題字用拉伸／變形入場、片尾縮成小畫面加黑邊。
# 只學結構與時間，畫面、文字、素材都是自己的。
_tut_cuts = every(1.6, 2.0, 21.6)
_tut_steps = {2.0: '步驟一', 8.4: '步驟二', 14.8: '步驟三'}
registry.template('script_tutorial', '步驟教學腳本', '剪輯腳本',
    '開場撕紙揭開＋標題；三個步驟各一張步驟標籤；步驟內約 1.6 秒一刀疊化；尾端淡出', [
    words('text_white_edge', '這樣做', 0.0, 2.0, 96, 0.14), sound('impact-medium-soft', 0.1),
    {'name': 'tear', 'from': 2.0, 'join': True, 'dur': 0.6}, sound('whoosh-fast-soft', 1.9, -16),
    *[j for t, j in zip(_tut_cuts[1:], joins(_tut_cuts[1:], 'dissolve'))],
    *[words('text_black_box', label, t + 0.2, 2.4, 64, 0.12) for t, label in _tut_steps.items()],
    *[sound('click-button-medium', t + 0.2, -14) for t in _tut_steps],
    {'name': 'fade_out', 'from': 22.5, 'dur': 1.5},
], cuts=_tut_cuts)

_hook_cuts = [2.0] + every(1.6, 3.6, 21.2)
registry.template('script_hook', '開場鉤子腳本', '剪輯腳本',
    '前 2 秒一句大字鉤子，撕紙揭開後快剪（約 1.6 秒一刀）；每三刀一張重點字；結尾一句收尾字', [
    words('text_in_stamp', '先看結果', 0.0, 2.0, 110, 0.14), sound('impact-medium-soft', 0.1),
    {'name': 'tear', 'from': 2.0, 'join': True, 'dur': 0.6}, sound('whoosh-fast-soft', 1.9, -16),
    *joins(_hook_cuts[1:], 'dissolve'),
    *[words('text_gold_box', '重點', t + 0.2, 1.4, 84, 0.2) for t in _hook_cuts[3::3]],
    words('text_black_box', '記得收藏', 21.2, 2.8, 70, 0.14), sound('tone-ding-high', 21.3, -14),
    {'name': 'fade_out', 'from': 22.8, 'dur': 1.2},
], cuts=_hook_cuts)
