"""音量一鍵調好的不變量。python3 -B test_balance.py"""
import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import balance
import blank
import core
import mcp_server
import meter
import server
import sound


def row(*parts):
    return [v for v, n in parts for _ in range(n)]


class Marks(unittest.TestCase):
    def test_talk_times_become_marks_and_back(self):
        on = meter.marks([[1.0, 2.0], [2.3, 3.0], [5.0, 5.2]], 80)
        self.assertFalse(on[12] or on[40])
        self.assertTrue(on[13] and on[20] and on[51])                       # 很短的一聲也算得到
        self.assertEqual(len(meter.runs(on)), 2)                            # 停不到半秒的連在一起，配樂才不會忽大忽小

    def test_film_noise_is_not_talking_but_dubbing_is(self):
        voice, on = meter.voices([-20.0] * 40, row((-120.0, 20), (-16.0, 20)), [])
        self.assertEqual((voice[5], voice[30], on[5], on[30]), (-120.0, -16.0, False, True))
        self.assertIsNone(meter.voices([-20.0] * 40, [-120.0] * 40, None)[1])           # 聽不出來就照音量猜

    def test_whole_ignores_silence_like_the_platforms_do(self):
        self.assertAlmostEqual(meter.whole(row((-14.0, 50), (-120.0, 500))), -14.0, delta=0.1)
        self.assertIsNone(meter.whole([-120.0] * 10))
        self.assertAlmostEqual(meter.together([[-20.0], [-20.0]])[0], -17.0, delta=0.1)


class Lift(unittest.TestCase):
    def test_each_film_gets_its_own_change(self):
        spans = [('a.mp4', 0, 2), ('a.mp4', 2, 3), ('b.mp4', 3, 5), ('a.mp4', 5, 6)]
        got = ','.join(sound.lift({'a.mp4': 6.0}, spans))
        self.assertIn('gte(t,0.000)*lt(t,3.000)+gte(t,5.000)*lt(t,6.000)', got)          # 連著的併成一段
        self.assertIn('alimiter', got)
        self.assertEqual(sound.lift({'a.mp4': -3.0}, spans[:2]), ['volume=-3.0dB'])       # 只變小不用擋破音
        self.assertEqual(sound.lift({'gone.mp4': 6.0}, spans), [])
        self.assertEqual(sound.voice_chain({}), '')

    def test_only_sensible_numbers_are_kept(self):
        self.assertEqual(sound.clean_voice({'gain': {'a.mp4': 0}}), {})
        self.assertEqual(sound.clean_voice({'gain': {'a.mp4': 3}})['gain'], {'a.mp4': 3.0})
        for bad in ({'a': 21}, {'a': True}, [3], {'a': '3'}):
            with self.assertRaises(ValueError):
                sound.clean_voice({'gain': bad})
        self.assertEqual(sound.DEFAULT_VOICE['gain'], {})


class Music(unittest.TestCase):
    on = [True] * 60 + [False] * 40

    def move(self, talk, rest, volume=-10.0, level=-15.0):
        item = {'asset': 'm', 'volume': volume}
        balance.set_music([item], [row((talk, 60), (rest, 40))], self.on, level)
        return item['volume'] - volume

    def test_music_sits_under_the_voice_and_good_music_is_left_alone(self):
        self.assertEqual(self.move(-20.0, -20.0), -7)                       # 太大聲：調到小 12
        self.assertEqual(self.move(-40.0, -30.0), 12)                       # 太小聲：調大，但沒人說話時不蓋過說話
        self.assertEqual(self.move(-25.0, -19.0), 0)                        # 自己調好的：不動
        self.assertEqual(self.move(-80.0, -80.0), 16)                       # 幾乎關掉的：最多到 +6
        self.assertEqual(self.move(-29.0, -12.0), -5)                       # 說話時剛好、沒人說話時蓋過說話：再小一點，但不會小到聽不見
        self.assertEqual(self.move(-27.0, -27.0, level=None), 12)           # 整支沒人說話：配樂自己到標準音量

    def test_a_track_that_is_mostly_silent_is_not_treated_as_music(self):
        item = {'asset': 'hits', 'volume': 0.0}
        hits = row((-14.0, 5), (-120.0, 45)) * 2                            # 整條混好的音效
        self.assertEqual((balance.set_music([item], [hits], self.on, -15.0), item['volume']), (0, 0.0))


