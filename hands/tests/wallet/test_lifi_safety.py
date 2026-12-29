"""Safety regression tests for wallet/lifi.py quote checks."""

from __future__ import annotations

import copy
import json
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

from teeny_hands import hand
from teeny_hands.wallet import caps, lifi

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "lifi"
SOL_OWN = "5vJ9JU1bJJE96FWSJKvHsmmFADCg4gpZQff4P3bkLKi"


@dataclass(frozen=True)
class _Conv:
    from_chain: str
    to_chain: str
    from_asset: str
    to_asset: str
    raw: int


def _caps() -> caps.Caps:
    return caps.Caps(
        cluster="mainnet",
        per_tx_micro=100_000_000,
        per_day_micro=500_000_000,
        recipient_week_micro=500_000_000,
        sol_usd_micro=200_000_000,
        eth_usd_micro=3_000_000_000,
        convert_day_micro=500_000_000,
        convert_loss_bps=300,
    )


def _evm_quote() -> tuple[_Conv, dict]:
    raw = json.loads((FIXTURES / "base_eth_to_usdc_swap.json").read_text())
    tx_req = raw.pop("transactionRequest")
    tx = {"to": tx_req["to"], "data": tx_req["data"], "value": str(int(tx_req["value"], 16))}
    raw.update(tx=tx, provider="lifi")
    conv = _Conv("base", "base", "ETH", "USDC", int(raw["action"]["fromAmount"]))
    return conv, raw


class LifiSafetyTest(unittest.TestCase):
    def test_recipient_bytes_refuses_invalid_solana_and_evm_addresses(self):
        with self.assertRaises(hand.Refused):
            lifi._recipient_bytes("solana", "not-base58-0OIl")
        with self.assertRaises(hand.Refused):
            lifi._recipient_bytes("solana", "1111")
        with self.assertRaises(hand.Refused):
            lifi._recipient_bytes("base", "0x1234")

    def test_zero_input_usd_valuation_cannot_bypass_loss_cap(self):
        conv, q = _evm_quote()
        q["estimate"]["fromAmountUSD"] = "0"
        q["estimate"]["toAmount"] = "1"
        q["estimate"]["toAmountMin"] = "1"
        q["estimate"]["feeCosts"] = []
        q["estimate"]["gasCosts"] = []
        with self.assertRaises(hand.Refused) as caught:
            lifi.check(conv, q, "mainnet", _caps(), q["action"]["fromAddress"], q["action"]["toAddress"])
        self.assertIn("zero", caught.exception.reason)

    def test_huge_usd_exponent_raises_refused_not_overflow(self):
        with self.assertRaises(hand.Refused):
            lifi._usd("1e999999999", "the input")
        with self.assertRaises(hand.Refused):
            lifi._usd("1e25", "the input")

    def test_non_list_fee_or_gas_costs_raises_refused_not_type_error(self):
        conv, q = _evm_quote()
        q1 = copy.deepcopy(q)
        q1["estimate"]["feeCosts"] = 123
        with self.assertRaises(hand.Refused):
            lifi.check(conv, q1, "mainnet", _caps(), q1["action"]["fromAddress"], q1["action"]["toAddress"])
        q2 = copy.deepcopy(q)
        q2["estimate"]["gasCosts"] = {"amountUSD": "0.01"}
        with self.assertRaises(hand.Refused):
            lifi.check(conv, q2, "mainnet", _caps(), q2["action"]["fromAddress"], q2["action"]["toAddress"])

    def test_solana_tx_with_no_signers_raises_refused_not_index_error(self):
        conv = _Conv("solana", "solana", "SOL", "USDC", 1_000_000)
        with mock.patch("teeny_hands.wallet.solana.tx_signers", return_value=[]):
            with self.assertRaises(hand.Refused) as caught:
                lifi._check_solana(conv, {"data": "0x00"}, "mainnet", SOL_OWN, SOL_OWN, 100)
        self.assertIn("no signers", caught.exception.reason)

    def test_solana_sim_rejects_bool_or_negative_token_balance(self):
        conv = _Conv("solana", "solana", "USDC", "SOL", 1_000_000)
        fake_wire = b"\x00" + lifi._recipient_bytes("solana", SOL_OWN)
        for bad_amt in (True, "-5"):
            sim = {
                "value": {
                    "err": None,
                    "accounts": [
                        {"lamports": 1_000_000},
                        {"data": {"parsed": {"info": {"tokenAmount": {"amount": bad_amt}}}}},
                    ],
                }
            }
            with (
                mock.patch("teeny_hands.wallet.solana.tx_signers", return_value=[(SOL_OWN, False)]),
                mock.patch("teeny_hands.wallet.solana.token_accounts", return_value={"ATA1": 1_000_000}),
                mock.patch("teeny_hands.wallet.solana.rpc", side_effect=[{"value": 1_000_000}, sim]),
            ):
                with self.assertRaises(hand.Refused):
                    lifi._check_solana(conv, {"data": "0x" + fake_wire.hex()}, "mainnet", SOL_OWN, SOL_OWN, 100)


if __name__ == "__main__":
    unittest.main()
