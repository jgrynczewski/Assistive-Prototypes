# -*- coding: utf-8 -*-
"""Tests of wicero_calls.py (video calls in AP, ablelab-plany #80 stage 3) -
no API, no browser, no sound. Run: python3 test_wicero_calls.py"""

import json
import os
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

import wicero_calls as wc


class SettingsTest(unittest.TestCase):
    def test_from_ap_parameters_camera_on_by_default(self):
        s = wc.page_settings({'timeGap': '2500', 'scanningColour': '#0033FF'})
        self.assertEqual((s['timeGap'], s['camera']), (2500, True))
        self.assertFalse(wc.page_settings({'callCamera': 'off'})['camera'])
        self.assertEqual(wc.page_settings({'timeGap': 'x'})['timeGap'], 2500)
        self.assertEqual(wc.page_settings({'timeGap': '10'})['timeGap'], 500)

    def test_the_repo_parameters_have_the_camera_on(self):
        self.assertEqual(wc.read_parameters().get('callCamera'), 'on')


PACTL = """Sink Input #41
\tDriver: protocol-native.c
\tProperties:
\t\tapplication.name = "ALSA plug-in [python2.7]"
\t\tapplication.process.id = "1234"
\t\tmodule-stream-restore.id = "sink-input-by-application-name:ALSA plug-in [python2.7]"
Sink Input #42
\tMute: yes
\tProperties:
\t\tmedia.name = "ap-wicero-odcisz"
\t\tapplication.process.id = "999"
\t\tmodule-stream-restore.id = "sink-input-by-application-name:pisak-symboler"
Sink Input #43
\tProperties:
\t\tapplication.process.id = "1234"
"""


class QuietTest(unittest.TestCase):
    def test_only_the_streams_of_ap_and_its_children(self):
        self.assertEqual(wc.sink_inputs_of(PACTL, {'1234'}), ['41', '43'])
        self.assertEqual(wc.sink_inputs_of(PACTL, {'5'}), [])
        # AP 1234 -> sh 2000 -> milena_say 999; the service 50 is not AP's
        tree = {'2000': '1234', '999': '2000', '50': '1', '1234': '1'}
        self.assertEqual(wc.family('1234', tree), {'1234', '2000', '999'})
        self.assertEqual(wc.sink_inputs_of(PACTL, wc.family('1234', tree)), ['41', '42', '43'])

    def test_the_names_pulseaudio_remembers_a_mute_for(self):
        self.assertEqual(wc.restore_names(PACTL), {
            '41': 'sink-input-by-application-name:ALSA plug-in [python2.7]',
            '42': 'sink-input-by-application-name:pisak-symboler'})
        self.assertEqual(wc.stream_of(PACTL, 999),
                         ('42', True, 'sink-input-by-application-name:pisak-symboler'))
        self.assertEqual(wc.stream_of(PACTL, 1234)[:2], ('41', False))
        self.assertIsNone(wc.stream_of(PACTL, 5))


HERE = os.path.dirname(os.path.abspath(__file__))


