"""What a swap or bridge does with a quote that hides a loss, a number no
quote should carry, a wait setting that never ends, and a core whose answer
is cut short: refused before anything is signed, or in the ledger as what it
is. The core and the chain are faked (support.py)."""

from __future__ import annotations

import http.client
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parents[1]
for entry in (TESTS.parent / "lib", TESTS):  # run by path, neither is on sys.path yet
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from teeny_hands import hand  # noqa: E402
from teeny_hands.wallet import caps, chains, convert, lifi, store  # noqa: E402
from wallet.support import OWN, USDC_MAINNET, Scratch, token_accounts  # noqa: E402
from wallet.test_convert import MOVING, NOW_MS, bridge_quote, dapp_call, swap_quote  # noqa: E402
from wallet.test_evm import EVM_OWN, MAINNET, balance_of_call, evm_balances  # noqa: E402

SWAP = {"chain": "base", "from": "ETH", "to": "USDC", "amount": "0.01"}
SWAP_OUT = {"chain": "base", "from": "USDC", "to": "ETH", "amount": "40"}
BRIDGE = {"from_chain": "base", "from": "USDC", "to_chain": "solana", "to": "USDC", "amount": "40"}


def cut_short() -> Exception:
    return http.client.IncompleteRead(b'{"jsonrpc"')


def not_json() -> Exception:
    return json.JSONDecodeError("Expecting value", "<html>", 0)


