"""Safety regression tests for teeny_hands.x.twitr (Run #759)."""

from __future__ import annotations

from unittest import mock

from x.test_twitr import Twitr
from teeny_hands import hand
from teeny_hands.wallet import x402 as wallet_x402
from teeny_hands.x import twitr


class TwitrSafety759Test(Twitr):
    def test_to_post_ignores_non_ascii_unicode_digits_without_value_error(self):
        post = twitr.to_post({"id": "7", "text": "gm", "likeCount": "\u00b2", "replyCount": "12"})
        self.assertEqual(post["metrics"]["likes"], 0)
        self.assertEqual(post["metrics"]["replies"], 12)

    def test_sub_microdollar_cap_and_non_https_base_are_rejected(self):
        for bad_cap in ("0.0000001", "0", "-1", "NaN", "Infinity"):
            self.configure(TWITR_MAX_PER_CALL_USD=bad_cap)
            with self.subTest(bad_cap=bad_cap), self.assertRaises(hand.HandError):
                twitr.TwitrApi.from_settings()
        self.configure(TWITR_MAX_PER_CALL_USD="0.05", TWITR_API_BASE="http://twitr.test")
        with self.assertRaises(hand.HandError):
            twitr.TwitrApi.from_settings()

    def test_call_rejects_boolean_status_and_non_mapping_core_answer(self):
        api = twitr.TwitrApi.from_settings(self.core)
        for bad_answer in ({"status": True, "body": "{}"}, {"status": False, "body": "{}"}, None, []):
            with self.subTest(bad_answer=bad_answer), mock.patch.object(wallet_x402, "fetch", return_value=bad_answer):
                with self.assertRaises(twitr.TwitrError):
                    api.get_post("77")

    def test_empty_username_and_handle_fail_before_making_paid_or_siwx_calls(self):
        api = twitr.TwitrApi.from_settings(self.core)
        for empty in ("", "   ", "@", " @ "):
            with self.subTest(empty=empty):
                with self.assertRaises(hand.HandError):
                    api.user_by_username(empty)
                with self.assertRaises(hand.HandError):
                    api.connect(empty)
        self.assertEqual(self.core.calls, [])
