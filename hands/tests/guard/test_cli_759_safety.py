"""Safety regression tests for teeny_hands.guard.cli (Run #759)."""

from __future__ import annotations

from guard.test_cli import Cli


class GuardCliSafety759Test(Cli):
    def test_holds_and_review_reject_negative_zero_underscore_and_64bit_overflow_ints(self):
        for argv in (
            ("holds", "list", "--limit", "-1"),
            ("holds", "list", "--limit", "0"),
            ("holds", "list", "--limit", "1_0"),
            ("holds", "approve", "0"),
            ("holds", "approve", "-3"),
            ("holds", "approve", str(1 << 80)),
            ("holds", "release", str(1 << 80)),
            ("review", "--limit", "0"),
            ("reviews", "--limit", "-5"),
            ("repeats", "--days", "1_0"),
            ("repeats", "--days", "\u0663\u0660"),
        ):
            with self.subTest(argv=argv):
                code, out = self.guard(*argv)
                self.assertEqual(code, 1)
                self.assertFalse(out["ok"])
                self.assertIn("bad arguments", out["error"])

    def test_expire_refuses_underscore_plus_and_non_ascii_days_with_exit_2(self):
        for bad in ("1_0", "+7", "\u0667", " 7 "):
            with self.subTest(bad=bad):
                code, out = self.guard(
                    "expire", "--category", "links", "--direction", "outbound", "--older-than-days", bad
                )
                self.assertEqual(code, 2)
                self.assertIn("refused", out)

    def test_links_approve_rejects_malformed_hosts_queries_and_strips_scheme(self):
        for bad in ("foo.com bar.com", "https://?", ".", "localhost", "dexscreener.com?x=1", "user@dexscreener.com", "dexscreener.com#frag"):
            with self.subTest(bad=bad):
                code, out = self.guard("links", "approve", bad)
                self.assertEqual(code, 1)
                self.assertFalse(out["ok"])
        code, out = self.guard("links", "approve", "https://Example.com/docs")
        self.assertEqual((code, out), (0, {"ok": True, "entry": "example.com/docs"}))