class Real(unittest.TestCase):
    """用合成的聲音真的跑一次：「說話」用 1000 Hz 代替，哪幾秒有人說話直接指定。"""
    def film(self, project, name, db, seconds=6):
        project.assets.mkdir(parents=True, exist_ok=True)
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', f'color=s=64x64:r=30:d={seconds}', '-f', 'lavfi', '-i', f'sine=frequency=1000:sample_rate=48000:d={seconds},volume={db + 18}dB',
                        '-ac', '2', '-c:v', 'libx264', '-preset', 'ultrafast', '-shortest', str(project.assets / name)], check=True, timeout=60)
        project.add_footage(name)

    def tone(self, project, name, seconds, db=0):
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', f'sine=frequency=500:sample_rate=48000:d={seconds},volume={db}dB', '-ac', '2', str(project.assets / name)], check=True, timeout=60)

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.project = core.Project(blank.create(Path(self.folder.name), '測試'))

    def fix(self, spans, state=None):
        with mock.patch.object(balance.talk, 'spans', lambda path: spans):
            return balance.fix(self.project, state or self.project.state())

    def test_quiet_and_loud_films_end_up_the_same_and_a_second_press_changes_nothing(self):
        self.film(self.project, 'quiet.mp4', -32)
        self.film(self.project, 'loud.mp4', -8)
        self.film(self.project, 'street.mp4', -30)
        self.tone(self.project, 'song.wav', 18)
        self.project.set_role('song.wav', 'music')
        before = self.project.save({**self.project.state(), 'audio': [{'asset': 'song.wav', 'at': 0, 'volume': 0}]})
        kept, spans = copy.deepcopy(before), [[0, 6], [6, 11.9]]
        got = self.fix(spans, before)
        self.assertEqual(before, kept)                                      # 只算，不動原本的
        gain = got['state']['voice']['gain']
        self.assertAlmostEqual(gain['quiet.mp4'] - gain['loud.mp4'], 24, delta=1)
        self.assertNotIn('street.mp4', gain)                                # 沒人說話的那支：原本的聲音不動
        self.assertTrue(got['state']['audio'][0]['duck'])
        now = got['loudness']
        self.assertAlmostEqual(now['voice'], balance.VOICE, delta=1)
        self.assertTrue(meter.GAP[0] <= now['voice'] - now['music_under_voice'] <= meter.GAP[1])
        self.assertEqual((now['todo'], now['mix']), (0, self.project.mix_mark(got['state'])))
        again = self.fix(spans, self.project.save(got['state']))
        self.assertFalse(again['changed'])
        self.assertIn('都剛好', again['say'][0])

    def test_what_the_user_already_tuned_stays_as_it_is(self):
        self.film(self.project, 'a.mp4', -12)
        self.tone(self.project, 'song.wav', 12)
        self.project.set_role('song.wav', 'music')
        state = self.project.save({**self.project.state(), 'audio': [{'asset': 'song.wav', 'at': 0, 'volume': -8}]})
        got = self.fix([[0, 5.9]], state)
        self.assertEqual((got['changed'], got['state']['audio']), (False, state['audio']))       # 也不會自己打開自動壓低
        loud = self.project.save({**state, 'voice': {'loudnorm': True}})
        self.assertNotIn('gain', {k for k, v in self.fix([[0, 5.9]], loud)['state']['voice'].items() if v})       # 開了「響度統一」就不重複調說話

    def test_the_sound_that_is_really_too_loud_gets_the_blame(self):
        self.film(self.project, 'a.mp4', -12)
        self.tone(self.project, 'long.wav', 3, 12)
        self.tone(self.project, 'tiny.wav', 0.4)
        state = self.project.save({**self.project.state(), 'audio': [{'asset': 'long.wav', 'at': 1, 'volume': 4}, {'asset': 'tiny.wav', 'at': 2.5, 'volume': -12}]})
        got = self.fix([[0, 5.9]], state)
        long, tiny = got['state']['audio']
        self.assertLess(long['volume'], 0)
        self.assertEqual(tiny['volume'], -12)                               # 前面那個還沒放完才吵，不是它
        self.assertEqual(got['loudness']['todo'], 0)

    def test_dubbing_over_street_noise(self):
        self.film(self.project, 'street.mp4', -12)
        self.tone(self.project, 'dub_a_1.wav', 5)
        got = self.fix([], self.project.save({**self.project.state(), 'audio': [{'asset': 'dub_a_1.wav', 'at': 0.5, 'volume': -14}]}))
        self.assertLess(got['state']['voice']['gain']['street.mp4'], -5)
        self.assertGreater(got['state']['audio'][0]['volume'], -14)
        self.assertIn('現場聲', '；'.join(got['say']))

    def test_music_steps_back_for_dubbing_too(self):
        self.film(self.project, 'street.mp4', -60, 12)
        self.tone(self.project, 'mine.wav', 5)                              # 自己錄的口白，不是 dub_ 開頭
        self.tone(self.project, 'song.wav', 12)
        self.project.set_role('song.wav', 'music')
        self.project.set_role('mine.wav', 'voice')
        state = self.project.save({**self.project.state(), 'audio': [{'asset': 'mine.wav', 'at': 3, 'volume': 0}, {'asset': 'song.wav', 'at': 0, 'volume': 6}]})
        got = self.fix([], state)
        voice, song = got['state']['audio']
        self.assertTrue(song['duck'])
        self.assertNotIn('duck', voice)
        now = got['loudness']
        self.assertGreater(now['music_alone'], now['music_under_voice'] + 4)
        self.assertTrue(meter.GAP[0] <= now['voice'] - now['music_under_voice'] <= meter.GAP[1])
        self.assertGreater(now['dip'], 4)                                   # 預覽照這個壓低，時段是配音那幾秒
        self.assertEqual([[round(a), round(b)] for a, b in now['talk']], [[3, 8]])
        folder = Path(self.folder.name)
        balance.voice_track(self.project, got['state'], folder / 'v.wav')
        for more in ([], [dict(song, volume=-20)]):                         # 真的混得出來、長度不變；兩條配樂也行
            command = core.compose_command(self.project, {**got['state'], 'audio': [voice, song, *more]}, folder / 'v.wav', folder / 'o.wav')
            subprocess.run([*command[:command.index('-map')], '-map', '[aout]', '-t', '12', str(folder / 'o.wav')], check=True, timeout=60)
            raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(folder / 'o.wav'), '-ac', '1', '-f', 'f32le', '-'], capture_output=True, check=True).stdout
            self.assertAlmostEqual(len(raw) / 4 / 48000, 12, delta=0.05)

    def test_quiet_narration_reaches_the_standard_without_breaking_up(self):
        self.film(self.project, 'street.mp4', -60, 12)
        self.tone(self.project, 'dub_a_1.wav', 5, -9)
        self.tone(self.project, 'song.wav', 12)
        self.project.set_role('song.wav', 'music')
        state = self.project.save({**self.project.state(), 'audio': [{'asset': 'dub_a_1.wav', 'at': 3, 'volume': 0}, {'asset': 'song.wav', 'at': 0, 'volume': 0}]})
        got = self.fix([], state)
        voice, song = got['state']['audio']
        self.assertGreater(voice['volume'], 6)
        self.assertAlmostEqual(got['loudness']['voice'], balance.VOICE, delta=1)
        self.assertFalse(self.fix([], self.project.save(got['state']))['changed'])
        self.assertIn('alimiter', ';'.join(core.compose_command(self.project, got['state'], 'v', 'o')).split('[r2]')[0])       # 配音自己先壓，不連累配樂
        self.assertEqual(balance.shifted({'volume': 12.0}, 5), 12.0)        # 使用者自己開到 12 的，自動調不會拉回 6
        self.assertEqual(balance.shifted({'volume': 0.0}, 30), 6.0)
        with self.assertRaises(ValueError):
            self.project.check_state({**state, 'audio': [{**voice, 'volume': 21}]})

    def test_quiet_narration_with_a_sudden_bang_stops_before_it_breaks_up(self):
        self.film(self.project, 'street.mp4', -60, 8)
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', "aevalsrc='if(between(t,2,2.01),0.35,0.02)*sin(3000*t)|if(between(t,2,2.01),0.35,0.02)*sin(3000*t)':s=48000:d=6", '-ac', '2', str(self.project.assets / 'dub_a_1.wav')], check=True, timeout=60)
        got = self.fix([], self.project.save({**self.project.state(), 'audio': [{'asset': 'dub_a_1.wav', 'at': 0, 'volume': 0}]}))
        self.assertAlmostEqual(got['state']['audio'][0]['volume'], 12, delta=1)       # 最大聲在 -9，最多再加 12
        self.assertIn('破音', '；'.join(got['say']))

    def test_first_dubbing_makes_the_music_step_back_and_later_ones_respect_the_owner(self):
        self.film(self.project, 'street.mp4', -60)
        for name in ('song.wav', 'dub_a_1.wav', 'dub_a_2.wav'):
            self.tone(self.project, name, 3)
        self.project.set_role('song.wav', 'music')
        self.project.save({**self.project.state(), 'audio': [{'asset': 'song.wav', 'at': 0, 'volume': 0}]})
        render = server.Render(self.project)
        with mock.patch.object(render, 'shed'), mock.patch.object(render, 'check_memory'):
            job = {'command': [], 'env': {}, 'asset': 'dub_a_1.wav', 'lines': 1, 'voice': 'a'}
            render.run_dub(job)
            self.assertTrue(render.status['ok'], render.status['message'])
            song, voice = self.project.state()['audio']
            self.assertEqual((song.get('duck'), voice['asset'], voice.get('duck')), (True, 'dub_a_1.wav', None))
            del song['duck']                                                # 使用者自己關掉，重配一次不會又打開
            self.project.save({**self.project.state(), 'audio': [song, voice]})
            render.run_dub({**job, 'asset': 'dub_a_2.wav'})
            self.assertNotIn('duck', self.project.state()['audio'][0])

    def test_a_film_nobody_talks_in_is_left_alone_and_empty_projects_do_not_break(self):
        self.film(self.project, 'street.mp4', -40)
        for spans in ([], None):
            got = self.fix(spans if spans is None else [])
            self.assertIn('loudness', got)
        self.assertFalse(self.fix([])['changed'])
        self.assertIn('沒聽到', self.fix([])['say'][0])

    def test_the_numbers_match_what_the_export_would_mix(self):
        self.film(self.project, 'a.mp4', -30)
        self.tone(self.project, 'song.wav', 12)
        self.project.set_role('song.wav', 'music')
        got = self.fix([[0, 5.9]], self.project.save({**self.project.state(), 'audio': [{'asset': 'song.wav', 'at': 0, 'volume': -3}]}))
        folder = Path(self.folder.name)
        balance.voice_track(self.project, got['state'], folder / 'v.wav')
        command = core.compose_command(self.project, got['state'], folder / 'v.wav', folder / 'out.wav')
        k = command.index('-map')
        command = [*command[:k], '-map', '[aout]', '-t', '6', str(folder / 'out.wav')]
        subprocess.run(command, check=True, timeout=60)
        said = subprocess.run(['ffmpeg', '-nostats', '-i', str(folder / 'out.wav'), '-af', 'ebur128', '-f', 'null', '-'], capture_output=True, text=True, timeout=60).stderr
        real = float(said.rsplit('I:', 1)[1].split()[0])
        self.assertAlmostEqual(got['loudness']['whole'], real, delta=0.6)
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(folder / 'out.wav'), '-f', 'f32le', '-'], capture_output=True, check=True).stdout
        self.assertLess(np.abs(np.frombuffer(raw, np.float32)).max(), 0.95)             # 不破音

    def test_page_and_assistant_get_the_same_answer(self):
        self.film(self.project, 'a.mp4', -30)
        with mock.patch.object(balance.talk, 'spans', lambda path: [[0, 5.9]]):
            got = self.project.level_sound()
            self.assertEqual(json.loads((self.project.studio / 'loudness.json').read_text())['voice'], got['loudness']['voice'])
            self.assertTrue(self.project.loudness()['old'])                 # 還沒存：數字是調好之後的，先標舊
            state = self.project.state()
            with mock.patch.object(mcp_server, 'request', lambda path, body=None: got):
                told = mcp_server.sound_level({}, state, {})
        self.project.save(state)
        self.assertFalse(self.project.loudness()['old'])
        self.assertEqual(told['said'], got['say'])
        self.assertIn('sound_level', mcp_server.ROUTES)

    def test_two_presses_at_once_do_not_pile_up(self):
        with core._LEVELING, self.assertRaisesRegex(ValueError, '正在調'):
            self.project.level_sound()


if __name__ == '__main__':
    unittest.main()
