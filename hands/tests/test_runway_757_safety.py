"""Safety regression tests for teeny_hands.runway (#757)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand, runway  # noqa: E402

T0 = 1_789_369_200.0  # 2026-09-14T07:00:00Z


class RunwaySafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("RUNWAY=1\nSAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_tiers_fail_closed_on_nan_inf_empty_and_non_mapping_entries(self) -> None:
        bad_tomls = [
            "[tiers.low]\nbelow_days = nan\n",
            "[tiers.low]\nbelow_days = inf\n",
            "[tiers]\n",
            'tiers = ["bad"]\n',
            "[tiers]\nlow = 10\n",
            "not = [valid toml\n",
        ]
        for idx, raw in enumerate(bad_tomls):
            with self.subTest(idx=idx, raw=repr(raw)):
                path = self.root / f"bad_{idx}.toml"
                path.write_text(raw, encoding="utf-8")
                with self.assertRaises(hand.HandError):
                    runway.tiers(path)

    def test_limits_fails_closed_on_unknown_tier_name_tampered_none_bad_at_and_bad_days(self) -> None:
        state_path = self.root / "state" / "runway.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        corrupt_states = [
            {"at": T0, "days": 5.0, "tier": "renamed_unknown_tier"},
            {"at": T0, "days": 5.0, "tier": None},
            {"at": "corrupt-ts", "days": 100.0, "tier": None},
            {"at": True, "days": 100.0, "tier": None},
            {"at": float("inf"), "days": 100.0, "tier": None},
            {"at": T0, "days": "not-a-number", "tier": "low"},
            {"at": T0, "days": True, "tier": None},
            {"at": T0, "days": -5.0, "tier": None},
        ]
        for state in corrupt_states:
            with self.subTest(state=repr(state)):
                state_path.write_text(json.dumps(state), encoding="utf-8")
                lim = runway.limits()
                self.assertIsNotNone(lim["tier"])
                self.assertIs(lim["media"], False)

    def test_measure_raises_hand_error_on_malformed_wallet_payloads_and_cap_candidates_validates_n(self) -> None:
        bad_balances = [
            None,
            {"usdc": "bad"},
            {"usdc": {"raw": "not-an-int"}},
            {"usdc": {"raw": True}},
            {"usdc": {"raw": -1}},
            {"usdc": {"raw": 100}, "evm": ["not-a-dict"]},
            {"usdc": {"raw": 100}, "evm": {"networks": {"base": None}}},
        ]
        for bal in bad_balances:
            with self.subTest(bal=repr(bal)):
                with mock.patch("teeny_hands.wallet.reads.balance", return_value=bal):
                    with self.assertRaises(hand.HandError):
                        runway.measure()

        for bad_n in (True, False, -1, "2"):
            with self.subTest(bad_n=repr(bad_n)):
                with self.assertRaises(hand.HandError):
                    runway.cap_candidates(bad_n)  # type: ignore[arg-type]


        with mock.patch("teeny_hands.wallet.reads.balance", return_value={"usdc": {"raw": 1_000_000}}), \
             mock.patch("teeny_hands.hand.core", return_value={"totals": {"cost_usd": "not-a-number"}}):
            with self.assertRaises(hand.HandError):
                runway.measure()
            daily_out = runway.daily()
            self.assertIs(daily_out["measured"], False)


if __name__ == "__main__":
    unittest.main()
