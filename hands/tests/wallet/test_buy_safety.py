"""What buy-tiny does with an answer it cannot trust: a transaction whose
signers or sender the RPC leaves out never counts as earned, a page the RPC
repeats ends, a reference quote for another amount measures nothing, and a
core whose answer is cut short is in the ledger as what it is. The core, the
chain and Jupiter are faked (support.py, test_buy.py)."""

from __future__ import annotations

import http.client
import json
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

TESTS = Path(__file__).resolve().parents[1]
for entry in (TESTS.parent / "lib", TESTS):  # run by path, neither is on sys.path yet
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from teeny_hands import hand  # noqa: E402
from teeny_hands.wallet import buy, caps, solana, store  # noqa: E402
from wallet.support import DAY, HOUR, OWN, STRANGER, T0, TINY, USDC_MAINNET, Scratch  # noqa: E402
from wallet.test_buy import RATE, SIG, TEAM, USDC_ACCOUNT, FakeJupiter, good_quote, inflow, parsed  # noqa: E402

HELD = 1000 * 10**6
AMOUNT = 10 * 10**6


def broken_answers() -> tuple[Exception, ...]:
    """What hand.core and solana.rpc let through when an answer is cut short,
    is not JSON, or is JSON but no object."""
    return (http.client.IncompleteRead(b'{"jsonrpc"'), json.JSONDecodeError("Expecting value", "<html>", 0),
            AttributeError("'list' object has no attribute 'get'"))


