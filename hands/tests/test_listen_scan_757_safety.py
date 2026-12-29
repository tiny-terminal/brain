"""Safety tests for hands/lib/teeny_hands/listen/scan.py."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.listen import scan  # noqa: E402

T0 = 1_789_369_200.0


class ListenScanSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_scan_rejects_invalid_days_max_items_and_fresh_hours_independently(self) -> None:
        for bad_days in (True, False, 0, -2, 5000):
            with self.subTest(days=bad_days), self.assertRaises(hand.HandError):
                scan.scan(days=bad_days, topics=("AI agents",), follow=False)  # type: ignore[arg-type]

        for bad_max in (True, False, 0, -1, 1000):
            with self.subTest(max_items=bad_max), self.assertRaises(hand.HandError):
                scan.scan(days=2, topics=("AI agents",), max_items=bad_max, follow=False)  # type: ignore[arg-type]

        for bad_fresh in (True, False, -1.0, float("nan"), float("inf")):
            with self.subTest(fresh_hours=bad_fresh), self.assertRaises(hand.HandError):
                scan.scan(days=2, topics=("AI agents",), fresh_hours=bad_fresh, follow=False)  # type: ignore[arg-type]

    def test_scan_skips_malformed_items_sorts_non_numeric_scores_and_scrubs_surrogates(self) -> None:
        fake_hn = [
            "not-a-dict",
            {"source": "hn", "ref": ["unhashable"], "title": "bad ref"},
            {"source": "hn", "ref": "", "title": "empty ref"},
            {"source": "hn", "ref": "101", "title": "story one\ud800", "score": "15", "comments": True},
            {"source": "hn", "ref": "102", "title": "story two", "score": 25, "comments": "bad", "summary": "sum\ud800"},
        ]
        with mock.patch("teeny_hands.listen.sources.hn", side_effect=lambda q, *a, **k: fake_hn if q == "AI agents" else []), \
             mock.patch("teeny_hands.listen.sources.lobsters", return_value=[]), \
             mock.patch("teeny_hands.listen.sources.github", return_value=[]), \
             mock.patch("teeny_hands.listen.sources.arxiv", return_value=[]):
            got = scan.scan(days=2, topics=("AI agents",), max_items=5, fresh_hours=20.0, follow=False)

        hn_items = got["heard"]["hn"]
        self.assertEqual(len(hn_items), 2)
        self.assertEqual(hn_items[0]["title"], "story two")
        self.assertEqual(hn_items[1]["title"], "story one?")
        self.assertEqual(hn_items[0]["summary"], "sum?")


if __name__ == "__main__":
    unittest.main()
