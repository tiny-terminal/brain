"""Regression tests for hands/vps/actions.py cap, regex, URL, and input safety."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]
_LIB = _TESTS.parent / "lib"
for _p in (str(_LIB), str(_TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vps.support import OPEN, Scratch  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.vps import actions  # noqa: E402


class VpsActionsSafetyTest(Scratch):
    def test_topup_rejects_bool_float_and_malformed_checkout_urls(self):
        self.configure(**OPEN)
        for bad_usd in (True, False, 1.5, 0, 201, "10"):
            with self.assertRaises(hand.HandError, msg=repr(bad_usd)):
                actions.topup(bad_usd, "valid reason")  # type: ignore[arg-type]

        for bad_url in (
            "https://",
            "https://user:pass@payram.eqvps.com/c/1",
            "https://payram.eqvps.com:99999/c/1",
            "https://exa<mple.com/c/1",
            "https://payram.eqvps.com/c/1\r\n",
            "http://payram.eqvps.com/c/1",
        ):
            self.eq.route("POST", "/balance/topup", {"checkout_url": bad_url})
            with self.assertRaises(hand.HandError, msg=bad_url):
                actions.topup(10, "valid reason")

    def test_identifiers_reject_trailing_newlines_and_non_strings(self):
        for bad_sid in ("SV-1\n", "", None, 123, "../evil"):
            with self.assertRaises(hand.HandError, msg=repr(bad_sid)):
                actions._server_id(bad_sid)  # type: ignore[arg-type]
        for bad_reg in ("bom\n", 123):
            with self.assertRaises(hand.HandError, msg=repr(bad_reg)):
                actions._region("vultr", bad_reg)  # type: ignore[arg-type]
        for bad_reason in ("ok\nline", 123, "ab", None):
            with self.assertRaises(hand.HandError, msg=repr(bad_reason)):
                actions._reason(bad_reason)  # type: ignore[arg-type]
        self.configure(**OPEN)
        with self.assertRaises(hand.HandError):
            actions.order("eqvps", "nano\n", "valid reason")

    def test_plans_release_and_register_validate_types_and_bounds(self):
        for bad_max in (True, -1, math.nan, math.inf, 10**400, "10"):
            with self.assertRaises(hand.HandError, msg=repr(bad_max)):
                actions.plans("eqvps", max_usd=bad_max)  # type: ignore[arg-type]
        for bad_oid in (True, False, 0, -1, 1.5, "1"):
            with self.assertRaises(hand.HandError, msg=repr(bad_oid)):
                actions.release(bad_oid, "valid note")  # type: ignore[arg-type]
        for bad_email in ("a@b.c\n", "a@b.c\r", 123, "no-at"):
            with self.assertRaises(hand.HandError, msg=repr(bad_email)):
                actions.register("Ada", "Lovelace", bad_email)  # type: ignore[arg-type]
        with self.assertRaises(hand.HandError):
            actions.register("Ada\n", "Lovelace", "ada@example.com")


if __name__ == "__main__":
    unittest.main()