class EarnedTest(unittest.TestCase):
    """earned_since against an RPC answered from a table."""

    def earned(self, *pairs: tuple[dict[str, Any], dict[str, Any]], pages: Any = None) -> dict[str, Any]:
        txs = {entry["signature"]: tx for entry, tx in pairs}
        self.calls: list[str] = []

        def rpc(cluster: str, method: str, params: list[Any]) -> Any:
            self.calls.append(method)
            if method == "getTokenAccountsByOwner":
                return {"value": [{"pubkey": USDC_ACCOUNT, "account": parsed(HELD, USDC_MAINNET)}]}
            if method == "getSignaturesForAddress":
                return pages(params) if pages else [entry for entry, _ in pairs]
            return txs[params[0]]

        with mock.patch.object(solana, "rpc", rpc):
            return buy.earned_since("mainnet", OWN, USDC_MAINNET, T0 - DAY, frozenset({TEAM}))

    def test_a_transaction_that_shows_no_signer_is_never_earned(self):
        # The `json` encoding: accountKeys are plain strings, so a team or own signature is not seen.
        entry, tx = inflow("team-signed", T0 - HOUR, 500 * 10**6, signers=(TEAM,))
        keys = [key["pubkey"] for key in tx["transaction"]["message"]["accountKeys"]]
        for message in ({"accountKeys": keys}, {"accountKeys": None}, {}, None, "gibberish"):
            with self.subTest(message=message):
                tx["transaction"] = {"message": message}
                with self.assertRaises(hand.HandError) as caught:
                    self.earned((entry, tx))
                self.assertIn("signers it could not read", str(caught.exception))

    def test_a_sender_the_rpc_does_not_name_is_never_earned(self):
        unnamed = inflow("unnamed", T0 - HOUR, 500 * 10**6)
        del unnamed[1]["meta"]["preTokenBalances"][0]["owner"], unnamed[1]["meta"]["postTokenBalances"][0]["owner"]
        got = self.earned(unnamed, inflow("named", T0 - HOUR, 4 * 10**6))
        self.assertEqual((got["micro"], got["transactions"]), (4 * 10**6, 1))

    def test_an_unnamed_credit_cannot_offset_an_unnamed_sender_debit(self):
        mixed = inflow("mixed-unnamed", T0 - HOUR, 500 * 10**6)
        meta = mixed[1]["meta"]
        meta["preTokenBalances"][0]["accountIndex"] = 0
        meta["postTokenBalances"][0]["accountIndex"] = 0
        del meta["preTokenBalances"][0]["owner"], meta["postTokenBalances"][0]["owner"]
        meta["preTokenBalances"].append({"accountIndex": 9, "mint": USDC_MAINNET, "uiTokenAmount": {"amount": "0"}})
        meta["postTokenBalances"].append({"accountIndex": 9, "mint": USDC_MAINNET, "uiTokenAmount": {"amount": str(600 * 10**6)}})
        got = self.earned(mixed, inflow("named", T0 - HOUR, 4 * 10**6))
        self.assertEqual((got["micro"], got["transactions"]), (4 * 10**6, 1))

    def test_a_page_that_repeats_for_ever_ends_and_is_said_to_be_cut(self):
        failed = [{"signature": f"failed-{i}", "err": {"InstructionError": [0, "Custom"]}, "blockTime": int(T0 - HOUR)} for i in range(buy.PAGE)]

        def pages(params: list[Any]) -> list[dict[str, Any]]:
            self.assertLessEqual(self.calls.count("getSignaturesForAddress"), buy.MAX_PAGES, "the reads never end")
            return failed

        got = self.earned(pages=pages)
        self.assertEqual((got["micro"], got["truncated"]), (0, True))
        self.assertEqual(self.calls.count("getSignaturesForAddress"), buy.MAX_PAGES)

    def test_a_short_last_page_is_not_said_to_be_cut(self):
        got = self.earned(inflow("in-1", T0 - HOUR, 4 * 10**6))
        self.assertEqual((got["micro"], got["truncated"]), (4 * 10**6, False))

    def test_a_transaction_with_any_unreadable_signer_is_rejected(self):
        entry, tx = inflow("partial-signer", T0 - HOUR, 500 * 10**6, signers=(STRANGER,))
        tx["transaction"]["message"]["accountKeys"].append({"pubkey": None, "signer": True})
        with self.assertRaises(hand.HandError) as caught:
            self.earned((entry, tx))
        self.assertIn("signers it could not read", str(caught.exception))

    def test_max_pages_caps_one_account_without_skipping_later_accounts(self):
        acct_a, acct_b = f"{USDC_ACCOUNT}-a", f"{USDC_ACCOUNT}-b"
        failed = [{"signature": f"failed-{i}", "err": {"InstructionError": [0, "Custom"]}, "blockTime": int(T0 - HOUR)} for i in range(buy.PAGE)]
        good_entry, good_tx = inflow("in-b", T0 - HOUR, 4 * 10**6)
        sig_calls: dict[str, int] = {acct_a: 0, acct_b: 0}

        def rpc(cluster: str, method: str, params: list[Any]) -> Any:
            if method == "getTokenAccountsByOwner":
                return {"value": [
                    {"pubkey": acct_a, "account": parsed(HELD, USDC_MAINNET)},
                    {"pubkey": acct_b, "account": parsed(HELD, USDC_MAINNET)},
                ]}
            if method == "getSignaturesForAddress":
                acct = params[0]
                sig_calls[acct] += 1
                return failed if acct == acct_a else [good_entry]
            return good_tx

        with mock.patch.object(solana, "rpc", rpc):
            got = buy.earned_since("mainnet", OWN, USDC_MAINNET, T0 - DAY, frozenset({TEAM}))
        self.assertEqual((got["micro"], got["transactions"], got["truncated"]), (4 * 10**6, 1, True))
        self.assertEqual(sig_calls, {acct_a: buy.MAX_PAGES, acct_b: 1})

    def test_max_inflow_txs_stops_every_later_account(self):
        acct_a, acct_b = f"{USDC_ACCOUNT}-a", f"{USDC_ACCOUNT}-b"
        _, tx = inflow("in-a", T0 - HOUR, 10**6)
        asked: list[str] = []

        def rpc(cluster: str, method: str, params: list[Any]) -> Any:
            if method == "getTokenAccountsByOwner":
                return {"value": [{"pubkey": acct, "account": parsed(HELD, USDC_MAINNET)} for acct in (acct_a, acct_b)]}
            if method == "getSignaturesForAddress":
                asked.append(params[0])
                return [{"signature": f"in-{len(asked)}-{i}", "err": None, "blockTime": int(T0 - HOUR)} for i in range(buy.PAGE)]
            return tx

        with mock.patch.object(solana, "rpc", rpc):
            got = buy.earned_since("mainnet", OWN, USDC_MAINNET, T0 - DAY, frozenset({TEAM}))
        self.assertEqual((got["transactions"], got["truncated"]), (buy.MAX_INFLOW_TXS, True))
        # The page past the limit is the last one read, for any account.
        self.assertEqual(asked, [acct_a] * (buy.MAX_INFLOW_TXS // buy.PAGE + 1))


class QuoteTest(unittest.TestCase):
    CONFIG = buy.BuyConfig(share=buy.SHARE_MAX, per_day_micro=1, per_buy_micro=1, min_micro=1, slippage_bps=50, impact_bps=50, team=frozenset())

    def refused(self, rule: str, **overrides: Any) -> str:
        query = {"inputMint": USDC_MAINNET, "outputMint": TINY, "amount": str(AMOUNT), "slippageBps": "50"}
        with self.assertRaises(hand.Refused) as caught:
            buy.check_quote(good_quote(query, **overrides), AMOUNT, USDC_MAINNET, self.CONFIG, [])
        self.assertEqual(caught.exception.detail["rule"], rule, caught.exception.reason)
        return caught.exception.reason

    def test_a_price_impact_no_decimal_can_scale_is_refused_by_its_rule(self):
        for impact in ("1e2000000", "-1e2000000", "1e999999", "-1e999999", "1e5000", "1.01", "NaN", "Infinity"):
            with self.subTest(impact=impact):
                self.refused("price_impact", priceImpactPct=impact)

    def test_an_amount_is_ascii_digits_only(self):
        for amount in ("30_000_000_000", " 30000000000", "+30000000000", "٣٠٠٠٠٠٠٠٠٠٠", "9" * 5000, "", None, True, 3e10):
            with self.subTest(amount=amount):
                self.assertIn("no readable outAmount", self.refused("quote", outAmount=amount))
        self.assertIn("outAmount is negative", self.refused("quote", outAmount="-5"))
        self.assertIn("outAmount is above u64", self.refused("quote", outAmount=str(buy.MAX_RAW + 1)))


class SettingsTest(Scratch):
    def test_a_cap_no_decimal_can_scale_is_over_its_ceiling(self):
        env = {"TINY_BUY_MAX_USDC_PER_DAY": "1e999999"}
        with self.assertRaises(caps.CapsError) as caught:
            buy._usd(env, "TINY_BUY_MAX_USDC_PER_DAY", buy.CEIL_PER_DAY_USD)
        self.assertIn("above its ceiling of 100", str(caught.exception))


class SendTest(Scratch):
    """buy_tiny with one thing broken on the way out."""

    settings = {
        "WALLET_CLUSTER": "mainnet",
        "TINY_BUY": "1",
        "TINY_BUY_SHARE": "0.5",
        "TINY_BUY_MAX_USDC_PER_DAY": "20",
        "TINY_BUY_MAX_USDC_PER_BUY": "10",
        "TINY_BUY_TEAM_ADDRESSES": TEAM,
    }

    def setUp(self) -> None:
        self.jupiter = FakeJupiter()
        self.addCleanup(self.jupiter.close)
        self.settings = {**self.settings, "JUPITER_QUOTE_URL": self.jupiter.url}
        super().setUp()
        entry, tx = inflow("in-1", T0 - HOUR, 30 * 10**6, sender=STRANGER)
        self.chain.answers.update({
            "getTokenAccountsByOwner": lambda p: {"value": [{"pubkey": USDC_ACCOUNT, "account": parsed(HELD, USDC_MAINNET)}]
                                                  if p[1]["mint"] == USDC_MAINNET else []},
            "getSignaturesForAddress": [entry],
            "getTransaction": tx,
            "simulateTransaction": {"value": {"err": None, "accounts": [parsed(HELD - AMOUNT, USDC_MAINNET)]}},
        })
        self.core.answers.update({
            "openhuman.cost_report": {"totals": {"cost_usd": 0.0, "calls": 0}},
            "openhuman.x402_list_payments": {"payments": []},
            "openhuman.web3_swap_quote": self.prepared,
            "openhuman.web3_swap_execute": lambda p: {"transactionHash": SIG},
        })

    def prepared(self, params: dict[str, Any]) -> dict[str, Any]:
        out = int(params["tokenInAmount"]) * RATE
        return {"quoteId": "swap-q-1", "kind": "swap", "quote": {
            "tokenIn": {"address": params["tokenIn"], "amount": params["tokenInAmount"]},
            "tokenOut": {"address": params["tokenOut"], "amount": str(out), "minAmount": str(out * 9950 // 10_000)},
            "tx": {"data": "0x" + "ab" * 64}}}

    def core_that_breaks(self, method: str, error: Exception) -> Any:
        """The fake core, except that hand.core raises `error` on `method`."""
        def core(name: str, params: Any = None, timeout: float = 300.0) -> Any:
            if name == method:
                raise error
            return hand.core(name, params, timeout=timeout)
        return core

    def last(self) -> dict[str, Any]:
        conn = store.db()
        try:
            return dict(conn.execute("SELECT * FROM wallet_tiny_buys ORDER BY id DESC LIMIT 1").fetchone())
        finally:
            conn.close()

    def counted(self) -> int:
        conn = store.db()
        try:
            return store.bought_since(conn, T0 - DAY)
        finally:
            conn.close()

    def test_the_fakes_let_a_buy_through(self):
        self.assertEqual(buy.buy_tiny()["bought"]["signature"], SIG)

    def test_a_reference_quote_for_another_amount_is_refused(self):
        # Its rate is read against the amount asked for: less in for the same out, and any impact is hidden.
        def answer(query: dict[str, str], **wrong: Any) -> dict[str, Any]:
            return good_quote(query) if query["amount"] == str(AMOUNT) else good_quote(query, **wrong)

        for wrong in ({"inAmount": "10000"}, {"swapMode": "ExactOut"}):
            with self.subTest(wrong=wrong):
                self.jupiter.answer = lambda query, wrong=wrong: answer(query, **wrong)
                with self.assertRaises(hand.Refused) as caught:
                    buy.buy_tiny()
                self.assertEqual(caught.exception.detail["rule"], "direction")
                self.assertIn("reference quote is not for exactly", caught.exception.reason)
        self.assertNotIn("openhuman.web3_swap_quote", self.core.methods())

    def test_a_prepare_answered_unreadably_is_a_failure_and_counts_for_nothing(self):
        for error in broken_answers():
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(hand.HandError) as caught:
                    buy.buy_tiny(core=self.core_that_breaks("web3_swap_quote", error))
                self.assertIn("could not prepare the swap", str(caught.exception))
                self.assertEqual((self.last()["status"], self.counted()), ("failed", 0))
        # Nothing moved, so the money earned before is still there to buy with.
        self.assertEqual(buy.buy_tiny()["bought"]["usd"], "10.00")

    def test_a_simulation_that_breaks_is_never_signed(self):
        for error in broken_answers():
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(buy, "simulate", side_effect=error), self.assertRaises(hand.Refused) as caught:
                    buy.buy_tiny()
                self.assertEqual(caught.exception.detail["rule"], "simulate")
                self.assertEqual((self.last()["status"], self.counted()), ("failed", 0))
        self.assertNotIn("openhuman.web3_swap_execute", self.core.methods())

    def test_an_execute_answered_unreadably_is_in_doubt_and_counted(self):
        for n, error in enumerate(broken_answers()[:2], 1):
            with self.subTest(error=type(error).__name__):
                self.chain.answers["getSignaturesForAddress"] = [inflow("in-1", T0 + n * HOUR, 30 * 10**6)[0]]
                self.at(T0 + n * HOUR + 1)
                with self.assertRaises(hand.HandError) as caught:
                    buy.buy_tiny(core=self.core_that_breaks("web3_swap_execute", error))
                self.assertIn("is in doubt", str(caught.exception))
                self.assertEqual((self.last()["status"], self.counted()), ("in_doubt", n * AMOUNT))


if __name__ == "__main__":
    unittest.main()
