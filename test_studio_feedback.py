# -*- coding: utf-8 -*-
import datetime
import os
import shutil
import tempfile
import unittest

import studio_feedback as sf

MONDAY = datetime.date(2027, 1, 4)


def work(kind, started=0, liked=0):
    return {'kind': kind, 'stats': {'started': started, 'finished': 0, 'liked': liked}}


class SentenceTest(unittest.TestCase):
    def test_poems_read_and_liked(self):
        before = sf.totals([work('poem', 3, 1)])
        after = sf.totals([work('poem', 8, 3)])
        self.assertEqual(sf.sentence(before, after),
                         u'W zeszłym tygodniu Twoje wiersze przeczytano 5 razy, a 2 osobom się spodobały.')

    def test_nothing_new_is_silence(self):
        same = sf.totals([work('poem', 3, 1)])
        self.assertIsNone(sf.sentence(same, same))

    def test_one_read_one_like(self):
        self.assertEqual(sf.sentence({}, sf.totals([work('poem', 1, 1)])),
                         u'W zeszłym tygodniu Twoje wiersze przeczytano raz, a jednej osobie się spodobały.')

    def test_games_and_poems_together(self):
        after = sf.totals([work('poem', 2), work('game', 4, 1), work('poem', 1)])
        self.assertEqual(sf.sentence({}, after),
                         u'W zeszłym tygodniu Twoje wiersze przeczytano 3 razy, '
                         u'w Twoje gry zagrano 4 razy, a jednej osobie się spodobały.')

    def test_only_likes(self):
        before = sf.totals([work('poem', 5, 0)])
        after = sf.totals([work('poem', 5, 2)])
        self.assertEqual(sf.sentence(before, after),
                         u'W zeszłym tygodniu Twoje wiersze spodobały się 2 osobom.')

    def test_a_poems_like_is_never_told_as_a_games(self):
        after = sf.totals([work('poem', 0, 1), work('game', 4, 0)])
        self.assertEqual(sf.sentence({}, after),
                         u'W zeszłym tygodniu Twoje wiersze spodobały się jednej osobie, '
                         u'w Twoje gry zagrano 4 razy.')

    def test_older_totals(self):
        self.assertEqual(sf.sentence({}, sf.totals([work('game', 2)]), last_week=False),
                         u'Od ostatniego razu w Twoje gry zagrano 2 razy.')

    def test_bad_data_is_zero(self):
        works = [None, {'kind': 'poem'}, {'kind': 'poem', 'stats': {'started': 'x', 'liked': True}},
                 {'kind': 'poem', 'stats': []}]
        self.assertEqual(sf.totals(works), {'poem': {'started': 0, 'liked': 0}})
        self.assertIsNone(sf.sentence({}, sf.totals(works)))
        self.assertIsNone(sf.sentence({'poem': 'x'}, {}))


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, 'ap', 'studio_feedback.json')
        self.works = [work('poem', 3, 1)]
        self.calls = 0

    def tearDown(self):
        shutil.rmtree(self.dir)

    def my_works(self):
        self.calls += 1
        return self.works

    def test_weekly_flow(self):
        # The first Monday: only the totals written down
        self.assertIsNone(sf.check(self.my_works, MONDAY, self.path))
        # The same Monday again (AP restarted): Wicero not asked
        self.assertIsNone(sf.check(self.my_works, MONDAY, self.path))
        self.assertEqual(self.calls, 1)
        # Later that week: nothing (told already)
        self.works = [work('poem', 8, 3)]
        self.assertIsNone(sf.check(self.my_works, MONDAY + datetime.timedelta(days=3), self.path))
        self.assertEqual(self.calls, 1)
        # The next Monday: the difference
        self.assertEqual(sf.check(self.my_works, MONDAY + datetime.timedelta(days=7), self.path),
                         u'W zeszłym tygodniu Twoje wiersze przeczytano 5 razy, a 2 osobom się spodobały.')
        # Two weeks later with no Monday in between: no "last week"
        self.works = [work('poem', 9, 3)]
        self.assertEqual(sf.check(self.my_works, MONDAY + datetime.timedelta(days=21), self.path),
                         u'Od ostatniego razu Twoje wiersze przeczytano raz.')

    def test_first_start_later_in_the_week(self):
        # AP not started on Monday: the first start that week tells it, once
        sf.check(self.my_works, MONDAY, self.path)
        self.works = [work('poem', 5, 1)]
        wednesday = MONDAY + datetime.timedelta(days=9)
        # 9 days since the totals: not "last week"
        self.assertEqual(sf.check(self.my_works, wednesday, self.path),
                         u'Od ostatniego razu Twoje wiersze przeczytano 2 razy.')
        self.assertIsNone(sf.check(self.my_works, wednesday + datetime.timedelta(days=1), self.path))

    def test_clock_gone_back_is_not_a_new_week(self):
        sf.check(self.my_works, MONDAY, self.path)
        self.works = [work('poem', 5, 1)]
        self.assertIsNone(sf.check(self.my_works, MONDAY - datetime.timedelta(days=30), self.path))
        self.assertEqual(self.calls, 1)

    def test_error_keeps_the_totals(self):
        sf.check(self.my_works, MONDAY, self.path)

        def broken():
            raise IOError('offline')
        nextMonday = MONDAY + datetime.timedelta(days=7)
        self.assertRaises(IOError, sf.check, broken, nextMonday, self.path)
        self.works = [work('poem', 4, 1)]
        self.assertEqual(sf.check(self.my_works, nextMonday, self.path),
                         u'W zeszłym tygodniu Twoje wiersze przeczytano raz.')

    def test_broken_file(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, 'w') as f:
            f.write('{nie json')
        self.assertIsNone(sf.check(self.my_works, MONDAY, self.path))
        self.assertEqual(sf.load_state(self.path)['monday'], MONDAY.isoformat())


if __name__ == '__main__':
    unittest.main()
