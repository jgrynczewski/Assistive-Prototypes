#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Lokalny analityk na komputerze uzytkownika (petla pracy, P3.3).
#
# Czyta logi z ostatniego okna czasowego (AP: wicero/gra/iot/ap.log, kontenery
# ap-gra przez `docker logs`, koszty z dane-kompan/koszty.jsonl), wyciaga TYLKO
# sygnaly techniczne (bledy, ostrzezenia, koszty), ANONIMIZUJE (nic z tresci
# rozmow/maili nie opuszcza komputera), grupuje w podpisy, i sklada jeden
# wniosek. Z osobnym kluczem API wniosek doprecyzowuje AI; bez klucza/offline -
# wniosek heurystyczny. Wysylka: zgloszenie `z:radek` w ablelab-plany (REST,
# bez gh). Bez sieci/tokenu payload laduje w kolejce i idzie przy nastepnym
# uruchomieniu.
#
# Uruchamiany python3, ale skladnia jest zgodna z python2 - inaczej test dymny
# updatera (py2 `py_compile` na zmienionych plikach) cofnalby aktualizacje,
# ktora ten plik wnosi. Wiec: bez f-stringow, adnotacji typow, yield from itp.
#
# Zero zaleznosci (tylko stdlib), jak petla.py.

from __future__ import print_function

import calendar
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta

try:                                   # python3
    from urllib.request import Request, urlopen
    from urllib.error import URLError
except ImportError:                    # python2 (tylko gdyby; normalnie py3)
    from urllib2 import Request, urlopen, URLError

try:                                   # w py2 json zwraca unicode, w py3 str
    STR_TYPES = (str, unicode)
except NameError:
    STR_TYPES = (str,)


# --- konfiguracja (domyslne wartosci pasuja do komputera uzytkownika) --------------

HOME = os.path.expanduser("~")

DEFAULTS = {
    "AP_DIR": os.path.join(HOME, "Assistive-Prototypes"),
    "DANE_DIR": os.path.join(HOME, "ap-gra", "dane-kompan"),
    "STAN_DIR": os.path.join(HOME, ".ablelab"),
    "AP_LOGS": "wicero.log,gra.log,iot.log,ap.log",
    "KONTENERY": "ap-gra-kompan,ap-gra-kreator,ap-gra-rysownik,unipress-game-server-1",
    "OKNO_H": "18",          # domyslne okno przy pierwszym uruchomieniu / dlugiej przerwie
    "MIN_OKNO_H": "0.5",     # dolne ograniczenie
    "MAX_OKNO_H": "48",      # gorne ograniczenie
    "PROG_BLEDU": "1",       # ile wystapien, zeby grupa trafila do wniosku
    "WYLACZ_FILE": "/etc/ablelab/analityk.off",   # jest ten plik => analityk nie dziala
    "TOKEN_FILE": "/etc/ablelab/token",
    "KLUCZ_API_FILE": "/etc/ablelab/klucz-api",
    "ISSUE_REPO": "jgrynczewski/ablelab-plany",
    "MODEL": "claude-haiku-5-5",   # tanie triazowanie; limit po stronie wlasciciela
}


def wczytaj_konfiguracje():
    cfg = dict(DEFAULTS)
    sciezka = os.environ.get("ABLELAB_ANALITYK_CONF", "/etc/ablelab/analityk.conf")
    if os.path.isfile(sciezka):
        try:
            f = open(sciezka)
            try:
                for linia in f:
                    linia = linia.strip()
                    if not linia or linia.startswith("#") or "=" not in linia:
                        continue
                    k, v = linia.split("=", 1)
                    cfg[k.strip()] = v.strip()
            finally:
                f.close()
        except (IOError, OSError):
            pass
    # nadpisania ze srodowiska (wygodne w testach)
    for k in list(cfg.keys()):
        if ("ABLELAB_" + k) in os.environ:
            cfg[k] = os.environ["ABLELAB_" + k]
    return cfg


# --- czas i stan -------------------------------------------------------------

LOG_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s+([A-Z]+)\s+(.*)$"
)
LOG_TS_FMT = "%Y-%m-%d %H:%M:%S"


def teraz():
    return datetime.now()


def wczytaj_stan(stan_dir):
    sciezka = os.path.join(stan_dir, "analityk_stan.json")
    if os.path.isfile(sciezka):
        try:
            f = open(sciezka)
            try:
                return json.load(f)
            finally:
                f.close()
        except (IOError, OSError, ValueError):
            pass
    return {"ostatni_czas": None, "podpisy": {}}


def zapisz_stan(stan_dir, stan):
    try:
        if not os.path.isdir(stan_dir):
            os.makedirs(stan_dir)
    except OSError:
        pass
    sciezka = os.path.join(stan_dir, "analityk_stan.json")
    tmp = sciezka + ".tmp"
    f = open(tmp, "w")
    try:
        json.dump(stan, f, ensure_ascii=False, indent=2)
    finally:
        f.close()
    os.rename(tmp, sciezka)


