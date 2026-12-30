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


if __name__ == '__main__':
    unittest.main()
