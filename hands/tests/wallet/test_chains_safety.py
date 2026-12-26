"""Regression tests for hands/lib/teeny_hands/wallet/chains.py."""

from __future__ import annotations

import io
import json
import unittest
from unittest import mock

from . import support

from teeny_hands import hand  # noqa: E402
from teeny_hands.wallet import chains  # noqa: E402

ADDR_A = "0x1111111111111111111111111111111111111111"
ADDR_B = "0x2222222222222222222222222222222222222222"


class _FakeResp:
    def __init__(self, data: bytes) -> None:
        self._buf = io.BytesIO(data)
        self.read_sizes: list[int] = []

    def read(self, n: int = -1) -> bytes:
        self.read_sizes.append(n)
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class WalletChainsSafetyTest(support.Scratch):
    def test_is_evm_and_rpc_url_reject_unknown_or_unhashable_chains(self):
        self.assertFalse(chains.is_evm(["base"]))
        self.assertFalse(chains.is_evm(None))
        for bad in ("solana", "bogus", None, 123):
            with self.subTest(chain=bad):
                with self.assertRaises(hand.HandError):
                    chains.rpc_url(bad)  # type: ignore[arg-type]

    def test_evm_rpc_bounds_response_and_catches_falsy_errors_without_leaking_url(self):
        self.configure(EVM_RPC_URL_BASE="https://secret.rpc.example/v2/TOP_SECRET_API_KEY")
        oversized = b"{" + b" " * (chains.MAX_RPC_BYTES + 16) + b"}"
        resp = _FakeResp(oversized)
        with mock.patch("urllib.request.urlopen", return_value=resp):
            with self.assertRaises(hand.HandError) as ctx:
                chains.evm_rpc("base", "eth_blockNumber", [])
        self.assertEqual(resp.read_sizes, [chains.MAX_RPC_BYTES + 1])
        self.assertNotIn("TOP_SECRET_API_KEY", str(ctx.exception))

        for err_val in (0, "", False):
            with self.subTest(error=err_val):
                raw = json.dumps({"jsonrpc": "2.0", "id": 1, "error": err_val}).encode()
                with mock.patch("urllib.request.urlopen", return_value=_FakeResp(raw)):
                    with self.assertRaises(hand.HandError):
                        chains.evm_rpc("base", "eth_call", [])

    def test_erc20_balance_validates_addresses_and_strict_uint256_hex(self):
        for bad_token, bad_owner in (
            ("not-an-address", ADDR_B),
            (ADDR_A, "0x" + "0" * 40),
            (ADDR_A, 123),
            (ADDR_A, "0x" + "f" * 42),
        ):
            with self.subTest(token=bad_token, owner=bad_owner):
                with self.assertRaises(hand.HandError):
                    chains.erc20_balance("base", bad_token, bad_owner)  # type: ignore[arg-type]

        for bad_hex in ("0x1_0", "0x" + "f" * 65, "0x-1", "100", None):
            with self.subTest(result=bad_hex):
                with mock.patch.object(chains, "evm_rpc", return_value=bad_hex):
                    with self.assertRaises(hand.HandError):
                        chains.erc20_balance("base", ADDR_A, ADDR_B)

        with mock.patch.object(chains, "evm_rpc", return_value="0x" + "f" * 64):
            self.assertEqual(chains.erc20_balance("base", ADDR_A, ADDR_B), 2**256 - 1)

    def test_approve_calldata_rejects_bool_float_and_string_amounts(self):
        for bad_amount in (True, False, 1.5, "100", -1, 2**256):
            with self.subTest(amount=bad_amount):
                with self.assertRaises(hand.HandError):
                    chains.approve_calldata(ADDR_A, bad_amount)  # type: ignore[arg-type]
        self.assertTrue(chains.approve_calldata(ADDR_A, 42).startswith("0x095ea7b3"))


if __name__ == "__main__":
    unittest.main()