class VoiceTest(unittest.TestCase):
    def test_speech_uses_milena_say_with_its_own_file_and_does_not_play(self):
        script = os.path.join(HERE, '.test_milena_say')
        with open(script, 'w') as f:
            f.write('#!/bin/bash\necho "$*" | piper --output_file /tmp/milena_say_out.wav\n'
                    'aplay -q /tmp/milena_say_out.wav 2>/dev/null\n')
        self.addCleanup(os.remove, script)
        ran = []
        with mock.patch.object(wc.shutil, 'which', return_value=script), \
                mock.patch.object(wc.subprocess, 'call', side_effect=lambda a, **k: ran.append(a)), \
                mock.patch.object(wc.os, 'makedirs'), \
                mock.patch.object(wc.os.path, 'exists', return_value=False):
            wc.speech(u'Dzwoni Ala.', '/home/x/.ap/ap-wicero-glos/mowa.wav')
        code = ran[0][2]
        self.assertIn('--output_file /home/x/.ap/ap-wicero-glos/mowa.wav.new', code)  # put in place whole
        self.assertNotIn('aplay', code)
        self.assertEqual(ran[0][3:], ['milena_say', u'Dzwoni', u'Ala.'])

    def test_a_missing_word_is_made_aside_never_waited_for(self):
        with mock.patch.object(wc.os.path, 'exists', return_value=False), \
                mock.patch.object(wc.threading, 'Thread') as thread:
            self.assertIsNone(wc.word_file('no'))
        thread.assert_called_once()

    def test_the_fallback_voice_is_stopped_with_all_it_started(self):
        process = mock.Mock(pid=4321)
        process.poll.return_value = None
        with mock.patch.object(wc.subprocess, 'Popen', return_value=process) as popen, \
                mock.patch.object(wc.os, 'killpg', create=True) as killpg:
            group = wc.Group.start(['milena_say', 'x'])
            group.terminate()
            process.poll.return_value = 0  # ended: its group id is no longer ours
            group.terminate()
        self.assertTrue(popen.call_args[1]['start_new_session'])
        killpg.assert_called_once_with(4321, wc.signal.SIGTERM)

    def test_own_sounds_under_own_name(self):
        with mock.patch.object(wc, 'run') as run, \
                mock.patch.object(wc.shutil, 'which', return_value='/usr/bin/paplay'):
            wc.play('/x.wav')
        self.assertIn('--property=application.name=ap-wicero-dzwonek', run.call_args[0][0])


