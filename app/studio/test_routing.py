"""模板標籤、細節、路由判斷。python3 -B test_routing.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: F401  載入外掛
import registry
import routing

ROUTED = [k for k, t in registry.TEMPLATES.items() if t.get('route')]


class Routing(unittest.TestCase):
    def test_every_template_has_tags_and_when(self):
        for key, t in registry.TEMPLATES.items():
            self.assertTrue(t.get('tags'), key)
            self.assertTrue(t.get('when'), key)

    def test_style_templates_have_routes_that_name_known_kinds(self):
        self.assertGreaterEqual(len(ROUTED), 10)
        for key in ROUTED:
            for kind in registry.TEMPLATES[key]['route']['kinds']:
                self.assertIn(kind, routing.KIND_LABEL, (key, kind))

    def test_describe_matches_items(self):
        d = registry.describe(registry.TEMPLATES['script_tutorial'])
        self.assertEqual(d['cuts'], 13)
        self.assertEqual(d['transitions'], {'dissolve': 12, 'tear': 1})
        self.assertEqual(d['gap'], 1.6)

    def test_long_single_speaking_clip_routes_to_talking(self):
        r = routing.route({'dur': 24, 'orient': 'v', 'units': 1, 'avg_len': 24, 'speech': True, 'person': True})
        self.assertEqual(r['guess']['kind'], 'talk')
        self.assertEqual(r['ranked'][0]['key'], 'style_talking')

    def test_many_short_silent_clips_route_to_beat_family(self):
        r = routing.route({'dur': 30, 'orient': 'v', 'units': 8, 'avg_len': 3.7, 'speech': False, 'person': True})
        self.assertEqual(r['guess']['kind'], 'travel')
        self.assertIn(r['ranked'][0]['key'], ('style_beat', 'style_slow', 'style_vlog', 'style_steady'))
        self.assertNotIn(r['ranked'][0]['key'], ('style_talking', 'style_broll'))

    def test_missing_numbers_are_reported_not_guessed(self):
        r = routing.route({})
        self.assertEqual(r['guess']['kind'], None)
        self.assertEqual(r['guess']['confidence'], '資訊不足')
        for name in ('素材類型', '總長'):
            self.assertIn(name, r['missing'])
        self.assertTrue(all(x['confidence'] == '資訊不足' for x in r['ranked']))

    def test_wanted_kind_beats_guess(self):
        r = routing.route({'dur': 24, 'units': 1, 'avg_len': 24, 'speech': True}, want='cards')
        self.assertEqual(r['ranked'][0]['key'], 'style_cards')

    def test_person_unknown_is_listed_as_missing(self):
        r = routing.route({'dur': 24, 'units': 1, 'avg_len': 24, 'speech': True, 'orient': 'v'})
        self.assertIn('人物', r['missing'])


if __name__ == '__main__':
    unittest.main(verbosity=1)
