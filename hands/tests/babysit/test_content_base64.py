"""A file's bytes at a ref are the whole base64 GitHub sent, or nothing."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.babysit.api import PullsApi  # noqa: E402


class ContentAtBase64Test(unittest.TestCase):
    def content(self, got):
        api = PullsApi.__new__(PullsApi)
        api.gh = mock.Mock()
        api.gh.call.return_value = got
        return api.content_at("o", "r", "f.txt", "abc")

    def test_wrapped_base64_reads_whole_and_garbage_reads_as_nothing(self):
        good = {"type": "file", "encoding": "base64", "content": "aGVs\nbG8=", "size": 5}
        self.assertEqual(self.content(good), b"hello")
        for bad in ("aGVsbG8=!!!", "aGVsbG8", 42, None):
            self.assertIsNone(self.content({**good, "content": bad}), bad)


if __name__ == "__main__":
    unittest.main()
