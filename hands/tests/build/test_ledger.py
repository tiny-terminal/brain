"""The build ledger's listing keeps its limit."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.build import ledger  # noqa: E402


class ListingLimitTest(unittest.TestCase):
    def test_a_limit_sqlite_would_read_as_unbounded_is_refused(self) -> None:
        for limit in (-1, 0, 501, True, 1.5):
            with self.assertRaises(hand.HandError, msg=repr(limit)):
                ledger.listing(limit=limit)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
