"""Safety regression tests for teeny_hands.vps.cli (Run #759)."""

from __future__ import annotations

from vps.support import Scratch


class VpsCliSafety759Test(Scratch):
    def test_plans_rejects_nan_inf_negative_and_underscore_max_usd(self):
        for bad in ("nan", "NaN", "inf", "-5", "1_5", "+15", " 15 "):
            with self.subTest(bad=bad):
                code, out = self.cli("plans", "--provider", "eqvps", "--max-usd", bad)
                self.assertEqual(code, 1)
                self.assertFalse(out["ok"])
                self.assertIn("bad arguments", out["error"])

    def test_release_and_topup_reject_overflow_non_ascii_and_underscore_ints(self):
        for bad_id in ("0", "-1", "1_0", "\u0661", str(1 << 80)):
            with self.subTest(bad_id=bad_id):
                code, out = self.cli("release", bad_id, "--note", "cancelled in console")
                self.assertEqual(code, 1)
                self.assertFalse(out["ok"])
        for bad_usd in ("1_0", "\u0661\u0660", "+10", str(1 << 80)):
            with self.subTest(bad_usd=bad_usd):
                code, out = self.cli("topup", "--usd", bad_usd, "--reason", "need balance")
                self.assertEqual(code, 1)
                self.assertFalse(out["ok"])
