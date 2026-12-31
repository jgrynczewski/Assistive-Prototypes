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


class StudioTest(unittest.TestCase):
    """AbleLab Studio: the poem's work among the user's works (#115)."""
    WORKS = [{'workId': 'g1', 'kind': 'game', 'source': 'w1', 'visibility': 'public'},
             {'workId': 'p1', 'kind': 'poem', 'source': 'w1', 'visibility': 'public', 'title': u'Jesień'},
             {'workId': 'p2', 'kind': 'poem', 'source': 'w2', 'visibility': 'private'}]

    def test_the_poem_work_by_its_kind_and_source(self):
        self.assertEqual(poems.poem_work(self.WORKS, 'w1')['workId'], 'p1')
        self.assertIsNone(poems.poem_work(self.WORKS, 'w3'))
        self.assertIsNone(poems.poem_work(None, 'w1'))
        self.assertIsNone(poems.poem_work(['zle', 5], 'w1'))

    def test_published_only_when_public(self):
        self.assertTrue(poems.is_published(self.WORKS, 'w1'))
        self.assertFalse(poems.is_published(self.WORKS, 'w2'))
        self.assertFalse(poems.is_published(self.WORKS, 'w3'))

    def test_after_publishing_and_withdrawing(self):
        works = poems.with_visibility(self.WORKS, 'w3', 'p3', 'public')
        self.assertTrue(poems.is_published(works, 'w3'))
        works = poems.with_visibility(works, 'w1', 'p1', 'private')
        self.assertFalse(poems.is_published(works, 'w1'))
        self.assertEqual(poems.poem_work(works, 'w1')['title'], u'Jesień')
        self.assertEqual(len(works), 4)
        self.assertTrue(poems.is_published(poems.with_visibility(None, 'w1', 'p1', 'public'), 'w1'))

    def test_the_limit_in_the_servers_words_otherwise_a_plain_failure(self):
        class Error(Exception):
            def __init__(self, kind, message):
                Exception.__init__(self, message)
                self.kind, self.message = kind, message
        limit = u'Dziś już 3 publikacje. Następna jutro.'
        self.assertEqual(poems.failure_text(Error('limit', limit)), limit)
        self.assertEqual(poems.failure_text(Error('limit', u' ')), poems.PUBLISH_FAILED)
        self.assertEqual(poems.failure_text(Error('offline', u'x')), poems.PUBLISH_FAILED)
        self.assertEqual(poems.failure_text(ValueError('x'), publishing=False), poems.WITHDRAW_FAILED)


if __name__ == '__main__':
    unittest.main()
