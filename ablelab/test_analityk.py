# -*- coding: utf-8 -*-
# Testy lokalnego analityka (petla P3.3). Offline, bez dockera i bez sieci.
# Uruchomienie: python3 ablelab/test_analityk.py  (dziala tez pod python2.7).

from __future__ import print_function

import calendar
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analityk as A


class TestOkno(unittest.TestCase):
    def test_pierwszy_raz_domyslne_okno(self):
        cfg = dict(A.DEFAULTS)
        now = datetime(2026, 11, 29, 12, 0, 0)
        od, delta = A.okno_od({"ostatni_czas": None}, cfg, now)
        self.assertAlmostEqual(delta, 18.0)
        self.assertEqual(od, now - timedelta(hours=18))

    def test_ze_stanu_liczy_delte(self):
        cfg = dict(A.DEFAULTS)
        now = datetime(2026, 11, 29, 12, 0, 0)
        stan = {"ostatni_czas": "2026-11-29 09:00:00"}
        od, delta = A.okno_od(stan, cfg, now)
        self.assertAlmostEqual(delta, 3.0, places=3)

    def test_ogranicza_do_max(self):
        cfg = dict(A.DEFAULTS)
        now = datetime(2026, 11, 29, 12, 0, 0)
        stan = {"ostatni_czas": "2026-01-01 00:00:00"}
        od, delta = A.okno_od(stan, cfg, now)
        self.assertAlmostEqual(delta, float(cfg["MAX_OKNO_H"]))


