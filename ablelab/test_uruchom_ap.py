# -*- coding: utf-8 -*-
# Tests of uruchom_ap.sh: every start and end of AP in start.log, its output
# in its own file. A fake python on PATH, no AP.
# Run: python3 ablelab/test_uruchom_ap.py  (works under python2.7 too).

from __future__ import print_function

import os
import re
import shutil
import stat
import subprocess
import signal
import tempfile
import time
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uruchom_ap.sh")

FAKE_PYTHON = """#!/bin/sh
echo "AP prints $1"
[ -n "${AP_SLEEP:-}" ] && sleep "$AP_SLEEP"
exit "$AP_RC"
"""


class StartTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        bin_dir = os.path.join(self.dir, "bin")
        os.mkdir(bin_dir)
        path = os.path.join(bin_dir, "python")
        with open(path, "w") as f:
            f.write(FAKE_PYTHON)
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
        os.makedirs(os.path.join(self.dir, "home", "Assistive-Prototypes"))
        self.env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"],
                        HOME=os.path.join(self.dir, "home"), AP_RC="0")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def start(self, rc):
        self.env["AP_RC"] = str(rc)
        with open(os.devnull, "w") as null:
            return subprocess.call(["sh", SCRIPT], env=self.env, stdout=null, stderr=subprocess.STDOUT)

    def read(self, name):
        with open(os.path.join(self.dir, "home", ".ablelab", name)) as f:
            return f.read()

    def test_start_and_end(self):
        self.assertEqual(self.start(0), 0)
        self.assertEqual(self.start(137), 137)
        lines = self.read("start.log").splitlines()
        pattern = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d (INFO|ERROR) start: ")
        self.assertEqual([l for l in lines if not pattern.match(l)], [])
        self.assertIn("INFO start: start AP nr=1 boot=", lines[0])
        self.assertIn("INFO start: koniec AP kod=0 czas=", lines[1])
        self.assertIn("INFO start: start AP nr=2 boot=", lines[2])  # started again
        self.assertIn("ERROR start: koniec AP kod=137 sygnal=9 czas=", lines[3])
        self.assertEqual(self.read("ap_wyjscie.log").count("AP prints ap.py"), 2)

    def test_the_call_service_starts_only_with_wicero(self):
        bin_dir = os.path.join(self.dir, "bin")
        marker = os.path.join(self.dir, "service_started")
        path = os.path.join(bin_dir, "python3")
        with open(path, "w") as f:
            f.write('#!/bin/sh\necho "$1" >> "%s"\n' % marker)
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
        self.start(0)
        time.sleep(0.5)
        self.assertFalse(os.path.exists(marker))  # no .wicero_token: no service
        open(os.path.join(self.dir, "home", "Assistive-Prototypes", ".wicero_token"), "w").close()
        self.start(0)
        for _ in range(20):
            if os.path.exists(marker):
                break
            time.sleep(0.1)
        with open(marker) as f:
            self.assertEqual(f.read(), "wicero_calls.py\n")

    def test_shutdown_signal(self):
        # The session is closed: the whole group (AP and the script) gets the signal
        for started, sig in enumerate((signal.SIGHUP, signal.SIGTERM), 1):
            self.env["AP_SLEEP"] = "30"
            with open(os.devnull, "w") as null:
                proc = subprocess.Popen(["sh", SCRIPT], env=self.env, stdout=null,
                                        stderr=subprocess.STDOUT, preexec_fn=os.setsid)
            out_log = os.path.join(self.dir, "home", ".ablelab", "ap_wyjscie.log")
            deadline = time.time() + 10
            while time.time() < deadline:
                if os.path.exists(out_log) and self.read("ap_wyjscie.log").count("AP prints") == started:
                    break
                time.sleep(0.05)
            os.killpg(proc.pid, sig)
            self.assertEqual(proc.wait(), 128 + sig)
        lines = self.read("start.log").splitlines()
        self.assertIn("INFO start: koniec AP wylaczanie sygnal=1 czas=", lines[1])
        self.assertIn("INFO start: koniec AP wylaczanie sygnal=15 czas=", lines[3])
        self.assertEqual(len(lines), 4)

    def test_the_log_rotates(self):
        os.makedirs(os.path.join(self.dir, "home", ".ablelab"))
        with open(os.path.join(self.dir, "home", ".ablelab", "start.log"), "w") as f:
            f.write("x" * 2048)
        self.env["LOG_MAX_KB"] = "1"
        self.start(1)
        self.assertEqual(self.read("start.log.1"), "x" * 2048)
        self.assertIn("ERROR start: koniec AP kod=1 ", self.read("start.log"))


if __name__ == "__main__":
    unittest.main()
