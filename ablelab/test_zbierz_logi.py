# -*- coding: utf-8 -*-
# Tests of zbierz_logi.py: log files with tracebacks, docker in UTC, the
# journal, one request on both sides. Fake docker and journalctl, no network.
# Run: python3 ablelab/test_zbierz_logi.py  (works under python2.7 too).

from __future__ import print_function

import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zbierz_logi  # noqa: E402

AP_LOG = u"""2026-12-17 09:59:59 INFO ap: before the window
2026-12-17 10:20:40 INFO ap: tile menu=3 req=a1b2c3d4
2026-12-17 10:20:45 ERROR ap: exception kind=ValueError
Traceback (most recent call last):
  File "ap.py", line 1, in <module>
ValueError: bad
2026-12-17 10:40:00 INFO ap: after the window
"""
GRA_LOG = u"2026-12-17 10:20:41,123 WARNING slow answer seconds=6\n"
OLD_AP_LOG = u"2026-12-17 10:05:00 INFO ap: AP start wersja=abc1234\n"
UPDATE_LOG = u"2026-12-17 10:01:00 ERROR aktualizacja: PRZERWANE przez limit czasu\n"

# 09:20:42 UTC is 10:20:42 in Warsaw in December
KOMPAN_DOCKER = u"""2026-12-17T09:20:42.000000001Z 2026-12-17 10:20:42 INFO kompan: answer seconds=1.2 req=a1b2c3d4
2026-12-17T09:20:43.5Z 2026-12-17 10:20:43 ERROR kompan.poczta: send failed kind=OSError
2026-12-17T09:20:43.5Z Traceback (most recent call last):
2026-12-17T09:20:43.5Z   File "poczta.py", line 3, in send
2026-12-17T09:20:43.5Z OSError: no route
2026-12-17T09:20:44Z INFO:     172.18.0.1:0 - "GET /v1/kompan/health HTTP/1.1" 200 OK
2026-12-17T10:00:00Z after the window
"""


def journal(seconds_utc, message, priority=6, who="kernel"):
    return json.dumps({"__REALTIME_TIMESTAMP": str(int(seconds_utc * 1000000)), "MESSAGE": message,
                       "PRIORITY": str(priority), "SYSLOG_IDENTIFIER": who})


def utc(text):
    return (datetime.strptime(text, "%Y-%m-%d %H:%M:%S") - datetime(1970, 1, 1)).total_seconds()


JOURNAL = "\n".join([
    journal(utc("2026-12-17 09:10:00"), "Out of memory: Killed process 123 (python)"),
    journal(utc("2026-12-17 09:11:00"), "Started Session 5 of user."),  # not important
    journal(utc("2026-12-17 09:12:00"), "nvme0: failed command", priority=3),
    journal(utc("2026-12-17 09:13:00"), "manager: NetworkManager state is now CONNECTED_GLOBAL",
            who="NetworkManager"),
])


