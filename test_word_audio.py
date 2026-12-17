# -*- coding: utf-8 -*-
"""Tests of modules/ewriting/word_audio.py (word recordings of the writing
exercises, without wx): python2.7 -m unittest test_word_audio (works in
Python 3 too)."""

import io, os, shutil, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'modules', 'ewriting'))
import word_audio


class FindRecordingTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def touch(self, name):
        io.open(os.path.join(self.dir, name), 'wb').close()

    def test_same_name(self):
        self.touch(u'kot.ogg')
        self.assertEqual(word_audio.find_recording(self.dir, u'kot'), os.path.join(self.dir, u'kot.ogg'))

    def test_other_letter_case(self):
        self.touch(u'AMOR.ogg')
        self.assertEqual(word_audio.find_recording(self.dir, u'amor'), os.path.join(self.dir, u'AMOR.ogg'))

    def test_polish_letters_and_bytes_name(self):
        self.touch(u'ADMIRAŁ.ogg')
        expected = os.path.join(self.dir, u'ADMIRAŁ.ogg')
        self.assertEqual(word_audio.find_recording(self.dir, u'admirał'), expected)
        self.assertEqual(word_audio.find_recording(self.dir, u'admirał'.encode('utf-8')), expected)

    def test_missing(self):
        self.touch(u'amulety.ogg')
        self.assertIsNone(word_audio.find_recording(self.dir, u'amulet'))
        self.assertIsNone(word_audio.find_recording(os.path.join(self.dir, u'brak'), u'amulet'))


class FallbackTest(unittest.TestCase):
    """Missing recording: the AP voice reads the word, nothing is raised."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.said = []
        self.say, word_audio.say = word_audio.say, self.said.append
        self.popen = word_audio.subprocess.Popen
        self.wait, word_audio.SPELLING_WAIT = word_audio.SPELLING_WAIT, 0

    def tearDown(self):
        word_audio.say = self.say
        word_audio.subprocess.Popen = self.popen
        word_audio.SPELLING_WAIT = self.wait
        shutil.rmtree(self.dir)

    def test_word_without_recording(self):
        word_audio.play_word(self.dir, u'achilles')
        self.assertEqual(self.said, [u'achilles'])

    def test_spelling_cannot_be_built(self):
        def no_sox(*args, **kwargs):
            raise OSError('no sox')
        word_audio.subprocess.Popen = no_sox
        length = word_audio.spell_word(self.dir, u'amor')
        self.assertEqual(self.said, [u'A M O R'])
        self.assertTrue(length > 0)


if __name__ == '__main__':
    unittest.main()
