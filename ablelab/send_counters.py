#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Sends the daily sums of the AI agents of this computer to the server
# (ablelab-plany #87; the server: wicero functions/liczniki_api.py).
#
# Reads the finished days from the liczniki.jsonl files of the agents
# (Kompan and the creator write them in ap-gra, the log analyst in ~/.ablelab)
# and sends the days not sent yet to POST <URL>/v1/counters with the header
# X-Klucz. Only numbers go out: each line is rebuilt from the known fields.
#
# The address and the key come from a local file outside the repo
# (/etc/ablelab/counters.conf, see counters.conf.example); without it nothing
# is sent. The last day sent per agent waits in ~/.ablelab/counters_sent.json,
# days missed offline go at the next run (the server replaces a day sent
# twice, never adds to it). No network or a server error: a line in the log,
# exit 0, the next run tries again.
#
# Python 2.7 and 3, standard library only, like analityk.py.

from __future__ import print_function

import json
import os
import re
import sys

try:                                   # python3
    from urllib.request import Request, urlopen
    from urllib.error import HTTPError, URLError
except ImportError:                    # python2
    from urllib2 import Request, urlopen, HTTPError, URLError

try:                                   # in py2 json gives unicode, in py3 str
    STR_TYPES = (str, unicode)
except NameError:
    STR_TYPES = (str,)

HOME = os.path.expanduser("~")
CONF_FILE = "/etc/ablelab/counters.conf"
STATE_FILE = "counters_sent.json"
DEFAULTS = {
    "URL": "",
    "KEY": "",
    "STATE_DIR": os.path.join(HOME, ".ablelab"),
    "KOMPAN_FILE": os.path.join(HOME, "ap-gra", "dane-kompan", "liczniki.jsonl"),
    "CREATOR_FILE": os.path.join(HOME, "ap-gra", "dane", "liczniki.jsonl"),
    "ANALYST_FILE": os.path.join(HOME, ".ablelab", "liczniki.jsonl"),
}
# agent -> the config key of its file
AGENTS = (
    ("user.kompan", "KOMPAN_FILE"),          # the conversation
    ("user.kompan.listy", "KOMPAN_FILE"),    # Kompan's skills, apart (ablelab-plany #169)
    ("user.kompan.wiersze", "KOMPAN_FILE"),
    ("user.kompan.gry", "KOMPAN_FILE"),      # the conversation about a game idea (#170)
    ("user.creator", "CREATOR_FILE"),
    ("user.log_analyst", "ANALYST_FILE"),
)
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FIELDS = ("agent", "day", "model", "tokens", "usd", "runs", "done", "time", "quality")
BATCH = 100        # the server takes at most 400 lines at once
TIMEOUT = 20
# The server does not know the agent yet (its update is not deployed): the
# days wait for the next run instead of being skipped for good
UNKNOWN_AGENT = "unknown agent"


def read_config():
    cfg = dict(DEFAULTS)
    path = os.environ.get("ABLELAB_COUNTERS_CONF", CONF_FILE)
    if not os.path.isfile(path):
        return None
    try:
        f = open(path)
        try:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                cfg[key.strip()] = os.path.expanduser(value.strip())
        finally:
            f.close()
    except (IOError, OSError):
        return None
    if not cfg["URL"] or not cfg["KEY"]:
        return None
    return cfg


def read_json(path, default):
    try:
        f = open(path)
        try:
            data = json.load(f)
        finally:
            f.close()
    except (IOError, OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def write_state(state_dir, state):
    if not os.path.isdir(state_dir):
        os.makedirs(state_dir)
    path = os.path.join(state_dir, STATE_FILE)
    tmp = path + ".tmp"
    f = open(tmp, "w")
    try:
        json.dump(state, f, indent=2, sort_keys=True)
    finally:
        f.close()
    os.rename(tmp, path)


def day_lines(path, agent, after):
    """{day: line} of `agent` after the day `after`, from a liczniki.jsonl file.

    Only the known fields; a broken line is skipped, a day written twice
    keeps the later line (the server would keep it too)."""
    days = {}
    try:
        f = open(path)
    except (IOError, OSError):
        return days
    try:
        for raw in f:
            try:
                line = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(line, dict) or line.get("agent") != agent:
                continue
            day = line.get("day")
            if not isinstance(day, STR_TYPES) or not DAY.match(day) or (after and day <= after):
                continue
            days[day] = dict((k, line[k]) for k in FIELDS if k in line)
    finally:
        f.close()
    return days


def post(cfg, lines):
    """POST the lines; returns the HTTP status (0 = no connection, UNKNOWN_AGENT)."""
    body = json.dumps({"lines": lines}).encode("utf-8")
    req = Request(cfg["URL"].rstrip("/") + "/v1/counters", data=body, headers={
        "X-Klucz": cfg["KEY"],
        "Content-Type": "application/json",
        "User-Agent": "ablelab-counters",
    })
    try:
        answer = urlopen(req, timeout=TIMEOUT)
        answer.read()
        return 200
    except HTTPError as error:
        if error.code == 400:
            try:
                text = error.read().decode("utf-8", "replace")
            except (IOError, OSError, ValueError):
                text = ""
            if ".agent: one of" in text:
                return UNKNOWN_AGENT
        return error.code
    except (URLError, IOError, OSError, ValueError):
        return 0


def send_agent(cfg, lines, log):
    """Sends the lines of one agent, oldest first.

    Returns (the last day the server has, True / False when a send failed
    and the rest waits for the next run / UNKNOWN_AGENT when the server does
    not know this agent yet - only its days wait). A batch the server rejects as wrong (400)
    goes again line by line, so one bad day skips only itself."""
    last = None
    for start in range(0, len(lines), BATCH):
        batch = lines[start:start + BATCH]
        status = post(cfg, batch)
        if status == UNKNOWN_AGENT:
            return last, UNKNOWN_AGENT
        if status == 400:
            for line in batch:
                status = post(cfg, [line])
                if status == UNKNOWN_AGENT:
                    return last, UNKNOWN_AGENT
                if status == 400:
                    log("Rejected by the server, skipped: {0} {1}".format(line["agent"], line["day"]))
                elif status != 200:
                    return last, False
                last = line["day"]
            continue
        if status != 200:
            return last, False
        last = batch[-1]["day"]
    return last, True


def main(argv):
    def log(message):
        print(message)

    cfg = read_config()
    if cfg is None:
        log("No {0} with URL and KEY - nothing is sent.".format(CONF_FILE))
        return 0
    state_path = os.path.join(cfg["STATE_DIR"], STATE_FILE)
    state = read_json(state_path, {})
    for agent, file_key in AGENTS:
        sent = state.get(agent)
        days = day_lines(cfg[file_key], agent, sent if isinstance(sent, STR_TYPES) else None)
        if not days:
            continue
        lines = [days[day] for day in sorted(days)]
        if "--dry-run" in argv:
            log("{0}: would send {1} day(s), {2} - {3}".format(
                agent, len(lines), lines[0]["day"], lines[-1]["day"]))
            continue
        last, ok = send_agent(cfg, lines, log)
        if last:
            state[agent] = last
            try:
                write_state(cfg["STATE_DIR"], state)
            except (IOError, OSError):
                log("Could not save {0}.".format(state_path))
        if ok == UNKNOWN_AGENT:
            log("{0}: the server does not know it yet - its days wait.".format(agent))
        elif ok:
            log("{0}: sent {1} day(s), up to {2}.".format(agent, len(lines), last))
        else:
            log("{0}: no connection or a server error, the rest goes next time.".format(agent))
            break  # the server or the network is down: no point in trying the others
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
