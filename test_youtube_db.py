# -*- coding: utf-8 -*-
# Test of youtube_db.db_path (the database outside git). Python 2.7 and 3.
import os
import shutil
import sqlite3
import tempfile
import unittest

import youtube_db

HERE = os.path.dirname(os.path.abspath(__file__))


class DbPathTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_first_start_copies_the_template(self):
        shutil.copy(os.path.join(HERE, 'youtube.db'), os.path.join(self.dir, 'youtube.db'))
        path = youtube_db.db_path(self.dir)
        self.assertEqual(path, os.path.join(self.dir, 'youtube.local.db'))
        db = sqlite3.connect(path)
        db.execute("INSERT INTO favourites (id, title) VALUES ('abc', 'Film')")
        db.commit()
        db.close()
        # The template stays untouched, the second start keeps the local one
        template = sqlite3.connect(os.path.join(self.dir, 'youtube.db'))
        self.assertEqual(template.execute('SELECT COUNT(*) FROM favourites').fetchone()[0], 0)
        template.close()
        self.assertEqual(youtube_db.db_path(self.dir), path)
        db = sqlite3.connect(path)
        self.assertEqual(db.execute("SELECT status FROM favourites").fetchall(), [('active',)])
        db.close()

    def test_without_template(self):
        path = youtube_db.db_path(self.dir)
        self.assertEqual(path, os.path.join(self.dir, 'youtube.local.db'))
        self.assertFalse(os.path.exists(path))  # sqlite3.connect creates it

    def test_tracked_template_is_empty(self):
        db = sqlite3.connect(os.path.join(HERE, 'youtube.db'))
        for table in ('favourites', 'seen'):
            self.assertEqual(db.execute('SELECT COUNT(*) FROM %s' % table).fetchone()[0], 0)
        db.close()


if __name__ == '__main__':
    unittest.main()
