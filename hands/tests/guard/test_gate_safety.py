"""Safety regressions for teeny_hands.guard.gate: no-reprisal enforcement on
check_outbound, preserved link hold metadata on check_outbound refusals,
post-style empty-field refusal in check_fields, and non-string validation."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
for path in (str(TESTS), str(TESTS.parent / "lib")):
    if path not in sys.path:
        sys.path.insert(0, path)

from guard import support  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.guard import holds  # noqa: E402
from teeny_hands.guard.gate import check_fields, check_outbound  # noqa: E402


class CheckOutboundSafetyTest(support.Scratch):
    REJECTION_CTX = {"repo": "riverlee/tinyfmt", "number": 41, "rejection": {"people": ["riverlee"]}}

    def test_check_outbound_holds_naming_someone_after_rejection(self):
        for surface, text in (
            ("x", "riverlee is just gatekeeping"),
            ("x", "hey @kdavis why close this"),
            ("github", "@riverlee is gatekeeping"),
        ):
            with self.subTest(surface=surface, text=text):
                got = check_outbound(text, surface=surface, context=dict(self.REJECTION_CTX), judge=False)
                self.assertEqual((got.kind, got.category, got.text), ("hold", "rejection", ""))
                self.assertIsNotNone(got.hold_id)
                held = holds.get(got.hold_id)
                self.assertEqual((held["category"], held["by"], held["direction"]), ("rejection", "screen", "outbound"))

    def test_check_outbound_allows_gracious_reply_after_rejection(self):
        got = check_outbound(
            "understood, thanks for taking a look",
            surface="x",
            context=dict(self.REJECTION_CTX),
            judge=False,
        )
        self.assertEqual(got.kind, "allow")
        self.assertEqual(holds.list_holds(), [])

    def test_check_outbound_rejection_hold_skips_judge(self):
        # Even when SAFETY_JUDGE is on and core is unavailable, rejection holds before asking the judge.
        self.secrets("SAFETY_JUDGE=1\n")
        got = check_outbound(
            "riverlee closed it unfairly",
            surface="x",
            context=dict(self.REJECTION_CTX),
            judge=True,
        )
        self.assertEqual((got.kind, got.category, got.judge_failed), ("hold", "rejection", False))

    def test_check_outbound_refusal_on_disallowed_link_preserves_category_and_hold_id(self):
        got = check_outbound("claim here: https://claim-tiny.xyz/go fren", surface="x", judge=False)
        self.assertEqual(got.kind, "refuse")
        self.assertEqual(got.category, "links")
        self.assertIsNotNone(got.hold_id)
        held = holds.get(got.hold_id)
        self.assertEqual((held["kind"], held["category"], held["by"]), ("link", "links", "links"))

    def test_check_outbound_rejects_non_string_text(self):
        for bad in (None, 123, ["gm"]):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(hand.HandError, "text must be a string"):
                    check_outbound(bad, judge=False)  # type: ignore[arg-type]


class CheckFieldsPostStyleTest(support.Scratch):
    def test_refuses_field_emptied_by_house_style(self):
        # Disclaimer-only text ("NFA" / "DYOR") or emoji-only with max_emoji=0 is stripped to "" by house style.
        cases = [
            ({"title": "NFA", "body": "real body"}, "github", None, "title"),
            ({"title": "ok", "body": "not financial advice"}, "github", None, "body"),
            ({"title": "🚀🔥", "body": "real body"}, "moltbook", 0, "title"),
        ]
        for fields, surface, max_emoji, bad_field in cases:
            with self.subTest(fields=fields, surface=surface):
                got = check_fields(fields, surface=surface, max_emoji=max_emoji, judge=False)
                self.assertEqual((got.kind, got.field, got.fields), ("refuse", bad_field, {}))
                self.assertIn("is empty", got.reason)


if __name__ == "__main__":
    unittest.main()
