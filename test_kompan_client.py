# -*- coding: utf-8 -*-
"""kompan_client: what each call sends to Kompan (ap-gra, kompan/app.py).
Python 2.7 only (urllib2 in kreator_client) - skipped elsewhere."""

import unittest

try:
    import urllib2  # noqa: F401
    import kreator_client
    import kompan_client
except ImportError:  # Python 3: the module is for AP's Python 2.7
    kompan_client = None


@unittest.skipIf(kompan_client is None, "Python 2.7 only")
class StartTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.request = kreator_client._request

        def request(method, path, body, base_url, timeout=None):
            self.calls.append((method, path, body, base_url))
            self.timeout = timeout
            return {'status': 'przekaz'}
        kreator_client._request = request

    def tearDown(self):
        kreator_client._request = self.request

    def test_letters_start_opens_the_letters_skill(self):
        self.assertEqual(kompan_client.letters_start(), {'status': 'przekaz'})
        self.assertEqual(self.calls, [('POST', '/v1/kompan/rozmowy', {'umiejetnosc': 'listy'},
                                       kompan_client.BASE_URL)])

    def test_a_new_conversation_sends_no_skill(self):
        kompan_client.start()
        self.assertEqual(self.calls, [('POST', '/v1/kompan/rozmowy', None, kompan_client.BASE_URL)])


    def test_a_poem_for_studio_waits_for_the_recording(self):
        kompan_client.poem_for_studio('w1')
        self.assertEqual(self.calls, [('GET', '/v1/kompan/wiersze/w1/studio', None, kompan_client.BASE_URL)])
        self.assertEqual(self.timeout, kompan_client.STUDIO_TIMEOUT)


if __name__ == '__main__':
    unittest.main()
