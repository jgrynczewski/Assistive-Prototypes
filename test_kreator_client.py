# -*- coding: utf-8 -*-
"""kreator_client._request (also Kompan's client): how failures are logged.
Python 2.7 only (urllib2) - skipped elsewhere."""

import io
import logging
import unittest

try:
    import urllib2
    import kreator_client
    import gra_client
except ImportError:  # Python 3: the module is for AP's Python 2.7
    urllib2 = None


class Capture(logging.Handler):
    def __init__(self):
        logging.Handler.__init__(self)
        self.records = []

    def emit(self, record):
        self.records.append(record)


@unittest.skipIf(urllib2 is None, "Python 2.7 only")
class RequestLogTest(unittest.TestCase):
    def setUp(self):
        self.capture = Capture()
        logging.getLogger('gra').addHandler(self.capture)
        self.urlopen = urllib2.urlopen

    def tearDown(self):
        logging.getLogger('gra').removeHandler(self.capture)
        urllib2.urlopen = self.urlopen

    def fail_with(self, code):
        def urlopen(request, timeout=None):
            raise urllib2.HTTPError(request.get_full_url(), code, 'x', {},
                                    io.BytesIO(b'{"error": "Nie ma do czego wrocic."}'))
        urllib2.urlopen = urlopen

    def test_409_is_a_warning(self):
        self.fail_with(409)
        with self.assertRaises(gra_client.GraError) as raised:
            kreator_client._request('POST', '/v1/kompan/rozmowy/r1/wroc')
        self.assertEqual(raised.exception.kind, 'state')
        self.assertEqual([r.levelno for r in self.capture.records], [logging.WARNING])

    def test_other_http_errors_stay_errors(self):
        self.fail_with(500)
        with self.assertRaises(gra_client.GraError) as raised:
            kreator_client._request('GET', '/v1/kompan/health')
        self.assertEqual(raised.exception.kind, 'server')
        self.assertEqual([r.levelno for r in self.capture.records], [logging.ERROR])


if __name__ == '__main__':
    unittest.main()
