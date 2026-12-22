# -*- coding: utf-8 -*-
# Tests of aktualizuj_pisak2.sh with a real git (a local "origin"), a fake
# venv (python, pip) and a fake nm-online. No network.
# Run: python3 ablelab/test_aktualizuj_pisak2.py  (needs git, sh and coreutils timeout).

import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aktualizuj_pisak2.sh")
START = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uruchom_pisak2.sh")

# The smoke test: exit SMOKE_RC
FAKE_PYTHON = """#!/bin/sh
echo "$*" >>"$FAKE_DIR/python_calls"
exit "$SMOKE_RC"
"""
# pip install: PIP_SECONDS long, exit PIP_RC
FAKE_PIP = """#!/bin/sh
echo "$*" >>"$FAKE_DIR/pip_calls"
sleep "$PIP_SECONDS"
exit "$PIP_RC"
"""
ENTRY = (u"## 2026-12-21 — 2.1.0rc1\n\nCo nowego: lepsze podpowiedzi\nw Pisaniu.\n\n"
         u"Przygotowanie (osoba pomagająca): ustawić płeć.\n\n"
         u"Do sprawdzenia:\n- Czy podpowiedzi mają\n  właściwą końcówkę?\n- Czy skanowanie idzie równo?\n\n"
         u"## 2026-12-01 — 2.0\n\nCo nowego: stare.\n")


def executable(path, text):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


