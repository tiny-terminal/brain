"""Regression tests for chan.client SSRF IP guards, trailing slash normalization, empty comma boards, and pace."""
from __future__ import annotations

import math
import unittest
from unittest import mock

from teeny_hands import hand
from teeny_hands.chan import client


class ChanClientSsrfAndBoardsGuardsTest(unittest.TestCase):
    def test_base_rejects_private_metadata_link_local_and_unbracketed_ipv6_literals(self) -> None:
        for bad_url in (
            "https://169.254.169.254",
            "https://0xa9fea9fe",
            "https://0251.0376.0251.0376",
            "https://169.254.0xa9fe",
            "https://2852039166",
            "https://10.0.0.1",
            "https://192.168.1.1",
            "https://172.16.0.1",
            "https://0.0.0.0",
            "https://[::]",
            "https://[fe80::1]",
            "https://[fc00::1]",
            "https://[127.0.0.1]",
        ):
            with self.subTest(url=bad_url), mock.patch.object(hand, "setting", return_value=bad_url):
                with self.assertRaises(hand.HandError):
                    client._base()

    def test_base_strips_trailing_slash_and_accepts_expanded_loopback_ipv6(self) -> None:
        with mock.patch.object(hand, "setting", return_value="https://a.4cdn.org/"):
            self.assertEqual(client._base(), "https://a.4cdn.org")
        with mock.patch.object(hand, "setting", return_value="https://4chan/"):
            self.assertEqual(client._base(), "https://4chan")
        with mock.patch.object(hand, "setting", return_value="http://[0:0:0:0:0:0:0:1]:8088/"):
            self.assertEqual(client._base(), "http://[0:0:0:0:0:0:0:1]:8088")

    def test_boards_rejects_invisible_fillers_and_oversized_inputs(self) -> None:
        with self.assertRaises(hand.HandError):
            client.board(" " * 300 + "x")
        for bad in ("x\u200b", "\u3164", "x,\u3164", "x,\ufe0f", ",".join(["x"] * 150)):
            with self.subTest(boards=repr(bad)[:40]):
                with self.assertRaises(hand.HandError):
                    client.boards(bad)
        self.assertEqual(client.boards("x,,lit"), ["x", "lit"])
        self.assertEqual(client.boards("x, lit, x"), ["x", "lit"])

    def test_pace_recovers_from_nan_or_future_last_request_timestamp(self) -> None:
        saved = client._last_request[0]
        try:
            with mock.patch.object(hand, "number", return_value=200), mock.patch("time.sleep") as sleep_mock:
                client._last_request[0] = float("nan")
                client.pace()
                sleep_mock.assert_not_called()
                self.assertIsNotNone(client._last_request[0])
                assert client._last_request[0] is not None
                self.assertTrue(math.isfinite(client._last_request[0]))

                with mock.patch("time.monotonic", side_effect=[10.0, 10.0]):
                    client._last_request[0] = 50.0
                    client.pace()
                    sleep_mock.assert_not_called()
                    self.assertEqual(client._last_request[0], 10.0)
        finally:
            client._last_request[0] = saved


if __name__ == "__main__":
    unittest.main()
