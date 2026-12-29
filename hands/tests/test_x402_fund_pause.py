"""Pause x402 top-ups after three consecutive same-kind failures in
x402_fund_runs, allowing one probe run every 24 hours (issue #4648)."""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import sqlite3
import subprocess
from pathlib import Path
from unittest import mock

from wallet.support import T0, USDC_MAINNET, Failure, Scratch, balances, token_accounts
from teeny_hands import hand, stimuli
from teeny_hands.wallet import chains, store
from teeny_hands.x402 import fund
from x402.test_fund import EVM_OWN, MOVING, QUOTES, USDC, bridge_quote, dapp_call, swap_quote

REPO = Path(__file__).resolve().parents[2]


class FundPauseTest(Scratch):
    settings = {
        "WALLET_CLUSTER": "mainnet",
        "WALLET_ETH_USD": "4000",
        "WALLET_MAX_CONVERT_PER_DAY_USD": "100",
        "WALLET_APPROVAL_POLL_SECONDS": "0",
        "WALLET_CONVERT_PROVIDER": "debridge",
        "X402_FUND": "1",
        "X402_FUND_FLOOR_USD": "1",
        "X402_FUND_TARGET_USD": "5",
        "X402_FUND_MAX_PER_DAY_USD": "20",
    }

    def setUp(self):
        super().setUp()
        self.configure()
        self.eth = {"base": 0, "arbitrum": 0, "ethereum": 0, "optimism": 0}
        self.usdc = {"base": 500_000, "arbitrum": 0, "ethereum": 0, "optimism": 0}
        self.sol = 0
        self.sol_usdc = 0
        self.core.answers.update({
            "openhuman.wallet_balances": lambda p: self._balances(),
            "openhuman.web3_swap_quote": swap_quote,
            "openhuman.web3_bridge_quote": bridge_quote,
            "openhuman.web3_swap_execute": lambda p: {"quoteId": p["quoteId"], "transactionHash": "0xswap"},
            "openhuman.web3_bridge_execute": lambda p: {"quoteId": p["quoteId"], "transactionHash": "sig-bridge"},
            "openhuman.web3_dapp_call": dapp_call,
            "openhuman.web3_dapp_execute": lambda p: {"quoteId": p["quoteId"], "transactionHash": "0xapprove"},
            "openhuman.wallet_tx_status": {"state": "confirmed"},
        })
        self.chain.answers["getTokenAccountsByOwner"] = lambda p: token_accounts(self.sol_usdc, USDC_MAINNET)
        self.chain.answers["eth_call"] = lambda p: self._erc20(p[0]["to"])

    def configure(self, **overrides):
        evm = {network.env: self.chain.url for network in chains.NETWORKS.values()} if hasattr(self, "chain") else {}
        super().configure(**{**evm, **overrides})

    def _balances(self):
        rows = [r for r in balances(self.sol) if r["chain"] == "solana"]
        for key, network in chains.NETWORKS.items():
            rows.append({
                "chain": "evm",
                "evmNetwork": network.evm_network,
                "address": EVM_OWN,
                "assetSymbol": "ETH",
                "decimals": 18,
                "raw": str(self.eth[key]),
                "formatted": "x",
                "providerStatus": "ready",
            })
        return rows

    def _erc20(self, contract):
        network = next(k for k, v in USDC.items() if v == contract.lower())
        return "0x" + format(self.usdc[network], "064x")

    def runs(self):
        conn = fund.db()
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM x402_fund_runs ORDER BY id")]
        finally:
            conn.close()

    def topups(self):
        conn = stimuli.db()
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM stimuli WHERE surface = 'wallet' AND kind = 'topup'")]
        finally:
            conn.close()

    def insert_run(self, outcome: str, rule: str | None = None, at: object = T0):
        conn = fund.db()
        try:
            conn.execute(
                "INSERT INTO x402_fund_runs (at, base_before_micro, need_micro, outcome, rule, detail)"
                " VALUES (?, 500000, 4500000, ?, ?, 'test')",
                (at, outcome, rule),
            )
            conn.commit()
        finally:
            conn.close()

    def test_three_same_kind_failures_pause_and_exit_zero_writing_no_row(self):
        self.configure(WALLET_MAX_CONVERT_PER_DAY_USD="2")
        self.sol_usdc = 1000 * 10**6
        for step in range(3):
            self.at(T0 + step * 1800)
            with self.assertRaises(hand.Refused):
                fund.fund()
        self.assertEqual(len(self.runs()), 3)
        self.assertEqual(len(self.topups()), 1)

        self.at(T0 + 3 * 1800)
        self.core.calls.clear()
        out = fund.fund()
        expected_probe = dt.datetime.fromtimestamp(T0 + 2 * 1800 + 86400, dt.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        self.assertEqual(
            out,
            {
                "kind": "paused",
                "signature": "refused:per_day_convert",
                "streak": 3,
                "next_probe": expected_probe,
            },
        )
        self.assertEqual(len(self.runs()), 3)
        self.assertEqual(len(self.topups()), 1)
        self.assertEqual([m for m in self.core.methods() if m in (*QUOTES, *MOVING)], [])

        # CLI / bin/x402-fund exits 0 while paused, just like OFF.
        for idx in range(3):
            self.insert_run("no_source", "no_source", at=T0 + 3600 + idx * 60)
        done = subprocess.run(
            [str(REPO / "hands" / "x402"), "fund"],
            capture_output=True,
            text=True,
            timeout=60,
            stdin=subprocess.DEVNULL,
            env={**os.environ, "TEENY_NOW": str(T0 + 4000)},
        )
        # Note: Scratch sets TEENY_ROOT/TEENY_SECRETS in os.environ for in-process calls; verify CLI wrapper via main.
        from teeny_hands.x402 import cli as x402_cli

        buf = io.StringIO()
        self.at(T0 + 4000)
        with mock.patch("sys.stdout", buf):
            code = x402_cli.main(["fund"])
        self.assertEqual(code, 0)
        cli_out = json.loads(buf.getvalue())
        self.assertTrue(cli_out["ok"])
        self.assertEqual(cli_out["kind"], "paused")
        self.assertEqual(cli_out["signature"], "no_source:no_source")
        _ = done

    def test_twenty_four_hours_allows_one_probe_and_same_failure_repauses_for_24h(self):
        self.configure(WALLET_MAX_CONVERT_PER_DAY_USD="2")
        self.sol_usdc = 1000 * 10**6
        for step in range(3):
            self.at(T0 + step * 600)
            with self.assertRaises(hand.Refused):
                fund.fund()
        last_fail = T0 + 2 * 600

        # Just under 24h: still paused.
        self.at(last_fail + 86399)
        self.assertEqual(fund.fund()["kind"], "paused")
        self.assertEqual(len(self.runs()), 3)

        # At 24h: one probe executes; failing with the same signature writes row 4 and restarts the 24h pause.
        self.at(last_fail + 86400)
        with self.assertRaises(hand.Refused):
            fund.fund()
        self.assertEqual(len(self.runs()), 4)

        self.at(last_fail + 86400 + 1800)
        paused = fund.fund()
        self.assertEqual(paused["kind"], "paused")
        self.assertEqual(paused["streak"], 4)
        self.assertEqual(
            paused["next_probe"],
            dt.datetime.fromtimestamp(last_fail + 2 * 86400, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        self.assertEqual(len(self.runs()), 4)

    def test_successful_probe_ends_the_pause(self):
        for step in range(3):
            self.insert_run("refused", "per_day_convert", at=T0 + step * 600)
        last_fail = T0 + 2 * 600
        self.sol_usdc = 1000 * 10**6

        self.at(last_fail + 86400)
        out = fund.fund()
        self.assertEqual(out["kind"], "sent")
        self.assertEqual(self.runs()[-1]["outcome"], "sent")

        # Next run after cooldown is not paused even if it fails once (streak starts over).
        self.sol_usdc = 0
        self.at(last_fail + 86400 + 7200)
        with self.assertRaises(hand.Refused) as caught:
            fund.fund()
        self.assertEqual(caught.exception.detail.get("rule"), "no_source")
        self.at(last_fail + 86400 + 9000)
        with self.assertRaises(hand.Refused):
            fund.fund()
        # Only 2 no_source failures so far: 3rd run still executes instead of pausing.
        self.at(last_fail + 86400 + 10800)
        with self.assertRaises(hand.Refused):
            fund.fund()
        # Now 3 no_source failures: 4th run pauses.
        self.at(last_fail + 86400 + 12600)
        self.assertEqual(fund.fund()["kind"], "paused")

    def test_probe_failing_with_new_signature_starts_streak_of_one(self):
        for step in range(3):
            self.insert_run("refused", "per_day_convert", at=T0 + step * 600)
        last_fail = T0 + 2 * 600

        # Probe fails with no_source instead of refused:per_day_convert -> new streak of 1.
        self.sol_usdc = 0
        self.at(last_fail + 86400)
        with self.assertRaises(hand.Refused) as caught:
            fund.fund()
        self.assertEqual(caught.exception.detail.get("rule"), "no_source")

        # Next run 30 minutes later is NOT paused (streak is 1, not 3).
        self.at(last_fail + 86400 + 1800)
        with self.assertRaises(hand.Refused):
            fund.fund()
        self.assertEqual([r["outcome"] for r in self.runs()[-2:]], ["no_source", "no_source"])

    def test_in_doubt_rows_never_count_toward_streak_and_newest_in_doubt_does_not_pause(self):
        # Two failures + one in_doubt + one failure is not a streak of 3.
        self.insert_run("refused", "per_day_convert", at=T0)
        self.insert_run("in_doubt", None, at=T0 + 600)
        self.insert_run("refused", "per_day_convert", at=T0 + 1200)
        self.insert_run("refused", "per_day_convert", at=T0 + 1800)
        self.sol_usdc = 1000 * 10**6
        self.at(T0 + 2400)
        self.assertEqual(fund.fund()["kind"], "sent")

        # Even after 3 identical failures, if the newest relevant row is in_doubt, no pause/probe applies;
        # the in-flight guard decides while inside cooldown, and normal execution resumes after.
        for step in range(3):
            self.insert_run("no_source", "no_source", at=T0 + 10_000 + step * 600)
        self.core.answers["openhuman.web3_bridge_execute"] = Failure("timeout")
        self.at(T0 + 10_000 + 2 * 600 + 86400)
        with self.assertRaises(hand.HandError):
            fund.fund()
        self.assertEqual(self.runs()[-1]["outcome"], "in_doubt")

        # Inside cooldown: in-flight guard returns in_flight, never paused.
        self.at(T0 + 10_000 + 2 * 600 + 86400 + 600)
        out = fund.fund()
        self.assertEqual(out["kind"], "in_flight")

        # Past cooldown with newest row still in_doubt: not paused.
        self.core.answers["openhuman.web3_bridge_execute"] = lambda p: {
            "quoteId": p["quoteId"],
            "transactionHash": "sig-ok",
        }
        self.at(T0 + 10_000 + 2 * 600 + 86400 + 7200)
        self.assertEqual(fund.fund()["kind"], "sent")

    def test_off_floor_and_in_flight_early_returns_behave_as_before(self):
        for step in range(3):
            self.insert_run("no_source", "no_source", at=T0 + step * 600)
        self.at(T0 + 1800)

        # OFF takes precedence.
        self.configure(X402_FUND=None)
        self.assertIn("off", fund.fund()["skipped"])

        # Floor funded takes precedence.
        self.configure(X402_FUND="1")
        self.usdc["base"] = 2_000_000
        self.assertEqual(fund.fund()["kind"], "funded")

        # In-flight takes precedence.
        self.usdc["base"] = 500_000
        conn = store.db()
        try:
            cid = store.insert_row(
                conn,
                "wallet_conversions",
                kind="bridge",
                from_chain="solana",
                from_asset="USDC",
                amount_raw="4000000",
                usd_micro=4_000_000,
                to_chain="base",
                to_asset="USDC",
            )
        finally:
            conn.close()
        in_flight = fund.fund()
        self.assertEqual((in_flight["kind"], in_flight["conversion_id"]), ("in_flight", cid))

    def test_query_failure_fails_open_and_logs_one_warning(self):
        self.sol_usdc = 1000 * 10**6
        err = io.StringIO()
        real_db = fund.db
        calls = 0

        def broken_first():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise sqlite3.OperationalError("database table is locked")
            return real_db()

        with mock.patch.object(fund, "db", side_effect=broken_first), mock.patch("sys.stderr", err):
            out = fund.fund()
        self.assertEqual(out["kind"], "sent")
        warnings = [line for line in err.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(warnings), 1)
        self.assertIn("x402_fund_runs", warnings[0])

    def test_missing_or_unparseable_timestamp_breaks_streak_and_never_pauses(self):
        self.sol_usdc = 1000 * 10**6
        # Unparseable timestamp on the 2nd row breaks the streak at 1 (< 3).
        self.insert_run("no_source", "no_source", at=T0)
        self.insert_run("no_source", "no_source", at="not-a-timestamp")
        self.insert_run("no_source", "no_source", at=T0 + 600)
        self.at(T0 + 1200)
        self.assertEqual(fund.fund()["kind"], "sent")

        # Unparseable/empty timestamp on the newest row breaks immediately.
        for bad in ("", "invalid", -5, float("nan")):
            conn = mock.MagicMock()
            conn.execute.return_value.fetchall.return_value = [
                {"outcome": "no_source", "rule": "no_source", "at": bad},
                {"outcome": "no_source", "rule": "no_source", "at": T0},
                {"outcome": "no_source", "rule": "no_source", "at": T0 - 60},
            ]
            with mock.patch.object(fund, "db", return_value=conn):
                self.assertIsNone(fund._paused())

        # None timestamp on row 2 breaks streak at 2 (< 3).
        conn = mock.MagicMock()
        conn.execute.return_value.fetchall.return_value = [
            {"outcome": "no_source", "rule": "no_source", "at": T0},
            {"outcome": "no_source", "rule": "no_source", "at": T0 - 60},
            {"outcome": "no_source", "rule": "no_source", "at": None},
            {"outcome": "no_source", "rule": "no_source", "at": T0 - 180},
        ]
        with mock.patch.object(fund, "db", return_value=conn):
            self.assertIsNone(fund._paused())

    def test_two_concurrent_runs_read_same_rows_and_agree_on_paused_or_in_flight(self):
        # While paused, two runs serialized by the x402-fund lock both read the same rows and return identical paused.
        for step in range(3):
            self.insert_run("no_source", "no_source", at=T0 + step * 600)
        self.at(T0 + 1800)
        first = fund.fund()
        second = fund.fund()
        self.assertEqual(first["kind"], "paused")
        self.assertEqual(first, second)
        self.assertEqual(len(self.runs()), 3)

        # At probe time (24h later), if the first run sends a conversion, the second run sees in_flight and spends nothing.
        self.sol_usdc = 1000 * 10**6
        self.at(T0 + 2 * 600 + 86400)
        probe_out = fund.fund()
        self.assertEqual(probe_out["kind"], "sent")
        second_out = fund.fund()
        self.assertEqual(second_out["kind"], "in_flight")
        self.assertEqual(len([m for m in self.core.methods() if m in MOVING]), 1)
