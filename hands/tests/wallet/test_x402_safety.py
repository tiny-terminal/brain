"""Regression tests for hands/lib/teeny_hands/wallet/x402.py."""

from __future__ import annotations

import unittest

from . import support

from teeny_hands import hand  # noqa: E402
from teeny_hands.wallet import caps, x402  # noqa: E402

URL = "https://api.example.com/v1/thing"
USDC = caps.USDC_MINTS["devnet"]


class WalletX402SafetyTest(support.Scratch):
    settings = {
        "WALLET_MAX_X402_PER_REQUEST_USD": "0.10",
        "WALLET_MAX_X402_PER_DAY_USD": "1.00",
    }

    def setUp(self) -> None:
        super().setUp()
        x402.hosts_add("api.example.com", "test")

    def test_host_of_rejects_control_chars_and_invalid_ports(self):
        for bad in (
            "https://api.example.com/v1\r\nX-Inject: 1",
            "https://api.example.com/v1\nfoo",
            "https://api.example.com:99999/v1",
            "https://api.example.com:abc/v1",
            "https://[bad/v1",
            123,
        ):
            with self.subTest(url=bad):
                with self.assertRaises(hand.Refused) as ctx:
                    x402.host_of(bad)
                self.assertEqual(ctx.exception.detail["rule"], "url")

    def test_fetch_rejects_non_string_url_falsy_non_string_method_and_bad_headers(self):
        for bad_url in (
            ["https://api.example.com/v1"],
            "https://api.example.com/v1\n",
            "https://api.example.com/v1\r\n",
        ):
            with self.subTest(url=bad_url):
                with self.assertRaises(hand.Refused) as ctx:
                    x402.fetch({"url": bad_url})
                self.assertEqual(ctx.exception.detail["rule"], "url")

        for bad_method in ("", False, 0, ["GET"]):
            with self.subTest(method=bad_method):
                with self.assertRaises(hand.Refused) as ctx:
                    x402.fetch({"url": URL, "method": bad_method})
                self.assertEqual(ctx.exception.detail["rule"], "fields")

        for bad_headers in (False, 0, "", [], {"": "x"}, {"X-Bad Key": "v"}, {"X-Ok": "a\r\nb"}):
            with self.subTest(headers=bad_headers):
                with self.assertRaises(hand.Refused) as ctx:
                    x402.fetch({"url": URL, "headers": bad_headers})
                self.assertEqual(ctx.exception.detail["rule"], "fields")

    def test_malformed_non_null_payment_marks_in_doubt_instead_of_free(self):
        self.core.answers["openhuman.x402_fetch"] = {"status": 200, "body": "ok", "payment": "paid"}
        with self.assertRaises(hand.HandError):
            x402.fetch({"url": URL})
        rows = x402.log(10)["requests"]
        self.assertEqual(rows[0]["status"], "in_doubt")

    def test_amount_atomic_rejects_bool_float_non_ascii_and_huge_digits(self):
        for bad_amount in (True, False, 1.5, "١٠", "\u00a01", "9" * 5000, "-1"):
            with self.subTest(amount=bad_amount):
                self.core.answers["openhuman.x402_fetch"] = {
                    "status": 200,
                    "body": "ok",
                    "payment": {"paymentId": "p1", "amountAtomic": bad_amount, "asset": USDC, "settled": True},
                }
                with self.assertRaises(hand.HandError):
                    x402.fetch({"url": URL})

    def test_settled_must_be_strict_true_and_bool_http_status_ignored(self):
        self.core.answers["openhuman.x402_fetch"] = {
            "status": True,
            "body": "ok",
            "payment": {"paymentId": "p1", "amountAtomic": "50000", "asset": USDC, "settled": "false"},
        }
        out = x402.fetch({"url": URL})
        self.assertIsNone(out["status"])
        self.assertFalse(out["paid"]["settled"])
        rows = x402.log(10)["requests"]
        self.assertEqual(rows[0]["status"], "in_doubt")

    def test_log_bounds_and_host_input_types(self):
        for bad in (0, -1, 1001, True, False, "5"):
            with self.subTest(max_rows=bad):
                with self.assertRaises(hand.HandError):
                    x402.log(bad)  # type: ignore[arg-type]
        with self.assertRaises(hand.HandError):
            x402.hosts_add(123, None)  # type: ignore[arg-type]
        with self.assertRaises(hand.HandError):
            x402.hosts_add("api.example.com", 456)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