def okno_od(stan, cfg, now):
    """Zwraca (od_dt, delta_h): poczatek okna i jego dlugosc w godzinach."""
    okno = float(cfg["OKNO_H"])
    min_h = float(cfg["MIN_OKNO_H"])
    max_h = float(cfg["MAX_OKNO_H"])
    ostatni = stan.get("ostatni_czas")
    if ostatni:
        try:
            od = datetime.strptime(ostatni, LOG_TS_FMT)
            delta_h = (now - od).total_seconds() / 3600.0
            if delta_h < min_h:
                delta_h = min_h
            if delta_h > max_h:
                delta_h = max_h
            return now - timedelta(hours=delta_h), delta_h
        except ValueError:
            pass
    return now - timedelta(hours=okno), okno


# --- anonimizacja ------------------------------------------------------------

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
URL_RE = re.compile(r"https?://[^\s\"'<>]+")
# dlugie identyfikatory: hex/alfanumeryczne >=12 znakow, id rozmow 20261128-...
ID_RE = re.compile(r"\b[0-9A-Za-z]{12,}\b")
# AP screen (class) names in logs are not ids - keep them, so a report says
# which screen a warning came from (TextPanel in modules/gra.py logs them).
SCREEN_NAMES = set([
    "WelcomeBoard", "ConversationBoard", "NarratedBoard", "AdventuresBoard",
])
# Exception class names (UnicodeDecodeError, KeyboardInterrupt) are not ids
# either: letters only, CamelCase, a known ending - keep them, so a report
# says which exception it was (ap_log.log_exception logs "ap: wyjatek <Name>").
EXCEPTION_NAME_RE = re.compile(r"^[A-Z][A-Za-z]*(Error|Exception|Interrupt|Exit|Warning)$")
ROZMOWA_ID_RE = re.compile(r"\b\d{8}-\d{6}-[0-9a-f]{3,}\b")
# The id of one request (X-Request-ID, watki/logi.md): different in every line
REQ_RE = re.compile(r"\s*\breq=\S+")
NUM_RE = re.compile(r"\d+")


# Pola, ktorych WARTOSCI to dane osobowe do wymazania. Wolny tekst (opis, kto,
# wiadomosci) swiadomie pomijamy - inaczej wymazywalibysmy pospolite slowa z
# opisow (np. "Nie") i zaciemniali tresc bledow.
POLA_OSOBOWE = set([
    "imie", u"imię", "name", "nazwa", "uzytkownik", u"użytkownik",
    "email", "mail", "adres", "osoba",
])


def _dodaj_termin(terminy, wartosc):
    wartosc = (wartosc or "").strip()
    if len(wartosc) >= 3:
        terminy.add(wartosc)                       # cale (np. "jan kowalski", email)
        for kawalek in re.split(r"[\s,;]+", wartosc):
            kawalek = kawalek.strip()
            if len(kawalek) >= 3:
                terminy.add(kawalek)               # i pojedyncze slowa imienia


def zbuduj_slownik_imion(dane_dir):
    """Zbiera imiona/adresy z osoby.json (tylko pola osobowe). Nie wypisuje wartosci."""
    terminy = set()
    sciezka = os.path.join(dane_dir, "osoby.json")
    if not os.path.isfile(sciezka):
        return terminy
    try:
        f = open(sciezka, encoding="utf-8")
    except TypeError:                  # py2 open bez encoding
        f = open(sciezka)
    try:
        try:
            dane = json.load(f)
        except ValueError:
            return terminy
    finally:
        f.close()

    def zbierz(x, klucz_rodzica):
        if isinstance(x, dict):
            for k, v in x.items():
                zbierz(v, k)
        elif isinstance(x, list):
            for v in x:
                zbierz(v, klucz_rodzica)
        elif isinstance(x, STR_TYPES):
            if klucz_rodzica and klucz_rodzica.lower() in POLA_OSOBOWE:
                _dodaj_termin(terminy, x)

    zbierz(dane, None)
    return terminy


def _keep_or_wipe_id(match):
    """Keeps screen and exception names, replaces any other long word with <id>."""
    word = match.group(0)
    if word in SCREEN_NAMES or EXCEPTION_NAME_RE.match(word):
        return word
    return "<id>"


def anonimizuj(tekst, imiona):
    """Wymazuje dane osobowe z pojedynczego fragmentu tekstu."""
    if not tekst:
        return tekst
    t = EMAIL_RE.sub("<email>", tekst)
    t = URL_RE.sub(lambda m: _url_bez_parametrow(m.group(0)), t)
    t = ROZMOWA_ID_RE.sub("<id-rozmowy>", t)
    # imiona/adresy z osoby.json (najdluzsze najpierw, zeby nie ciac kawalkow)
    for term in sorted(imiona, key=len, reverse=True):
        if term and term.lower() in t.lower():
            t = re.sub(re.escape(term), "<osoba>", t, flags=re.IGNORECASE)
    t = ID_RE.sub(_keep_or_wipe_id, t)
    return t