class UpdatePisak2Test(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        bin_dir = os.path.join(self.dir, "bin")
        os.mkdir(bin_dir)
        executable(os.path.join(bin_dir, "nm-online"), '#!/bin/sh\nexit "$NM_ONLINE_RC"\n')
        # python3 = the python running the tests (no python3 on Windows)
        executable(os.path.join(bin_dir, "python3"), '#!/bin/sh\nexec "%s" "$@"\n'
                   % sys.executable.replace(os.sep, "/"))
        # The PISAK2 repo: the work copy "upstream", pushed to the bare "origin"
        self.upstream = os.path.join(self.dir, "upstream")
        origin = os.path.join(self.dir, "origin.git")
        self.git("init", "-q", "-b", "main", self.upstream)
        self.git("config", "user.email", "test@example.com", cwd=self.upstream)
        self.git("config", "user.name", "Test", cwd=self.upstream)
        self.write("pyproject.toml", "deps = 1\n")
        self.write("README.md", "start\n")
        self.first = self.commit("start")
        self.git("clone", "-q", "--bare", self.upstream, origin)
        self.git("remote", "add", "origin", origin, cwd=self.upstream)
        # The user's computer: a clone at the first commit with a venv
        self.pisak = os.path.join(self.dir, "pisak2-main")
        self.git("clone", "-q", origin, self.pisak)
        venv = os.path.join(self.pisak, ".venv", "bin")
        os.makedirs(venv)
        executable(os.path.join(venv, "python"), FAKE_PYTHON)
        executable(os.path.join(venv, "pip"), FAKE_PIP)
        with open(os.path.join(self.pisak, ".git", "info", "exclude"), "a") as f:
            f.write(".venv/\n")
        self.result = os.path.join(self.dir, "home", ".ablelab", "pisak2_result.json")
        conf = os.path.join(self.dir, "aktualizacja.conf")
        self.news = os.path.join(self.dir, "home", ".ap", "co_nowego_lokalne.json")
        with open(conf, "w") as f:
            f.write("PISAK2_DIR=%s\nTOKEN_FILE=%s\nNEWS_FILE=%s\nFETCH_WAIT=0\nFETCH_TRIES=2\n" % tuple(
                path.replace(os.sep, "/") for path in (
                    self.pisak, os.path.join(self.dir, "brak-tokenu"), self.news)))
        self.env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"],
                        HOME=os.path.join(self.dir, "home"), ABLELAB_CONF=conf, FAKE_DIR=self.dir,
                        NM_ONLINE_RC="0", SMOKE_RC="0", PIP_RC="0", PIP_SECONDS="0")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    # --- helpers ----------------------------------------------------------

    def git(self, *args, **kwargs):
        return subprocess.check_output(("git",) + args, cwd=kwargs.get("cwd")).decode("utf-8").strip()

    def write(self, name, text):
        with io.open(os.path.join(self.upstream, name), "w", encoding="utf-8") as f:
            f.write(text if isinstance(text, type(u"")) else text.decode("utf-8"))

    def commit(self, message):
        """Commit everything in upstream (and push, once origin exists)."""
        self.git("add", "-A", cwd=self.upstream)
        self.git("commit", "-q", "-m", message, cwd=self.upstream)
        if os.path.isdir(os.path.join(self.dir, "origin.git")):
            self.git("push", "-q", "origin", "main", cwd=self.upstream)
        return self.git("rev-parse", "HEAD", cwd=self.upstream)

    def entry(self, notes=ENTRY, message="Do sprawdzenia"):
        self.write("DO_SPRAWDZENIA.md", u"# Do sprawdzenia\n\n" + notes)
        return self.commit(message)

    def head(self):
        return self.git("rev-parse", "HEAD", cwd=self.pisak)

    def calls(self, name):
        path = os.path.join(self.dir, name)
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return f.read().splitlines()

    def run_script(self, limit=None, **env):
        self.env.update(env)
        # shutil.which: the first timeout on PATH (on Windows not the system one)
        command = ([shutil.which("timeout"), str(limit)] if limit else []) + ["sh", SCRIPT]
        with open(os.devnull, "w") as null:
            rc = subprocess.call(command, env=self.env, stdout=null, stderr=subprocess.STDOUT)
        if not limit:
            self.assertEqual(rc, 0)  # never blocks the start
        if not os.path.exists(self.result):
            return None
        with open(self.result) as f:
            return json.load(f)["result"]

    # --- tests --------------------------------------------------------------

    def test_no_entry_file_no_change(self):
        self.write("README.md", "zmiana\n")
        self.commit("zmiana bez wpisu")
        self.assertEqual(self.run_script(), "no_change")
        self.assertEqual(self.head(), self.first)

    def test_a_new_entry_installs_its_commit_not_later_ones(self):
        wanted = self.entry()
        self.write("README.md", "pozniej\n")
        self.commit("zmiana po wpisie")
        self.assertEqual(self.run_script(), "ok")
        self.assertEqual(self.head(), wanted)
        self.assertEqual(self.calls("pip_calls"), [])  # the same dependencies
        self.assertIn("import pisak.apps.launcher.app", self.calls("python_calls")[0])
        # Main moves on, no new entry: nothing changes
        self.write("README.md", "jeszcze pozniej\n")
        self.commit("kolejna zmiana")
        self.assertEqual(self.run_script(), "no_change")
        self.assertEqual(self.head(), wanted)

    def test_the_next_entry_moves_on(self):
        self.entry()
        self.run_script()
        self.write("README.md", "poprawka\n")
        self.commit("poprawka")
        second = self.entry(u"## 2026-12-28 — 2.1.0rc2\n\nCo nowego: poprawka.\n\n" + ENTRY, "Do sprawdzenia: rc2")
        self.assertEqual(self.run_script(), "ok")
        self.assertEqual(self.head(), second)

    def test_changed_dependencies_are_installed(self):
        self.write("pyproject.toml", "deps = 2\n")
        self.entry()
        self.assertEqual(self.run_script(), "ok")
        self.assertEqual(len(self.calls("pip_calls")), 1)

    def test_a_failed_smoke_test_goes_back(self):
        self.write("pyproject.toml", "deps = 2\n")
        self.entry()
        self.assertEqual(self.run_script(SMOKE_RC="1"), "rolled_back")
        self.assertEqual(self.head(), self.first)
        self.assertEqual(len(self.calls("pip_calls")), 2)  # the new dependencies, then the old ones again

    def test_a_failed_pip_install_goes_back(self):
        self.write("pyproject.toml", "deps = 2\n")
        self.entry()
        self.assertEqual(self.run_script(PIP_RC="1"), "rolled_back")
        self.assertEqual(self.head(), self.first)

    def test_the_time_limit_goes_back(self):
        self.write("pyproject.toml", "deps = 2\n")
        self.entry()
        self.assertEqual(self.run_script(limit=3, PIP_SECONDS="5"), "rolled_back")
        self.assertEqual(self.head(), self.first)

    def test_local_changes_are_kept(self):
        self.entry()
        with open(os.path.join(self.pisak, "README.md"), "w") as f:
            f.write("zmiana lokalna\n")
        self.assertEqual(self.run_script(), "skipped")
        self.assertEqual(self.head(), self.first)

    def test_no_network(self):
        self.entry()
        self.assertEqual(self.run_script(NM_ONLINE_RC="1"), "no_network")
        self.assertEqual(self.head(), self.first)

    def test_no_pisak2_no_result(self):
        os.rename(self.pisak, self.pisak + "-stary")
        self.assertIsNone(self.run_script())

    def news_items(self):
        if not os.path.exists(self.news):
            return []
        with io.open(self.news, encoding="utf-8") as f:
            return json.load(f)

    def test_the_newest_entry_is_said_once_by_ap(self):
        os.makedirs(os.path.dirname(self.news))
        with io.open(self.news, "w", encoding="utf-8") as f:
            f.write(u'[{"id": "osoba-1", "data": "2026-12-01", "tekst": "Nowa osoba."}]')
        wanted = self.entry()
        self.run_script()
        old, item = self.news_items()
        self.assertEqual(old["id"], "osoba-1")  # the news there stay
        self.assertEqual(item["id"], "pisak2-" + wanted[:7])
        self.assertEqual(item["tekst"], u"Nowa wersja PISAKa do sprawdzenia. Co nowego: lepsze podpowiedzi "
                         u"w Pisaniu. Do sprawdzenia: 1. Czy podpowiedzi mają właściwą końcówkę? "
                         u"2. Czy skanowanie idzie równo?")
        # The same version again (e.g. after going back by hand): not a second time
        self.git("checkout", "-q", "--detach", self.first, cwd=self.pisak)
        self.run_script()
        self.assertEqual(len(self.news_items()), 2)

    def test_only_news_without_checks(self):
        self.entry(u"## 2026-12-21 — 2.1.1\n\nCo nowego: poprawka.\n")
        self.run_script()
        item, = self.news_items()
        self.assertEqual(item["tekst"], u"Nowa wersja PISAKa do sprawdzenia. Co nowego: poprawka.")

    def test_questions_after_a_blank_line(self):
        # The layout of the first real entry (2026-12-22): a blank line under
        # "Do sprawdzenia:", blank lines between the points, a paragraph after them
        self.entry(u"## 2026-12-22 — 2.1.0rc1\n\nCo nowego: dźwięki.\n\nPrzygotowanie (osoba pomagająca): "
                   u"`sudo apt install x`.\n\nDo sprawdzenia:\n\n- Czy słychać dźwięki?\n\n"
                   u"- Czy w Filmach widać\n  obraz?\n- Czy działa cały dzień?\n\nUwaga: to nie pytanie.\n")
        self.run_script()
        item, = self.news_items()
        self.assertEqual(item["tekst"], u"Nowa wersja PISAKa do sprawdzenia. Co nowego: dźwięki. Do sprawdzenia: "
                         u"1. Czy słychać dźwięki? 2. Czy w Filmach widać obraz? 3. Czy działa cały dzień?")

    def test_no_news_when_it_failed(self):
        self.entry()
        self.run_script(SMOKE_RC="1")
        self.assertEqual(self.news_items(), [])

    def test_log(self):
        self.entry()
        self.run_script()
        with io.open(os.path.join(self.dir, "home", ".ablelab", "aktualizacja.log"), encoding="utf-8") as f:
            log = f.read()
        self.assertIn("INFO pisak2: Nowy wpis do sprawdzenia", log)
        self.assertIn("INFO pisak2: WYNIK: Zainstalowano wersje do sprawdzenia", log)


