"""Regression tests for hands/giveaway/publish.py validation and secret filtering."""

from __future__ import annotations

import math
import re
import sys
import types
import unittest
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]
_LIB = _TESTS.parent / "lib"
for _p in (str(_LIB), str(_TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from giveaway.support import GiveawayCase  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.giveaway import publish, store  # noqa: E402


class PublishSafetyTest(GiveawayCase):
    def test_iso_rejects_bool_non_finite_and_out_of_range(self):
        self.assertIsNone(publish.iso(None))
        for bad in (True, False, math.nan, math.inf, -math.inf, 1e20, 10**400, "2026-01-01"):
            with self.assertRaises(hand.HandError, msg=repr(bad)):
                publish.iso(bad)  # type: ignore[arg-type]

    def test_public_status_and_round_id_reject_invalid_values_and_path_traversal(self):
        self.assertEqual(publish.public_status("void"), "drawn")
        for bad_status in ("bogus", "", None, 123):
            with self.assertRaises(hand.HandError, msg=repr(bad_status)):
                publish.public_status(bad_status)  # type: ignore[arg-type]

        conn = store.db()
        try:
            for bad_id in (0, -1, True, False, "../evil", "1", 1.5):
                with self.assertRaises(hand.HandError, msg=repr(bad_id)):
                    publish.sync(conn, bad_id)  # type: ignore[arg-type]
                with self.assertRaises(hand.HandError, msg=repr(bad_id)):
                    publish._write(self.root, bad_id, "{}", "{}")  # type: ignore[arg-type]
            self.opened()
            with self.assertRaises(hand.HandError) as caught:
                publish.sync(conn, 1, overlay=["bad"])  # type: ignore[arg-type]
            self.assertIn("overlay", str(caught.exception))
        finally:
            conn.close()

    def test_round_json_rejects_missing_seed_slot_and_corrupt_claim_proof(self):
        self.opened()
        conn = store.db()
        try:
            conn.execute("UPDATE giveaway_rounds SET seed_sha256 = ? WHERE id = 1", ("a" * 64,))
            row = store.get(conn, 1)
            with self.assertRaises(hand.HandError):
                publish.round_json(conn, row)
            conn.execute("UPDATE giveaway_rounds SET seed_slot = 100 WHERE id = 1")
            conn.execute(
                "INSERT INTO giveaway_entries (round_id, user_id, handle, post_id, text, created_at, collected_at, updated_at)"
                " VALUES (1, 'u1', 'alice', 'p1', 'hi', 1.0, 1.0, 1.0)"
            )
            eid = conn.execute("SELECT id FROM giveaway_entries WHERE handle = 'alice'").fetchone()[0]
            conn.execute(
                "INSERT INTO giveaway_draws (round_id, entry_id, handle, eligible, reason, position, kind, address, amount_raw, leaf_index, proof)"
                " VALUES (1, ?, 'alice', 1, 'ok', 0, 'random', 'addr1', 100, 0, '{not json')",
                (eid,),
            )
            with self.assertRaises(hand.HandError):
                publish.round_json(conn, store.get(conn, 1))
            conn.execute("UPDATE giveaway_draws SET proof = ? WHERE entry_id = ?", ('{"not": "a list"}', eid))
            with self.assertRaises(hand.HandError):
                publish.round_json(conn, store.get(conn, 1))
            conn.execute("UPDATE giveaway_draws SET proof = '[]', amount_raw = -1 WHERE entry_id = ?", (eid,))
            with self.assertRaises(hand.HandError):
                publish.round_json(conn, store.get(conn, 1))
        finally:
            conn.close()

    def test_check_secrets_ignores_empty_secret_values_and_catches_real_leaks(self):
        fake_receipts = types.SimpleNamespace(
            KEY_SHAPES=re.compile(r"ghp_[A-Za-z0-9]{20,}"),
            secret_values=lambda: ["", None, "super_secret_token_999"],
        )
        publish.check_secrets(fake_receipts, "+normal public content\n")
        with self.assertRaises(hand.Refused):
            publish.check_secrets(fake_receipts, "+leaked super_secret_token_999 here\n")


if __name__ == "__main__":
    unittest.main()
