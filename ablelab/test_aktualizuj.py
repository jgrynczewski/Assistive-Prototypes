# -*- coding: utf-8 -*-
# Tests of aktualizuj.sh: the retried check, the copy of the data, the time
# limit, the result file for AP and the log (levels, step times, build output). Fake git, docker, curl and nm-online on
# PATH, no network, no docker.
# Run: python3 ablelab/test_aktualizuj.py  (works under python2.7 too).

from __future__ import print_function

import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aktualizuj.sh")

# Fails the first FAIL_FETCHES fetches (all repos together), then works;
# HEAD and origin/main are the same commit - nothing to update, unless NEW_VERSION.
FAKE_GIT = """#!/bin/sh
count_file="$FAKE_DIR/fetches"
case "$1" in
    status) exit 0 ;;
    fetch)
        n=$(cat "$count_file" 2>/dev/null || echo 0)
        n=$((n+1)); echo "$n" >"$count_file"
        [ "$n" -gt "$FAIL_FETCHES" ] || exit 1
        exit 0 ;;
    rev-parse)
        case "$*" in
            *origin/*) [ -n "$NEW_VERSION" ] && { echo 2222222222222222222222222222222222222222; exit 0; } ;;
        esac
        echo 1111111111111111111111111111111111111111; exit 0 ;;
    merge|reset) echo "$*" >>"$FAKE_DIR/git_calls"; exit 0 ;;
esac
exit 0
"""
FAKE_NM_ONLINE = """#!/bin/sh
exit "$NM_ONLINE_RC"
"""


# The first build takes BUILD_SECONDS (the time limit stops it), the next ones nothing
# Prints its steps like docker does; BUILD_RC - the exit code of every build
FAKE_DOCKER = """#!/bin/sh
echo "$*" >>"$FAKE_DIR/docker_calls"
if [ "$2" = build ]; then
    echo "Step 1/2 : FROM python"
    echo "Step 2/2 : RUN pip install"
    if [ ! -f "$FAKE_DIR/built" ]; then
        touch "$FAKE_DIR/built"
        sleep "$BUILD_SECONDS"
    fi
    [ "$BUILD_RC" = 0 ] || { echo "ERROR: failed to solve"; exit "$BUILD_RC"; }
fi
exit 0
"""
# Like the real one, then the exit code as if a file changed (1) or was not readable (2)
FAKE_TAR = """#!/bin/sh
"$REAL_TAR" "$@" || exit 2
[ "$TAR_RC" = 0 ] || echo "tar: dane-kompan: file changed as we read it" >&2
exit "$TAR_RC"
"""