class StartPisak2Test(unittest.TestCase):
    """uruchom_pisak2.sh: the tile of AP."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.new = os.path.join(self.dir, "pisak2-main")
        os.makedirs(os.path.join(self.new, ".venv", "bin"))
        executable(os.path.join(self.new, ".venv", "bin", "python"),
                   '#!/bin/sh\necho "nowy $*" >>"$FAKE_DIR/started"\nexit "$PISAK_RC"\n')
        self.old = os.path.join(self.dir, "run_pisak2.sh")
        executable(self.old, '#!/bin/sh\necho stary >>"$FAKE_DIR/started"\n')
        self.log = os.path.join(self.dir, "start.log")
        conf = os.path.join(self.dir, "aktualizacja.conf")
        with open(conf, "w") as f:
            f.write("PISAK2_DIR=%s\nOLD_SCRIPT=%s\nSTART_LOG=%s\n" % tuple(
                path.replace(os.sep, "/") for path in (self.new, self.old, self.log)))
        self.env = dict(os.environ, ABLELAB_CONF=conf, FAKE_DIR=self.dir, PISAK_RC="0")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def start(self, **env):
        self.env.update(env)
        rc = subprocess.call(["sh", START], env=self.env)
        with open(os.path.join(self.dir, "started")) as f:
            started = f.read().split()
        with open(self.log) as f:
            return rc, started, f.read().splitlines()

    def test_the_new_one(self):
        rc, started, log = self.start(PISAK_RC="3")
        self.assertEqual((rc, started), (3, ["nowy", "-m", "pisak.apps.launcher"]))
        self.assertIn("INFO start: start PISAK2 wersja=", log[0])
        self.assertIn("ERROR start: koniec PISAK2 kod=3 czas=", log[1])

    def test_the_old_one_without_the_new(self):
        shutil.rmtree(os.path.join(self.new, ".venv"))
        rc, started, log = self.start()
        self.assertEqual((rc, started), (0, ["stary"]))
        self.assertIn("WARNING start: start PISAK2 stara kopia", log[0])
        self.assertIn("INFO start: koniec PISAK2 kod=0", log[1])


if __name__ == "__main__":
    unittest.main()