class ConvertSafetyTest(Scratch):
    settings = {**MAINNET, "WALLET_MAX_CONVERT_PER_DAY_USD": "80", "WALLET_APPROVAL_POLL_SECONDS": "0", "WALLET_CONVERT_PROVIDER": "debridge"}

    def setUp(self):
        super().setUp()
        self.configure(EVM_RPC_URL_BASE=self.chain.url)
        self.core.answers.update({
            "openhuman.wallet_balances": evm_balances(10**18),
            "openhuman.web3_swap_quote": swap_quote,
            "openhuman.web3_bridge_quote": bridge_quote,
            "openhuman.web3_swap_execute": lambda p: {"quoteId": p["quoteId"], "transactionHash": "0xswap"},
            "openhuman.web3_bridge_execute": lambda p: {"quoteId": p["quoteId"], "transactionHash": "0xbridge"},
            "openhuman.web3_dapp_call": dapp_call,
            "openhuman.web3_dapp_execute": lambda p: {"quoteId": p["quoteId"], "transactionHash": "0xapprove"},
            "openhuman.wallet_tx_status": {"chain": "evm", "hash": "0xapprove", "state": "confirmed"},
        })
        self.chain.answers["getTokenAccountsByOwner"] = token_accounts(1000 * 10**6, USDC_MAINNET)
        self.chain.answers["eth_call"] = balance_of_call(500 * 10**6)

    def moved(self):
        return [m for m in self.core.methods() if m in MOVING]

    def refused(self, kind, body, rule):
        with self.assertRaises(hand.Refused) as caught:
            convert.convert(kind, body)
        self.assertEqual(caught.exception.detail.get("rule"), rule, caught.exception.reason)
        self.assertEqual(self.moved(), [], "a refusal must not approve or execute")
        return caught.exception.reason

    def rows(self):
        conn = store.db()
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM wallet_conversions ORDER BY id")]
        finally:
            conn.close()

    def core_that_breaks(self, method, error):
        """The fake core, except that hand.core raises `error` on `method`."""
        def core(name, params=None, timeout=300.0):
            if name == method:
                raise error
            return hand.core(name, params, timeout=timeout)
        return core

    # --- the quote ----------------------------------------------------------------------

    def test_a_swap_minimum_above_its_estimate_is_refused(self):
        # $20 of ETH for $40: scaled by a minimum of twice the estimate it read as $40 back.
        self.core.answers["openhuman.web3_swap_quote"] = lambda p: swap_quote(
            p, out_raw="5000000000000000", min_raw="10000000000000000", usd_out=20.0)
        self.assertIn("minimum output is above", self.refused("swap", SWAP_OUT, "quote"))

    def test_a_bridge_recommending_more_than_it_gives_is_refused(self):
        self.core.answers["openhuman.web3_bridge_quote"] = lambda p: bridge_quote(p, recommended="40000000")
        self.assertIn("minimum output is above", self.refused("bridge", BRIDGE, "quote"))

    def test_an_input_valued_at_nothing_is_refused(self):
        # $40 of ETH for one USDC atom: against an input worth $0 that is no loss at all.
        self.core.answers["openhuman.web3_swap_quote"] = lambda p: swap_quote(p, out_raw="1", usd_in=0)
        self.assertIn("values the input at nothing", self.refused("swap", SWAP, "quote"))

    def test_an_input_lifi_values_at_nothing_is_refused_too(self):
        c = convert.parse("swap", SWAP, "mainnet")
        terms = lifi.Terms(1, 1, 0, 1, 0, None, "tool")
        envelope = {"quoteId": "lq-1", "kind": "swap", "expiresAtMs": NOW_MS + 60_000, "signingChain": "evm", "quote": {}}
        with mock.patch.object(lifi, "check", return_value=terms), self.assertRaises(hand.Refused) as caught:
            convert.check_quote(c, "lifi", envelope, "mainnet", caps.load(hand.secrets()), NOW_MS, EVM_OWN, OWN)
        self.assertIn("LI.FI quote is not usable: it values the input at nothing", caught.exception.reason)

    def test_a_usd_estimate_no_decimal_can_scale_is_refused(self):
        for estimate in ("1e999999", "1e5000", "NaN", "-1", True, None):
            with self.subTest(estimate=estimate), self.assertRaises(hand.Refused) as caught:
                convert._usd(estimate, "the input")
            self.assertEqual(caught.exception.detail["rule"], "quote")
        self.assertEqual(convert._usd(39.9, "the input"), 39_900_000)
        self.assertEqual(convert._usd("0", "the input"), 0)

    def test_a_whole_number_is_ascii_digits_only(self):
        for value in ("40_000_000", " 40", "+40", "٤٠", "4e7", "", "-", "9" * 5000, True, None, 1.5):
            with self.subTest(value=value), self.assertRaises(hand.Refused) as caught:
                convert._int(value, "the input amount")
            self.assertIn("not a whole number", caught.exception.reason)
        with self.assertRaises(hand.Refused) as caught:
            convert._int("-5", "the input amount")
        self.assertIn("is negative", caught.exception.reason)
        self.assertEqual((convert._int("40000000", "x"), convert._int(7, "x")), (40_000_000, 7))
        self.assertEqual(convert._int(str(convert.MAX_RAW), "x"), convert.MAX_RAW)
        with self.assertRaises(hand.Refused) as caught:
            convert._int(str(convert.MAX_RAW + 1), "the output amount")
        self.assertIn("above uint256", caught.exception.reason)

    # --- the amount ---------------------------------------------------------------------

    def test_an_amount_beyond_any_token_is_refused_by_its_rule(self):
        for amount in ("1e999999", "1e5000", "1e70"):
            with self.subTest(amount=amount):
                self.refused("swap", {**SWAP, "amount": amount}, "amount")

    # --- the wait for an approval -------------------------------------------------------

    def test_a_wait_setting_is_bounded_and_a_typo_is_the_default(self):
        for raw, seconds in (("nan", 3.0), ("inf", 3.0), ("soon", 3.0), (None, 3.0), ("-1", 0.0), ("0", 0.0), ("1.5", 1.5), ("1e9", 60.0)):
            with self.subTest(raw=raw):
                self.configure(WALLET_APPROVAL_POLL_SECONDS=raw)
                self.assertEqual(convert._seconds("WALLET_APPROVAL_POLL_SECONDS", 3.0, 60.0), seconds)

    def test_an_approval_that_never_confirms_ends_whatever_the_setting_says(self):
        self.core.answers["openhuman.wallet_tx_status"] = {"chain": "evm", "hash": "0xapprove", "state": "pending"}
        for setting in ("nan", "inf", "later"):
            with self.subTest(setting=setting):
                self.configure(EVM_RPC_URL_BASE=self.chain.url, WALLET_APPROVAL_WAIT_SECONDS=setting, WALLET_MAX_CONVERT_PER_DAY_USD="80")
                clock = iter(range(0, 10**6, 50))
                with mock.patch.object(convert.time, "monotonic", side_effect=lambda: next(clock)), \
                        mock.patch.object(convert.time, "sleep") as sleep, self.assertRaises(hand.HandError) as caught:
                    self.wait_for_the_approval()
                self.assertIn("did not confirm in time", str(caught.exception))
                self.assertLess(sleep.call_count, 5)
                self.assertEqual(self.rows()[-1]["status"], "failed")

    def wait_for_the_approval(self):
        """_approve alone: hand.lock reads the clock the test has replaced."""
        c = convert.parse("bridge", BRIDGE, "mainnet")
        conn = store.db()
        try:
            row_id = store.insert_row(conn, "wallet_conversions", kind="bridge", from_chain="base", from_asset="USDC", amount_raw=str(c.raw),
                                      usd_micro=c.raw, to_chain="solana", to_asset="USDC")
            convert._approve(conn, row_id, c, "debridge", next(iter(chains.DEBRIDGE_EVM_CONTRACTS)), hand.core)
        finally:
            conn.close()

    # --- a core that does not answer in full --------------------------------------------

    def test_an_execute_answered_unreadably_is_in_doubt(self):
        for error in (cut_short(), not_json(), AttributeError("'list' object has no attribute 'get'")):
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(hand.HandError) as caught:
                    convert.convert("swap", {**SWAP, "amount": "0.001"}, core=self.core_that_breaks("web3_swap_execute", error))
                self.assertIn("is in doubt", str(caught.exception))
                self.assertEqual(self.rows()[-1]["status"], "in_doubt")

    def test_an_approval_answered_unreadably_is_a_failure_and_nothing_is_bridged(self):
        for method in ("web3_dapp_call", "web3_dapp_execute"):
            with self.subTest(method=method):
                with self.assertRaises(hand.HandError) as caught:
                    convert.convert("bridge", BRIDGE, core=self.core_that_breaks(method, cut_short()))
                self.assertIn("nothing was swapped", str(caught.exception))
                self.assertEqual(self.rows()[-1]["status"], "failed")
        self.assertNotIn("openhuman.web3_bridge_execute", self.core.methods())

    def test_a_status_answered_unreadably_is_asked_again(self):
        broken = [cut_short(), not_json()]

        def core(name, params=None, timeout=300.0):
            if name == "wallet_tx_status" and broken:
                raise broken.pop()
            return hand.core(name, params, timeout=timeout)

        self.assertEqual(convert.convert("bridge", BRIDGE, core=core)["sent"]["signature"], "0xbridge")
        self.assertEqual(broken, [])

    def test_a_quote_answered_unreadably_is_a_hand_error(self):
        with self.assertRaises(hand.HandError) as caught:
            convert.convert("swap", SWAP, core=self.core_that_breaks("web3_swap_quote", not_json()))
        self.assertIn("deBridge could not quote the swap", str(caught.exception))
        self.assertEqual((self.rows(), self.moved()), ([], []))


    def test_approval_wait_bounds_sleeps_and_subsequent_status_timeouts(self):
        self.configure(
            EVM_RPC_URL_BASE=self.chain.url,
            WALLET_APPROVAL_WAIT_SECONDS="10",
            WALLET_APPROVAL_POLL_SECONDS="6",
            WALLET_MAX_CONVERT_PER_DAY_USD="80",
        )
        now = [100.0]
        sleeps = []
        timeouts = []

        def fake_monotonic():
            return now[0]

        def fake_sleep(secs):
            sleeps.append(secs)
            now[0] += secs

        def core(name, params=None, timeout=300.0):
            if name == "wallet_tx_status":
                timeouts.append(timeout)
                now[0] += 1.0
                return {"state": "pending"}
            return hand.core(name, params, timeout=timeout)

        c = convert.parse("bridge", BRIDGE, "mainnet")
        conn = store.db()
        try:
            row_id = store.insert_row(
                conn, "wallet_conversions", kind="bridge", from_chain="base", from_asset="USDC",
                amount_raw=str(c.raw), usd_micro=c.raw, to_chain="solana", to_asset="USDC",
            )
            with mock.patch.object(convert.time, "monotonic", side_effect=fake_monotonic), \
                    mock.patch.object(convert.time, "sleep", side_effect=fake_sleep), \
                    self.assertRaises(hand.HandError) as caught:
                convert._approve(conn, row_id, c, "lifi", "0x" + "11" * 20, core)
        finally:
            conn.close()
        self.assertIn("did not confirm in time", str(caught.exception))
        # First call at t=100->101 (sleep 6 -> 107), second call at t=107 (timeout bounded to 3.0 -> 108),
        # second sleep bounded to 2.0 -> 110 (deadline), terminates without overshooting 110.
        self.assertEqual(sleeps, [6.0, 2.0])
        self.assertEqual(timeouts, [30.0, 3.0])

    def test_zero_approval_wait_still_checks_status_once(self):
        self.configure(
            EVM_RPC_URL_BASE=self.chain.url,
            WALLET_APPROVAL_WAIT_SECONDS="0",
            WALLET_APPROVAL_POLL_SECONDS="6",
            WALLET_MAX_CONVERT_PER_DAY_USD="80",
        )
        calls = []

        def core(name, params=None, timeout=300.0):
            if name == "wallet_tx_status":
                calls.append(timeout)
                return {"state": "confirmed"}
            return hand.core(name, params, timeout=timeout)

        out = convert.convert("bridge", BRIDGE, core=core)
        self.assertEqual(out["sent"]["signature"], "0xbridge")
        self.assertEqual(calls, [30.0])


if __name__ == "__main__":
    unittest.main()
