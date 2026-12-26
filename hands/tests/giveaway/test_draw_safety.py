"""Regression tests for hands/lib/teeny_hands/giveaway/draw.py."""

from __future__ import annotations

import io
import math
import unittest
from unittest import mock

from . import support

from teeny_hands import hand  # noqa: E402
from teeny_hands.giveaway import draw  # noqa: E402


class _FakeResp:
    def __init__(self, data: bytes) -> None:
        self._buf = io.BytesIO(data)

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class GiveawayDrawSafetyTest(support.Scratch):
    def test_seed_hash_and_draw_key_validate_inputs(self):
        for bad_id in (True, False, -1, "1"):
            with self.subTest(round_id=bad_id):
                with self.assertRaises(hand.HandError):
                    draw.seed_hash(bad_id, "11111111111111111111111111111111")  # type: ignore[arg-type]
        for bad_bh in ("", "   ", None, 123):
            with self.subTest(blockhash=bad_bh):
                with self.assertRaises(hand.HandError):
                    draw.seed_hash(1, bad_bh)  # type: ignore[arg-type]

        for bad_hex in ("aa" * 31, "aa " + "bb" * 31, "zz" * 32, 123):
            with self.subTest(seed_hex=bad_hex):
                with self.assertRaises(hand.HandError):
                    draw.draw_key(bad_hex, "alice")  # type: ignore[arg-type]
        with self.assertRaises(hand.HandError):
            draw.draw_key("ab" * 32, "")

    def test_http_rejects_non_dict_oversized_and_falsy_error(self):
        with mock.patch.object(hand, "setting", return_value="https://rpc.example.invalid"):
            with mock.patch("urllib.request.urlopen", return_value=_FakeResp(b"[1,2,3]")):
                with self.assertRaises(hand.HandError):
                    draw._http("getSlot", [])

            oversized = b"{" + b" " * (draw.MAX_RPC_BYTES + 16) + b"}"
            with mock.patch("urllib.request.urlopen", return_value=_FakeResp(oversized)):
                with self.assertRaises(hand.HandError):
                    draw._http("getSlot", [])

            with mock.patch("urllib.request.urlopen", return_value=_FakeResp(b'{"jsonrpc":"2.0","id":1,"error":0}')):
                with self.assertRaises(hand.HandError):
                    draw._http("getSlot", [])

    def test_seed_slot_rejects_non_finite_deadline_bool_slot_time_and_bad_blocks(self):
        for bad_deadline in (math.nan, math.inf, -math.inf, True, "1000"):
            with self.subTest(deadline=bad_deadline):
                with self.assertRaises(hand.HandError):
                    draw.seed_slot(bad_deadline)  # type: ignore[arg-type]

        for bad_tip in (True, False, -5):
            with self.subTest(tip=bad_tip):
                with mock.patch.object(draw, "rpc", return_value=bad_tip):
                    with self.assertRaises(hand.HandError):
                        draw.seed_slot(1000.0)

        def bad_time_rpc(method, params):
            if method == "getSlot":
                return 100
            if method == "getBlocks":
                return [100]
            if method == "getBlockTime":
                return True
            raise AssertionError(method)

        with mock.patch.object(draw, "rpc", side_effect=bad_time_rpc):
            with self.assertRaises(hand.HandError):
                draw.seed_slot(1000.0)

        for bad_blocks in ("123", [True], [999999], ["100"]):
            with self.subTest(blocks=bad_blocks):
                def bad_blocks_rpc(method, params, payload=bad_blocks):
                    if method == "getSlot":
                        return 100
                    if method == "getBlocks":
                        return payload
                    raise AssertionError(method)

                with mock.patch.object(draw, "rpc", side_effect=bad_blocks_rpc):
                    with self.assertRaises(hand.HandError):
                        draw.seed_slot(1000.0)


if __name__ == "__main__":
    unittest.main()
