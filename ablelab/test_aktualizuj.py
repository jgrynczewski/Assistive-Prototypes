# -*- coding: utf-8 -*-
# Tests of aktualizuj.sh: the retried check and the result file for AP.
# Fake git and nm-online on PATH, no network, no docker.
# Run: python3 ablelab/test_aktualizuj.py  (works under python2.7 too).

from __future__ import print_function

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aktualizuj.sh")

# Fails the first FAIL_FETCHES fetches (all repos together), then works;
# HEAD and origin/main are the same commit - nothing to update.
FAKE_GIT = """#!/bin/sh
count_file="$FAKE_DIR/fetches"
case "$1" in
    status) exit 0 ;;
    fetch)
        n=$(cat "$count_file" 2>/dev/null || echo 0)
        n=$((n+1)); echo "$n" >"$count_file"
        [ "$n" -gt "$FAIL_FETCHES" ] || exit 1
        exit 0 ;;
    rev-parse) echo 1111111111111111111111111111111111111111; exit 0 ;;
esac
exit 0
"""
FAKE_NM_ONLINE = """#!/bin/sh
exit "$NM_ONLINE_RC"
"""


def executable(path, text):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


class UpdateResultTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        bin_dir = os.path.join(self.dir, "bin")
        os.mkdir(bin_dir)
        executable(os.path.join(bin_dir, "git"), FAKE_GIT)
        executable(os.path.join(bin_dir, "nm-online"), FAKE_NM_ONLINE)
        for repo in ("ap", "ap-gra"):
            os.makedirs(os.path.join(self.dir, repo, ".git"))
        self.result = os.path.join(self.dir, "home", ".ablelab", "update_result.json")
        conf = os.path.join(self.dir, "aktualizacja.conf")
        with open(conf, "w") as f:
            f.write("AP_DIR=%s\nAPGRA_DIR=%s\nTOKEN_FILE=%s\nFETCH_WAIT=0\n" % (
                os.path.join(self.dir, "ap"), os.path.join(self.dir, "ap-gra"),
                os.path.join(self.dir, "brak-tokenu")))
        self.env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"],
                        HOME=os.path.join(self.dir, "home"), ABLELAB_CONF=conf,
                        FAKE_DIR=self.dir, FAIL_FETCHES="0", NM_ONLINE_RC="0")
        self.env.pop("ABLELAB_REEXEC", None)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def run_script(self, **env):
        self.env.update(env)
        if os.path.exists(os.path.join(self.dir, "fetches")):
            os.remove(os.path.join(self.dir, "fetches"))
        rc = subprocess.call(["sh", SCRIPT], env=self.env,
                             stdout=open(os.devnull, "w"), stderr=subprocess.STDOUT)
        self.assertEqual(rc, 0)  # never blocks the start
        with open(self.result) as f:
            return json.load(f)

    def test_fetch_fails_twice_then_works(self):
        result = self.run_script(FAIL_FETCHES="2")
        self.assertEqual((result["result"], result["net_failures_in_row"]), ("no_change", 0))

    def test_no_connection_counted_in_a_row(self):
        self.assertEqual(self.run_script(FAIL_FETCHES="100")["result"], "no_network")
        result = self.run_script(FAIL_FETCHES="100")
        self.assertEqual((result["result"], result["net_failures_in_row"]), ("no_network", 2))
        # 6 tries, both repos: 12 fetches
        with open(os.path.join(self.dir, "fetches")) as f:
            self.assertEqual(f.read().strip(), "12")
        self.assertEqual(self.run_script(FAIL_FETCHES="0")["net_failures_in_row"], 0)

    def test_no_network_at_all(self):
        result = self.run_script(NM_ONLINE_RC="1")
        self.assertEqual((result["result"], result["net_failures_in_row"]), ("no_network", 1))

    def test_nothing_new_keeps_a_result_not_said_yet(self):
        os.makedirs(os.path.dirname(self.result))
        saved = '{"time": "2026-12-08T18:02:00", "result": "ok", "net_failures_in_row": 0}\n'
        with open(self.result, "w") as f:
            f.write(saved)
        self.run_script()
        with open(self.result) as f:
            self.assertEqual(f.read(), saved)


if __name__ == "__main__":
    unittest.main()
