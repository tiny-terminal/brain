"""Safety and boundary tests for teeny_hands.moltbook.model_read."""

from __future__ import annotations

import json
import unittest

from guard.support import FakeCore, result
from teeny_hands.moltbook import model_read

from .support import CORRECTED, UNREADABLE, Scratch


def raw_reply(payload: object) -> dict:
    return result({"response": json.dumps(payload)})


class ModelReadSafetyTest(Scratch):
    def wire(self, *replies) -> FakeCore:
        fake = FakeCore(*replies)
        self.addCleanup(fake.close)
        (self.root / "state").mkdir(exist_ok=True)
        (self.root / "state" / "core.url").write_text(fake.url + "\n")
        (self.root / "secrets" / "core.token").write_text("tok\n")
        self.configure(MOLTBOOK_CHALLENGE_MODEL="1")
        return fake

    def test_unhashable_or_non_string_op_returns_none_without_type_error(self):
        for bad_op in (["*"], {"op": "+"}, 1, True, None):
            with self.subTest(op=bad_op):
                self.wire(raw_reply({"a": 23, "op": bad_op, "b": 7}))
                self.assertIsNone(model_read.solve(UNREADABLE))

    def test_bool_non_finite_and_huge_operands_do_not_crash_number_or_quantize(self):
        # Direct _number checks including >4300-digit ints, >1e309 strings, NaN/inf, and bools.
        for idx, bad in enumerate((
            True,
            False,
            float("nan"),
            float("inf"),
            float("-inf"),
            10**400,
            10**5000,
            "1e50",
            "1e310",
            "9e450",
            "-2e310",
            "NaN",
            "Infinity",
        )):
            with self.subTest(idx=idx):
                self.assertIsNone(model_read._number(bad))

        # End-to-end solve on ambiguous text (numbers_in is None) where huge operands previously
        # reached challenge.compute -> Decimal.quantize and raised decimal.InvalidOperation.
        for huge_a, huge_b in (("1e50", "2"), ("1e310", "3e310"), ("9e450", "1")):
            with self.subTest(a=huge_a, b=huge_b):
                self.wire(raw_reply({"a": huge_a, "op": "+", "b": huge_b}))
                self.assertIsNone(model_read.solve(UNREADABLE))

    def test_lone_surrogates_and_nul_bytes_are_rejected_without_calling_core(self):
        for bad_text in (
            "twenty three plus seven\ud800?",
            "\udfff" + CORRECTED,
            "twenty\x00 three plus seven?",
        ):
            with self.subTest(bad_text=repr(bad_text[:20])):
                fake = self.wire(raw_reply({"a": 23, "op": "*", "b": 7}))
                self.assertIsNone(model_read.solve(bad_text))
                self.assertEqual(fake.calls, [])

    def test_whitespace_model_override_is_stripped_and_omitted(self):
        fake = self.wire(raw_reply({"a": 23, "op": "*", "b": 7}))
        self.configure(MOLTBOOK_CHALLENGE_MODEL="1", SAFETY_JUDGE_MODEL="   ")
        self.assertEqual(model_read.solve(CORRECTED), "161.00")
        self.assertEqual(len(fake.calls), 2)
        for call in fake.calls:
            self.assertNotIn("model_override", call["params"])


if __name__ == "__main__":
    unittest.main()

    def test_extreme_exponent_and_compute_formatting_failure_return_none(self):
        self.wire(raw_reply({"a": "1e1000000", "op": "+", "b": 1}))
        self.assertIsNone(model_read.solve(UNREADABLE))
        self.wire(raw_reply({"a": 1, "op": "/", "b": "1e-30"}))
        self.assertIsNone(model_read.solve(UNREADABLE))