def _url_bez_parametrow(url):
    # zostawiamy sciezke API (diagnostyczna), tniemy query (moze miec id osob)
    return url.split("?", 1)[0]


def podpis(tekst, imiona):
    """Normalizuje tresc bledu do klucza grupowania (bez czasow/liczb/id)."""
    t = anonimizuj(REQ_RE.sub("", tekst), imiona)
    t = NUM_RE.sub("#", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:200]


# --- zbieranie sygnalow ------------------------------------------------------

POZIOMY = ("WARNING", "ERROR", "CRITICAL")
DOCKER_BLAD_RE = re.compile(
    r"(ERROR|CRITICAL|Traceback|Exception|HTTP 5\d\d|\bError\b)", re.IGNORECASE
)


# A frame of a Python traceback: `  File "/path/x.py", line 120, in onPress`
FRAME_RE = re.compile(r'^\s+File "([^"]+)", line (\d+), in (\S+)\s*$')
TRACEBACK_HEAD = "Traceback (most recent call last)"
EXTRA_LINES = 3  # lines of a message / an exception text on more lines
STRAY_HEAD = "Exception in thread"  # threading prints it before its own traceback
# Chained exceptions (Python 3): the traceback after it is the one that was raised
CHAIN_LINES = ("During handling of the above exception", "The above exception was the direct cause")


def frame_place(frames, ap_dir):
    """The place of an exception from its traceback frames [(path, line,
    function)]: "modules/x.py:120 onPress" - the last frame in the AP folder
    (relative path), else the last one with the file name only (a library).
    Only the path, the number and the name: no message, no source line
    (watki/logi.md, rule 4). "" - no frames."""
    if not frames:
        return ""
    root = os.path.normpath(ap_dir) + os.sep if ap_dir else None

    def inside(path):
        return not os.path.isabs(path) or (root is not None and os.path.normpath(path).startswith(root))

    own = [f for f in frames if inside(f[0])]
    path, line, function = (own or frames)[-1]
    if not own:
        shown = os.path.basename(path)
    elif os.path.isabs(path):
        shown = os.path.normpath(path)[len(root):]
    else:
        shown = os.path.normpath(path)
    return "{0}:{1} {2}".format(shown.replace(os.sep, "/"), line, function)


def _traceback_step(linia, state, frames, extra):
    """One line under an entry (not an entry itself) -> the next state;
    frames of the entry's own traceback added to `frames` (of chained ones
    the last: emptied when a chained one starts). extra - lines counted per
    state since the entry."""
    if state is None:
        return None
    if linia.startswith(STRAY_HEAD):
        return None  # a thread's own traceback follows - not this entry's
    if linia.startswith(TRACEBACK_HEAD):
        if state in ("head", "chain"):
            del frames[:]
            extra.clear()  # counted per traceback of a chain
            return "frames"
        return None  # another traceback without a chain line - not this entry's
    if linia.startswith(CHAIN_LINES):
        return "chain" if state in ("frames", "ended") else None
    if state == "frames":
        frame = FRAME_RE.match(linia)
        if frame:
            frames.append(frame.groups())
            return "frames"
        if linia[:1].isspace():  # a source line, "[Previous line repeated ...]"
            return "frames"
        return "ended"  # its exception line
    if state == "chain":
        return state if not linia.strip() else None  # only empty lines before its Traceback
    # "head" (the rest of a message), "ended" (more lines of the exception
    # message): at most EXTRA_LINES - beyond that unknown, no place rather
    # than another program's (stderr of AP's children goes to the same log)
    seen = extra.get(state, 0) + 1
    extra[state] = seen
    return state if seen <= EXTRA_LINES else None


def czytaj_log_ap(sciezka, od_dt, ap_dir=None):
    """Zwraca liste (dt, poziom, tresc, miejsce) z poziomow WARNING+ po od_dt.
    miejsce - where an exception was raised, from the traceback under the
    entry (frame_place; ap_dir - the AP folder, by default the log's folder);
    "" without a traceback."""
    ap_dir = ap_dir or os.path.dirname(os.path.abspath(sciezka))
    wynik = []
    # The traceback of the last entry taken: only one that starts right under
    # it (a stray one - e.g. printed by a thread without an entry - is not its
    # own); of chained ones the last. state: None - nothing taken / done,
    # "head" - its Traceback line expected next, "frames" - reading frames,
    # "ended" - after its exception line (a chain may follow), "chain"
    frames, state, extra = [], None, {}
    if not os.path.isfile(sciezka):
        return wynik
    try:
        f = open(sciezka, "rb")
    except (IOError, OSError):
        return wynik
    try:
        for surowa in f:
            try:
                linia = surowa.decode("utf-8", "replace").rstrip("\n")
            except AttributeError:
                linia = surowa.rstrip("\n")
            m = LOG_RE.match(linia)
            if not m:
                state = _traceback_step(linia, state, frames, extra)
                continue
            if frames:
                wynik[-1] = wynik[-1][:3] + (frame_place(frames, ap_dir),)
            frames, state = [], None
            poziom = m.group(2)
            if poziom not in POZIOMY:
                continue
            try:
                dt = datetime.strptime(m.group(1), LOG_TS_FMT)
            except ValueError:
                continue
            if dt < od_dt:
                continue
            wynik.append((dt, poziom, m.group(3), ""))
            state, extra = "head", {}
            frames = []
        if frames:
            wynik[-1] = wynik[-1][:3] + (frame_place(frames, ap_dir),)
    finally:
        f.close()
    return wynik