def which(name):
    for folder in os.environ["PATH"].split(os.pathsep):
        for path in (os.path.join(folder, name), os.path.join(folder, name + ".exe")):
            if os.path.isfile(path):
                return path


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
        executable(os.path.join(bin_dir, "docker"), FAKE_DOCKER)
        executable(os.path.join(bin_dir, "curl"), "#!/bin/sh\nexit 0\n")
        executable(os.path.join(bin_dir, "tar"), FAKE_TAR)
        for repo in ("ap", "ap-gra"):
            os.makedirs(os.path.join(self.dir, repo, ".git"))
        self.result = os.path.join(self.dir, "home", ".ablelab", "update_result.json")
        conf = os.path.join(self.dir, "aktualizacja.conf")
        with open(conf, "w") as f:
            f.write("AP_DIR=%s\nAPGRA_DIR=%s\nTOKEN_FILE=%s\nFETCH_WAIT=0\nLOG_MAX_KB=1\n" % (
                os.path.join(self.dir, "ap"), os.path.join(self.dir, "ap-gra"),
                os.path.join(self.dir, "brak-tokenu")))
        self.env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"],
                        HOME=os.path.join(self.dir, "home"), ABLELAB_CONF=conf,
                        FAKE_DIR=self.dir, FAIL_FETCHES="0", NM_ONLINE_RC="0", NEW_VERSION="",
                        BUILD_SECONDS="0", BUILD_RC="0", TAR_RC="0", REAL_TAR=which("tar"))
        self.env.pop("ABLELAB_REEXEC", None)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def run_script(self, limit=None, **env):
        self.env.update(env)
        if os.path.exists(os.path.join(self.dir, "fetches")):
            os.remove(os.path.join(self.dir, "fetches"))
        command = (["timeout", str(limit)] if limit else []) + ["sh", SCRIPT]
        with open(os.devnull, "w") as null:
            rc = subprocess.call(command, env=self.env, stdout=null, stderr=subprocess.STDOUT)
        if not limit:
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

    # --- a new version: the copy of the data, the time limit ---------------

    def kompan_data(self):
        data = os.path.join(self.dir, "home", "ap-gra", "dane-kompan")
        for name in ("rozmowy", "nagrania"):
            os.makedirs(os.path.join(data, name))
            with open(os.path.join(data, name, "plik"), "w") as f:
                f.write(name)

    def read(self, *path):
        path = os.path.join(self.dir, *path)
        if not os.path.exists(path):
            return ""
        with open(path) as f:
            return f.read()

    def copies(self):
        return os.listdir(os.path.join(self.dir, "home", "kopie-kompan"))

    def test_the_copy_has_everything_but_the_recordings(self):
        self.kompan_data()
        self.assertEqual(self.run_script(NEW_VERSION="1")["result"], "ok")
        copy, = self.copies()
        self.assertTrue(copy.endswith(".tgz"))
        with tarfile.open(os.path.join(self.dir, "home", "kopie-kompan", copy)) as archive:
            names = archive.getnames()
        self.assertIn("dane-kompan/rozmowy/plik", names)
        self.assertFalse([name for name in names if "nagrania" in name])

    def test_a_file_changed_during_the_copy_does_not_stop_the_update(self):
        self.kompan_data()
        self.assertEqual(self.run_script(NEW_VERSION="1", TAR_RC="1")["result"], "ok")
        self.assertEqual(len(self.copies()), 1)
        self.assertIn("file changed as we read it", self.read("home", ".ablelab", "aktualizacja.log"))

    def test_a_real_error_of_the_copy_stops_the_update(self):
        self.kompan_data()
        self.assertEqual(self.run_script(NEW_VERSION="1", TAR_RC="2")["result"], "rolled_back")
        self.assertEqual(self.copies(), [])
        self.assertEqual(self.read("git_calls"), "")  # nothing was installed

    def test_the_time_limit_goes_back_to_the_old_version(self):
        self.kompan_data()
        self.assertEqual(self.run_script(limit=8, NEW_VERSION="1", BUILD_SECONDS="60")["result"], "rolled_back")
        self.assertIn("PRZERWANE przez limit czasu, krok: przebudowa ap-gra",
                      self.read("home", ".ablelab", "aktualizacja.log"))
        calls = self.read("git_calls").splitlines()
        self.assertEqual(len([c for c in calls if c.startswith("merge --ff-only")]), 2)
        self.assertEqual(len([c for c in calls if c.startswith("reset --hard 1111")]), 2)
        # built again from the old version before AP starts
        self.assertEqual(self.read("docker_calls").splitlines()[-1], "compose up -d")
        log = self.read("home", ".ablelab", "aktualizacja.log")
        self.assertIn("Czasy krokow: czekanie na siec", log)
        self.assertIn("przebudowa ap-gra", log)
        self.assertIn("  | Step 1/2 : FROM python", log)  # what the build did before the limit

    # --- the log ------------------------------------------------------------

    def test_every_line_has_the_time_and_the_level(self):
        self.kompan_data()
        self.run_script(NEW_VERSION="1")
        lines = self.read("home", ".ablelab", "aktualizacja.log").splitlines()
        pattern = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d (INFO|WARNING|ERROR) aktualizacja: ")
        self.assertEqual([l for l in lines if not pattern.match(l)], [])
        log = "\n".join(lines)
        self.assertIn("wolne_MB=", log)
        self.assertTrue(re.search(r"Czasy krokow: czekanie na siec \d+s, sprawdzanie nowosci \d+s, "
                                  r"kopia danych \d+s, pobranie nowej wersji \d+s, "
                                  r"przebudowa ap-gra \d+s, testy dymne \d+s; razem \d+s", log), log)

    def test_the_build_output_goes_to_its_own_file_and_older_builds_stay(self):
        self.run_script(NEW_VERSION="1")
        self.run_script(NEW_VERSION="1")
        self.assertIn("Step 2/2 : RUN pip install", self.read("home", ".ablelab", "build.log"))
        self.assertIn("Step 2/2 : RUN pip install", self.read("home", ".ablelab", "build.log.1"))
        self.assertNotIn("Step", self.read("home", ".ablelab", "aktualizacja.log"))  # only after a failure

    def test_a_failed_build_puts_its_last_lines_in_the_log(self):
        self.assertEqual(self.run_script(NEW_VERSION="1", BUILD_RC="1")["result"], "rolled_back")
        log = self.read("home", ".ablelab", "aktualizacja.log")
        self.assertIn("INFO aktualizacja:   | ERROR: failed to solve", log)
        self.assertIn("Odbudowa poprzedniej wersji ap-gra nie przeszla", log)
        # the failed build is kept next to the rebuild of the old version
        self.assertIn("aktualizacja, ap-gra", self.read("home", ".ablelab", "build.log.1"))
        self.assertIn("cofniecie, ap-gra", self.read("home", ".ablelab", "build.log"))

    def test_the_log_rotates(self):
        os.makedirs(os.path.join(self.dir, "home", ".ablelab"))
        with open(os.path.join(self.dir, "home", ".ablelab", "aktualizacja.log"), "w") as f:
            f.write("x" * 2048)  # LOG_MAX_KB=1
        self.run_script()
        self.assertEqual(self.read("home", ".ablelab", "aktualizacja.log.1"), "x" * 2048)
        self.assertIn("Nic do aktualizacji.", self.read("home", ".ablelab", "aktualizacja.log"))


if __name__ == "__main__":
    unittest.main()
