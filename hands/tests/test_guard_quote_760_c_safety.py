"""Safety tests for hands/lib/teeny_hands/guard/quote.py."""

from __future__ import annotations

import json
import unittest
from unittest import mock

from teeny_hands import hand
from teeny_hands.guard import quote


class GuardQuoteSafety760Test(unittest.TestCase):
    def test_prompt_and_judge_scrub_nul_and_lone_surrogates_and_coerce_non_string_extra(self) -> None:
        msg = quote.prompt("hi\x00\ud800there", "quoted\x00\udfffpost", ["top\ud800line"])  # type: ignore[arg-type]
        msg.encode("utf-8")
        self.assertNotIn("\x00", msg)
        self.assertIn("hi\ufffdthere", msg)
        self.assertIn("quoted\ufffdpost", msg)
        self.assertIn("top\ufffdline", msg)

        # NUL-only text or quoted post is treated as empty
        with self.assertRaises(hand.HandError):
            quote.cli_body({"text": "\x00   \x00", "quoted": "real post"})

    def test_cli_body_rejects_non_finite_with_payloads_and_scrubs_judge_reason(self) -> None:
        for bad_with in (float("nan"), float("inf"), {"score": float("-inf")}):
            with self.subTest(bad_with=bad_with), self.assertRaises(hand.HandError):
                quote.cli_body({"text": "funny joke", "quoted": "original post", "with": bad_with})

        def fake_ask(params, reader, **kwargs):
            # Ensure outbound prompt sent to core is strict valid UTF-8 JSON
            json.dumps(params, ensure_ascii=False, allow_nan=False).encode("utf-8")
            verdict = reader({"message": json.dumps({"reason": "clean\x00\ud800reason", "reacts": True}, ensure_ascii=False)})
            return verdict, None

        with (
            mock.patch.object(quote, "enabled", return_value=True),
            mock.patch.object(quote, "ask", side_effect=fake_ask),
        ):
            got = quote.cli_body({"text": "hello\ud800", "quoted": "world\x00", "with": {"meme": "caption\udfff"}})
        self.assertEqual(got["reacts"], True)
        self.assertEqual(got["judged"], True)
        self.assertEqual(got["reason"], "clean\ufffdreason")
        json.dumps(got, ensure_ascii=False).encode("utf-8")


if __name__ == "__main__":
    unittest.main()
