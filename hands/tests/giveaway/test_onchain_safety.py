"""Safety and concurrency regression tests for teeny_hands.giveaway.onchain."""

from __future__ import annotations

import base64
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parents[1]
LIB = Path(__file__).resolve().parents[2] / "lib"
for p in (TESTS, LIB):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from giveaway.test_chain import SIG, VECTORS, ChainCase, distribution_bytes, vector_build
from teeny_hands import hand
from teeny_hands.giveaway import onchain


class OnchainValidationAndSecurityTest(ChainCase):
    def test_unknown_cluster_never_passes_with_none_genesis(self) -> None:
        self.rpc.genesis = None  # type: ignore[assignment]
        with mock.patch("teeny_hands.wallet.caps.cluster", return_value="testnet"):
            self.refused("cluster", self.impl.create_distribution, self.plan(cluster="testnet"))
        self.refused("cluster", self.impl.create_distribution, self.plan(cluster=None))

    def test_bool_and_out_of_range_plan_fields_rejected(self) -> None:
        for field, bad in (
            ("round_id", True),
            ("round_id", 0),
            ("total_amount", True),
            ("total_amount", 0),
            ("total_amount", (1 << 64)),
            ("total_amount", "9" * 5000),
            ("clawback_ts", False),
            ("clawback_ts", (1 << 63)),
        ):
            with self.subTest(field=field, bad=repr(bad)[:30]):
                with self.assertRaises(hand.HandError):
                    self.impl.create_distribution(self.plan(**{field: bad}))
        with self.assertRaises(hand.HandError):
            self.impl.create_distribution("not-a-plan")  # type: ignore[arg-type]

    def test_blockhash_and_expired_reject_bool_and_non_positive_heights(self) -> None:
        orig_rpc = self.impl.rpc

        def bool_blockhash_rpc(method: str, params: list):
            if method == "getLatestBlockhash":
                return {"value": {"blockhash": VECTORS["recent_blockhash"], "lastValidBlockHeight": True}}
            return orig_rpc(method, params)

        self.impl.rpc = bool_blockhash_rpc
        with self.assertRaises(hand.HandError):
            self.impl.create_distribution(self.plan())

        self.impl.rpc = orig_rpc
        self.fake_core.execute_error = "timeout"
        self.doubted(self.impl.create_distribution, self.plan())
        self.fake_core.execute_error = None
        # RPC returns bool True for block height -> must NOT treat attempt as expired/dead!
        self.rpc.height = True  # type: ignore[assignment]
        self.doubted(self.impl.create_distribution, self.plan())
        self.assertEqual(self.attempts()[0]["state"], "in_doubt")

    def test_built_none_accounts_cannot_bypass_quote_check(self) -> None:
        def bad_build(op: str, request: dict) -> dict:
            out = vector_build(op, request)
            out["authority_token_account"] = None
            return out

        self.impl.build = bad_build
        with self.assertRaises(hand.HandError):
            self.impl.create_distribution(self.plan())
        self.assertEqual(self.fake_core.calls, [("wallet_account", {"chain": "solana", "accountIndex": 1})])

    def test_debits_reject_none_bool_non_address_and_overflow(self) -> None:
        self.assertIsNone(onchain._debits([{"mint": None, "amountRaw": "10"}]))
        self.assertIsNone(onchain._debits([{"mint": VECTORS["mint"], "amountRaw": True}]))
        self.assertIsNone(onchain._debits([{"mint": VECTORS["mint"], "amountRaw": "-1"}]))
        self.assertIsNone(onchain._debits([{"mint": VECTORS["mint"], "amountRaw": "9" * 5000}]))
        self.assertIsNone(onchain._debits([{"mint": VECTORS["mint"], "amountRaw": str(1 << 64)}]))
        self.assertEqual(
            onchain._debits([{"mint": VECTORS["mint"], "amountRaw": "0" * 5000 + "42"}]),
            [(VECTORS["mint"], "42")],
        )
        self.assertEqual(
            onchain._debits([{"mint": VECTORS["mint"], "amountRaw": "42"}]),
            [(VECTORS["mint"], "42")],
        )

    def test_corrupt_base64_and_non_list_signatures_handled_as_hand_error_or_none(self) -> None:
        orig_rpc = self.impl.rpc

        def corrupt_rpc(method: str, params: list):
            if method == "getAccountInfo":
                return {"value": {"data": ["!!!not-base64!!!", "base64"]}}
            if method == "getSignaturesForAddress":
                return {"unexpected": "dict"}
            return orig_rpc(method, params)

        self.impl.rpc = corrupt_rpc
        with self.assertRaises(hand.HandError):
            self.impl._distribution(VECTORS["distribution"])
        self.assertIsNone(self.impl._first_signature(VECTORS["distribution"], newest=True))

    def test_mismatch_rejects_bool_and_malformed_numbers_without_crashing(self) -> None:
        state = {"total_amount": 1, "clawback_ts": 100}
        self.assertEqual(onchain._mismatch(state, {"total_amount": True, "clawback_ts": 100}, ("total_amount", "clawback_ts")),
                         ["total_amount"])
        self.assertEqual(onchain._mismatch(state, {"total_amount": "not-a-num"}, ("total_amount",)), ["total_amount"])

    def test_concurrent_create_distribution_executes_only_once(self) -> None:
        started = threading.Event()
        release = threading.Event()
        build_calls = 0
        exec_calls = 0
        orig_core = self.fake_core
        orig_build = self.impl.build

        def slow_build(op: str, request: dict) -> dict:
            nonlocal build_calls
            build_calls += 1
            started.set()
            release.wait(timeout=5)
            return orig_build(op, request)

        def counting_core(method: str, params: dict, timeout: float = 0):
            nonlocal exec_calls
            if method == "wallet_execute_prepared_program":
                exec_calls += 1
            return orig_core(method, params, timeout=timeout)

        self.impl.build = slow_build
        self.impl.core = counting_core
        results: list[dict] = []
        errors: list[BaseException] = []

        def worker() -> None:
            try:
                results.append(dict(self.impl.create_distribution(self.plan())))
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        self.assertTrue(started.wait(timeout=5))
        t2.start()
        # Give t2 time to enter create_distribution and block on hand.lock while t1 is still before _record()
        threading.Event().wait(0.15)
        release.set()
        t1.join(timeout=10)
        t2.join(timeout=10)
        self.assertFalse(t1.is_alive())
        self.assertFalse(t2.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        self.assertEqual(build_calls, 1)
        self.assertEqual(exec_calls, 1)
        self.assertEqual(results[0]["txs"]["create"], SIG)
        self.assertEqual(results[1]["txs"]["create"], SIG)


if __name__ == "__main__":
    unittest.main()
