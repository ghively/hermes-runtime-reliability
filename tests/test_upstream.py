"""The download step of `python -m hrr upstream`, without the network."""
from __future__ import annotations

import io
import unittest
import urllib.error
from unittest import mock

from hrr import upstream


def _error(code):
    return urllib.error.HTTPError("https://example.invalid", code, "x", {}, io.BytesIO())


class DownloadTests(unittest.TestCase):
    def _run(self, answers):
        with mock.patch.object(upstream.urllib.request, "urlopen", side_effect=answers) as get, \
                mock.patch.object(upstream.time, "sleep") as sleep:
            try:
                return upstream._download("https://example.invalid"), get.call_count, sleep.call_count
            except urllib.error.HTTPError as err:
                return err.code, get.call_count, sleep.call_count

    def test_busy_answers_are_tried_again(self):
        self.assertEqual(self._run([_error(429), _error(503), io.BytesIO(b"ok")]), (b"ok", 3, 2))

    def test_gives_up_after_the_last_wait(self):
        tries = len(upstream.RETRY_WAITS) + 1
        self.assertEqual(self._run([_error(429) for _ in range(tries)]), (429, tries, tries - 1))

    def test_a_missing_file_is_not_tried_again(self):
        self.assertEqual(self._run([_error(404)]), (404, 1, 0))


if __name__ == "__main__":
    unittest.main()
