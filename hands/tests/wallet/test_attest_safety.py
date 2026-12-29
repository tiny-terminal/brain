"""Safety regressions for wallet/attest.py: substring false-positives in
recognise_applied() (e.g. 'per' inside 'unknown_operation', 'add' inside
'padding', 'sum' inside 'assume'), ambiguous multi-operation strings, bare
operator glyphs, and non-string inputs to find_evidence/recognise_applied/grade."""

from __future__ import annotations

import unittest

from . import support  # noqa: F401
from teeny_hands.wallet import attest


class AttestSafetyTest(unittest.TestCase):
    def test_recognise_applied_rejects_substring_false_positives_and_ambiguous_labels(self) -> None:
        for false_pos in (
            "unknown_operation",
            "operation",
            "helper",
            "upper",
            "padding",
            "padded",
            "address",
            "saddle",
            "assume",
            "resume",
            "surplus",
            "multiple_choices_none",
            "multiply or divide",
            "add then subtract",
            "",
            "   ",
        ):
            with self.subTest(label=false_pos):
                self.assertIsNone(attest.recognise_applied(false_pos))

    def test_recognise_applied_accepts_canonical_names_abbreviations_and_symbols(self) -> None:
        expected = {
            "multiply": "multiply",
            "multiplication": "multiply",
            "mul": "multiply",
            "*": "multiply",
            "×": "multiply",
            "add": "add",
            "addition": "add",
            "+": "add",
            "subtract": "subtract",
            "subtraction": "subtract",
            "sub": "subtract",
            "-": "subtract",
            "divide": "divide",
            "division": "divide",
            "div": "divide",
            "/": "divide",
            "÷": "divide",
        }
        for raw, want in expected.items():
            with self.subTest(raw=raw):
                self.assertEqual(attest.recognise_applied(raw), want)

    def test_non_string_inputs_do_not_crash_find_evidence_or_grade(self) -> None:
        for bad in (None, 123, ["add"], {"op": "add"}):
            self.assertEqual(attest.find_evidence(bad), {})
            self.assertIsNone(attest.recognise_applied(bad))
            report = attest.grade(bad, bad, answer=42)
            self.assertEqual(report["verdict"], "not-attested")
            self.assertFalse(report["attested"])

        # Valid operation with non-string text still grades cleanly as not-attested.
        report2 = attest.grade(None, "add", answer=10)
        self.assertEqual(report2["applied_operation"], "add")
        self.assertEqual(report2["verdict"], "not-attested")

        # Unknown operation containing 'per' ('unknown_operation') must never ship as attested divide!
        report3 = attest.grade("Split 20 apples per basket among 4 baskets", "unknown_operation", answer=5)
        self.assertIsNone(report3["applied_operation"])
        self.assertEqual(report3["verdict"], "not-attested")


if __name__ == "__main__":
    unittest.main()

    def test_mixed_word_and_symbol_operation_labels_are_rejected_as_ambiguous(self) -> None:
        for mixed in ("add or /", "multiply / divide", "+ or -", "subtract + add", "* or plus"):
            with self.subTest(label=mixed):
                self.assertIsNone(attest.recognise_applied(mixed))
        self.assertEqual(attest.grade("8 + 2", "add or /", answer=4)["verdict"], "not-attested")
        self.assertEqual(attest.recognise_applied("add (+)"), "add")
        self.assertEqual(attest.recognise_applied("subtract (-)"), "subtract")
