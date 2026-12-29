# -*- coding: utf-8 -*-
"""Testy co_nowego.py (bez okien): python2.7 -m unittest test_co_nowego
(dziala tez w Pythonie 3)."""

import os, io, json, shutil, tempfile, datetime, unittest

import co_nowego

TODAY = datetime.date(2026, 11, 23)


def entry(n, data='2026-11-23', **extra):
    item = {'id': 'e%d' % n, 'data': data, 'tekst': u'Nowość %d.' % n}
    item.update(extra)
    return item


class SelectTest(unittest.TestCase):

    def test_waiting_after_a_break(self):
        # Po dlugiej przerwie - wszystkie zalegle, nie tylko ostatnia
        entries = [entry(3), entry(2, '2026-11-01'), entry(1, '2026-10-01')]
        waiting, save = co_nowego.select(entries, set(['e1']), {}, TODAY)
        self.assertEqual([e['id'] for e in waiting], ['e3', 'e2'])
        self.assertIsNone(save)

    def test_first_run_skips_old(self):
        entries = [entry(3), entry(2, '2026-11-17'), entry(1, '2026-11-15')]
        waiting, save = co_nowego.select(entries, None, {}, TODAY)
        self.assertEqual([e['id'] for e in waiting], ['e3', 'e2'])
        self.assertEqual(save, set(['e1']))

    def test_first_run_nothing_old(self):
        waiting, save = co_nowego.select([entry(1)], None, {}, TODAY)
        self.assertEqual(len(waiting), 1)
        self.assertEqual(save, set())  # plik powstaje - nastepny start to nie pierwszy

    def test_all_heard(self):
        waiting, save = co_nowego.select([entry(1)], set(['e1']), {}, TODAY)
        self.assertEqual(waiting, [])

    def test_needs(self):
        entries = [entry(1, wymaga='wicero'), entry(2, wymaga='kompan'), entry(3)]
        waiting, _ = co_nowego.select(entries, set(), {'wicero': False}, TODAY)
        # kompan - nieznany w features: pokazujemy
        self.assertEqual([e['id'] for e in waiting], ['e2', 'e3'])

    def test_24_all_shown(self):
        entries = [entry(n) for n in range(24)]
        waiting, save = co_nowego.select(entries, set(), {}, TODAY)
        self.assertEqual(len(waiting), 24)
        self.assertIsNone(save)

    def test_25_newest_10_and_all_heard(self):
        entries = [entry(n) for n in range(30)]
        heard = set(['e0', 'e1', 'e2', 'e3', 'e4'])
        waiting, save = co_nowego.select(entries, heard, {}, TODAY)
        self.assertEqual([e['id'] for e in waiting], ['e%d' % n for n in range(5, 15)])
        self.assertEqual(save, set(e['id'] for e in entries))


class FilesTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.entries = os.path.join(self.dir, 'co_nowego.json')
        self.heard = os.path.join(self.dir, 'ap', 'uslyszane.json')
        self.local = os.path.join(self.dir, 'ap', 'lokalne.json')

    def tearDown(self):
        shutil.rmtree(self.dir)

    def write(self, entries, path=None):
        path = path or self.entries
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        text = json.dumps(entries, ensure_ascii=False)
        if isinstance(text, bytes):
            text = text.decode('utf-8')
        with io.open(path, 'w', encoding='utf-8') as f:
            f.write(text)

    def pending(self):
        return co_nowego.pending({}, TODAY, self.entries, self.heard, self.local)

    def test_order_newest_first(self):
        self.write([entry(1, '2026-11-20'), entry(2), entry(3), entry(4, '2026-11-21')])
        self.assertEqual([e['id'] for e in self.pending()], ['e3', 'e2', 'e4', 'e1'])

    def test_interrupted_reading(self):
        # Przeczytane do konca tylko e2 - AP wylaczone; przy nastepnym starcie e1
        self.write([entry(1), entry(2)])
        self.assertEqual(len(self.pending()), 2)
        co_nowego.mark_heard('e2', self.heard)
        self.assertEqual([e['id'] for e in self.pending()], ['e1'])
        co_nowego.mark_heard('e1', self.heard)
        self.assertEqual(self.pending(), [])

    def test_new_entry_after_update(self):
        self.write([entry(1)])
        co_nowego.mark_heard('e1', self.heard)
        self.write([entry(1), entry(2, '2026-12-01')])
        self.assertEqual([e['id'] for e in self.pending()], ['e2'])

    def test_local_entries(self):
        # Nowosci tego komputera (poza repo) dochodza do tych z repo
        self.write([entry(1)])
        co_nowego.mark_heard('e1', self.heard)
        self.write([entry(9, u'2026-11-23', tekst=u'Na liście jest nowa osoba.')], self.local)
        self.assertEqual([e['tekst'] for e in self.pending()], [u'Na liście jest nowa osoba.'])
        co_nowego.mark_heard('e9', self.heard)
        self.assertEqual(self.pending(), [])

    def test_broken_local_file_keeps_repo_entries(self):
        self.write([entry(1)])
        os.makedirs(os.path.dirname(self.local))
        with io.open(self.local, 'w', encoding='utf-8') as f:
            f.write(u'{zepsuty')
        self.assertEqual([e['id'] for e in self.pending()], ['e1'])

    def test_wrong_date_in_local_file_skips_only_that_entry(self):
        # 2026-11-31 does not exist, 2026-12-1 would sort wrong: only these are skipped, with a log line
        self.write([entry(1)])
        self.write([entry(8, u'2026-11-31'), entry(9, 20261123), entry(11, u'2026-12-1'), entry(10)], self.local)
        logged = []
        original = co_nowego._log.error
        co_nowego._log.error = lambda *args: logged.append(args)
        try:
            self.assertEqual([e['id'] for e in self.pending()], ['e10', 'e1'])
        finally:
            co_nowego._log.error = original
        self.assertEqual([args[3] for args in logged], ['e8', 'e9', 'e11'])

    def test_broken_file_starts_ap(self):
        with io.open(self.entries, 'w', encoding='utf-8') as f:
            f.write(u'{zepsuty')
        self.assertEqual(self.pending(), [])

    def test_repo_file_is_valid(self):
        entries = co_nowego.load_entries(local_path=None)
        ids = [e['id'] for e in entries]
        self.assertEqual(len(ids), len(set(ids)))
        for e in entries:
            co_nowego._date(e['data'])
            self.assertTrue(e['tekst'].strip())


class UpdateNoticeTest(unittest.TestCase):
    """The update result (ablelab/aktualizuj.sh) - one sentence, once."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.result = os.path.join(self.dir, 'ablelab', 'update_result.json')
        self.announced = os.path.join(self.dir, 'ap', 'update_announced.json')

    def tearDown(self):
        shutil.rmtree(self.dir)

    def result_is(self, result, time='2026-11-23T18:02:00'):
        if not os.path.isdir(os.path.dirname(self.result)):
            os.makedirs(os.path.dirname(self.result))
        with io.open(self.result, 'w', encoding='utf-8') as f:
            f.write(u'{"time": "%s", "result": "%s", "net_failures_in_row": 0}\n' % (time, result))

    def notice(self, today=TODAY):
        return co_nowego.update_notice(today, self.result, self.announced)

    def test_said_once(self):
        self.result_is('ok')
        notice = self.notice()
        self.assertEqual(notice['text'], co_nowego.UPDATE_TEXTS['ok'])
        co_nowego.mark_update_announced(notice, TODAY, self.announced)
        self.assertIsNone(self.notice())
        self.result_is('rolled_back', '2026-11-24T08:00:00')  # the next start
        self.assertEqual(self.notice()['result'], 'rolled_back')

    def test_no_network_at_most_once_a_day(self):
        self.result_is('no_network')
        co_nowego.mark_update_announced(self.notice(), TODAY, self.announced)
        self.result_is('no_network', '2026-11-23T20:00:00')  # a restart the same day
        self.assertIsNone(self.notice())
        self.assertIsNotNone(self.notice(TODAY + datetime.timedelta(days=1)))

    def test_nothing_to_say(self):
        self.assertIsNone(self.notice())  # no file
        self.result_is('no_change')
        self.assertIsNone(self.notice())
        with io.open(self.result, 'w', encoding='utf-8') as f:
            f.write(u'{zepsuty')
        self.assertIsNone(self.notice())  # broken file - AP starts as usual


class HeadingTest(unittest.TestCase):

    def test_headings(self):
        self.assertEqual(co_nowego.heading(0, 1), u'Cześć! Jest nowość w AP.')
        self.assertEqual(co_nowego.heading(0, 3), u'Cześć! Są nowości w AP. Pierwsza z trzech:')
        self.assertEqual(co_nowego.heading(1, 3), u'Druga z trzech:')
        self.assertEqual(co_nowego.heading(4, 5), u'Piąta z pięciu:')
        self.assertEqual(co_nowego.heading(20, 22), u'Dwudziesta pierwsza z dwudziestu dwóch:')
        self.assertEqual(co_nowego.heading(23, 24), u'Dwudziesta czwarta z dwudziestu czterech:')


if __name__ == '__main__':
    unittest.main()