class TestLogAP(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_filtruje_poziom_i_czas(self):
        p = os.path.join(self.d, "wicero.log")
        f = open(p, "w")
        f.write("2026-11-29 10:00:00 INFO zwykla linia\n")
        f.write("2026-11-29 10:05:00 ERROR cos sie zepsulo\n")
        f.write("2026-11-29 08:00:00 ERROR stare, poza oknem\n")
        f.write("2026-11-29 10:06:00 WARNING uwaga\n")
        f.write("nie pasuje do formatu\n")
        f.close()
        od = datetime(2026, 11, 29, 9, 0, 0)
        wynik = A.czytaj_log_ap(p, od)
        poziomy = [w[1] for w in wynik]
        self.assertEqual(poziomy, ["ERROR", "WARNING"])  # INFO i stary ERROR odpadaja

    def test_place_of_an_exception_without_its_message(self):
        # ablelab-plany #163: where it was raised (file:line function), never the message
        ap = os.path.join(self.d, "ap")
        p = os.path.join(self.d, "ap.log")
        f = open(p, "w")
        f.write("2026-12-26 22:39:00 ERROR ap: wyjatek ValueError\n")
        f.write("Traceback (most recent call last):\n")
        f.write('  File "ap.py", line 40, in <module>\n')
        f.write("    app.MainLoop()\n")
        f.write('  File "%s/modules/kompan.py", line 120, in onPress\n' % ap)
        f.write("    number = int(text)\n")
        f.write('  File "/usr/lib/python2.7/json/decoder.py", line 380, in raw_decode\n')
        f.write("ValueError: invalid literal for int() with base 10: 'Jan Kowalski'\n")
        f.write("2026-12-26 22:40:00 WARNING bez sladu\n")
        f.write("2026-12-26 22:41:00 ERROR ap: wyjatek KeyError\n")
        f.write("Traceback (most recent call last):\n")
        f.write('  File "/usr/lib/python2.7/threading.py", line 801, in run\n')
        f.write("KeyError: 'x'\n")
        f.close()
        wynik = A.czytaj_log_ap(p, datetime(2026, 12, 26, 22, 0), ap)
        self.assertEqual([w[3] for w in wynik], ["modules/kompan.py:120 onPress", "", "threading.py:801 run"])
        summary = A.zbuduj_skrot(A.grupuj([("ap.log", w[1], w[2], w[0], w[3]) for w in wynik], set(), 1),
                                 {}, 0.0, 1.0)
        self.assertIn("- ERROR x1 (ap.log) [22:39]: ap: wyjatek ValueError (w modules/kompan.py:120 onPress)",
                      summary)
        for private in ("Kowalski", "int(text)", "invalid literal", self.d):
            self.assertNotIn(private, summary)

    def test_a_stray_traceback_is_not_the_entrys(self):
        # a thread prints its traceback without an entry: not the WARNING's place
        p = os.path.join(self.d, "ap.log")
        f = open(p, "w")
        f.write("2026-12-26 22:41:00 WARNING wolno\n")
        f.write("Exception in thread Thread-3:\n")
        f.write("Traceback (most recent call last):\n")
        f.write('  File "modules/radio.py", line 9, in run\n')
        f.write("IOError: x\n")
        f.write("2026-12-26 22:42:00 ERROR blad\n")
        f.write("Traceback (most recent call last):\n")
        f.write('  File "modules/kompan.py", line 5, in onPress\n')
        f.write("KeyError: 'x'\n")
        f.write("Exception in thread Thread-4:\n")
        f.write("Traceback (most recent call last):\n")
        f.write('  File "modules/tv.py", line 7, in run\n')
        f.write("IOError: y\n")
        f.close()
        self.assertEqual([w[3] for w in A.czytaj_log_ap(p, datetime(2026, 12, 26, 22, 0))],
                         ["", "modules/kompan.py:5 onPress"])

    def test_of_chained_tracebacks_the_last_one(self):
        p = os.path.join(self.d, "ap.log")
        f = open(p, "w")
        f.write("2026-12-26 22:42:00 ERROR blad\n")
        f.write("Traceback (most recent call last):\n")
        f.write('  File "modules/a.py", line 1, in first\n')
        f.write("KeyError: 'x'\n")
        f.write("\n")
        f.write("During handling of the above exception, another exception occurred:\n")
        f.write("\n")
        f.write("Traceback (most recent call last):\n")
        f.write('  File "modules/b.py", line 2, in second\n')
        f.write("    raise ValueError()\n")
        f.write("ValueError\n")
        f.close()
        self.assertEqual([w[3] for w in A.czytaj_log_ap(p, datetime(2026, 12, 26, 22, 0))],
                         ["modules/b.py:2 second"])

    def test_messages_on_more_lines_and_repeated_frames(self):
        p = os.path.join(self.d, "ap.log")
        f = open(p, "w")
        f.write("2026-12-26 22:42:00 ERROR blad odpowiedzi:\n")
        f.write("druga linia komunikatu\n")
        f.write("Traceback (most recent call last):\n")
        f.write('  File "modules/a.py", line 1, in f\n')
        f.write("  [Previous line repeated 996 more times]\n")
        f.write('  File "modules/a.py", line 3, in g\n')
        f.write("ValueError: line1\n")
        f.write("line2\n")
        f.write("\n")
        f.write("During handling of the above exception, another exception occurred:\n")
        f.write("\n")
        f.write("Traceback (most recent call last):\n")
        f.write('  File "modules/b.py", line 2, in second\n')
        f.write("ValueError\n")
        f.close()
        self.assertEqual([w[3] for w in A.czytaj_log_ap(p, datetime(2026, 12, 26, 22, 0))],
                         ["modules/b.py:2 second"])

    def test_the_threshold_counts_a_message_from_all_its_places(self):
        zdarzenia = [("ap.log", "ERROR", "brak polaczenia", None, "modules/kompan.py:5 a")] * 2 + \
                    [("ap.log", "ERROR", "brak polaczenia", None, "modules/radio.py:9 b")]
        grupy = A.grupuj(zdarzenia, set(), 3)
        self.assertEqual(sorted((g["miejsce"], g["liczba"]) for g in grupy),
                         [("modules/kompan.py:5 a", 2), ("modules/radio.py:9 b", 1)])
        wniosek = A.wniosek_heurystyczny(grupy)
        self.assertIn("(ap.log x3; w modules/kompan.py:5 a x2, modules/radio.py:9 b x1)", wniosek)
        self.assertEqual(wniosek.count("Zbadac"), 1)  # one message - one line
        self.assertEqual(A.grupuj(zdarzenia[:2], set(), 3), [])  # 2 together - below

    def test_a_long_chain_still_gives_the_last(self):
        p = os.path.join(self.d, "ap.log")
        f = open(p, "w")
        f.write("2026-12-26 22:42:00 ERROR blad\n")
        for n in range(5):
            if n:
                f.write("\nDuring handling of the above exception, another exception occurred:\n\n")
            f.write("Traceback (most recent call last):\n")
            f.write('  File "modules/m%d.py", line 1, in f\n' % n)
            f.write("ValueError: a\nb\nc\n")
        f.close()
        self.assertEqual([w[3] for w in A.czytaj_log_ap(p, datetime(2026, 12, 26, 22, 0))],
                         ["modules/m4.py:1 f"])

    def test_raw_lines_of_other_programs_do_not_lend_their_traceback(self):
        p = os.path.join(self.d, "ap.log")
        f = open(p, "w")
        f.write("2026-12-30 10:00:00 ERROR kompan: blad odpowiedzi\n")
        for n in range(4):
            f.write("(python:123): Gtk-WARNING **: %d\n" % n)
        f.write("Traceback (most recent call last):\n")
        f.write('  File "main.py", line 9, in run\n')
        f.write("IOError\n")
        f.close()
        self.assertEqual([w[3] for w in A.czytaj_log_ap(p, datetime(2026, 12, 30, 9, 0))], [""])

    def test_old_entry_keeps_its_traceback_out(self):
        p = os.path.join(self.d, "ap.log")
        f = open(p, "w")
        f.write("2026-12-26 08:00:00 ERROR stare, poza oknem\n")
        f.write('  File "modules/x.py", line 1, in f\n')
        f.write("2026-12-26 22:41:00 ERROR nowe\n")
        f.close()
        self.assertEqual([w[3] for w in A.czytaj_log_ap(p, datetime(2026, 12, 26, 22, 0))], [""])

    def test_brak_pliku_nie_wywala(self):
        self.assertEqual(A.czytaj_log_ap(os.path.join(self.d, "x.log"),
                                         datetime(2000, 1, 1)), [])


class TestAnonimizacja(unittest.TestCase):
    def test_wymazuje_dane_osobowe(self):
        imiona = set(["jan", "kowalski"])
        t = "user jan kowalski mail a@b.com link http://x/y?id=5YB2QtY6 id abcdef123456"
        out = A.anonimizuj(t, imiona)
        self.assertNotIn("a@b.com", out)
        self.assertIn("<email>", out)
        self.assertNotIn("abcdef123456", out)
        self.assertNotIn("?id=", out)        # query uciete
        self.assertIn("<osoba>", out)

    def test_id_rozmowy(self):
        out = A.anonimizuj("rozmowa 20261128-211400-72e3 wroc", set())
        self.assertIn("<id-rozmowy>", out)
        self.assertNotIn("20261128-211400", out)

    def test_keeps_screen_names(self):
        out = A.podpis("tekst nie miesci sie (WelcomeBoard, 136 znakow) abcdefghijklmn", set())
        self.assertIn("WelcomeBoard", out)
        self.assertIn("<id>", out)          # other long ids still wiped

    def test_keeps_exception_names(self):
        for name in ("UnicodeDecodeError", "KeyboardInterrupt", "SystemExit",
                     "AttributeError", "DeprecationWarning"):
            out = A.anonimizuj("ap: wyjatek " + name, set())
            self.assertEqual(out, "ap: wyjatek " + name)
        # ids and long words without a known ending are still wiped
        self.assertEqual(A.anonimizuj("ap: wyjatek a1b2c3d4e5f6a7", set()),
                         "ap: wyjatek <id>")
        self.assertEqual(A.anonimizuj("ap: wyjatek Abcdef1234Error", set()),
                         "ap: wyjatek <id>")
        self.assertEqual(A.anonimizuj("ap: wyjatek Wiadomosciowanie", set()),
                         "ap: wyjatek <id>")

    def test_podpis_grupuje_rozne_liczby(self):
        a = A.podpis("Error code 404 at 12:00", set())
        b = A.podpis("Error code 500 at 13:30", set())
        self.assertEqual(a, b)

    def test_slownik_bierze_imie_mail_pomija_opis(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "osoby.json")
            f = open(p, "w")
            f.write(
                '{"uzytkownik":"Tester",'
                '"osoby":[{"imie":"Jan Kowalski","email":"jan@x.pl",'
                '"kto":"brat","opis":"Nie lubi dlugich filmow"}]}'
            )
            f.close()
            terminy = A.zbuduj_slownik_imion(d)
            self.assertIn("Jan Kowalski", terminy)
            self.assertIn("Kowalski", terminy)
            self.assertIn("jan@x.pl", terminy)
            self.assertIn("Tester", terminy)
            self.assertNotIn("Nie", terminy)          # slowo z opisu NIE trafia
            self.assertNotIn("brat", terminy)         # pole kto pomijane
        finally:
            shutil.rmtree(d, ignore_errors=True)


class TestGrupowanie(unittest.TestCase):
    def test_grupuje_i_liczy(self):
        zd = [
            ("wicero.log", "ERROR", "Error code 404 at 12:00"),
            ("wicero.log", "ERROR", "Error code 500 at 13:00"),
            ("gra.log", "ERROR", "HTTP 409 Nie ma do czego wrocic"),
        ]
        grupy = A.grupuj(zd, set(), 1)
        self.assertEqual(len(grupy), 2)
        self.assertEqual(grupy[0]["liczba"], 2)      # najliczniejsza pierwsza

    def test_req_does_not_split_a_group_and_times_are_in_the_summary(self):
        events = [
            ("kompan", "WARNING", "kompan.poczta: empty req=a1b2c3d4", datetime(2026, 12, 17, 10, 20)),
            ("kompan", "WARNING", "kompan.poczta: empty req=ffee0011", datetime(2026, 12, 17, 11, 5)),
            ("kompan", "WARNING", "kompan.poczta: empty req=00aa11bb", datetime(2026, 12, 17, 9, 40)),
        ]
        groups = A.grupuj(events, set(), 1)
        self.assertEqual(len(groups), 1)
        self.assertNotIn("req=", groups[0]["przyklad"])
        summary = A.zbuduj_skrot(groups, {}, 0.0, 2.0)
        self.assertIn("- WARNING x3 (kompan) [09:40-11:05]: kompan.poczta: empty", summary)

    def test_times_with_the_day_and_without_times(self):
        two_days = {"pierwszy": datetime(2026, 12, 16, 23, 50), "ostatni": datetime(2026, 12, 17, 0, 10)}
        self.assertEqual(A.group_times(two_days), " [12-16 23:50 - 12-17 00:10]")
        self.assertEqual(A.group_times({"pierwszy": None, "ostatni": None}), "")

    def test_prog_odcina(self):
        zd = [("a", "WARNING", "pojedyncze ostrzezenie")]
        self.assertEqual(A.grupuj(zd, set(), 2), [])

    def test_powtorki_zliczaja_dni(self):
        zd = [("gra.log", "ERROR", "HTTP 409 cos")]
        stan = {"podpisy": {}}
        g1 = A.oznacz_powtorki(A.grupuj(zd, set(), 1), stan, "2026-11-28")
        self.assertEqual(g1[0]["dni"], 1)
        g2 = A.oznacz_powtorki(A.grupuj(zd, set(), 1), stan, "2026-11-29")
        self.assertEqual(g2[0]["dni"], 2)


class TestDocker(unittest.TestCase):
    def test_filtruje_bledy(self):
        def fake(k, since):
            return "normalna linia\nboom ERROR tak\nTraceback (most recent call last)\n"
        linie = A.czytaj_docker("x", 1.0, uruchom=fake)
        self.assertEqual(len(linie), 2)

    def test_service_lines_with_level_and_time(self):
        # the shared format of the services (watki/logi.md), with docker's time in UTC
        def fake(k, since):
            return ("2026-12-17T09:20:41.5Z 2026-12-17 10:20:41 WARNING kompan.poczta: empty after cleaning req=a1b2c3d4\n"
                    "2026-12-17T09:20:42Z 2026-12-17 10:20:42 INFO kompan: answer seconds=1.2\n"
                    "2026-12-17T09:20:43Z Traceback (most recent call last)\n")
        lines = A.czytaj_docker("x", 1.0, uruchom=fake)
        self.assertEqual([(level, text) for _, level, text in lines], [
            ("WARNING", "kompan.poczta: empty after cleaning req=a1b2c3d4"),
            ("ERROR", "Traceback (most recent call last)")])
        dt = lines[0][0]
        self.assertEqual(dt, datetime.fromtimestamp(calendar.timegm((2026, 12, 17, 9, 20, 41, 0, 0, 0))))

    def test_awaria_dockera_pusto(self):
        def fake(k, since):
            raise OSError("brak docker")
        self.assertEqual(A.czytaj_docker("x", 1.0, uruchom=fake), [])


class TestKoszty(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_sumuje_w_oknie(self):
        p = os.path.join(self.d, "koszty.jsonl")
        f = open(p, "w")
        f.write('{"czas":"2026-11-29T10:00:00.000+00:00","model":"opus","usd":0.1}\n')
        f.write('{"czas":"2026-11-29T10:05:00.000+00:00","model":"opus","usd":0.2}\n')
        f.write('{"czas":"2020-01-01T00:00:00.000+00:00","model":"opus","usd":9.9}\n')
        f.close()
        wg, suma = A.czytaj_koszty(p, datetime(2026, 11, 29, 9, 0, 0))
        self.assertAlmostEqual(suma, 0.3, places=6)
        self.assertAlmostEqual(wg["opus"], 0.3, places=6)


class TestZgloszenie(unittest.TestCase):
    def test_marker_i_label(self):
        p = A.zbuduj_zgloszenie("skrot tu", "- cos", False, "2026-11-29")
        self.assertIn("z:radek", p["labels"])
        self.assertIn('"rodzaj": "radek-log"', p["body"])
        self.assertIn("heurystyka", p["body"])
        self.assertTrue(p["body"].startswith("**[Analityk lokalny]** "))  # author label first


class TestKolejka(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_enqueue_tworzy_plik(self):
        cfg = dict(A.DEFAULTS)
        cfg["STAN_DIR"] = self.d
        sc = A.do_kolejki(cfg, {"title": "t", "body": "b", "labels": ["z:radek"]})
        self.assertTrue(os.path.isfile(sc))


class TestCounter(unittest.TestCase):
    """Daily AI counter (ablelab-plany #75): numbers only, finished days once."""

    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _lines(self):
        path = os.path.join(self.d, A.COUNTERS_FILE)
        if not os.path.exists(path):
            return []
        f = open(path)
        try:
            return [json.loads(l) for l in f if l.strip()]
        finally:
            f.close()

    def test_day_sums_go_to_the_file_once_the_day_is_over(self):
        usage = {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 0,
                 "cache_creation_input_tokens": 0}
        A.count_answer(self.d, "claude-haiku-5-5", usage, datetime(2026, 12, 12, 8, 0),
                       datetime(2026, 12, 12, 7, 0))
        A.count_answer(self.d, "claude-haiku-5-5", usage, datetime(2026, 12, 12, 20, 0),
                       datetime(2026, 12, 12, 19, 0))
        self.assertEqual(A.flush_counters(self.d, "2026-12-12"), [])  # the day is not over
        A.flush_counters(self.d, "2026-12-13")
        A.flush_counters(self.d, "2026-12-13")                          # written only once
        lines = self._lines()
        self.assertEqual(len(lines), 1)
        line = lines[0]
        self.assertEqual(line["agent"], "user.log_analyst")
        self.assertEqual(line["day"], "2026-12-12")
        self.assertEqual(line["time"], "2026-12-12T19:00:00Z")
        self.assertEqual(line["model"], "claude-haiku-5-5")
        self.assertEqual(line["tokens"], {"input": 2000, "output": 400, "cache_read": 0, "cache_write": 0})
        self.assertAlmostEqual(line["usd"], 0.0004)
        self.assertEqual(line["runs"], 2)
        self.assertEqual(sorted(line.keys()), sorted(
            ["agent", "time", "model", "tokens", "usd", "runs", "done", "session", "day"]))

    def test_unknown_model_has_no_usd(self):
        A.count_answer(self.d, "claude-nowy", {"input_tokens": 10, "output_tokens": 5},
                       datetime(2026, 12, 12, 8, 0), datetime(2026, 12, 12, 7, 0))
        A.flush_counters(self.d, "2026-12-13")
        self.assertIsNone(self._lines()[0]["usd"])

    def test_damaged_day_stops_neither_counting_nor_later_days(self):
        A._write_counter_days(self.d, {"2026-12-10": {"runs": 2},
                                       "2026-12-11": "zepsute"})
        A.count_answer(self.d, "claude-haiku-5-5", {"input_tokens": 10},
                       datetime(2026, 12, 11, 8, 0), datetime(2026, 12, 11, 7, 0))
        A.count_answer(self.d, "claude-haiku-5-5", {"input_tokens": 10},
                       datetime(2026, 12, 12, 8, 0), datetime(2026, 12, 12, 7, 0))
        days = A._read_counter_days(self.d)
        days["2026-12-09"] = {"models": {}, "tokens": {}}
        A._write_counter_days(self.d, days)
        lines = A.flush_counters(self.d, "2026-12-13")
        self.assertEqual([(l["day"], l["runs"]) for l in lines],
                         [("2026-12-11", 1), ("2026-12-12", 1)])
        self.assertEqual(A._read_counter_days(self.d), {})

    def test_ai_answer_is_counted(self):
        key = os.path.join(self.d, "key")
        f = open(key, "w")
        f.write("k")
        f.close()

        class Answer(object):
            def read(self):
                return json.dumps({"model": "claude-haiku-5-5",
                                   "content": [{"type": "text", "text": "- sprawdzic"}],
                                   "usage": {"input_tokens": 300, "output_tokens": 50}}).encode("utf-8")
        original = A.urlopen
        A.urlopen = lambda *a, **k: Answer()
        try:
            text = A.wniosek_ai("skrot", {"KLUCZ_API_FILE": key, "STAN_DIR": self.d,
                                          "MODEL": "claude-haiku-5-5"})
        finally:
            A.urlopen = original
        self.assertEqual(text, "- sprawdzic")
        days = A._read_counter_days(self.d)
        self.assertEqual(len(days), 1)
        totals = list(days.values())[0]
        self.assertEqual(totals["runs"], 1)
        self.assertEqual(totals["tokens"]["input"], 300)


class TestDryRun(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)
        for k in list(os.environ.keys()):
            if k.startswith("ABLELAB_"):
                del os.environ[k]

    def test_dry_run_nie_pisze_stanu_ani_kolejki(self):
        ap_dir = os.path.join(self.d, "ap")
        dane_dir = os.path.join(self.d, "dane")
        stan_dir = os.path.join(self.d, "stan")
        os.makedirs(ap_dir)
        os.makedirs(dane_dir)
        f = open(os.path.join(ap_dir, "wicero.log"), "w")
        f.write("2026-11-29 10:00:00 ERROR cos sie zepsulo przy wysylce\n")
        f.close()
        os.environ["ABLELAB_AP_DIR"] = ap_dir
        os.environ["ABLELAB_DANE_DIR"] = dane_dir
        os.environ["ABLELAB_STAN_DIR"] = stan_dir
        os.environ["ABLELAB_KONTENERY"] = ""        # bez dockera
        os.environ["ABLELAB_KLUCZ_API_FILE"] = os.path.join(self.d, "brak-klucza")
        os.environ["ABLELAB_TOKEN_FILE"] = os.path.join(self.d, "brak-tokenu")
        rc = A.main(["--dry-run", "--no-ai"])
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(os.path.join(stan_dir, "analityk_stan.json")))
        self.assertFalse(os.path.isdir(os.path.join(stan_dir, "kolejka")))

    def _run_with_log(self, line):
        """Real run (not dry) on one AP log line from an hour ago, without docker, key or token."""
        ap_dir = os.path.join(self.d, "ap")
        dane_dir = os.path.join(self.d, "dane")
        self.stan_dir = os.path.join(self.d, "stan")
        os.makedirs(ap_dir)
        os.makedirs(dane_dir)
        stamp = (datetime.now() - timedelta(hours=1)).strftime(A.LOG_TS_FMT)
        f = open(os.path.join(ap_dir, "wicero.log"), "w")
        f.write("%s %s\n" % (stamp, line))
        f.close()
        os.environ["ABLELAB_AP_DIR"] = ap_dir
        os.environ["ABLELAB_DANE_DIR"] = dane_dir
        os.environ["ABLELAB_STAN_DIR"] = self.stan_dir
        os.environ["ABLELAB_KONTENERY"] = ""
        os.environ["ABLELAB_KLUCZ_API_FILE"] = os.path.join(self.d, "no-key")
        os.environ["ABLELAB_TOKEN_FILE"] = os.path.join(self.d, "no-token")
        os.environ["ABLELAB_WYLACZ_FILE"] = os.path.join(self.d, "no-off-switch")
        return A.main([])

    def test_clean_window_files_nothing_and_skips_ai(self):
        original = A.wniosek_ai

        def no_ai(*args):
            raise AssertionError("AI must not be called for a clean window")
        A.wniosek_ai = no_ai
        try:
            rc = self._run_with_log("INFO wszystko w porzadku")
        finally:
            A.wniosek_ai = original
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.exists(os.path.join(self.stan_dir, "analityk_stan.json")))  # window moves on
        self.assertFalse(os.path.isdir(os.path.join(self.stan_dir, "kolejka")))  # no issue queued

    def test_errors_are_still_filed(self):
        rc = self._run_with_log("ERROR cos sie zepsulo przy wysylce")
        self.assertEqual(rc, 0)
        kolejka = os.path.join(self.stan_dir, "kolejka")
        self.assertTrue(os.path.isdir(kolejka) and os.listdir(kolejka))  # no token -> queued

    def test_wylacznik_konczy_bez_dzialania(self):
        stan_dir = os.path.join(self.d, "stan")
        off = os.path.join(self.d, "analityk.off")
        f = open(off, "w")
        f.write("wylaczone")
        f.close()
        os.environ["ABLELAB_STAN_DIR"] = stan_dir
        os.environ["ABLELAB_WYLACZ_FILE"] = off
        os.environ["ABLELAB_TOKEN_FILE"] = os.path.join(self.d, "brak")
        os.environ["ABLELAB_KLUCZ_API_FILE"] = os.path.join(self.d, "brak")
        rc = A.main([])                       # nawet bez --dry-run nic nie robi
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(stan_dir))


if __name__ == "__main__":
    unittest.main(verbosity=2)
