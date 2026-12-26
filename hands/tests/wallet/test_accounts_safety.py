"""Hardening tests for wallet/accounts.py: blockTime validation and undated
signature pagination, unreadable getTransaction classification, token-account
validation, strict atomic-unit bounds and missing owner/pubkey handling, and
concurrent weekly close race detection."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

_ROOT = Path(__file__).resolve().parents[2]
for _p in (_ROOT / "lib", _ROOT / "tests"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from teeny_hands import hand  # noqa: E402
from teeny_hands.wallet import accounts  # noqa: E402
from wallet.support import OWN, STRANGER, T0, USDC_MAINNET, Scratch, token_accounts  # noqa: E402


class AccountsUnitSafetyTests(unittest.TestCase):
    def test_block_time_rejects_bool_nonfinite_nonpositive_and_far_future(self) -> None:
        with mock.patch.object(hand, "now", return_value=T0):
            self.assertEqual(accounts._block_time(T0), float(T0))
            self.assertEqual(accounts._block_time(T0 + accounts.MAX_AHEAD_SECS), float(T0 + accounts.MAX_AHEAD_SECS))
            for bad in (None, True, False, 0, -10, math.nan, math.inf, -math.inf, "1700000000", T0 + accounts.MAX_AHEAD_SECS + 1):
                self.assertIsNone(accounts._block_time(bad), f"expected None for {bad!r}")

    def test_signatures_does_not_truncate_on_undated_entry(self) -> None:
        page = [
            {"signature": "sig_undated", "blockTime": None, "err": None},
            {"signature": "sig_valid", "blockTime": T0 + 50, "err": None},
            {"signature": "sig_old", "blockTime": T0 - 5, "err": None},
        ]
        with mock.patch.object(hand, "now", return_value=T0 + 100), \
             mock.patch.object(accounts, "_call", return_value=page):
            sigs, truncated = accounts._signatures("mainnet-beta", OWN, T0)
        self.assertFalse(truncated)
        self.assertEqual(sigs, [(float(T0 + 50), "sig_undated"), (float(T0 + 50), "sig_valid")])

    def test_why_unread_classifies_null_tx_missing_meta_and_missing_signer(self) -> None:
        self.assertIsNotNone(accounts._why_unread(None))
        self.assertIsNotNone(accounts._why_unread({"meta": None}))
        self.assertIsNotNone(accounts._why_unread({
            "meta": {"err": None},
            "transaction": {"message": {"accountKeys": [{"pubkey": STRANGER, "signer": False}]}},
        }))
        self.assertIsNotNone(accounts._why_unread({
            "meta": {"err": None},
            "transaction": {"message": {"accountKeys": [{"pubkey": "", "signer": True}]}},
        }))
        self.assertIsNone(accounts._why_unread({
            "meta": {"err": None},
            "transaction": {"message": {"accountKeys": [{"pubkey": STRANGER, "signer": True}]}},
        }))

    def test_token_accounts_rejects_malformed_entry(self) -> None:
        bad_resp = {"value": [{"pubkey": "GoodAcct111"}, {"pubkey": ""}]}
        with mock.patch.object(accounts, "_call", return_value=bad_resp):
            with self.assertRaises(hand.HandError):
                accounts._token_accounts("mainnet-beta", OWN, USDC_MAINNET)

    def test_units_strict_bounds_and_types(self) -> None:
        self.assertEqual(accounts._units(0), 0)
        self.assertEqual(accounts._units("123456"), 123456)
        self.assertEqual(accounts._units(accounts.MAX_UNITS), accounts.MAX_UNITS)
        for bad in (True, False, 1.9, -1, accounts.MAX_UNITS + 1, "99999999999999999999", "-5", " 10 ", "١٢٣", None):
            with self.assertRaises(ValueError, msg=f"expected ValueError for {bad!r}"):
                accounts._units(bad)

    def test_deltas_ignore_missing_owner_and_pubkey_instead_of_none_string(self) -> None:
        tx = {
            "meta": {
                "err": None,
                "preBalances": [100, 200],
                "postBalances": [150, 150],
                "preTokenBalances": [
                    {"mint": USDC_MAINNET, "owner": None, "uiTokenAmount": {"amount": "500"}},
                    {"mint": USDC_MAINNET, "owner": OWN, "uiTokenAmount": {"amount": "0"}},
                ],
                "postTokenBalances": [
                    {"mint": USDC_MAINNET, "owner": None, "uiTokenAmount": {"amount": "0"}},
                    {"mint": USDC_MAINNET, "owner": OWN, "uiTokenAmount": {"amount": "500"}},
                ],
            },
            "transaction": {"message": {"accountKeys": [{"pubkey": None, "signer": False}, {"pubkey": OWN, "signer": False}]}},
        }
        toks = accounts._token_deltas(tx, USDC_MAINNET)
        self.assertEqual(toks, {OWN: 500})
        self.assertNotIn("None", toks)
        lamps = accounts._lamport_deltas(tx)
        self.assertEqual(lamps, {OWN: -50})
        self.assertNotIn("None", lamps)


class AccountsFlowSafetyTests(Scratch):
    settings = {"WALLET_CLUSTER": "mainnet", "WALLET_ACCOUNTS": "1"}

    def setUp(self) -> None:
        super().setUp()
        for name, fake in (("_sleep", lambda _: None), ("_clock", lambda: 1000.0)):
            p = mock.patch.object(accounts, name, fake, create=True)
            p.start()
            self.addCleanup(p.stop)

    def test_scan_records_unreadable_when_rpc_returns_null_tx_and_uses_tx_blocktime(self) -> None:
        sig_null = "1" + "A" * 87
        sig_ok = "2" + "B" * 87
        tx_ok = {
            "blockTime": int(T0 - 120),
            "meta": {
                "err": None,
                "preBalances": [5_000_000, 5_000_000],
                "postBalances": [5_000_000, 5_000_000],
                "preTokenBalances": [
                    {"mint": USDC_MAINNET, "owner": STRANGER, "uiTokenAmount": {"amount": "1000000"}},
                    {"mint": USDC_MAINNET, "owner": OWN, "uiTokenAmount": {"amount": "0"}},
                ],
                "postTokenBalances": [
                    {"mint": USDC_MAINNET, "owner": STRANGER, "uiTokenAmount": {"amount": "0"}},
                    {"mint": USDC_MAINNET, "owner": OWN, "uiTokenAmount": {"amount": "1000000"}},
                ],
            },
            "transaction": {"message": {"accountKeys": [
                {"pubkey": STRANGER, "signer": True},
                {"pubkey": OWN, "signer": False},
            ]}},
        }
        self.chain.answers["getTokenAccountsByOwner"] = token_accounts(0, USDC_MAINNET)
        self.chain.answers["getSignaturesForAddress"] = lambda params: (
            [
                {"signature": sig_ok, "blockTime": None, "err": None},
                {"signature": sig_null, "blockTime": int(T0 - 300), "err": None},
            ]
            if params[0] == OWN
            else []
        )
        self.chain.answers["getTransaction"] = lambda params: None if params[0] == sig_null else tx_ok

        res = accounts.scan()
        self.assertEqual(res["count"], 1)
        conn = accounts.db()
        try:
            row = conn.execute("SELECT at, amount_raw FROM wallet_inflows WHERE signature = ?", (sig_ok,)).fetchone()
            unr = conn.execute("SELECT signature FROM wallet_unreadable WHERE signature = ?", (sig_null,)).fetchone()
        finally:
            conn.close()
        self.assertEqual(tuple(row), (float(int(T0 - 120)), 1_000_000))
        self.assertIsNotNone(unr)

    def test_close_returns_already_closed_on_concurrent_insert_race(self) -> None:
        monday = 1789344000.0  # 2026-09-14T00:00:00Z (Monday)
        fake_page = {"complete": True, "summary": {}}
        with mock.patch.object(hand, "now", return_value=monday), \
             mock.patch.object(accounts, "scan", return_value={"truncated": False}), \
             mock.patch.object(accounts, "page", side_effect=lambda _: dict(fake_page)):
            first = accounts.close()
            self.assertTrue(first["closed"])
            orig_db = accounts.db

            class RacingConn:
                def __init__(self, inner: Any) -> None:
                    self._inner = inner

                def __getattr__(self, name: str) -> Any:
                    return getattr(self._inner, name)

                def execute(self, sql: str, params: Any = ()) -> Any:
                    if "SELECT 1 FROM wallet_accounts" in sql:
                        return self._inner.execute("SELECT 1 WHERE 0")
                    return self._inner.execute(sql, params)

            with mock.patch.object(accounts, "db", side_effect=lambda: RacingConn(orig_db())):
                second = accounts.close()
            self.assertFalse(second["closed"])
            self.assertEqual(second["why"], "already closed")

    def test_undated_non_deposits_keep_lasting_scanned_markers_and_do_not_starve_newer_deposits(self) -> None:
        undated_sigs = [f"u{i}" + "U" * 85 for i in range(2)]
        newer_sig = "9" + "D" * 87
        non_deposit_tx = {
            "meta": {
                "err": None,
                "preBalances": [5_000_000, 5_000_000],
                "postBalances": [5_000_000, 5_000_000],
                "preTokenBalances": [],
                "postTokenBalances": [],
            },
            "transaction": {"message": {"accountKeys": [
                {"pubkey": STRANGER, "signer": True},
                {"pubkey": OWN, "signer": False},
            ]}},
        }
        deposit_tx = {
            "blockTime": int(T0 - 60),
            "meta": {
                "err": None,
                "preBalances": [5_000_000, 5_000_000],
                "postBalances": [5_000_000, 5_000_000],
                "preTokenBalances": [
                    {"mint": USDC_MAINNET, "owner": STRANGER, "uiTokenAmount": {"amount": "2000000"}},
                    {"mint": USDC_MAINNET, "owner": OWN, "uiTokenAmount": {"amount": "0"}},
                ],
                "postTokenBalances": [
                    {"mint": USDC_MAINNET, "owner": STRANGER, "uiTokenAmount": {"amount": "0"}},
                    {"mint": USDC_MAINNET, "owner": OWN, "uiTokenAmount": {"amount": "2000000"}},
                ],
            },
            "transaction": {"message": {"accountKeys": [
                {"pubkey": STRANGER, "signer": True},
                {"pubkey": OWN, "signer": False},
            ]}},
        }
        fetched: list[str] = []
        self.chain.answers["getTokenAccountsByOwner"] = token_accounts(0, USDC_MAINNET)
        self.chain.answers["getSignaturesForAddress"] = lambda params: (
            [
                {"signature": newer_sig, "blockTime": int(T0 - 60), "err": None},
                {"signature": undated_sigs[0], "blockTime": None, "err": None},
                {"signature": undated_sigs[1], "blockTime": None, "err": None},
                {"signature": "old" + "O" * 85, "blockTime": int(T0 - 40 * 86400), "err": None},
            ]
            if params[0] == OWN
            else []
        )

        def get_tx(params: list[Any]) -> dict[str, Any]:
            fetched.append(params[0])
            return deposit_tx if params[0] == newer_sig else non_deposit_tx

        self.chain.answers["getTransaction"] = get_tx

        with mock.patch.object(accounts, "MAX_TXS", 2):
            first = accounts.scan()
            self.assertEqual(first["count"], 0)
            self.assertEqual(first["left"], 1)
            # Second scan must skip already-scanned undated txs and reach the newer deposit.
            second = accounts.scan()
            self.assertEqual(second["count"], 1)
            self.assertEqual(second["left"], 0)
        self.assertEqual(fetched, [undated_sigs[0], undated_sigs[1], newer_sig])
        conn = accounts.db()
        try:
            markers = {r["signature"]: r["at"] for r in conn.execute("SELECT signature, at FROM wallet_scanned")}
        finally:
            conn.close()
        for u in undated_sigs:
            self.assertEqual(markers.get(u), 0.0)


if __name__ == "__main__":
    unittest.main()
