"""A chan numeric argument reads by its significant digits, not its padding."""

from __future__ import annotations

import argparse
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.chan import cli  # noqa: E402


class ChanCliPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        parse = cli._bounded(1, 50, "--max")
        self.assertEqual(parse("5"), 5)
        self.assertEqual(parse("0005"), 5)
        self.assertEqual(parse("0" * 5000 + "5"), 5)
        for bad in ("1_0", "+5", " 5", "5 ", "\u0665", "9" * 5000, "0", "51", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                parse(bad)


if __name__ == "__main__":
    unittest.main()
