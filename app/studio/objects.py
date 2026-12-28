#!/usr/bin/env python3
"""預覽畫面上的物件：某一鏡某一格畫出來的字與圖示各在哪、來自卡片的哪個欄位；並即時畫出那一格（不含字幕）。
做法：卡片資料的每個字串記住自己的欄位路徑（Tagged），照出片同一套程式畫一次，從畫筆的字框反查回欄位。
"""
import io
import threading

import core
import film_cards
import rank_cards as rc


class Tagged(str):
    """帶著欄位路徑的字串；畫圖程式當一般字串用。"""

    def __new__(cls, value, path):
        out = str.__new__(cls, value)
        out.path = path
        return out


def tag(node, path=''):
    if isinstance(node, dict):
        return {key: tag(value, f'{path}.{key}' if path else key) for key, value in node.items()}
    if isinstance(node, list):
        return [tag(value, f'{path}.{index}') for index, value in enumerate(node)]
    return Tagged(node, path) if isinstance(node, str) else node


class Viewer:
    def __init__(self, project):
        self.project, self.lock = project, threading.Lock()
        self.painter, self.key = None, None

    def painter_for(self, job_path):
        key = (str(job_path), job_path.stat().st_mtime_ns)
        if key != self.key:
            self.painter = film_cards.Painter(dict(core.read_json(job_path), burn_sub=False))
            self.key = key
        return self.painter

    def draw(self, shot_id, frame):
        """回傳 (畫面, 物件清單)。frame＝這一鏡裡的第幾格。"""
        with self.lock:
            project = self.project
            spec_path, job_path = project.context()
            cards = project.cards(project.state())
            shots = project.timeline()
            shot = next((s for s in shots if s['id'] == shot_id), None)
            if shot is None or shot_id not in cards:
                raise ValueError(f'沒有這一鏡：{shot_id}')
            index = max(0, min(int(frame), shot['frames'] - 1))
            total = shots[-1]['frame0'] + shots[-1]['frames']
            painter = self.painter_for(job_path)
            painter.data = {key: tag(value) for key, value in cards.items()}
            original = rc.Card.icon

            def icon(card, name, cx, cy, size, k=1.0):
                original(card, name, cx, cy, size, k)
                if name and k > 0.02:
                    card.pen.boxes.append((name, (cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2)))
            rc.Card.icon = icon
            try:
                pen = painter.stage(shot, index)
            finally:
                rc.Card.icon = original
            zoom = film_cards.zoom_at(shot, index)
            image = film_cards.camera(pen.image, pen.s, zoom)
            film_cards.words_layer(painter, image, shot, index, total)
            return image, self.objects(cards[shot_id], shot_id, pen.boxes, zoom)

    def objects(self, card, shot_id, boxes, zoom):
        fields = core.fields_of(card)
        source = core.fields_of(core.read_json(self.project.job['cards'])[shot_id])
        out = []
        for string, box in boxes:
            path = getattr(string, 'path', None)
            if path is None and 'big' in fields and str(string).lstrip('+').replace(',', '').isdigit():
                path = 'big'                       # 往上跳的數字是另外算出來的字
            if path not in fields:
                continue
            x0, y0, x1, y1 = film_cards.zoomed(box, zoom)
            x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, film_cards.W), min(y1, film_cards.H)
            if x1 - x0 < 4 or y1 - y0 < 4:
                continue
            kind = 'icon' if path.rsplit('.', 1)[-1] == 'icon' else 'text'
            parent = path.rsplit('.', 1)[0] + '.' if '.' in path else ''
            tone = parent + 'tone'
            item = {'box': [round(x0), round(y0), round(x1), round(y1)], 'kind': kind, 'path': path,
                    'value': fields[path], 'original': source.get(path, fields[path])}
            if tone in fields:
                item['tone'] = {'path': tone, 'value': fields[tone], 'original': source.get(tone, fields[tone])}
            out.append(item)
        return out

    def still(self, shot_id, frame):
        image, _ = self.draw(shot_id, frame)
        data = io.BytesIO()
        image.save(data, 'JPEG', quality=92)
        return data.getvalue()
