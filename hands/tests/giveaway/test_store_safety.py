"""Regression tests for hands/giveaway/store.py round_id validation."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]
_LIB = _TESTS.parent / "lib"
for _p in (str(_LIB), str(_TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from giveaway.support import GiveawayCase  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.giveaway import store  # noqa: E402


class GiveawayStoreSafetyTest(GiveawayCase):
    def test_tag_and_tag_pattern_reject_bool_float_non_positive_and_strings(self):
        self.assertEqual(store.tag(3), "drop #3")
        pat = store.tag_pattern(3)
        self.assertIsNotNone(pat.search("join drop #3 now"))
        self.assertIsNone(pat.search("join drop #30 now"))
        self.assertIsNone(pat.search("join drop #3\u0662 now"))

        for bad in (True, False, 0, -1, 3.9, "3", None):
            with self.assertRaises(hand.HandError, msg=f"tag({bad!r})"):
                store.tag(bad)  # type: ignore[arg-type]
            with self.assertRaises(hand.HandError, msg=f"tag_pattern({bad!r})"):
                store.tag_pattern(bad)  # type: ignore[arg-type]

    def test_get_rejects_bool_and_non_positive_ids_even_when_round_1_exists(self):
        self.opened()
        conn = store.db()
        try:
            self.assertIsNotNone(store.get(conn, 1))
            for bad in (True, False, 0, -1, 1.0, "1", None):
                self.assertIsNone(store.get(conn, bad), msg=f"get({bad!r})")  # type: ignore[arg-type]
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
