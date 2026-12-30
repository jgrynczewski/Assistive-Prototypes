# -*- coding: utf-8 -*-
import unittest

import notices


class NoticesTest(unittest.TestCase):
    def test_add_and_take_in_order(self):
        notices.take()
        notices.add(u'Pierwsza.')
        notices.add(u'Druga.')
        self.assertEqual(notices.take(), [u'Pierwsza.', u'Druga.'])
        self.assertEqual(notices.take(), [])

    def test_hold_and_release(self):
        self.assertFalse(notices.held())
        notices.hold('wiersze')
        notices.hold('wiersze')       # a board opened inside another one
        notices.release('wiersze')    # the inner one left
        self.assertTrue(notices.held())
        notices.release('wiersze')
        self.assertFalse(notices.held())
        notices.release('wiersze')    # one release too many does not break it
        self.assertFalse(notices.held())

    def test_discard(self):
        notices.take()
        notices.add(u'A.')
        notices.add(u'B.')
        notices.discard(u'A.')
        notices.discard(u'C.')
        self.assertEqual(notices.take(), [u'B.'])


if __name__ == '__main__':
    unittest.main()