class QuietStopTest(unittest.TestCase):
    def setUp(self):
        self.file = os.path.join(HERE, '.test_muted.json')
        self.addCleanup(lambda: os.path.exists(self.file) and os.remove(self.file))

    def test_nothing_is_muted_after_the_call(self):
        quiet = wc.Quiet()
        muted, forgotten = [], []
        name = 'sink-input-by-application-name:pisak-symboler'
        with mock.patch.object(wc.Quiet, '_ap_sink_inputs', return_value={'7': name}), \
                mock.patch.object(wc, 'run', side_effect=lambda args, wait=True: muted.append(args[-2:]) or True), \
                mock.patch.object(wc, 'forget', side_effect=lambda n: forgotten.append(n) or True), \
                mock.patch.object(wc, 'MUTED_FILE', self.file), \
                mock.patch.object(wc, 'CALL_FLAG', os.path.join(HERE, '.test_call_flag')), \
                mock.patch.object(wc.Quiet, '_keep'):
            quiet.start()
            self.assertEqual(wc.load_muted(), {name})  # kept before muting (a crash, power-off)
            quiet.stop()
            quiet.refresh()  # its thread, late: must not mute again
            self.assertEqual(wc.load_muted(), set())
        self.assertEqual(muted.count(['7', '1']), 1)
        self.assertEqual(muted[-1], ['7', '0'])
        self.assertEqual(forgotten, [name])  # its sound may have ended during the call

    def test_forgetting_stops_after_its_time_the_rest_waits(self):
        names = {'sink-input-by-application-name:%d' % i for i in range(3)}
        now = [0]

        def forget(name):
            now[0] += 3  # a slow PulseAudio
            return True
        with mock.patch.object(wc, 'MUTED_FILE', self.file), \
                mock.patch.object(wc, 'forget', side_effect=forget), \
                mock.patch.object(wc, 'clock', side_effect=lambda: now[0]):
            wc.save_muted(names)
            wc.Quiet.forget_all()
            self.assertEqual(len(wc.load_muted()), 1)  # 2 done in 5 s, 1 next time

    def test_names_left_by_a_broken_run_are_forgotten_at_start(self):
        done, failed = 'sink-input-by-media-role:event', 'sink-input-by-application-name:x'
        with mock.patch.object(wc, 'MUTED_FILE', self.file), \
                mock.patch.object(wc, 'forget', side_effect=lambda n: n == done), \
                mock.patch.object(wc, 'run'), \
                mock.patch.object(wc, 'CALL_FLAG', os.path.join(HERE, '.test_call_flag')):
            wc.save_muted({done, failed})
            wc.Quiet().stop()
            self.assertEqual(wc.load_muted(), {failed})  # PulseAudio not up yet: tried next time

    def forget(self, name, replies):
        """forget() with each fresh stream muted or not as in `replies`."""
        calls = []
        replies = list(replies)

        class Player(object):
            pid = 999

            def terminate(self):
                calls.append('terminate')

            def wait(self):
                pass

        def pactl():
            return PACTL.replace('Mute: yes', 'Mute: yes' if replies[0] else 'Mute: no')

        def run(args, wait=True):
            calls.append(args)
            if args[0] == 'pactl':
                replies.pop(0)
            return Player()
        with mock.patch.object(wc, 'run', side_effect=run), \
                mock.patch.object(wc.shutil, 'which', return_value='/usr/bin/paplay'), \
                mock.patch.object(wc, 'pactl_sink_inputs', side_effect=pactl), \
                mock.patch.object(wc, 'silence', return_value=True), \
                mock.patch.object(wc.time, 'sleep'):
            return wc.forget(name), calls

    def test_forget_plays_silence_by_that_name_until_it_starts_unmuted(self):
        done, calls = self.forget('sink-input-by-application-name:pisak-symboler', [True, False])
        self.assertTrue(done)
        self.assertIn('--property=module-stream-restore.id=sink-input-by-application-name:pisak-symboler',
                      calls[0])
        self.assertEqual(calls[1], ['pactl', 'set-sink-input-mute', '42', '0'])
        self.assertEqual(calls[2], 'terminate')
        self.assertEqual(calls[3][0], 'paplay')  # checked again: a fresh stream is unmuted
        self.assertEqual(calls[-1], 'terminate')

    def test_forget_gives_up_and_keeps_the_name(self):
        done, calls = self.forget('sink-input-by-application-name:pisak-symboler', [True] * 4)
        self.assertFalse(done)
        self.assertEqual(calls.count('terminate'), wc.FORGET_TRIES)

    def test_forget_trusts_only_the_entry_kept(self):
        done, calls = self.forget('sink-input-by-media-role:event', [False])
        self.assertTrue(done)  # kept as another entry: dropped (logged), not tried for ever
        self.assertEqual(calls[1], 'terminate')
        self.assertFalse(any(c[0] == 'pactl' for c in calls if isinstance(c, list)))

    def test_the_silence_is_short_and_made_once(self):
        path = os.path.join(HERE, '.test_silence.raw')
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        with mock.patch.object(wc, 'SILENCE', path):
            self.assertTrue(wc.silence())
            self.assertEqual(os.path.getsize(path), wc.SILENCE_BYTES)  # 5 s: a stray player ends

    def test_forget_skips_what_is_not_a_sound_going_out(self):
        with mock.patch.object(wc, 'run') as run:
            self.assertTrue(wc.forget('source-output-by-application-name:x'))
        run.assert_not_called()


class BrowserTest(unittest.TestCase):
    def which(self, found):
        return lambda name: found.get(name)

    def test_chromium_first_with_the_camera_allowed(self):
        cmd = wc.browser_command('http://x/', self.which({'chromium-browser': '/usr/bin/chromium-browser',
                                                          'firefox': '/usr/bin/firefox'}), home='/h',
                                 snap=False)
        self.assertEqual(cmd[0], '/usr/bin/chromium-browser')
        self.assertIn('--kiosk', cmd)
        self.assertIn('--use-fake-ui-for-media-stream', cmd)
        self.assertEqual(cmd[-1], 'http://x/')
        self.assertIn('--user-data-dir=' + os.path.join('/h', '.ap', 'ap-rozmowa-przegladarka'), cmd)

    def test_a_snap_gets_a_folder_it_may_use(self):
        cmd = wc.browser_command('u', self.which({'chromium-browser': '/usr/bin/chromium-browser'}),
                                 home='/h', snap=True)
        self.assertIn('--user-data-dir=' + os.path.join('/h', 'snap', 'chromium', 'common',
                                                        'ap-rozmowa-przegladarka'), cmd)

    def test_firefox_with_a_profile_that_allows_the_camera(self):
        home = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.test_home_calls')
        self.addCleanup(lambda: __import__('shutil').rmtree(home, ignore_errors=True))
        cmd = wc.browser_command('u', self.which({'firefox': '/usr/bin/firefox'}), home=home)
        self.assertEqual(cmd[:2], ['/usr/bin/firefox', '--kiosk'])
        with open(os.path.join(home, '.ap', 'ap-rozmowa-firefox', 'user.js')) as f:
            prefs = f.read()
        self.assertIn('media.navigator.permission.disabled", true', prefs)
        self.assertIn('toolkit.startup.max_resumed_crashes", -1', prefs)  # no Troubleshoot Mode question

    def test_no_browser(self):
        self.assertIsNone(wc.browser_command('u', self.which({})))


