"""Regression tests for hands/lib/teeny_hands/deliveries/vault.py."""

from __future__ import annotations

import base64
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teeny_hands import hand
from teeny_hands.deliveries import vault


class DeliveriesVaultSafetyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "state").mkdir()
        (root / "secrets").mkdir()
        key = base64.b64encode(os.urandom(32)).decode()
        (root / "secrets" / "deliveries.env").write_text(f"DELIVERIES_KEY={key}\n")
        p1 = mock.patch.object(hand, "root", return_value=root)
        p1.start()
        self.addCleanup(p1.stop)

    def test_number_rejects_bool_float_non_ascii_and_oversized_strings(self):
        self.assertEqual(vault._number(1), 1)
        self.assertEqual(vault._number(" 42 "), 42)
        self.assertEqual(vault._number("000000000000007"), 7)
        self.assertEqual(vault._number("0" * 5000 + "1"), 1)
        for bad in (True, False, 0, -1, 1.9, "1_2", "+1", "\u0661", "9" * 5000, None, []):
            with self.subTest(bad=bad):
                with self.assertRaises(hand.Refused):
                    vault._number(bad)

    def test_address_for_refuses_unlinked_delivery_even_when_job_id_is_none(self):
        conn = vault.db()
        try:
            now = hand.now()
            nonce = os.urandom(12)
            sealed = vault._aead().encrypt(nonce, b"123 Secret St", b"1")
            with hand.transaction(conn):
                conn.execute(
                    "INSERT INTO deliveries (conversation_id, who, what, status, job_id, nonce, sealed, lines, opened_at, sealed_at, updated_at)"
                    " VALUES (?, ?, ?, 'sealed', NULL, ?, ?, 1, ?, ?, ?)",
                    ("conv1", "alice", "sticker", nonce, sealed, now, now, now),
                )
        finally:
            conn.close()

        # Unlinked delivery (job_id IS NULL) must NEVER open for a job dict missing id or with id=None.
        for bad_job in (
            {"status": "hired", "conversation_id": "conv1"},
            {"id": None, "status": "hired", "conversation_id": "conv1"},
            {"id": True, "status": "hired", "conversation_id": "conv1"},
        ):
            with self.subTest(job=bad_job):
                with self.assertRaises(hand.Refused):
                    vault.address_for(1, bad_job)



    def test_address_for_refuses_bool_job_id_even_when_linked_to_job_1(self):
        conn = vault.db()
        try:
            now = hand.now()
            nonce = os.urandom(12)
            sealed = vault._aead().encrypt(nonce, b"456 Linked Ave", b"1")
            with hand.transaction(conn):
                conn.execute(
                    "INSERT INTO deliveries (conversation_id, who, what, status, job_id, nonce, sealed, lines, opened_at, sealed_at, updated_at)"
                    " VALUES (?, ?, ?, 'sealed', 1, ?, ?, 1, ?, ?, ?)",
                    ("conv2", "bob", "book", nonce, sealed, now, now, now),
                )
        finally:
            conn.close()

        # True == 1 in Python; boolean job_id must still be refused even when delivery is linked to job 1.
        with self.assertRaises(hand.Refused):
            vault.address_for(1, {"id": True, "status": "hired", "conversation_id": "conv2"})
        self.assertEqual(
            vault.address_for(1, {"id": 1, "status": "hired", "conversation_id": "conv2"}),
            "456 Linked Ave",
        )


if __name__ == "__main__":
    unittest.main()
