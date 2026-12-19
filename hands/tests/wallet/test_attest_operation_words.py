"""The /attest grader reads the applied operation by its words: a name
inside another word ("sum" in "summary", "per" in "percentage", "add"
in "address") is no operation, so it cannot attest one."""

from __future__ import annotations

import unittest

import wallet.support  # noqa: F401 - puts hands/lib on sys.path
from teeny_hands.wallet import attest


class AppliedOperationWordsTest(unittest.TestCase):
    def test_a_name_inside_another_word_names_no_operation(self):
        for operation in ("summary", "percentage", "address", "production",
                          "assume", "upper", "totally"):
            with self.subTest(operation=operation):
                self.assertIsNone(attest.recognise_applied(operation))

    def test_it_cannot_attest_an_operation_it_never_named(self):
        got = attest.grade("What is the total of 2 and 3?", "summary")
        self.assertIsNone(got["applied_operation"])
        self.assertEqual(got["verdict"], "not-attested")
        got = attest.grade("What is 80 divided by 4?", "percentage")
        self.assertIsNone(got["applied_operation"])
        self.assertEqual(got["verdict"], "not-attested")

    def test_the_words_that_name_an_operation_still_do(self):
        for operation, want in (("multiply 32 by 4", "multiply"),
                                ("multiplication", "multiply"),
                                ("times", "multiply"),
                                ("addition", "add"),
                                ("sum", "add"),
                                ("subtraction", "subtract"),
                                ("minus", "subtract"),
                                ("division", "divide"),
                                ("divided by", "divide")):
            with self.subTest(operation=operation):
                self.assertEqual(attest.recognise_applied(operation), want)
        got = attest.grade("What is 32 times 4?", "multiply 32 by 4", "128")
        self.assertEqual(got["verdict"], "attested")


if __name__ == "__main__":
    unittest.main()