FOUND = {'callId': 'c1', 'callerName': 'Ala', 'say': 'Dzwoni Ala. Odebrać?', 'secondsLeft': 60}


class FakeBrowser(object):
    def __init__(self):
        self.opened, self.closed, self.process = [], 0, None

    def open(self, url):
        self.opened.append(url)
        return True

    def close(self):
        self.closed += 1


class FakeQuiet(object):
    def __init__(self):
        self.log = []

    def start(self):
        self.log.append('start')

    def refresh(self):
        pass

    def stop(self):
        self.log.append('stop')


class ServiceTest(unittest.TestCase):
    """One call from ringing to the end, the API and the page faked."""

    def setUp(self):
        self.events = []
        self.played, self.playing, self.stopped = [], set(), []
        self.status = 'ringing'
        self.service = wc.Service()
        self.service.browser = FakeBrowser()
        self.service.quiet = FakeQuiet()
        self.accept_fails = False
        patches = [
            mock.patch.object(wc, 'api', side_effect=self.api),
            mock.patch.object(wc, 'play', side_effect=self.play),
            mock.patch.object(wc, 'speech_file', return_value='question.wav'),
            mock.patch.object(wc, 'remove'),
            mock.patch.object(wc, 'read_parameters', return_value={'timeGap': '1000'}),
            mock.patch.object(wc, 'WATCH_SECONDS', 0.05),
            mock.patch.object(wc, 'REPEAT_SECONDS', 0.2),
            mock.patch.object(wc.time, 'sleep', side_effect=lambda s: time_sleep(min(s, 0.02))),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def play(self, path, wait=True):
        """Every sound ends at once - unless a test holds `self.playing`."""
        self.played.append(path)
        player = mock.Mock()
        player.poll.side_effect = lambda: None if path in self.playing else 0
        player.terminate.side_effect = lambda: self.stopped.append(path)
        return player

    def api(self, method, endpoint, body=None, timeout=None):
        if method == 'POST':
            if body['event'] == 'accept' and self.accept_fails:
                self.events.append('accept')
                raise wc.ApiError('HTTP 409')
            self.events.append(body['event'])
            if body['event'] == 'accept':
                if self.accept_fails:
                    raise wc.ApiError('HTTP 409')
                self.status = 'active'
                return {'status': 'active', 'url': 'wss://lk', 'token': 'tok'}
            if body['event'] in ('reject', 'end'):
                self.status = 'ended'
            return {'status': self.status}
        return {'status': self.status}

    def ring_in_background(self, found=FOUND, page=True):
        t = threading.Thread(target=self.service.ring, args=(dict(found),))
        t.daemon = True
        t.start()
        if page:  # the page asks for its state while the call lasts
            def ask():
                while t.is_alive():
                    call = self.service.call
                    if call and not getattr(self, 'page_stopped', False):
                        self.service.page_state(call.key)
                    time_sleep(0.02)
            threading.Thread(target=ask, daemon=True).start()
        return t

    def test_scanned_words_only_after_the_question_never_over_it(self):
        with mock.patch.object(wc, 'word_file', side_effect=lambda c: c + '.wav'):
            self.playing.add('question.wav')  # the question is being said
            t = self.ring_in_background()
            self.wait_for(lambda: 'question.wav' in self.played)
            key = self.service.call.key
            self.service.page_scanned(key, 'yes')  # over the question: silent
            self.playing.clear()
            self.wait_for(lambda: self.service.call.asked)
            self.service.page_scanned(key, 'yes')
            self.service.page_scanned('other key', 'no')  # not this call's page
            self.service.page_scanned(key, 'maybe')
            self.assertEqual(self.service.call.round, 1)
            self.service.page_answer(key, False)
            t.join(3)
        self.assertEqual([p for p in self.played if p.endswith('s.wav')], ['yes.wav'])

    def test_the_fallback_voice_is_stopped_by_a_press_too(self):
        stopped = []
        player = mock.Mock()
        player.poll.return_value = None
        player.terminate.side_effect = lambda: stopped.append('milena')
        with mock.patch.object(wc, 'speech_file', return_value=None), \
                mock.patch.object(wc.Group, 'start', return_value=player) as start:
            t = self.ring_in_background()
            self.wait_for(lambda: any(c[0][0][:1] == ['milena_say'] for c in start.call_args_list))
            call = self.service.call
            call.asked = True
            self.service.page_answer(call.key, False)
            t.join(3)
        self.assertEqual(stopped, ['milena'])

    def test_nothing_sounds_once_the_service_closes(self):
        self.service._silence(closing=True)
        self.assertIsNone(self.service._sound('x.wav'))
        self.assertEqual(self.played, [])

    def test_a_press_stops_the_question_at_once(self):
        self.playing.add('question.wav')
        t = self.ring_in_background()
        self.wait_for(lambda: 'question.wav' in self.played)
        call = self.service.call
        call.asked = True  # a repeated question: presses count
        self.service.page_answer(call.key, False)
        self.assertIn('question.wav', self.stopped)  # not said to its end
        t.join(3)
        self.assertEqual(self.events, ['reject'])

    def wait_for(self, check, seconds=3):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return True
            time_sleep(0.01)
        self.fail('timed out')

    def test_presses_count_only_after_the_question(self):
        t = self.ring_in_background()
        self.wait_for(lambda: self.service.call is not None)
        call = self.service.call
        self.service.page_answer(call.key, True) if not call.asked else None
        self.wait_for(lambda: call.asked)
        self.assertIsNone(call.answer)  # the early press was ignored
        self.assertEqual(self.service.page_state(call.key)['name'], 'Ala')
        self.assertNotIn('token', self.service.page_state(call.key))  # no token before answering
        self.assertTrue(self.service.browser.opened[0].endswith('/#' + call.key))
        self.service.page_answer('other page', True)  # not this call's page: nothing
        self.assertEqual(self.service.page_state(None), {'phase': 'over'})
        self.assertIsNone(call.answer)
        self.service.page_answer(call.key, False)
        t.join(3)
        self.assertEqual(self.events, ['reject'])
        self.assertEqual(self.service.quiet.log, ['start', 'stop'])
        self.assertEqual(self.service.browser.closed, 1)
        self.assertEqual(self.service.page_state(call.key), {'phase': 'over'})

    def test_yes_gives_the_page_the_room_and_the_other_person_ends_it(self):
        t = self.ring_in_background()
        self.wait_for(lambda: self.service.call is not None and self.service.call.asked)
        key = self.service.call.key
        self.service.page_answer(key, True)
        self.wait_for(lambda: self.service.page_state(key).get('phase') == 'call')
        state = self.service.page_state(key)
        self.assertEqual((state['url'], state['token'], state['settings']['timeGap']), ('wss://lk', 'tok', 1000))
        self.status = 'ended'  # the other person hung up
        t.join(3)
        self.assertFalse(t.is_alive())
        self.assertEqual(self.events, ['accept'])
        self.assertEqual(self.service.quiet.log, ['start', 'stop'])

    def test_the_page_says_the_other_person_is_gone(self):
        t = self.ring_in_background()
        self.wait_for(lambda: self.service.call is not None and self.service.call.asked)
        key = self.service.call.key
        self.service.page_answer(key, True)
        self.wait_for(lambda: self.service.page_state(key).get('phase') == 'call')
        self.service.page_ended(key)
        t.join(3)
        self.assertEqual(self.events, ['accept', 'end'])

    def test_the_caller_gives_up(self):
        t = self.ring_in_background()
        self.wait_for(lambda: self.service.call is not None)
        self.status = 'missed'
        t.join(3)
        self.assertFalse(t.is_alive())
        self.assertEqual(self.events, [])
        self.assertEqual(self.service.browser.closed, 1)

    def test_a_failed_accept_is_said(self):
        self.accept_fails = True
        t = self.ring_in_background()
        self.wait_for(lambda: self.service.call is not None and self.service.call.asked)
        call = self.service.call
        self.service.page_answer(call.key, True)
        self.wait_for(lambda: call.message == wc.ACCEPT_FAILED_TEXT)
        t.join(3)
        wc.speech_file.assert_any_call(wc.ACCEPT_FAILED_TEXT)
        self.assertEqual(self.service.quiet.log, ['start', 'stop'])

    def test_a_page_that_stops_asking_ends_the_ringing(self):
        t = self.ring_in_background()
        self.wait_for(lambda: self.service.call is not None and self.service.call.asked_at)
        self.page_stopped = True  # the browser went away
        with mock.patch.object(wc, 'PAGE_GONE_SECONDS', 0.1):
            t.join(3)
        self.assertFalse(t.is_alive())
        self.assertEqual(self.service.quiet.log, ['start', 'stop'])

    def test_a_call_rings_here_once(self):
        class Stop(BaseException):  # the loop catches every Exception
            pass
        answers = [FOUND, FOUND, FOUND]  # the same call on three polls

        def who(demo):
            if not answers:
                raise Stop()
            return answers.pop()
        with mock.patch.object(self.service, '_who_rings', side_effect=who), \
                mock.patch.object(self.service, 'ring',  # ring() marks the call rung
                                  side_effect=lambda found: self.service.handled.add(found['callId'])) as ring, \
                mock.patch.object(wc, 'POLL_SECONDS', 0):
            with self.assertRaises(Stop):
                self.service.forever()
        # Once only (e.g. a reject that did not reach the server must not ring it again)
        self.assertEqual(ring.call_count, 1)

    def test_no_page_in_time_ends_the_ringing(self):
        with mock.patch.object(wc, 'PAGE_START_SECONDS', 0.1):
            t = self.ring_in_background(page=False)
            t.join(3)
        self.assertFalse(t.is_alive())
        self.assertEqual(self.service.quiet.log, ['start', 'stop'])

    def test_the_watcher_survives_an_error(self):
        replies = [ValueError('bad body'), {'status': 'missed'}]

        def api(method, endpoint, body=None, timeout=None):
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        with mock.patch.object(wc, 'api', side_effect=api):
            t = self.ring_in_background()
            t.join(3)
        self.assertFalse(t.is_alive())  # the second look saw the caller give up
        self.assertEqual(replies, [])

    def test_no_answer_in_time(self):
        t = self.ring_in_background(dict(FOUND, secondsLeft=wc.ANSWER_MARGIN))
        t.join(3)
        self.assertEqual(self.events, [])
        self.assertEqual(self.service.quiet.log, ['start', 'stop'])


time_sleep = time.sleep  # the real one (the service's is sped up in the tests)


class DialTest(ServiceTest):
    """Calling out (stage 4): POST /dial from AP, the API and the page faked."""

    def setUp(self):
        ServiceTest.setUp(self)
        self.start_error = None
        self.started = {'callId': 'out1', 'status': 'ringing', 'ringSeconds': 30,
                        'url': 'wss://lk', 'token': 'tok'}
        self.said = []
        p = mock.patch.object(wc, 'speech_file', side_effect=lambda text: self.said.append(text) or 'text.wav')
        p.start()
        self.addCleanup(p.stop)

    def api(self, method, endpoint, body=None, timeout=None):
        if method == 'POST' and endpoint.startswith('v1/conversations/'):
            self.events.append('start ' + endpoint.split('/')[2])
            if self.start_error:
                raise self.start_error
            return dict(self.started)
        if method == 'POST':
            self.events.append(body['event'])
            if body['event'] == 'cancel' and getattr(self, 'answered_at_cancel', False):
                self.status = 'active'  # answered just before: the cancel changes nothing
            elif body['event'] in ('cancel', 'end'):
                self.status = 'missed' if self.status == 'ringing' else 'ended'
            return {'status': self.status}
        return {'status': self.status}

    def dial(self, page=True):
        self.assertTrue(self.service.dial('conv1', u'Mama'))
        if page:
            def ask():
                while self.service.call is not None or not self.events:
                    call = self.service.call
                    if call:
                        self.service.page_state(call.key)
                    time_sleep(0.02)
            threading.Thread(target=ask, daemon=True).start()

    def over(self):
        self.wait_for(lambda: self.service.call is None and self.events)

    def test_answered_the_same_page_shows_the_call(self):
        self.dial()
        self.wait_for(lambda: self.service.call is not None and self.service.call.phase == 'dialing')
        key = self.service.call.key
        self.assertEqual(self.service.page_state(key)['name'], u'Mama')
        self.status = 'active'  # the other person answered
        self.wait_for(lambda: self.service.page_state(key).get('phase') == 'call')
        state = self.service.page_state(key)
        self.assertEqual((state['url'], state['token']), ('wss://lk', 'tok'))
        self.assertIn(wc.RINGBACK, self.played)  # the line tone while it rang
        self.assertEqual(self.said[0], u'Dzwonię: Mama.')
        self.status = 'ended'  # the other person hung up
        self.over()
        self.assertEqual(self.events, ['start conv1'])
        self.assertEqual(self.service.quiet.log, ['start', 'stop'])

    def test_no_answer_cancels_and_says_so(self):
        with mock.patch.object(wc, 'RING_OUT', 0.3):
            self.dial()
            self.over()
        self.assertEqual(self.events, ['start conv1', 'cancel'])
        self.assertEqual(self.said[-1], u'Mama nie odbiera.')
        self.assertEqual(self.service.browser.closed, 1)

    def test_answered_in_the_last_seconds_is_not_hung_up(self):
        self.answered_at_cancel = True
        with mock.patch.object(wc, 'RING_OUT', 0.3), mock.patch.object(wc, 'WATCH_SECONDS', 10):
            self.dial()
            self.wait_for(lambda: self.service.call is not None and self.service.call.phase == 'call')
        self.assertNotIn(u'Mama nie odbiera.', self.said)
        self.service.page_ended(self.service.call.key)
        self.over()
        self.assertEqual(self.events, ['start conv1', 'cancel', 'end'])

    def test_ap_learns_when_the_page_covers_it(self):
        self.assertEqual(self.service.dialing(), 'over')
        self.dial(page=False)
        self.wait_for(lambda: self.service.call is not None and self.service.call.id == 'out1')
        self.assertEqual(self.service.dialing(), 'waiting')
        self.service.page_state(self.service.call.key)
        self.assertEqual(self.service.dialing(), 'shown')
        self.status = 'rejected'
        self.over()
        self.assertEqual(self.service.dialing(), 'over')

    def test_rejected(self):
        self.dial()
        self.wait_for(lambda: self.service.call is not None and self.service.call.phase == 'dialing')
        self.status = 'rejected'
        self.over()
        self.assertEqual(self.events, ['start conv1'])
        self.assertEqual(self.said[-1], u'Mama nie może teraz rozmawiać.')

    def test_the_servers_words_when_it_refuses(self):
        self.start_error = wc.ApiError('HTTP 409', 409, u'Ta osoba teraz rozmawia. Spróbuj później.')
        self.dial(page=False)
        self.over()
        self.assertEqual(self.said, [u'Ta osoba teraz rozmawia. Spróbuj później.'])
        self.assertEqual(self.service.browser.opened, [])
        self.assertEqual(self.service.quiet.log, ['start', 'stop'])

    def test_no_network(self):
        self.start_error = wc.ApiError('URLError')
        self.dial(page=False)
        self.over()
        self.assertEqual(self.said, [wc.DIAL_FAILED_TEXT])

    def test_one_call_at_a_time(self):
        self.dial()
        self.wait_for(lambda: self.service.call is not None)
        self.assertFalse(self.service.dial('conv2', u'Tata'))
        self.service.ring(dict(FOUND))  # somebody rings meanwhile: not rung over it
        self.assertEqual(self.service.call.name, u'Mama')
        self.assertNotIn('c1', self.service.handled)  # ... but rung at a later look
        self.status = 'rejected'
        self.over()

    def test_dial_only_from_a_program_not_a_page(self):
        server = wc.PageServer(('127.0.0.1', 0), wc.handler_for(self.service))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = 'http://127.0.0.1:%d/dial' % server.server_address[1]
        body = json.dumps({'conversationId': 'conv1', 'name': 'Mama'}).encode('utf-8')

        def post(headers):
            req = urllib.request.Request(url, data=body, method='POST', headers=dict({'Host': wc.HOST}, **headers))
            try:
                return urllib.request.urlopen(req).status
            except urllib.error.HTTPError as e:
                return e.code

        self.assertEqual(post({'Origin': 'http://' + wc.HOST}), 403)
        with mock.patch.object(self.service, 'dial', return_value=True) as dial:
            self.assertEqual(post({}), 200)
        dial.assert_called_once_with('conv1', 'Mama')


# DialTest takes ServiceTest's fakes and helpers, not its tests of ringing in
for _name in dir(ServiceTest):
    if _name.startswith('test_') and _name not in DialTest.__dict__:
        setattr(DialTest, _name, None)


class PageServerTest(unittest.TestCase):
    def test_the_page_and_its_state(self):
        service = wc.Service()
        server = wc.PageServer(('127.0.0.1', 0), wc.handler_for(service))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        base = 'http://127.0.0.1:%d' % server.server_address[1]
        host = {'Host': wc.HOST}  # the test server has another port; the page asks by this name
        get = lambda path, headers=host: urllib.request.urlopen(urllib.request.Request(base + path, headers=headers))
        self.assertIn('call.js', get('/').read().decode('utf-8'))
        for name in ('/call.js', '/livekit-client.umd.js'):
            self.assertGreater(len(get(name).read()), 1000)
        self.assertEqual(json.loads(get('/state').read()), {'phase': 'over'})
        service.call = wc.Call(dict(FOUND), wc.page_settings({}))
        service.call.asked = True
        self.assertEqual(json.loads(get('/state', dict(host, **{'X-Call-Key': service.call.key})).read())['name'],
                         'Ala')

        def answer(headers):
            req = urllib.request.Request(base + '/answer', data=b'{"yes": true}', method='POST', headers=headers)
            try:
                return urllib.request.urlopen(req).status
            except urllib.error.HTTPError as e:
                return e.code

        self.assertEqual(answer(dict(host, Origin='https://evil.example', **{'X-Call-Key': service.call.key})), 403)
        self.assertEqual(answer({'Host': 'evil.example:8790', 'X-Call-Key': service.call.key}), 403)
        self.assertEqual(answer(host), 200)  # no key: accepted as a request, but nothing happens
        self.assertIsNone(service.call.answer)
        self.assertEqual(answer(dict(host, **{'X-Call-Key': service.call.key})), 200)
        self.assertTrue(service.call.answer)
        with self.assertRaises(urllib.error.HTTPError):
            get('/../wicero_calls.py')


if __name__ == '__main__':
    unittest.main()
