"""量聲音大小的不變量。python3 -B test_meter.py"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import core
import meter
import talk


class Judge(unittest.TestCase):
    talk = [-15.0] * 50 + [-120.0] * 30

    def test_good_levels_say_nothing_is_wrong(self):
        got = meter.judge(self.talk, [-28.0] * 50 + [-20.0] * 30, [-120.0] * 10 + [-22.0] * 5 + [-120.0] * 65, [('kit:pop', 1.0)])
        self.assertEqual((got['voice'], got['music_under_voice'], got['music_alone']), (-15.0, -28.0, -20.0))
        self.assertEqual(got['sfx'], [{'sound': 'kit:pop', 'at': 1.0, 'loud': -22.0, 'under_voice': 7.0, 'state': 'ok', 'say': ''}])
        self.assertEqual((got['todo'], got['music_state'], got['fit']), (0, 'ok', [-35.0, -24.0]))
        self.assertEqual(len(got['say']), 1)
        self.assertIn('合適', got['say'][0])

    def test_each_problem_is_named(self):
        def say(music, sfx, at=1.0):
            return ''.join(meter.judge(self.talk, [music] * 80, [sfx] * 80, [('kit:boom', at)])['say'])
        self.assertIn('搶到說話', say(-18, -22))
        self.assertIn('配樂幾乎聽不到', say(-45, -22))
        self.assertIn('蓋過說話', say(-28, -10))
        self.assertIn('kit:boom 幾乎聽不到', say(-28, -50))
        self.assertIn('配樂蓋過說話：大了 5 dB', say(-10, -22))
        self.assertIn('合適', say(-28, -10, 6.0))                   # 沒人說話的地方，音效可以大聲

    def test_a_loud_neighbour_is_not_blamed_on_a_quiet_sound(self):
        voice, music = [-15.0] * 17 + [-120.0] * 23, [-26.0] * 40
        sfx = [-120.0] * 10 + [-24.0] * 7 + [-12.0] * 23                       # 1.0 秒小聲的，1.7 秒停止說話後來一個大聲的
        got = meter.judge(voice, music, sfx, [('kit:quiet', 1.0), ('kit:slam', 1.7)])
        self.assertEqual([(r['loud'], r['state']) for r in got['sfx']], [(-24.0, 'ok'), (-12.0, 'ok')])
        self.assertEqual(got['todo'], 0)
        loud = meter.judge(voice, music, [-120.0] * 10 + [-12.0] * 30, [('kit:big', 1.0), ('kit:slam', 1.7)])
        self.assertEqual([r['state'] for r in loud['sfx']], ['loud', 'ok'])                  # 自己真的太大聲：照樣抓到
        self.assertEqual(meter.judge(voice, music, sfx, [('kit:quiet', 1.0)])['sfx'][0]['state'], 'loud')     # 後面沒有別的音效：1 秒內都算它的

    def test_silence_and_empty_input(self):
        got = meter.judge([-120.0] * 20, [-120.0] * 20, [-120.0] * 20, [('kit:x', 9.0)])
        self.assertEqual((got['voice'], got['music_under_voice'], got['sfx'], got['fit'], got['todo']), (None, None, [], None, 0))
        self.assertIn('沒有量到', got['say'][0])                       # 沒聲音不能說「都合適」
        self.assertIn('只有說話', meter.judge(self.talk, [-120.0] * 80, [-120.0] * 80, [])['say'][0])
        self.assertIn('沒有人說話', meter.judge([-120.0] * 80, [-20.0] * 80, [-120.0] * 80, [])['say'][0])

    def test_page_gets_the_verdict_on_each_row(self):
        got = meter.judge(self.talk, [-18.0] * 80, [-10.0] * 80, [('kit:boom', 1.0), ('kit:boom', 6.0)])
        self.assertEqual((got['music_state'], [r['state'] for r in got['sfx']], got['todo']), ('loud', ['loud', 'ok'], 2))
        self.assertEqual(got['todo'], len(got['say']))


class Stems(unittest.TestCase):
    def measure(self, folder, state, voice_db=-20):
        base = folder / 'base.mp4'
        (folder / 'roles.json').write_text('{"song.wav": "music"}')
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=s=64x64:r=30:d=6', '-f', 'lavfi',
                        '-i', f'sine=frequency=1000:sample_rate=48000:d=6,volume={voice_db + 18}dB,volume=0:enable=gt(t\\,4)', '-ac', '2', '-t', '6', str(base)], check=True, timeout=60)
        for name, freq, length in (('song.wav', 500, 6), ('hit.wav', 1000, 1)):
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', f'sine=frequency={freq}:sample_rate=48000:d={length}', '-ac', '2', str(folder / name)], check=True, timeout=60)
        project = mock.Mock(asset_path=lambda name: folder / name, length=lambda *a: 6.0, studio=folder)
        project.overlay_sounds = lambda state: []
        with mock.patch.object(core.sfxkit, 'path', lambda key: folder / 'hit.wav'), mock.patch.object(core.sfxkit, 'lead', lambda key: 0.0):
            command = core.compose_command(project, state, base, folder / 'out.mp4', measure=True)
            plan = folder / 'meter.json'
            plan.write_text(json.dumps({'command': command, 'total': 6.0, 'hits': [[a['asset'], a['at']] for a in state['audio'] if a['asset'].startswith('kit:')], 'mix': 'm1', 'music': 'song.wav'}))
            meter.main(plan)
        return json.loads((folder / 'loudness.json').read_text())

    def test_three_sounds_are_measured_apart(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            state = {'audio': [{'asset': 'song.wav', 'at': 0, 'volume': -12, 'duck': False}, {'asset': 'kit:hit', 'at': 2.0, 'volume': -9}]}
            quiet = self.measure(folder, state)
            louder = self.measure(folder, {'audio': [dict(state['audio'][0], volume=-6), state['audio'][1]]})
            self.assertAlmostEqual(louder['music_under_voice'] - quiet['music_under_voice'], 6, delta=0.3)      # 配樂加 6 dB，只有配樂的數字變 6
            self.assertEqual(louder['voice'], quiet['voice'])
            self.assertAlmostEqual(louder['sfx'][0]['loud'], quiet['sfx'][0]['loud'], delta=0.1)
            ducked = self.measure(folder, {'audio': [dict(state['audio'][0], duck=True), state['audio'][1]]})
            self.assertGreater(ducked['music_alone'], ducked['music_under_voice'] + 3)                           # 有自動壓低時，說話那段的配樂比較小聲
            self.assertEqual((quiet['mix'], quiet['music']), ('m1', 'song.wav'))
            self.assertEqual([p.name for p in folder.glob('*.loud.txt')], [])

    def test_each_track_is_counted_as_the_right_kind(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            project = mock.Mock(asset_path=lambda name: name, studio=folder)
            def kind(asset, **more):
                return core.sound_kind(project, {'asset': asset, **more})
            with mock.patch.object(core, 'duration', lambda name: 60 if 'long' in name else 3):
                self.assertEqual([kind(a) for a in ('kit:pop', 'sfx:thump', 'dub_a_1.wav', 'long.mp3', 'hit.wav')], ['sfx', 'sfx', 'voice', 'music', 'sfx'])
                self.assertEqual(kind('loop.wav', duck=True), 'music')
                (folder / 'roles.json').write_text('{"loop.wav": "voice"}')
                self.assertEqual(kind('loop.wav', duck=True), 'voice')
                (folder / 'roles.json').write_text('{"long.mp3": "sfx"}')
                self.assertEqual(kind('long.mp3'), 'sfx')                       # 使用者指定的優先

    def test_a_recorded_voice_is_recognised_once_and_remembered(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / 'me.mp3').write_bytes(b'x')
            project = mock.Mock(asset_path=lambda name: folder / name, studio=folder)
            with mock.patch.object(core, 'duration', lambda path: 60), mock.patch.object(core.talk, 'is_narration', return_value=True) as heard:
                self.assertFalse(core.is_voice(project, folder / 'me.mp3', listen=False))           # 素材清單不會停下來聽
                self.assertEqual([core.sound_kind(project, {'asset': 'me.mp3'}) for _ in range(3)], ['voice'] * 3)
                self.assertTrue(core.is_voice(project, folder / 'me.mp3', listen=False))
                self.assertEqual(heard.call_count, 1)
                (folder / 'me.mp3').write_bytes(b'xy')                                              # 換了檔案就重聽
                heard.return_value = None                                                           # 這台電腦聽不了：照長短分
                self.assertEqual(core.sound_kind(project, {'asset': 'me.mp3'}), 'music')

    def test_narration_is_mostly_talk_with_quiet_pauses(self):
        def sound(pause):                                                   # 說 2 秒停 1 秒，停頓時有沒有伴奏
            one = np.concatenate([np.full(2 * talk.SR, 0.2), np.full(talk.SR, pause)])
            return np.tile(one, 4).astype(np.float32), [[3 * k, 3 * k + 2] for k in range(4)]
        self.assertTrue(talk.narration(*sound(0.002)))
        self.assertFalse(talk.narration(*sound(0.15)))                      # 有人唱的歌
        self.assertFalse(talk.narration(sound(0.002)[0], [[0, 2]]))         # 只有一小段在說話
        self.assertFalse(talk.narration(sound(0.002)[0], []))

    def test_dubbing_counts_as_talking_not_as_music(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            with mock.patch.object(core, 'sound_kind', lambda project, item: 'voice'):
                got = self.measure(folder, {'audio': [{'asset': 'song.wav', 'at': 0, 'volume': 0}]}, voice_db=-60)
            self.assertIsNone(got['music_under_voice'])
            self.assertGreater(got['voice'], -40)

    def test_voice_alone_works_and_a_broken_command_never_stops_the_export(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            self.assertIsNone(self.measure(folder, {'audio': [], 'voice': None})['music_under_voice'])
            self.assertIsNotNone(self.measure(folder, {'audio': [], 'voice': {'loudnorm': True, 'denoise': False, 'effect': ''}})['voice'])
            (folder / 'meter.json').write_text(json.dumps({'command': ['ffmpeg', '-i', 'none.mp4'], 'total': 1, 'hits': []}))
            meter.main(folder / 'meter.json')
            self.assertFalse((folder / 'loudness.json').exists())       # 舊數字也不留，免得看錯


if __name__ == '__main__':
    unittest.main()
