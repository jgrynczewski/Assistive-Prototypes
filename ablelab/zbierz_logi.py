#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One timeline of the computer with AP (ablelab-plany watki/logi.md). Read only.

    python3 ablelab/zbierz_logi.py --od "2026-12-17 10:00" --do "10:30"
    python3 ablelab/zbierz_logi.py --od "10:00" --req a1b2c3d4

Puts together, by time: the logs of AP (ap.log, gra.log, wicero.log,
iot.log, also the rotated ones), of the computer (~/.ablelab:
aktualizacja.log, start.log), `docker logs` of every container (Kompan,
kreator, the IoT hub, the Unipress game server...) and the important
entries of `journalctl` (start, shutdown, sleep, network, out of memory,
disk, errors). Docker gives its times in UTC: they are shown in local time,
like the rest. A traceback stays under its line.

--req ID shows only the lines of one request (req=ID), on both sides: AP
and the service.

Runs with python3; the syntax is python2 compatible (the update checks
changed files with python2 py_compile). Standard library only.
"""

from __future__ import print_function

import argparse
import calendar
import itertools
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta

HOME = os.path.expanduser("~")
AP_DIR = os.environ.get("ABLELAB_AP_DIR", os.path.join(HOME, "Assistive-Prototypes"))
STATE_DIR = os.environ.get("ABLELAB_STATE_DIR", os.path.join(HOME, ".ablelab"))
AP_LOGS = ("ap.log", "gra.log", "wicero.log", "iot.log")
STATE_LOGS = ("aktualizacja.log", "start.log")
ROTATED = 5  # file.log.1 ... file.log.5
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

# A line of a log file: the local time first ("2026-12-17 10:20:41 ERROR ...",
# with ",123" milliseconds too)
LINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})(?:[.,]\d+)?\s?(.*)$")
# A line of `docker logs --timestamps`: the time in UTC, then the line
DOCKER_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d+)?Z?\s(.*)$")
# What of the system journal matters (besides errors, PRIORITY <= 3)
JOURNAL_RE = re.compile(
    r"Startup finished|Shutting down|Reached target .*(Shutdown|Sleep|Suspend|Hibernat|Power-Off|Reboot)"
    r"|Linux version|Journal started|suspend|resum|sleep state|Lid (opened|closed)|Power key"
    r"|NetworkManager state is now|connectivity|link (is )?(up|down)|carrier"
    r"|Out of memory|oom|Killed process|No space left|I/O error|EXT4-fs|Read-only file system",
    re.IGNORECASE)


class Entry(object):
    """One line with its time and the lines under it (a traceback)."""

    def __init__(self, time, source, text, order):
        self.time, self.source, self.text, self.order = time, source, text, order
        self.more = []

    def lines(self):
        return [self.text] + self.more


# --- the time window -------------------------------------------------------

def parse_time(text, day=None):
    """'2026-12-17 10:00[:00]' or '10:00[:00]' (the day of `day`, else today)."""
    text = text.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            clock = datetime.strptime(text, fmt)
        except ValueError:
            continue
        base = day or datetime.now()
        return base.replace(hour=clock.hour, minute=clock.minute, second=clock.second, microsecond=0)
    raise ValueError("nieznany czas: %s (np. \"2026-12-17 10:00\" albo \"10:30\")" % text)


def window(since_text, until_text, now=None):
    """(since, until) from --od and --do: --do with the time only is on the day
    of --od (the next day, when it would be before it). Default: the last hour."""
    now = now or datetime.now()
    since = parse_time(since_text, now) if since_text else now - timedelta(hours=1)
    if not until_text:
        return since, now
    until = parse_time(until_text, since)
    if until < since and ":" in until_text and "-" not in until_text:
        until += timedelta(days=1)
    return since, until


def local_from_utc(text):
    """'2026-12-17T09:20:41' (UTC) -> the local time, naive."""
    utc = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S")
    return datetime.fromtimestamp(calendar.timegm(utc.timetuple()))


def to_text(raw):
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace")
    return raw


# --- the sources -----------------------------------------------------------

def read_file(path, source, since, until, counter):
    """Entries of one log file in the window; a line without a time belongs
    to the line before it (a traceback)."""
    entries = []
    current = None
    try:
        f = open(path, "rb")
    except (IOError, OSError):
        return entries
    try:
        for raw in f:
            line = to_text(raw).rstrip("\r\n")
            m = LINE_RE.match(line)
            stamp = None
            if m:
                try:
                    stamp = datetime.strptime(m.group(1).replace("T", " "), TIME_FORMAT)
                except ValueError:
                    stamp = None
            if stamp is None:
                if current is not None and line.strip():
                    current.more.append(line)
                continue
            if since <= stamp <= until:
                current = Entry(stamp, source, m.group(2), next(counter))
                entries.append(current)
            else:
                current = None
    finally:
        f.close()
    return entries


def log_files(ap_dir=AP_DIR, state_dir=STATE_DIR):
    """(path, source) of every log file there is, the rotated ones too."""
    found = []
    for folder, names in ((ap_dir, AP_LOGS), (state_dir, STATE_LOGS)):
        for name in names:
            for suffix in [""] + [".%d" % i for i in range(1, ROTATED + 1)]:
                path = os.path.join(folder, name + suffix)
                if os.path.isfile(path):
                    found.append((path, name))
    return found


def run(command):
    """The output of a command, or None (no such program, no access)."""
    try:
        p = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out, _ = p.communicate()
    except OSError:
        return None
    if p.returncode != 0:
        return None
    return to_text(out)


def epoch(local):
    """A local time as seconds since 1970 (docker logs --since/--until)."""
    return str(int(time.mktime(local.timetuple())))


def is_more(line, in_traceback):
    """A docker line that belongs to the line before (a traceback)."""
    return line[:1] in (" ", "\t") or line.startswith("Traceback") or \
        (in_traceback and bool(line.strip()))


def read_docker(name, since, until, counter, runner=run):
    """`docker logs --timestamps` of one container in the window."""
    out = runner(["docker", "logs", "--timestamps", "--since", epoch(since),
                  "--until", epoch(until), name])
    entries = []
    if not out:
        return entries
    current, in_traceback = None, False
    for line in out.splitlines():
        m = DOCKER_RE.match(line)
        if not m:
            continue
        text = m.group(2)
        if current is not None and is_more(text, in_traceback):
            current.more.append(text)
            if text.startswith("Traceback"):
                in_traceback = True
            elif text[:1] not in (" ", "\t"):
                in_traceback = False  # the exception line closes the traceback
            continue
        in_traceback = False
        stamp = local_from_utc(m.group(1))
        if since <= stamp <= until:
            current = Entry(stamp, "docker:" + name, text, next(counter))
            entries.append(current)
        else:
            current = None
    return entries


def containers(runner=run):
    out = runner(["docker", "ps", "-a", "--format", "{{.Names}}"])
    return [name.strip() for name in (out or "").splitlines() if name.strip()]


def read_journal(since, until, counter, runner=run):
    """The important entries of the system journal in the window."""
    out = runner(["journalctl", "--no-pager", "-o", "json",
                  "--since", since.strftime(TIME_FORMAT), "--until", until.strftime(TIME_FORMAT)])
    entries = []
    for line in (out or "").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        message = record.get("MESSAGE")
        if isinstance(message, list):  # not UTF-8: bytes
            message = bytearray(message).decode("utf-8", "replace")
        if not message:
            continue
        try:
            priority = int(record.get("PRIORITY", 6))
            stamp = int(record["__REALTIME_TIMESTAMP"]) / 1000000.0
        except (KeyError, ValueError, TypeError):
            continue
        if priority > 3 and not JOURNAL_RE.search(message):
            continue
        who = record.get("SYSLOG_IDENTIFIER") or record.get("_COMM") or "?"
        text = "%s %s: %s" % ("ERROR" if priority <= 3 else "INFO", who, message)
        entries.append(Entry(datetime.fromtimestamp(stamp), "journal", text, next(counter)))
    return entries


# --- together --------------------------------------------------------------

def collect(since, until, runner=run, ap_dir=AP_DIR, state_dir=STATE_DIR, docker=True, journal=True):
    counter = itertools.count()
    entries = []
    for path, source in log_files(ap_dir, state_dir):
        entries.extend(read_file(path, source, since, until, counter))
    if docker:
        for name in containers(runner):
            entries.extend(read_docker(name, since, until, counter, runner))
    if journal:
        entries.extend(read_journal(since, until, counter, runner))
    entries.sort(key=lambda e: (e.time, e.order))
    return entries


def only_request(entries, request):
    mark = re.compile(r"\breq=" + re.escape(request) + r"\b")
    return [e for e in entries if any(mark.search(line) for line in e.lines())]


def show(entries, out=None):
    out = out or sys.stdout
    width = max([len(e.source) for e in entries] + [8])
    for e in entries:
        out.write("%s %s %s\n" % (e.time.strftime(TIME_FORMAT), e.source.ljust(width), e.text))
        for line in e.more:
            out.write("%s %s\n" % (" " * (19 + 1 + width), line))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Jedna os czasu logow komputera z AP (tylko odczyt).")
    parser.add_argument("--od", help='poczatek, np. "2026-12-17 10:00" albo "10:00" (domyslnie godzina temu)')
    parser.add_argument("--do", help='koniec, np. "10:30" (domyslnie teraz)')
    parser.add_argument("--req", help="tylko jedno zapytanie (req=...) po obu stronach")
    parser.add_argument("--bez-dockera", action="store_true", help="bez docker logs")
    parser.add_argument("--bez-journala", action="store_true", help="bez journalctl")
    args = parser.parse_args(argv)
    try:
        since, until = window(args.od, args.do)
    except ValueError as error:
        parser.error(str(error))
    if since > datetime.now():
        sys.stderr.write("Uwaga: poczatek okna jest w przyszlosci (podaj dzien, np. \"2026-12-17 10:00\").\n")
    entries = collect(since, until, docker=not args.bez_dockera, journal=not args.bez_journala)
    if args.req:
        entries = only_request(entries, args.req)
    sys.stderr.write("Od %s do %s: %d wpisow.\n" % (since.strftime(TIME_FORMAT), until.strftime(TIME_FORMAT),
                                                    len(entries)))
    show(entries)
    return 0


if __name__ == "__main__":
    sys.exit(main())
