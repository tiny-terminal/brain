"""I read a cue phrase split by a line break as the phrase it is: a
challenge that wraps "multiplied by" over two lines still attests
multiply, so my answer may ship instead of reading as not-attested."""

from __future__ import annotations

import unittest

import wallet.support  # noqa: F401 - puts hands/lib on sys.path
from teeny_hands.wallet import attest


class CuePhraseWhitespaceTest(unittest.TestCase):
    def test_a_phrase_split_by_a_line_break_still_attests(self):
        got = attest.grade("What is 32 multiplied\nby 4?", "multiply", "128")
        self.assertEqual(got["verdict"], "attested")
        self.assertEqual(sorted(got["attested_operations"]), ["multiply"])

    def test_a_phrase_split_by_a_doubled_space_still_attests(self):
        got = attest.grade("What is 80 shared  equally among 4?", "divide", "20")
        self.assertEqual(got["verdict"], "attested")
        self.assertEqual(sorted(got["attested_operations"]), ["divide"])

    def test_the_plain_spelling_still_attests(self):
        got = attest.grade("What is 32 multiplied by 4?", "multiply", "128")
        self.assertEqual(got["verdict"], "attested")


if __name__ == "__main__":
    unittest.main()
