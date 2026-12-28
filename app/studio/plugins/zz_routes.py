"""模板的標籤、適用說明、路由條件（z_styles 之後載入）。條件怎麼比對寫在 routing.py，這裡只放資料。
數字依據：量過一批公開短影片的剪速。沒有 route 的模板（例如常用組合）不參與路由，只顯示標籤。"""
import registry

registry.annotate('style_talking', ['口播', '固定機位', '知識', '底部橫幅', '少切'],
                  '一個人對鏡頭講重點。底部橫幅、開場大字、名詞條與清單；量到的口播片整支只切 0–1 刀，所以只在中段切一刀。需要畫面裡有人。',
                  {'kinds': ['talk'], 'speech': True, 'person': True, 'orient': 'v', 'dur': (15, 60)})
registry.annotate('style_vlog', ['生活', 'vlog', '疊化', '暖色', '時間戳', '貼紙'],
                  '一天的生活紀錄。開頭 1.5 秒一切、之後約 3 秒一切（疊化）；標題只在開頭，之後只放小字時間戳。切點跟句子走，不強求對拍。',
                  {'kinds': ['travel'], 'dur': (15, 60)})
registry.annotate('style_beat', ['旅行', '拍點', '快剪', '疊化', '日系色'],
                  '多段短素材配有節拍的歌。約每 1.5 秒一個疊化，切點對在拍點（實測對齊率 0.89，隨機水準 0.21）；歌要約每分鐘 80 拍。',
                  {'kinds': ['travel'], 'speech': False, 'dur': (15, 45)})
registry.annotate('style_oneshot', ['一鏡到底', '舞蹈', '健身', '開箱', '節拍放大'],
                  '整段不切鏡，靠音樂節拍放大、開頭小標、尾端淡出撐住；適合舞蹈、健身、整段開箱。',
                  {'kinds': ['oneshot'], 'dur': (10, 60)})
registry.annotate('style_cards', ['字卡', '無聲', '大字', '色塊'],
                  '沒有影片也能做：約每 1 秒換一張大色塊字卡、顏色輪流、無聲。字要改成自己的。',
                  {'kinds': ['cards'], 'speech': False, 'dur': (8, 30)})
registry.annotate('style_broll', ['口播', 'B-roll', '快剪', '疊化', '閃白', '跳切'],
                  '口播加 B-roll 的快剪。約 2.4 秒一切；疊化為主、兩次閃白、一次閃黑；同一人的跳切用推近遮；底部橫幅加關鍵字。',
                  {'kinds': ['talk_broll'], 'speech': True, 'person': True, 'dur': (15, 60)})
registry.annotate('style_steady', ['敘事', '中速', '疊化', '跳切', '推近'],
                  '中等節奏的敘事或生活片。約 2.4 秒一切，疊化約七成、硬切兩成半；同場景的跳切用推近遮；首刀約 1.4 秒。',
                  {'kinds': ['travel', 'talk_broll'], 'dur': (20, 60)})
registry.annotate('style_slow', ['慢剪', '氛圍', '疊化', '暖色', '慢歌'],
                  '安靜、氛圍型。約 4.5 秒一切，幾乎全是疊化；首刀約 2.1 秒；開頭小標、尾端淡出；配慢歌。',
                  {'kinds': ['travel', 'oneshot'], 'speech': False, 'dur': (20, 60)})
registry.annotate('script_tutorial', ['教學', '步驟', '撕紙', '標籤字', '剪輯腳本'],
                  '步驟教學的固定流程：開場撕紙揭開＋標題 → 三個步驟各一張步驟標籤、步驟內約 1.6 秒一刀疊化 → 尾端淡出。教學帳號實測硬切約 45%。',
                  {'kinds': ['tutorial', 'talk_broll'], 'dur': (20, 60)})
registry.annotate('script_hook', ['開場鉤子', '撕紙', '快剪', '重點字', '剪輯腳本'],
                  '前 2 秒一句大字鉤子、撕紙揭開後快剪（約 1.6 秒一刀），每三刀一張重點字，結尾一句收尾字。',
                  {'kinds': ['tutorial', 'talk_broll', 'travel'], 'dur': (15, 45)})
for _t in registry.TEMPLATES.values():          # 沒補的（常用組合等）：標籤用分組、說明用原本的用途
    _t.setdefault('tags', [_t['group']])
    _t.setdefault('when', _t['use'])
