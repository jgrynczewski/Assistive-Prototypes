# -*- coding: utf-8 -*-
"""Tests of poems.py (the "Wiersze" board without windows):
python2.7 -m unittest test_poems (works in Python 3 too)."""

import io, json, os, shutil, tempfile, unittest

import poems


class TileLabelTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, 'local_settings.json')

    def tearDown(self):
        shutil.rmtree(self.dir)

    def write(self, text):
        with io.open(self.path, 'w', encoding='utf-8') as f:
            f.write(text if isinstance(text, type(u'')) else text.decode('utf-8'))

    def test_default_without_the_setting(self):
        self.assertEqual(poems.tile_label(self.path), u'WIERSZE')

    def test_name_from_the_setting(self):
        self.write(json.dumps({'poems_tile': u'  MOJE   SŁOWA '}, ensure_ascii=False))
        self.assertEqual(poems.tile_label(self.path), u'MOJE SŁOWA')

    def test_broken_or_empty_setting(self):
        self.write(u'{nie json')
        self.assertEqual(poems.tile_label(self.path), u'WIERSZE')
        self.write(u'{"poems_tile": " "}')
        self.assertEqual(poems.tile_label(self.path), u'WIERSZE')
        self.write(u'[]')
        self.assertEqual(poems.tile_label(self.path), u'WIERSZE')
        self.write(u'{"poems_tile": 5}')
        self.assertEqual(poems.tile_label(self.path), u'WIERSZE')
        self.write(u'{"poems_tile": ["A"]}')
        self.assertEqual(poems.tile_label(self.path), u'WIERSZE')

    def test_too_long_name_is_cut(self):
        self.write(json.dumps({'poems_tile': u'A' * 40}))
        self.assertEqual(len(poems.tile_label(self.path)), poems.MAX_LABEL)


class PagesTest(unittest.TestCase):

    def test_write_a_poem_first_then_the_poems(self):
        self.assertEqual(poems.pages([]), [[poems.NEW]])
        items = ['p%d' % i for i in range(5)]
        self.assertEqual(poems.pages(items), [[poems.NEW, 'p0', 'p1', 'p2'], ['p3', 'p4']])


class PartsTest(unittest.TestCase):

    def test_short_poem_is_one_part(self):
        text = u'Wers pierwszy\nwers drugi\n\nZwrotka druga'
        self.assertEqual(poems.parts(text), [text])

    def test_cut_between_stanzas_never_inside_a_verse(self):
        stanza = u'\n'.join(u'Wers numer %d tej zwrotki' % i for i in range(4))
        text = u'\n\n'.join([stanza] * 5)
        result = poems.parts(text)
        self.assertTrue(len(result) > 1)
        for part in result:
            self.assertTrue(poems.text_lines(part) <= poems.PART_LINES)
            self.assertEqual(part.split(u'\n\n'), [stanza] * len(part.split(u'\n\n')))
        self.assertEqual(u'\n\n'.join(result), text)

    def test_long_stanza_is_cut_between_its_verses(self):
        verses = [u'Wers numer %d' % i for i in range(25)]
        result = poems.parts(u'\n'.join(verses))
        self.assertTrue(len(result) > 1)
        self.assertEqual(u'\n'.join(result).split(u'\n'), verses)

    def test_empty_poem(self):
        self.assertEqual(poems.parts(u''), [u''])
        self.assertEqual(poems.parts(None), [u''])


if __name__ == '__main__':
    unittest.main()
