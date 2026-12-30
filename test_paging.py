# -*- coding: utf-8 -*-
"""Tests of paging.py: python2.7 -m unittest test_paging (works in Python 3 too)."""

import unittest

import paging


class PagesTest(unittest.TestCase):

    def test_everything_fits_on_one_page(self):
        self.assertEqual(paging.pages([], 5), [[]])
        self.assertEqual(paging.pages('abcde', 5), [list('abcde')])

    def test_more_than_fits_leaves_a_place_for_the_next_page(self):
        self.assertEqual(paging.pages('abcdef', 5), [list('abcd'), list('ef')])
        self.assertEqual(paging.pages('abcdefgh', 5), [list('abcd'), list('efgh')])
        self.assertEqual(paging.pages('abcdefghi', 5), [list('abcd'), list('efgh'), list('i')])


if __name__ == '__main__':
    unittest.main()
