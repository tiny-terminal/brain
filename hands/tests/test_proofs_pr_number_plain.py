"""A PR number in the evolve archive is read plainly, or as none."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))

import proofs  # noqa: E402


class ProofsPrNumberPlainTest(unittest.TestCase):
    def test_a_torn_pr_url_tail_is_no_number_not_a_crash(self):
        url = "https://github.com/tiny-terminal/brain/pull/"
        self.assertEqual(proofs._pr_number({"pr_url": url + "1937"}), 1937)
        self.assertEqual(proofs._pr_number({"pr_url": url + "0" * 5000 + "7"}), 7)
        self.assertIsNone(proofs._pr_number({"pr_url": url + "\u00b2"}))
        self.assertIsNone(proofs._pr_number({"pr_url": url + "\u0665"}))
        self.assertIsNone(proofs._pr_number({"pr_url": url + "9" * 5000}))


if __name__ == "__main__":
    unittest.main()
