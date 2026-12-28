"""文字特效：每個花字樣式一個項目，點了就在畫面上加一段文字。"""
import fonts
import registry
import typeset
from _element import ANIMS, ENTRANCES, place, position_fields

FONT_OPTIONS = fonts.available()
GROUPS = (('基本', ('white_edge', 'gold_edge', 'soft', 'hollow', 'double', 'sticker_edge')),
          ('漸層', ('gold_grad', 'candy', 'sunset', 'mint')),
          ('發光立體', ('neon_blue', 'neon_pink', 'glow_teal', 'glow_red', 'glow_blue', 'block_red', 'block_gold')),
          ('底框', ('black_box', 'gold_box', 'white_pill', 'red_tag')))
MOVING = (   # 動態字：(動畫, 名稱, 樣式)——點一下就是整段都在動的字
    ('blink', '閃爍字', 'neon_pink'), ('pulse', '放大字', 'gold_edge'), ('punch', '重擊字', 'block_red'),
    ('grow', '慢放大字', 'double'), ('heartbeat', '心跳字', 'red_tag'), ('swing', '搖擺字', 'candy'), ('jelly', '果凍字', 'mint'),
    ('flip', '翻轉字', 'sunset'), ('shine', '掃光字', 'gold_grad'), ('rainbow', '彩虹字', 'white_edge'),
    ('neon', '霓虹閃字', 'neon_blue'), ('glitch', '故障字', 'white_edge'), ('wave', '波浪字', 'candy'),
    ('bounce', '跳動字', 'black_box'), ('typewriter', '打字機字', 'white_pill'))
DEFAULT_FONT = {'sunset': 'dela', 'candy': 'huninn', 'sticker_edge': 'huninn', 'soft': 'wenkai', 'mint': 'marker',
                'hollow': 'classic', 'neon_blue': 'lubri', 'block_red': 'dela'}


def build(style, key=None, anim='pop'):
    key = key or f'text_{style}'
    have = [key for key, _ in FONT_OPTIONS]
    font_default = DEFAULT_FONT.get(style) if DEFAULT_FONT.get(style) in have else 'noto'
    fields = [registry.field('text', '文字', 'text', '輸入文字'),
              registry.field('style', '樣式', 'select', style, options=[(k, v[0]) for k, v in typeset.STYLES.items()]),
              registry.field('font', '字型', 'select', font_default, options=FONT_OPTIONS),
              registry.field('colour', '字色', 'select', '', options=typeset.COLOURS),
              registry.field('size', '字級', 'range', 120, 30, 320, 2),
              registry.field('anim', '動畫', 'select', anim, options=ANIMS),
              registry.field('angle', '傾斜', 'range', 0, -45, 45, 1)] + position_fields(0.32)

    def draw(c):
        entry = registry.ENTRIES[key]
        v = lambda key: registry.value(entry, c.item, key)
        size = int(v('size'))
        layer = typeset.rows(v('text'), v('style'), v('font'), size, v('colour'))
        limit = c.w * 0.94 / (min(c.w, c.h) / registry.H)   # 進場擺位時還會照畫面短邊縮放
        if layer.shape[1] > limit:          # 字太長：縮到畫面放得下，不讓兩邊被切掉
            layer = typeset.rows(v('text'), v('style'), v('font'), max(int(size * limit / layer.shape[1]), 8), v('colour'))
        return place(layer, c, v('x'), v('y'), v('anim'), v('angle'))
    return draw, fields


for anim, name, style in MOVING:
    fn, fields = build(style, f'text_move_{anim}', anim)
    registry.add('element', f'text_move_{anim}', name, 'text', '動態字', fn, use='整段都在動；右側改字、換樣式', dur=3.0,
                 fields=fields, thumb_fields={'text': '動態字', 'size': 330, 'y': 0.5})


ENTRANCE_STYLE = {'stamp': 'red_tag', 'blur_left': 'white_edge', 'slide_down': 'white_pill', 'sling': 'gold_edge', 'roll': 'double',
                  'rise': 'white_edge', 'drop': 'sunset', 'gold_dust': 'gold_grad', 'electric': 'neon_blue'}
for anim, name in ENTRANCES:                        # 進場字：開頭動一下就停住，方便配音效
    fn, fields = build(ENTRANCE_STYLE[anim], f'text_in_{anim}', anim)
    registry.add('element', f'text_in_{anim}', name, 'text', '進場字', fn, use='進場動一下就停住；右側改字', dur=2.5,
                 fields=fields, thumb_fields={'text': '進場字', 'size': 330, 'y': 0.5})


for group, styles in GROUPS:
    for style in styles:
        fn, fields = build(style)
        registry.add('element', f'text_{style}', typeset.STYLES[style][0], 'text', group, fn, use='拖到畫面任意位置、右側改字',
                     dur=3.0, fields=fields, thumb_fields={'text': '花字A', 'size': 330, 'y': 0.5, 'anim': 'pop'})