def fake_runner(command):
    if command[:2] == ["docker", "ps"]:
        return u"ap-gra-kompan\nunipress-game-server-1\n"
    if command[:2] == ["docker", "logs"]:
        return KOMPAN_DOCKER if command[-1] == "ap-gra-kompan" else u""
    if command[0] == "journalctl":
        return JOURNAL
    return None


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.tz = os.environ.get("TZ")
        os.environ["TZ"] = "Europe/Warsaw"
        time.tzset()
        self.dir = tempfile.mkdtemp()
        self.ap = os.path.join(self.dir, "ap")
        self.state = os.path.join(self.dir, "state")
        os.makedirs(self.ap)
        os.makedirs(self.state)
        self.write(self.ap, "ap.log", AP_LOG)
        self.write(self.ap, "ap.log.1", OLD_AP_LOG)
        self.write(self.ap, "gra.log", GRA_LOG)
        self.write(self.state, "aktualizacja.log", UPDATE_LOG)

    def tearDown(self):
        shutil.rmtree(self.dir)
        if self.tz is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = self.tz
        time.tzset()

    def write(self, folder, name, text):
        with io.open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            f.write(text)

    def collect(self):
        since, until = zbierz_logi.window("2026-12-17 10:00", "10:30")
        return zbierz_logi.collect(since, until, runner=fake_runner, ap_dir=self.ap, state_dir=self.state)

    def test_one_timeline(self):
        entries = self.collect()
        self.assertEqual([(e.time.strftime("%H:%M:%S"), e.source) for e in entries], [
            ("10:01:00", "aktualizacja.log"),
            ("10:05:00", "ap.log"),
            ("10:10:00", "journal"),
            ("10:12:00", "journal"),
            ("10:13:00", "journal"),
            ("10:20:40", "ap.log"),
            ("10:20:41", "gra.log"),
            ("10:20:42", "docker:ap-gra-kompan"),
            ("10:20:43", "docker:ap-gra-kompan"),
            ("10:20:44", "docker:ap-gra-kompan"),
            ("10:20:45", "ap.log"),
        ])

    def test_a_traceback_stays_under_its_line(self):
        entries = self.collect()
        ap_error = [e for e in entries if "kind=ValueError" in e.text][0]
        self.assertEqual(ap_error.more, ['Traceback (most recent call last):',
                                         '  File "ap.py", line 1, in <module>', 'ValueError: bad'])
        docker_error = [e for e in entries if "kind=OSError" in e.text][0]
        self.assertEqual(docker_error.more[-1], "OSError: no route")
        self.assertTrue([e for e in entries if "/v1/kompan/health" in e.text])  # not part of it

    def test_the_journal_shows_only_what_matters(self):
        texts = [e.text for e in self.collect() if e.source == "journal"]
        self.assertEqual(texts, ["INFO kernel: Out of memory: Killed process 123 (python)",
                                 "ERROR kernel: nvme0: failed command",
                                 "INFO NetworkManager: manager: NetworkManager state is now CONNECTED_GLOBAL"])

    def test_one_request_on_both_sides(self):
        entries = zbierz_logi.only_request(self.collect(), "a1b2c3d4")
        self.assertEqual([e.source for e in entries], ["ap.log", "docker:ap-gra-kompan"])

    def test_show(self):
        out = io.StringIO()
        zbierz_logi.show(self.collect()[-1:], out)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "2026-12-17 10:20:45 ap.log   ERROR ap: exception kind=ValueError")
        self.assertEqual(lines[-1].strip(), "ValueError: bad")

    def test_without_docker_and_journal(self):
        def nothing(command):
            return None
        since, until = zbierz_logi.window("2026-12-17 10:00", "10:30")
        entries = zbierz_logi.collect(since, until, runner=nothing, ap_dir=self.ap, state_dir=self.state)
        self.assertEqual(len(entries), 5)


class WindowTest(unittest.TestCase):
    def test_the_end_is_on_the_day_of_the_start(self):
        since, until = zbierz_logi.window("2026-12-17 10:00", "10:30")
        self.assertEqual((since, until), (datetime(2026, 12, 17, 10, 0), datetime(2026, 12, 17, 10, 30)))

    def test_over_midnight(self):
        since, until = zbierz_logi.window("2026-12-17 23:50", "00:10")
        self.assertEqual(until, datetime(2026, 12, 18, 0, 10))

    def test_the_last_hour_by_default(self):
        now = datetime(2026, 12, 17, 12, 0)
        self.assertEqual(zbierz_logi.window(None, None, now), (datetime(2026, 12, 17, 11, 0), now))
        self.assertEqual(zbierz_logi.window("11:30", None, now)[0], datetime(2026, 12, 17, 11, 30))

    def test_a_wrong_time(self):
        self.assertRaises(ValueError, zbierz_logi.window, "jutro", None)


if __name__ == "__main__":
    unittest.main()
