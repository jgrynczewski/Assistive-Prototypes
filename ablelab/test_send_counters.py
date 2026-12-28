# -*- coding: utf-8 -*-
# Tests of send_counters.py (ablelab-plany #87). Offline: the server is a fake.
# Run: python3 ablelab/test_send_counters.py  (works under python2.7 too).

from __future__ import print_function

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import send_counters as S


def line(agent, day, **extra):
    entry = {"agent": agent, "day": day, "time": day + "T20:00:00Z", "model": "m",
             "tokens": {"input": 1, "output": 2, "cache_read": 0, "cache_write": 0},
             "usd": 0.5, "runs": 3, "done": "3 odpowiedzi AI", "session": None}
    entry.update(extra)
    return entry


class Server(object):
    """A fake POST: records the lines, answers with the next status."""

    def __init__(self, statuses=None, bad_days=()):
        self.posts = []
        self.statuses = list(statuses or [])
        self.bad_days = bad_days

    def __call__(self, cfg, lines):
        self.posts.append(lines)
        if self.statuses:
            return self.statuses.pop(0)
        if any(l["day"] in self.bad_days for l in lines):
            return 400
        return 200


class TestSend(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.conf = os.path.join(self.d, "counters.conf")
        self.files = {}
        lines = ["STATE_DIR=" + self.d, "URL=https://example.invalid/liczniki",
                 "KEY=k"]
        for agent, key in S.AGENTS:
            path = os.path.join(self.d, key.lower() + ".jsonl")
            self.files[agent] = path
            lines.append("{0}={1}".format(key, path))
        self.write(self.conf, "\n".join(lines) + "\n")
        os.environ["ABLELAB_COUNTERS_CONF"] = self.conf
        self.original = S.post

    def tearDown(self):
        S.post = self.original
        os.environ.pop("ABLELAB_COUNTERS_CONF", None)
        shutil.rmtree(self.d, ignore_errors=True)

    def write(self, path, text):
        f = open(path, "w")
        try:
            f.write(text)
        finally:
            f.close()

    def add(self, agent, *entries):
        f = open(self.files[agent], "a")
        try:
            for entry in entries:
                f.write((entry if isinstance(entry, str) else json.dumps(entry)) + "\n")
        finally:
            f.close()

    def run_with(self, server):
        S.post = server
        self.assertEqual(S.main([]), 0)
        return server

    def state(self):
        return S.read_json(os.path.join(self.d, S.STATE_FILE), {})

    def test_without_config_nothing_is_sent(self):
        os.environ["ABLELAB_COUNTERS_CONF"] = os.path.join(self.d, "missing.conf")
        server = self.run_with(Server())
        self.assertEqual(server.posts, [])

    def test_new_days_go_once_numbers_only(self):
        self.add("user.kompan", line("user.kompan", "2026-12-10", quality={"choices": 4}),
                 line("user.kompan", "2026-12-11"))
        self.add("user.log_analyst", line("user.log_analyst", "2026-12-11"))
        server = self.run_with(Server())
        self.assertEqual(len(server.posts), 2)
        sent = server.posts[0]
        self.assertEqual([l["day"] for l in sent], ["2026-12-10", "2026-12-11"])
        self.assertNotIn("session", sent[0])
        self.assertEqual(sent[0]["quality"], {"choices": 4})
        self.assertEqual(self.state(), {"user.kompan": "2026-12-11", "user.log_analyst": "2026-12-11"})
        server = self.run_with(Server())          # nothing new: no request
        self.assertEqual(server.posts, [])
        self.add("user.kompan", line("user.kompan", "2026-12-12"))
        server = self.run_with(Server())
        self.assertEqual([[l["day"] for l in p] for p in server.posts], [["2026-12-12"]])

    def test_only_its_own_agent_and_good_lines(self):
        self.add("user.creator", "{broken", line("user.kompan", "2026-12-10"),
                 line("user.creator", "dzisiaj"), line("user.creator", "2026-12-10"))
        server = self.run_with(Server())
        self.assertEqual([[(l["agent"], l["day"]) for l in p] for p in server.posts],
                         [[("user.creator", "2026-12-10")]])

    def test_kompans_skills_from_the_same_file_apart(self):
        # ablelab-plany #169, #170: the conversation, Listy, Wiersze and Gry in one liczniki.jsonl
        self.add("user.kompan", line("user.kompan", "2026-12-10"), line("user.kompan.listy", "2026-12-10"),
                 line("user.kompan.wiersze", "2026-12-10"), line("user.kompan.gry", "2026-12-10"))
        server = self.run_with(Server())
        self.assertEqual(sorted(p[0]["agent"] for p in server.posts),
                         ["user.kompan", "user.kompan.gry", "user.kompan.listy", "user.kompan.wiersze"])
        self.assertEqual(self.state(), {"user.kompan": "2026-12-10", "user.kompan.listy": "2026-12-10",
                                        "user.kompan.wiersze": "2026-12-10", "user.kompan.gry": "2026-12-10"})

    def test_no_connection_keeps_the_days_for_the_next_run(self):
        self.add("user.kompan", line("user.kompan", "2026-12-10"))
        self.add("user.creator", line("user.creator", "2026-12-10"))
        server = self.run_with(Server(statuses=[0]))
        self.assertEqual(len(server.posts), 1)    # the others wait as well
        self.assertEqual(self.state(), {})
        server = self.run_with(Server())
        self.assertEqual(len(server.posts), 2)
        self.assertEqual(self.state()["user.kompan"], "2026-12-10")

    def test_a_bad_day_skips_only_itself(self):
        self.add("user.kompan", line("user.kompan", "2026-12-09"), line("user.kompan", "2026-12-10"),
                 line("user.kompan", "2026-12-11"))
        server = self.run_with(Server(bad_days=("2026-12-10",)))
        self.assertEqual(len(server.posts), 4)    # the batch, then line by line
        self.assertEqual(self.state()["user.kompan"], "2026-12-11")

    def test_an_agent_the_server_does_not_know_yet_waits(self):
        self.add("user.kompan", line("user.kompan", "2026-12-09"), line("user.kompan", "2026-12-10"))
        self.add("user.creator", line("user.creator", "2026-12-09"))
        server = self.run_with(Server(statuses=[S.UNKNOWN_AGENT]))
        self.assertNotIn("user.kompan", self.state())
        self.assertEqual(self.state()["user.creator"], "2026-12-09")  # the other agents still go
        server = self.run_with(Server())  # after the server's update
        self.assertEqual(self.state()["user.kompan"], "2026-12-10")

    def test_long_backlog_goes_in_batches(self):
        self.add("user.kompan", *[line("user.kompan", "2026-%02d-%02d" % (m, d))
                                  for m in range(1, 11) for d in range(1, 26)])
        server = self.run_with(Server())
        self.assertEqual([len(p) for p in server.posts], [100, 100, 50])
        self.assertEqual(self.state()["user.kompan"], "2026-10-25")

    def test_post_without_network_is_zero(self):
        cfg = {"URL": "http://127.0.0.1:9", "KEY": "k"}
        self.assertEqual(self.original(cfg, []), 0)


if __name__ == "__main__":
    unittest.main()