# `docker logs --timestamps`: the time of the line in UTC before it
DOCKER_TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d+)?Z?\s(.*)$")


def _local_from_utc(text):
    utc = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S")
    return datetime.fromtimestamp(calendar.timegm(utc.timetuple()))


def czytaj_docker(kontener, delta_h, uruchom=None):
    """Zwraca liste (dt albo None, poziom, tresc) z bledami z `docker logs --since`.
    A line of a service in the shared format ("date LEVEL name: ...", ap-gra
    engine/logs.py) keeps its level, WARNING too; other lines - ERROR when they
    look like one. `uruchom` do testow."""
    if uruchom is None:
        uruchom = _docker_logs
    minut = max(1, int(delta_h * 60))
    try:
        tekst = uruchom(kontener, "{0}m".format(minut))
    except Exception:
        return []
    linie = []
    for linia in tekst.splitlines():
        dt = None
        m = DOCKER_TS_RE.match(linia)
        if m:
            try:
                dt = _local_from_utc(m.group(1))
            except (ValueError, OverflowError):
                dt = None
            linia = m.group(2)
        linia = linia.strip()
        m = LOG_RE.match(linia)
        if m:
            if m.group(2) in POZIOMY:
                linie.append((dt, m.group(2), m.group(3)))
        elif DOCKER_BLAD_RE.search(linia):
            linie.append((dt, "ERROR", linia))
    return linie


