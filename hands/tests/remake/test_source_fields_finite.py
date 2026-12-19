"""A source fact is a plain finite non-negative number, or unknown."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.remake import source  # noqa: E402


def fields(**over):
    got = {"source": {"source": "youtube", "video_id": "v1", "url": "https://youtu.be/v1",
                      "seconds": 30, "views": 100, "age_limit": 0, "width": 720, "height": 1280, **over}}
    return source.source_fields(got, "https://youtu.be/v1")


class SourceFieldsFiniteTest(unittest.TestCase):
    def test_plain_facts_are_kept(self):
        got = fields()
        self.assertEqual((got["seconds"], got["views"], got["width"]), (30, 100, 720))

    def test_an_unfinite_negative_or_huge_fact_is_unknown(self):
        for key in ("seconds", "views", "age_limit", "width", "height"):
            for bad in (math.inf, math.nan, -1, 10**400, True):
                self.assertIsNone(fields(**{key: bad})[key], (key, bad))


if __name__ == "__main__":
    unittest.main()
