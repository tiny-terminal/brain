"""Safety regression tests for hands/lib/teeny_hands/giveaway/chain.py."""
from __future__ import annotations

import unittest
from typing import Any, Mapping

from giveaway.support import address
from teeny_hands import hand
from teeny_hands.giveaway import chain


def _valid_create_plan(**overrides: Any) -> dict[str, Any]:
    plan: dict[str, Any] = {
        "round_id": 1,
        "cluster": "devnet",
        "mint": address(1),
        "decimals": 6,
        "token_program": address(2),
        "program_id": address(3),
        "authority": address(4),
        "merkle_root": "ab" * 32,
        "total_amount": 1_000_000,
        "clawback_ts": 1_800_000_000,
        "leaves": 3,
    }
    plan.update(overrides)
    return plan


def _valid_close_plan(**overrides: Any) -> dict[str, Any]:
    plan: dict[str, Any] = {
        "round_id": 1,
        "cluster": "devnet",
        "mint": address(1),
        "token_program": address(2),
        "program_id": address(3),
        "authority": address(4),
        "distributor": address(5),
        "vault": address(6),
        "distribution_seed": address(7),
    }
    plan.update(overrides)
    return plan


class RecordingChain:
    def __init__(self) -> None:
        self.created: list[Mapping[str, Any]] = []
        self.closed: list[Mapping[str, Any]] = []

    def create_distribution(self, plan: Mapping[str, Any]) -> Mapping[str, Any]:
        self.created.append(plan)
        return {
            "distribution_seed": address(10),
            "distributor": address(11),
            "vault": address(12),
            "txs": {"create": "5" + "K" * 87},
        }

    def close_distribution(self, plan: Mapping[str, Any]) -> Mapping[str, Any]:
        self.closed.append(plan)
        return {"tx": "4" + "Q" * 87}


class GiveawayChain760SafetyTest(unittest.TestCase):
    def tearDown(self) -> None:
        chain.use(None)

    def test_use_rejects_invalid_chain_implementations(self) -> None:
        for bad in ("not-a-chain", object(), 123):
            with self.assertRaises(TypeError):
                chain.use(bad)  # type: ignore[arg-type]

        rec = RecordingChain()
        chain.use(rec)
        got = chain.create_distribution(_valid_create_plan())
        self.assertEqual(len(rec.created), 1)
        self.assertIn("distributor", got)
        got_close = chain.close_distribution(_valid_close_plan())
        self.assertEqual(len(rec.closed), 1)
        self.assertIn("tx", got_close)

    def test_not_ready_refuses_valid_plans_with_chain_not_ready(self) -> None:
        chain.use(chain.NOT_READY)
        with self.assertRaises(hand.Refused) as c1:
            chain.create_distribution(_valid_create_plan())
        self.assertEqual(c1.exception.detail.get("rule"), "chain_not_ready")

        with self.assertRaises(hand.Refused) as c2:
            chain.close_distribution(_valid_close_plan())
        self.assertEqual(c2.exception.detail.get("rule"), "chain_not_ready")

    def test_create_distribution_rejects_malformed_plans_before_dispatch(self) -> None:
        rec = RecordingChain()
        chain.use(rec)
        bad_plans: list[Any] = [
            None,
            [],
            _valid_create_plan(round_id=True),
            _valid_create_plan(round_id=0),
            _valid_create_plan(round_id=2**63),
            _valid_create_plan(cluster="testnet"),
            _valid_create_plan(mint="not-base58!"),
            _valid_create_plan(authority=address(4) + "\n"),
            _valid_create_plan(decimals=True),
            _valid_create_plan(decimals=-1),
            _valid_create_plan(decimals=19),
            _valid_create_plan(merkle_root="ab" * 32 + "\n"),
            _valid_create_plan(merkle_root="zz" * 32),
            _valid_create_plan(total_amount=True),
            _valid_create_plan(total_amount=0),
            _valid_create_plan(total_amount=1 << 64),
            _valid_create_plan(clawback_ts=True),
            _valid_create_plan(clawback_ts=0),
            _valid_create_plan(clawback_ts=2**63),
            _valid_create_plan(leaves=0),
            _valid_create_plan(leaves=True),
        ]
        for bad in bad_plans:
            with self.assertRaises(hand.HandError, msg=repr(bad)):
                chain.create_distribution(bad)
        self.assertEqual(rec.created, [])

    def test_close_distribution_rejects_malformed_plans_before_dispatch(self) -> None:
        rec = RecordingChain()
        chain.use(rec)
        bad_plans: list[Any] = [
            None,
            "bad",
            _valid_close_plan(round_id=False),
            _valid_close_plan(round_id=-1),
            _valid_close_plan(round_id=2**63),
            _valid_close_plan(cluster="localnet"),
            _valid_close_plan(distributor="bad"),
            _valid_close_plan(vault=None),
            _valid_close_plan(distribution_seed=address(7) + "\n"),
        ]
        for bad in bad_plans:
            with self.assertRaises(hand.HandError, msg=repr(bad)):
                chain.close_distribution(bad)
        self.assertEqual(rec.closed, [])


if __name__ == "__main__":
    unittest.main()