def _docker_logs(kontener, since):
    p = subprocess.Popen(
        ["docker", "logs", "--timestamps", "--since", since, kontener],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    out, _ = p.communicate()
    if isinstance(out, bytes):
        out = out.decode("utf-8", "replace")
    return out


def czytaj_koszty(sciezka, od_dt):
    """Sumuje usd wg modelu po od_dt. czas w ISO (UTC). Zwraca (dict, suma)."""
    wg_modelu = {}
    suma = 0.0
    if not os.path.isfile(sciezka):
        return wg_modelu, suma
    od_naiwny = od_dt                 # porownujemy na naiwnym lokalnym przyblizeniu
    try:
        f = open(sciezka, "rb")
    except (IOError, OSError):
        return wg_modelu, suma
    try:
        for surowa in f:
            try:
                linia = surowa.decode("utf-8", "replace").strip()
            except AttributeError:
                linia = surowa.strip()
            if not linia:
                continue
            try:
                rek = json.loads(linia)
            except ValueError:
                continue
            czas = rek.get("czas")
            usd = rek.get("usd")
            if czas is None or usd is None:
                continue
            dt = _parsuj_iso(czas)
            if dt is not None and dt < od_naiwny:
                continue
            model = rek.get("model", "?")
            wg_modelu[model] = wg_modelu.get(model, 0.0) + float(usd)
            suma += float(usd)
    finally:
        f.close()
    return wg_modelu, suma


def _parsuj_iso(s):
    """Tolerancyjny parser ISO -> naiwny datetime (odcina strefe)."""
    s = s.strip()
    s = re.sub(r"(\+\d{2}:?\d{2}|Z)$", "", s)   # odetnij strefe
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


# --- skrot + dedup -----------------------------------------------------------

def grupuj(zdarzenia, imiona, prog):
    """zdarzenia: lista (zrodlo, poziom, tresc[, dt[, miejsce]]) -> lista grup posortowana malejaco.
    With the times: "pierwszy" and "ostatni" - the first and the last one;
    miejsce - where an exception was raised (another place - another group)."""
    grupy = {}
    for zdarzenie in zdarzenia:
        zrodlo, poziom, tresc = zdarzenie[:3]
        dt = zdarzenie[3] if len(zdarzenie) > 3 else None
        miejsce = zdarzenie[4] if len(zdarzenie) > 4 else ""
        klucz = (zrodlo, poziom, podpis(tresc, imiona), miejsce)
        g = grupy.get(klucz)
        if g is None:
            g = {"zrodlo": zrodlo, "poziom": poziom, "podpis": klucz[2],
                 "liczba": 0, "przyklad": anonimizuj(REQ_RE.sub("", tresc), imiona),
                 "pierwszy": None, "ostatni": None, "miejsce": miejsce}
            grupy[klucz] = g
        g["liczba"] += 1
        if dt is not None:
            if g["pierwszy"] is None or dt < g["pierwszy"]:
                g["pierwszy"] = dt
            if g["ostatni"] is None or dt > g["ostatni"]:
                g["ostatni"] = dt
    # The threshold counts one message together, from all its places (2 here,
    # 1 there with prog 3 - shown, each place in its own group; owner 2026-12-30)
    razem = {}
    for g in grupy.values():
        k = (g["zrodlo"], g["poziom"], g["podpis"])
        razem[k] = razem.get(k, 0) + g["liczba"]
    lista = list(grupy.values())
    lista.sort(key=lambda g: g["liczba"], reverse=True)
    return [g for g in lista if razem[(g["zrodlo"], g["poziom"], g["podpis"])] >= prog]


def oznacz_powtorki(grupy, stan, dzis):
    """Dopisuje 'dni' (ile dni z rzedu widziany podpis) na podstawie stanu."""
    historia = stan.get("podpisy", {})
    nowa = {}
    for g in grupy:
        klucz = g["zrodlo"] + "|" + g["poziom"] + "|" + g["podpis"]
        wpis = historia.get(klucz, {"dni": 0, "ostatni_dzien": None})
        if wpis.get("ostatni_dzien") != dzis:
            wpis = {"dni": wpis.get("dni", 0) + 1, "ostatni_dzien": dzis}
        g["dni"] = wpis["dni"]
        nowa[klucz] = wpis
    stan["podpisy"] = nowa
    return grupy


# --- daily counter of the AI (ablelab-plany #49, #75) -----------------------
#
# One JSON line per Polish day with AI answers in STAN_DIR/liczniki.jsonl, in
# the format of the work loop's counters (ablelab-plany petla/liczniki.jsonl)
# and of ap-gra tools/liczniki.py:
#
#   {"agent": "user.log_analyst", "time": "2026-12-12T07:40:12Z", "model": "claude-haiku-5-5",
#    "tokens": {"input": ..., "output": ..., "cache_read": ..., "cache_write": ...},
#    "usd": 0.0012, "runs": 1, "done": "1 odpowiedzi AI", "session": null, "day": "2026-12-12"}
#
# Numbers only (tokens from the API's "usage"), nothing of the logs. The day
# being counted waits in STAN_DIR/liczniki_dzien.json; finished days go to
# the file at the next run, each once. send_counters.py sends them (#87).

COUNTER_AGENT = "user.log_analyst"
COUNTERS_FILE = "liczniki.jsonl"
COUNTER_DAYS_FILE = "liczniki_dzien.json"
# API "usage" fields -> the counter's tokens
USAGE_TOKENS = (
    ("input_tokens", "input"),
    ("output_tokens", "output"),
    ("cache_read_input_tokens", "cache_read"),
    ("cache_creation_input_tokens", "cache_write"),
)
# USD per million tokens: input, output, cache read, cache write - as in ap-gra
# kompan/koszty.py (platform.claude.com/docs/en/about-claude/pricing, 2026-11-08).
# Another model: "usd" is null rather than a guess.
PRICES = {
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
    "claude-sonnet-5-5": {"input": 2.0, "output": 10.0, "cache_read": 0.10, "cache_write": 2.50},
    "claude-opus-5-5": {"input": 4.0, "output": 20.0, "cache_read": 0.20, "cache_write": 5.0},
}


def _read_counter_days(stan_dir):
    path = os.path.join(stan_dir, COUNTER_DAYS_FILE)
    if os.path.isfile(path):
        try:
            f = open(path)
            try:
                days = json.load(f)
            finally:
                f.close()
            if isinstance(days, dict):
                return days
        except (IOError, OSError, ValueError):
            pass
    return {}


def _write_counter_days(stan_dir, days):
    if not os.path.isdir(stan_dir):
        os.makedirs(stan_dir)
    path = os.path.join(stan_dir, COUNTER_DAYS_FILE)
    tmp = path + ".tmp"
    f = open(tmp, "w")
    try:
        json.dump(days, f, indent=2, sort_keys=True)
    finally:
        f.close()
    os.rename(tmp, path)


def answer_usd(model, tokens):
    """USD of one answer, or None for a model without a known price."""
    prices = PRICES.get(model)
    if prices is None:
        return None
    return sum(prices[k] * tokens[k] for k in prices) / 1000000.0


def _new_day():
    return {"models": {}, "tokens": dict((key, 0) for _, key in USAGE_TOKENS),
            "usd": 0.0, "runs": 0, "time": None}


def _valid_day(totals):
    """A day's sums as count_answer writes them; anything else is damaged."""
    if not isinstance(totals, dict) or not isinstance(totals.get("models"), dict) \
            or not isinstance(totals.get("tokens"), dict):
        return False
    numbers = [totals.get("runs")] + [totals["tokens"].get(key) for _, key in USAGE_TOKENS] \
        + list(totals["models"].values())
    if any(isinstance(n, bool) or not isinstance(n, int) for n in numbers):
        return False
    usd = totals.get("usd")
    return (usd is None or (isinstance(usd, (int, float)) and not isinstance(usd, bool))) \
        and (totals.get("time") is None or isinstance(totals.get("time"), STR_TYPES))


def count_answer(stan_dir, model, usage, now=None, utc_now=None):
    """Adds one AI answer (the API's "usage") to the sums of its day."""
    now = now or datetime.now()
    utc_now = utc_now or datetime.utcnow()
    tokens = {}
    for field, key in USAGE_TOKENS:
        tokens[key] = int((usage or {}).get(field) or 0)
    days = _read_counter_days(stan_dir)
    key_day = now.strftime("%Y-%m-%d")
    if not _valid_day(days.get(key_day)):  # a damaged day starts again from zero
        days[key_day] = _new_day()
    day = days[key_day]
    day["models"][model] = day["models"].get(model, 0) + 1
    for key in tokens:
        day["tokens"][key] += tokens[key]
    usd = answer_usd(model, tokens)
    day["usd"] = None if usd is None or day["usd"] is None else day["usd"] + usd
    day["runs"] += 1
    day["time"] = utc_now.strftime("%Y-%m-%dT%H:%M:%SZ")
    _write_counter_days(stan_dir, days)


def counter_line(day, totals):
    models = sorted(totals["models"].items(), key=lambda m: (-m[1], m[0]))
    usd = totals["usd"]
    return {"agent": COUNTER_AGENT, "time": totals["time"],
            "model": ", ".join(model for model, _ in models),
            "tokens": totals["tokens"], "usd": None if usd is None else round(usd, 6),
            "runs": totals["runs"], "done": "{0} odpowiedzi AI".format(totals["runs"]),
            "session": None, "day": day}


def flush_counters(stan_dir, today):
    """Appends the finished days (before `today`) to liczniki.jsonl; returns the new lines."""
    days = _read_counter_days(stan_dir)
    finished = sorted(d for d in days if d < today)
    if not finished:
        return []
    # A damaged day is dropped: it must not stop the later days
    lines = [counter_line(d, days[d]) for d in finished if _valid_day(days[d])]
    f = open(os.path.join(stan_dir, COUNTERS_FILE), "a")
    try:
        for entry in lines:
            f.write(json.dumps(entry, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())
    finally:
        f.close()
    for d in finished:
        del days[d]
    _write_counter_days(stan_dir, days)
    return lines


# --- wniosek -----------------------------------------------------------------

def group_times(g):
    """ " [10:20]" or " [10:20-11:05]" (with the day when they differ): the
    first and the last time of a group; "" without times."""
    first, last = g.get("pierwszy"), g.get("ostatni")
    if first is None:
        return ""
    if first.date() != last.date():
        return " [{0} - {1}]".format(first.strftime("%m-%d %H:%M"), last.strftime("%m-%d %H:%M"))
    if first.strftime("%H:%M") == last.strftime("%H:%M"):
        return " [{0}]".format(first.strftime("%H:%M"))
    return " [{0}-{1}]".format(first.strftime("%H:%M"), last.strftime("%H:%M"))


def zbuduj_skrot(grupy, koszty_modelu, koszty_suma, delta_h):
    linie = []
    linie.append("Okno: ostatnie {0:.1f} h.".format(delta_h))
    if grupy:
        linie.append("")
        linie.append("Grupy bledow/ostrzezen (malejaco):")
        for g in grupy:
            powt = ""
            if g.get("dni", 0) > 1:
                powt = " [powtarza sie {0}. dzien]".format(g["dni"])
            miejsce = " (w {0})".format(g["miejsce"]) if g.get("miejsce") else ""
            linie.append("- {0} x{1} ({2}){3}{4}: {5}{6}".format(
                g["poziom"], g["liczba"], g["zrodlo"], powt, group_times(g), g["przyklad"][:300], miejsce))
    else:
        linie.append("Brak bledow i ostrzezen w oknie.")
    if koszty_suma > 0:
        linie.append("")
        czesci = ", ".join(
            "{0}={1:.3f}".format(m, v) for m, v in sorted(koszty_modelu.items()))
        linie.append("Koszt AI w oknie: {0:.3f} USD ({1}).".format(koszty_suma, czesci))
    return "\n".join(linie)


def wniosek_heurystyczny(grupy):
    """Bez AI: krotkie propozycje na podstawie grup."""
    prop = []
    # Top 3 messages, not places: one message from many places is one line
    razem, kolejnosc = {}, []
    for g in grupy:
        k = (g["zrodlo"], g["poziom"], g["podpis"])
        if k not in razem:
            razem[k] = {"liczba": 0, "miejsca": []}
            kolejnosc.append(k)
        razem[k]["liczba"] += g["liczba"]
        if g.get("miejsce"):
            razem[k]["miejsca"].append("{0} x{1}".format(g["miejsce"], g["liczba"]))
    kolejnosc.sort(key=lambda k: razem[k]["liczba"], reverse=True)
    for zrodlo, poziom, podpis_ in kolejnosc[:3]:
        r = razem[(zrodlo, poziom, podpis_)]
        miejsca = "; w " + ", ".join(r["miejsca"]) if r["miejsca"] else ""
        prop.append("- Zbadac: {0} ({1} x{2}{4}) - {3}".format(
            podpis_[:120], zrodlo, r["liczba"], poziom, miejsca))
    if not prop:
        return "Brak sygnalow wymagajacych uwagi."
    return "\n".join(prop)


def wniosek_ai(skrot, cfg):
    """Opcjonalnie: AI doprecyzowuje. Zwraca tekst albo None (gdy brak klucza/blad)."""
    plik = cfg.get("KLUCZ_API_FILE")
    if not plik or not os.path.isfile(plik):
        return None
    try:
        f = open(plik)
        try:
            klucz = f.read().strip()
        finally:
            f.close()
    except (IOError, OSError):
        return None
    if not klucz:
        return None
    system = (
        "Jestes analitykiem technicznym. Dostajesz zanonimizowany skrot logow "
        "z komputera osoby korzystajacej z aplikacji wspomagajacej komunikacje. "
        "Wskaz maksymalnie 3 najwazniejsze rzeczy do sprawdzenia lub poprawienia, "
        "po polsku, zwiezle, kazda jako jedno zdanie zaczynajace sie od '- '. "
        "Nie wymyslaj danych, opieraj sie tylko na skrocie. "
        "Drozszy model (claude-opus) w Kompanie to swiadoma decyzja wlasciciela "
        "(jakosc rozmowy): nie proponuj tanszego modelu. Koszty komentuj tylko, "
        "gdy sa wyraznie wyzsze niz zwykle (zwykle ok. 1-2 USD na dobe)."
    )
    body = json.dumps({
        "model": cfg.get("MODEL", "claude-haiku-5-5"),
        "max_tokens": 700,
        "system": system,
        "messages": [{"role": "user", "content": skrot}],
    }).encode("utf-8")
    req = Request(
        "https://api.anthropic.com/v1/messages",
        data=body,
        headers={
            "x-api-key": klucz,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
            "user-agent": "ablelab-analityk",
        },
    )
    try:
        odp = urlopen(req, timeout=30)
        tresc = odp.read()
        if isinstance(tresc, bytes):
            tresc = tresc.decode("utf-8", "replace")
        dane = json.loads(tresc)
        try:                           # the counter never stops the analyst
            count_answer(cfg["STAN_DIR"], cfg.get("MODEL", "claude-haiku-5-5"), dane.get("usage"))
        except (IOError, OSError, ValueError, TypeError, AttributeError):
            pass
        czesci = dane.get("content", [])
        teksty = [c.get("text", "") for c in czesci if c.get("type") == "text"]
        wynik = "\n".join(t for t in teksty if t).strip()
        return wynik or None
    except (URLError, ValueError, KeyError):
        return None


# The issue is posted from the owner's account, so it starts with who wrote it
# (legend: ablelab-plany petla/JAK.md "Kto napisal komentarz").
AUTHOR_LABEL = "**[Analityk lokalny]**"


def zbuduj_zgloszenie(skrot, propozycje, zrodlo_ai, dzis):
    tytul = "Z komputera uzytkownika: log z {0}".format(dzis)
    naglowek_prop = "Propozycje (AI)" if zrodlo_ai else "Propozycje (heurystyka)"
    body = (
        AUTHOR_LABEL + " Automatyczny wniosek z logow komputera uzytkownika. Dane osobowe wymazane.\n\n"
        "## Skrot\n\n```\n{0}\n```\n\n"
        "## {1}\n\n{2}\n\n"
        "<!-- petla: {{\"rodzaj\": \"radek-log\"}} -->"
    ).format(skrot, naglowek_prop, propozycje)
    return {"title": tytul, "body": body, "labels": ["z:radek"]}


# --- wysylka + kolejka -------------------------------------------------------

def kolejka_dir(cfg):
    return os.path.join(cfg["STAN_DIR"], "kolejka")


def do_kolejki(cfg, payload):
    d = kolejka_dir(cfg)
    try:
        if not os.path.isdir(d):
            os.makedirs(d)
    except OSError:
        pass
    nazwa = "zgl-{0}.json".format(datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    sciezka = os.path.join(d, nazwa)
    f = open(sciezka, "w")
    try:
        json.dump(payload, f, ensure_ascii=False)
    finally:
        f.close()
    return sciezka


def wyslij_rest(cfg, payload, token):
    body = json.dumps(payload).encode("utf-8")
    req = Request(
        "https://api.github.com/repos/{0}/issues".format(cfg["ISSUE_REPO"]),
        data=body,
        headers={
            "Authorization": "token {0}".format(token),
            "Accept": "application/vnd.github+json",
            "User-Agent": "ablelab-analityk",
        },
    )
    odp = urlopen(req, timeout=20)
    odp.read()


def wczytaj_token(cfg):
    plik = cfg.get("TOKEN_FILE")
    if not plik or not os.path.isfile(plik):
        return None
    try:
        f = open(plik)
        try:
            return f.read().strip() or None
        finally:
            f.close()
    except (IOError, OSError):
        return None


def oproznij_kolejke(cfg, token, log):
    d = kolejka_dir(cfg)
    if not os.path.isdir(d):
        return
    import glob
    for sciezka in sorted(glob.glob(os.path.join(d, "zgl-*.json"))):
        try:
            f = open(sciezka)
            try:
                payload = json.load(f)
            finally:
                f.close()
        except (IOError, OSError, ValueError):
            continue
        try:
            wyslij_rest(cfg, payload, token)
            os.remove(sciezka)
            log("Z kolejki wyslano: " + os.path.basename(sciezka))
        except (URLError, OSError):
            log("Kolejka: nadal brak polaczenia, zostawiam.")
            return


# --- przebieg ----------------------------------------------------------------

def main(argv):
    dry = "--dry-run" in argv
    bez_ai = "--no-ai" in argv
    cfg = wczytaj_konfiguracje()

    def log(msg):
        print(msg)

    # wylacznik: uzytkownik/wlasciciel moze wylaczyc temat jednym plikiem
    wyl = cfg.get("WYLACZ_FILE")
    if wyl and os.path.isfile(wyl):
        log("Analityk wylaczony (plik {0}) - koncze.".format(wyl))
        return 0

    now = teraz()
    dzis = now.strftime("%Y-%m-%d")
    stan = wczytaj_stan(cfg["STAN_DIR"])
    if not dry:
        try:                           # the counter never stops the analyst
            flush_counters(cfg["STAN_DIR"], dzis)
        except (IOError, OSError, ValueError, KeyError, TypeError):
            log("Licznik AI: nie udalo sie zapisac zakonczonych dni.")
    od_dt, delta_h = okno_od(stan, cfg, now)

    imiona = zbuduj_slownik_imion(cfg["DANE_DIR"])

    zdarzenia = []
    # AP logi
    for nazwa in cfg["AP_LOGS"].split(","):
        nazwa = nazwa.strip()
        if not nazwa:
            continue
        sciezka = os.path.join(cfg["AP_DIR"], nazwa)
        for dt, poziom, tresc, miejsce in czytaj_log_ap(sciezka, od_dt, cfg["AP_DIR"]):
            zdarzenia.append((nazwa, poziom, tresc, dt, miejsce))
    # kontenery
    for kont in cfg["KONTENERY"].split(","):
        kont = kont.strip()
        if not kont:
            continue
        for dt, poziom, tresc in czytaj_docker(kont, delta_h):
            zdarzenia.append((kont, poziom, tresc, dt))
    # koszty
    koszty_modelu, koszty_suma = czytaj_koszty(
        os.path.join(cfg["DANE_DIR"], "koszty.jsonl"), od_dt)

    prog = int(float(cfg["PROG_BLEDU"]))
    grupy = grupuj(zdarzenia, imiona, prog)
    grupy = oznacz_powtorki(grupy, stan, dzis)

    skrot = zbuduj_skrot(grupy, koszty_modelu, koszty_suma, delta_h)

    # A clean window is not news: every issue becomes a proposal in the work loop,
    # so with no errors there is no AI call and no issue (queued ones still go out).
    if not grupy:
        log("Brak bledow w oknie ({0:.1f} h) - bez zgloszenia.".format(delta_h))
        if dry:
            return 0
        token = wczytaj_token(cfg)
        if token:
            oproznij_kolejke(cfg, token, log)
        stan["ostatni_czas"] = now.strftime(LOG_TS_FMT)
        zapisz_stan(cfg["STAN_DIR"], stan)
        return 0

    propozycje = None
    zrodlo_ai = False
    if not bez_ai:
        propozycje = wniosek_ai(skrot, cfg)
        zrodlo_ai = propozycje is not None
    if propozycje is None:
        propozycje = wniosek_heurystyczny(grupy)

    payload = zbuduj_zgloszenie(skrot, propozycje, zrodlo_ai, dzis)

    if dry:
        log("=== DRY-RUN: zdarzen={0}, grup={1} ===".format(len(zdarzenia), len(grupy)))
        log("TYTUL: " + payload["title"])
        log("LABELS: " + ", ".join(payload["labels"]))
        log("--- BODY ---")
        log(payload["body"])
        log("=== DRY-RUN: nic nie wyslano, stan niezmieniony ===")
        return 0

    token = wczytaj_token(cfg)
    if token:
        oproznij_kolejke(cfg, token, log)
    wyslane = False
    if token:
        try:
            wyslij_rest(cfg, payload, token)
            wyslane = True
            log("Zgloszenie wyslane.")
        except (URLError, OSError):
            log("Brak polaczenia/blad wysylki - do kolejki.")
    if not wyslane:
        sc = do_kolejki(cfg, payload)
        log("Zapisano w kolejce: " + sc)

    # zapis stanu dopiero po udanym przebiegu
    stan["ostatni_czas"] = now.strftime(LOG_TS_FMT)
    zapisz_stan(cfg["STAN_DIR"], stan)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
