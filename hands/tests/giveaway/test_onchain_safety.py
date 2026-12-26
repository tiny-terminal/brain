"""The on-chain step (teeny_hands/giveaway/onchain.py) when the RPC or the
builder answers badly, or the chain moves between two reads: a round's
distribution is never sent twice, and a bad answer is a HandError."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

TESTS = Path(__file__).resolve().parents[1]
for path in (str(TESTS), str(TESTS.parent / "lib")):
    if path not in sys.path:
        sys.path.insert(0, path)

from giveaway import test_chain as base  # noqa: E402 - as a module, so its tests are not collected here
from teeny_hands import hand  # noqa: E402
from teeny_hands.giveaway import onchain  # noqa: E402

VECTORS = base.VECTORS
ADDRESS = VECTORS["distribution"]


class SafetyCase(base.ChainCase):
    def lose(self, call, plan: dict) -> None:
        """An execute that was sent and never came back."""
        self.fake_core.execute_error = "core unreachable"
        self.doubted(call, plan)
        self.fake_core.execute_error = None
        self.fake_core.calls.clear()

    def answering(self, method: str, answer: Any) -> None:
        real = self.rpc
        self.impl.rpc = lambda m, params: answer if m == method else real(m, params)

    def landing_at_the_height_read(self, account: bytes) -> None:
        """The transaction lands after the account read, before the epoch/height read."""
        real = self.rpc

        def rpc(method: str, params: list) -> Any:
            if method == "getEpochInfo":
                real.accounts[ADDRESS] = account
            return real(method, params)

        self.impl.rpc = rpc


class ConfirmTest(SafetyCase):
    def test_an_error_only_processed_is_not_a_failure(self):
        self.rpc.status = {"err": {"InstructionError": [0, "Custom"]}, "confirmationStatus": "processed"}
        self.doubted(self.impl.create_distribution, self.plan())
        self.assertEqual(self.attempts()[0]["state"], "sent")
        # The fork was dropped and it landed after all: the same distribution, nothing sent again.
        self.rpc.accounts[ADDRESS] = base.distribution_bytes(self.plan(), VECTORS["seed_pubkey"])
        self.fake_core.calls.clear()
        self.assertEqual(self.impl.create_distribution(self.plan())["distributor"], ADDRESS)
        self.assertEqual(self.fake_core.calls, [])
        self.assertEqual([a["state"] for a in self.attempts()], ["done"])

    def test_a_processed_error_that_confirms_clean_is_done(self):
        real = self.rpc
        answers = [{"err": {"InstructionError": [0, "Custom"]}, "confirmationStatus": "processed"},
                   {"err": None, "confirmationStatus": "confirmed"}]
        self.impl.rpc = lambda m, p: {"value": [answers.pop(0)]} if m == "getSignatureStatuses" else real(m, p)
        self.assertEqual(self.impl.create_distribution(self.plan())["txs"], {"create": base.SIG})
        self.assertEqual(answers, [])


class SettleTest(SafetyCase):
    def test_a_create_that_lands_between_the_reads_is_not_made_again(self):
        self.lose(self.impl.create_distribution, self.plan())
        self.rpc.height = 251  # past lastValidBlockHeight 250
        self.landing_at_the_height_read(base.distribution_bytes(self.plan(), VECTORS["seed_pubkey"]))
        self.assertEqual(self.impl.create_distribution(self.plan())["distributor"], ADDRESS)
        self.assertEqual(self.fake_core.calls, [])
        self.assertEqual([a["state"] for a in self.attempts()], ["done"])

    def test_a_close_that_lands_between_the_reads_is_recorded(self):
        self.rpc.accounts[ADDRESS] = base.distribution_bytes(self.plan(), VECTORS["seed_pubkey"])
        self.lose(self.impl.close_distribution, self.close_plan())
        self.rpc.height = 251
        self.rpc.signatures = [{"signature": base.CLOSE_SIG, "err": None}]
        self.landing_at_the_height_read(base.distribution_bytes(self.plan(), VECTORS["seed_pubkey"], closed=True))
        self.assertEqual(self.impl.close_distribution(self.close_plan()), {"tx": base.CLOSE_SIG})
        self.assertEqual([a["state"] for a in self.attempts("close")], ["done"])

    def test_an_unreadable_account_answer_is_not_an_absent_account(self):
        self.lose(self.impl.create_distribution, self.plan())
        self.rpc.height = 251
        for answer in (None, [], {}, {"context": {"slot": 1}}):
            with self.subTest(answer=answer):
                self.answering("getAccountInfo", answer)
                with self.assertRaisesRegex(hand.HandError, "unreadably"):
                    self.impl.create_distribution(self.plan())
                self.assertEqual(self.fake_core.calls, [])
        self.assertEqual([a["state"] for a in self.attempts()], ["in_doubt"])

    def test_account_data_that_is_not_base64_is_a_hand_error(self):
        for data in ("abc", "AAA*A", "é"):
            with self.subTest(data=data):
                self.answering("getAccountInfo", {"value": {"data": [data, "base64"]}})
                with self.assertRaisesRegex(hand.HandError, "unreadably"):
                    self.impl.close_distribution(self.close_plan())

    def test_post_expiry_reread_pins_absolute_slot_and_rejects_stale_or_missing_context(self):
        # On Solana absoluteSlot leads blockHeight due to skipped slots (e.g. slot=500 at height=251 > last_valid=250).
        # The second getAccountInfo MUST pass minContextSlot=500 (not 251) and reject both a lagging node at slot=300
        # (above blockHeight 251, but still before expiry slot 500) and any answer omitting context.slot.
        self.lose(self.impl.create_distribution, self.plan())
        self.rpc.height = 251
        self.rpc.slot = 500
        for stale_answer in ({"context": {"slot": 300}, "value": None}, {"value": None}):
            with self.subTest(stale_answer=stale_answer):
                seen_params = []
                orig = self.rpc

                def lagging(method, params):
                    if method == "getAccountInfo":
                        seen_params.append(params)
                        if len(seen_params) >= 2:
                            return stale_answer
                    return orig(method, params)

                self.impl.rpc = lagging
                with self.assertRaisesRegex(hand.HandError, "stale context slot"):
                    self.impl.create_distribution(self.plan())
                self.assertEqual(seen_params[-1][1].get("minContextSlot"), 500)
                self.assertEqual(self.fake_core.calls, [])
        self.assertEqual([a["state"] for a in self.attempts()], ["in_doubt"])


class BuildTest(SafetyCase):
    def test_a_last_valid_height_that_is_not_one_stops_before_the_build(self):
        for height in (True, 0, -1):
            with self.subTest(height=height):
                self.answering("getLatestBlockhash", {"value": {"blockhash": VECTORS["recent_blockhash"],
                                                                "lastValidBlockHeight": height}})
                with self.assertRaisesRegex(hand.HandError, "recent blockhash"):
                    self.impl.create_distribution(self.plan())
                self.assertEqual(self.attempts(), [])

    def test_a_build_that_is_not_an_object_is_a_hand_error(self):
        for stdout in ("[]", "null", '"built"'):
            done = subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")
            with self.subTest(stdout=stdout), mock.patch.object(onchain, "spine_bin", return_value="teeny-core"), \
                    mock.patch.object(onchain.subprocess, "run", return_value=done):
                with self.assertRaisesRegex(hand.HandError, "unreadable"):
                    onchain.spine_build("create", {})


if __name__ == "__main__":
    unittest.main()
