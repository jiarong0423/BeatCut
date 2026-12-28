"""模板：一鍵在播放頭套一組特效＋轉場＋文字＋貼紙。套完每一項都還是獨立的，可以各自改、各自刪。
items 的 from＝相對播放頭的秒數；join＝掛在播放頭所在那一段開頭的轉場。"""
import registry

T = registry.template

T('opening', '開場標題', '開場', '片頭或章節開始', [
    {'name': 'open_bars', 'from': 0, 'dur': 1.0},
    {'name': 'text_gold_grad', 'from': 0.4, 'dur': 2.6, 'text': '今天的主題', 'size': 150, 'y': 0.42, 'anim': 'zoom'},
    {'name': 'sparkle', 'from': 0.6, 'dur': 2.4}])
T('rank_one', '第一名揭曉', '揭曉', '榜單最高潮', [
    {'name': 'white_in', 'from': 0, 'dur': 0.4},
    {'name': 'punch_zoom', 'from': 0, 'dur': 0.6},
    {'name': 'sticker_crown', 'from': 0.2, 'dur': 2.5, 'x': 0.5, 'y': 0.14, 'size': 240},
    {'name': 'confetti', 'from': 0.2, 'dur': 3.0},
    {'name': 'fireworks', 'from': 0.5, 'dur': 2.5}])
T('reveal', '神秘揭曉', '揭曉', '先賣關子再打開', [
    {'name': 'countdown', 'from': 0, 'dur': 3.0},
    {'name': 'open_circle', 'from': 3.0, 'dur': 0.8},
    {'name': 'snap_zoom', 'from': 3.0, 'dur': 0.8}])
T('highlight', '重點強調', '強調', '講到關鍵數字', [
    {'name': 'flash', 'from': 0, 'dur': 0.5},
    {'name': 'punch_zoom', 'from': 0, 'dur': 0.6},
    {'name': 'corner_frame', 'from': 0, 'dur': 2.5},
    {'name': 'text_block_red', 'from': 0.1, 'dur': 2.2, 'text': '重點', 'size': 150, 'y': 0.2}])
T('warning', '注意警告', '強調', '踩雷、提醒', [
    {'name': 'glitch_slices', 'from': 0, 'dur': 0.6},
    {'name': 'shake', 'from': 0, 'dur': 0.6},
    {'name': 'sticker_exclaim', 'from': 0.1, 'dur': 2.0, 'x': 0.88, 'y': 0.22, 'size': 260},
    {'name': 'text_gold_box', 'from': 0.2, 'dur': 2.0, 'text': '注意', 'size': 110, 'y': 0.14}])
T('memory', '回憶段落', '氣氛', '講以前的事', [
    {'name': 'fade_white', 'join': True},
    {'name': 'old_photo', 'from': 0, 'dur': 4.0},
    {'name': 'film_frame', 'from': 0, 'dur': 4.0},
    {'name': 'scratches', 'from': 0, 'dur': 4.0}])
T('celebrate', '慶祝', '氣氛', '達成、破紀錄', [
    {'name': 'confetti', 'from': 0, 'dur': 3.5},
    {'name': 'sticker_burst', 'from': 0.1, 'dur': 2.0, 'x': 0.12, 'y': 0.24, 'size': 300},
    {'name': 'beat_zoom', 'from': 0, 'dur': 2.0}])
T('next_chapter', '換下一項', '轉場', '榜單換名次', [
    {'name': 'cube', 'join': True},
    {'name': 'progress_bar', 'from': 0, 'dur': 5.0},
    {'name': 'text_white_pill', 'from': 0.4, 'dur': 2.0, 'text': '下一個', 'size': 80, 'y': 0.12, 'anim': 'slide_up'}])
T('ending', '結尾訂閱', '收尾', '片尾呼籲', [
    {'name': 'text_candy', 'from': 0, 'dur': 3.0, 'text': '喜歡請訂閱', 'size': 130, 'y': 0.34},
    {'name': 'sticker_subscribe', 'from': 0.4, 'dur': 2.6, 'x': 0.5, 'y': 0.62, 'size': 420},
    {'name': 'hearts', 'from': 0.2, 'dur': 3.0},
    {'name': 'fade_out', 'from': 3.0, 'dur': 1.0}])


# 以下三組的段落順序：（結果先行 → 痛點 → 做法 → 見證 → 呼籲），文字是佔位，套完直接改。
T('creator', '網紅開場', '社群', '自己拍的短影音：三秒抓住人、重點彈出來', [
    {'name': 'white_in', 'from': 0, 'dur': 0.4},
    {'name': 'punch_zoom', 'from': 0, 'dur': 0.6},
    {'name': 'text_move_punch', 'from': 0.1, 'dur': 2.2, 'text': '三秒看完', 'size': 150, 'y': 0.18},
    {'name': 'sticker_fire', 'from': 0.3, 'dur': 2.0, 'x': 0.86, 'y': 0.2, 'size': 240},
    {'name': 'push', 'join': True},
    {'name': 'text_move_shine', 'from': 2.6, 'dur': 2.2, 'text': '重點來了', 'size': 130, 'y': 0.18},
    {'name': 'confetti', 'from': 4.6, 'dur': 2.0}])
T('sponsored', '業配推薦', '社群', '介紹產品：結果、痛點、做法、好評、行動呼籲', [
    {'name': 'text_move_punch', 'from': 0, 'dur': 2.4, 'text': '先看結果', 'size': 140, 'y': 0.18},
    {'name': 'punch_zoom', 'from': 0, 'dur': 0.6},
    {'name': 'sticker_question', 'from': 2.8, 'dur': 2.4, 'x': 0.86, 'y': 0.22, 'size': 250},
    {'name': 'text_move_swing', 'from': 2.8, 'dur': 2.4, 'text': '你也卡在這嗎', 'size': 110, 'y': 0.16},
    {'name': 'corner_frame', 'from': 5.6, 'dur': 3.0},
    {'name': 'text_move_pulse', 'from': 5.6, 'dur': 3.0, 'text': '這樣解決', 'size': 130, 'y': 0.16},
    {'name': 'sticker_like', 'from': 9.0, 'dur': 2.0, 'x': 0.86, 'y': 0.24, 'size': 260},
    {'name': 'text_move_heartbeat', 'from': 11.2, 'dur': 2.6, 'text': '連結放下面', 'size': 120, 'y': 0.18}])
T('talking', '口說講解', '社群', '一個人對鏡頭講：標題打字、講到重點推近', [
    {'name': 'text_move_typewriter', 'from': 0, 'dur': 3.0, 'text': '今天講一件事', 'size': 100, 'y': 0.13},
    {'name': 'push_in', 'from': 0, 'dur': 3.0},
    {'name': 'punch_zoom', 'from': 3.6, 'dur': 0.6},
    {'name': 'text_white_pill', 'from': 5.0, 'dur': 2.4, 'text': '重點一', 'size': 90, 'y': 0.14, 'anim': 'slide_up'},
    {'name': 'punch_zoom', 'from': 8.0, 'dur': 0.6},
    {'name': 'text_white_pill', 'from': 9.4, 'dur': 2.4, 'text': '重點二', 'size': 90, 'y': 0.14, 'anim': 'slide_up'}])
