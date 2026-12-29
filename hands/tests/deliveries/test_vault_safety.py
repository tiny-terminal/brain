"""Safety and integrity regression tests for teeny_hands.deliveries.vault."""

from __future__ import annotations

import base64
import os
import sqlite3
import stat
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parents[1]
LIB = Path(__file__).resolve().parents[2] / "lib"
for p in (TESTS, LIB):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from rent.support import HOUR, T0, Scratch

from teeny_hands import hand
from teeny_hands.deliveries import vault
from teeny_hands.rent import store as rent_store
from teeny_hands.x import dms

CID = "200-100"
ADDRESS = "123 Maple Street\nSpringfield OR 97477"
DAY = 24 * HOUR


class VaultSafetyCase(Scratch):
    def setUp(self) -> None:
        super().setUp()
        (self.root / "secrets" / vault.KEY_FILE).write_text(
            f"{vault.KEY_NAME}={base64.b64encode(os.urandom(32)).decode()}\n")
        conn = dms.db()
        try:
            with hand.transaction(conn):
                conn.execute(
                    "INSERT INTO x_dm_conversations (conversation_id, participant_id, handle, first_seen, last_inbound_at)"
                    " VALUES (?,?,?,?,?)",
                    (CID, "200", "@alice", T0, T0),
                )
        finally:
            conn.close()

    def make_job(self, status: str = "hired", conversation: str | None = "conv-1") -> int:
        conn = rent_store.db()
        try:
            with hand.transaction(conn):
                number = rent_store.insert(conn, status, "cake", {"title": "cake"}, 2000, 2400)
                rent_store.update(conn, number, conversation_id=conversation, hire_id="h1" if conversation else None)
            return number
        finally:
            conn.close()


class NumberAndPayloadValidationTest(VaultSafetyCase):
    def test_number_rejects_bool_float_unicode_huge_and_int64_overflow(self) -> None:
        for bad in (True, False, 1.0, 1.5, 0, -1, None, [], {}, "٢", "²", "9" * 5000, (1 << 63), str(1 << 63)):
            with self.subTest(bad=repr(bad)[:40]):
                with self.assertRaises(hand.Refused):
                    vault._number(bad)
        self.assertEqual(vault._number(1), 1)
        self.assertEqual(vault._number(" 42 "), 42)
        self.assertEqual(vault._number("0" * 5000 + "7"), 7)
        self.assertEqual(vault._number(str(vault.MAX_SQLITE_INT)), vault.MAX_SQLITE_INT)

    def test_open_link_cancel_reject_non_string_and_unknown_fields(self) -> None:
        with self.assertRaises(hand.Refused):
            vault.open_({"conversation_id": True, "for": "cake"})
        with self.assertRaises(hand.Refused):
            vault.open_({"conversation_id": CID, "for": 123})
        num = vault.open_({"conversation_id": CID, "for": "cake"})["delivery"]
        job = self.make_job()
        with self.assertRaises(hand.Refused):
            vault.link({"delivery": num, "job": job, "extra": 1})
        with self.assertRaises(hand.Refused):
            vault.cancel({"delivery": num, "extra": 1})
        with self.assertRaises(hand.Refused):
            vault.cancel({"delivery": True})
        with self.assertRaises(hand.Refused):
            vault.listing(status=True)  # type: ignore[arg-type]


class PermissionsAndConnectionLeakTest(VaultSafetyCase):
    def test_db_enforces_0600_even_on_preexisting_lax_file(self) -> None:
        target = vault.path()
        target.write_bytes(b"")
        os.chmod(target, 0o644)
        conn = vault.db()
        conn.close()
        self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o600)

    def test_operations_close_every_sqlite_connection(self) -> None:
        opened: list[sqlite3.Connection] = []
        closed: list[sqlite3.Connection] = []
        real_connect = sqlite3.connect

        class TrackedConn(sqlite3.Connection):
            def close(self) -> None:
                closed.append(self)
                super().close()

        def tracking_connect(*args, **kwargs):
            kwargs.setdefault("factory", TrackedConn)
            conn = real_connect(*args, **kwargs)
            opened.append(conn)
            return conn

        job = self.make_job()
        with mock.patch("sqlite3.connect", side_effect=tracking_connect):
            num = vault.open_({"conversation_id": CID, "for": "cake"})["delivery"]
            self.assertEqual(vault.awaiting(CID), num)
            self.assertFalse(vault.taken("ev-1"))
            vault.take(num, ADDRESS, "ev-1")
            self.assertTrue(vault.taken("ev-1"))
            vault.link({"delivery": num, "job": job})
            vault.listing("sealed")
            with mock.patch("sqlite3.connect", side_effect=real_connect):
                rconn = rent_store.db()
                job_row = rent_store.row(rconn, job)
                rconn.close()
            self.assertEqual(vault.address_for(num, job_row), ADDRESS)
            vault.sent(num)
            vault.purge()
            vault.cancel({"delivery": num})
        self.assertGreater(len(opened), 0)
        self.assertEqual(len(opened), len(closed))


class TakeExpiryAndReplayTest(VaultSafetyCase):
    def test_take_refuses_expired_ask_without_prior_purge(self) -> None:
        num = vault.open_({"conversation_id": CID, "for": "cake"})["delivery"]
        self.at(T0 + (vault.ASK_HOURS + 1) * HOUR)
        with self.assertRaises(hand.Refused):
            vault.take(num, ADDRESS, "ev-late")
        self.assertEqual(vault.listing()["deliveries"][0]["status"], "cancelled")
        self.assertFalse(vault.taken("ev-late"))

    def test_take_refuses_blank_non_str_and_duplicate_event_id(self) -> None:
        num = vault.open_({"conversation_id": CID, "for": "cake"})["delivery"]
        with self.assertRaises(hand.Refused):
            vault.take(num, None)  # type: ignore[arg-type]
        with self.assertRaises(hand.Refused) as got:
            vault.take(num, "   \n\t  ")
        self.assertEqual(got.exception.detail.get("rule"), "empty_address")
        with self.assertRaises(hand.Refused):
            vault.take(num, ADDRESS, "   ")
        vault.take(num, ADDRESS, "ev-dup")
        num2 = vault.open_({"conversation_id": CID, "for": "another cake"})["delivery"]
        with self.assertRaises(hand.Refused) as dup:
            vault.take(num2, ADDRESS, "ev-dup")
        self.assertEqual(dup.exception.detail.get("rule"), "duplicate_event")

    def test_address_for_rejects_bad_job_or_missing_nonce(self) -> None:
        num = vault.open_({"conversation_id": CID, "for": "cake"})["delivery"]
        vault.take(num, ADDRESS, "ev-n")
        job = self.make_job()
        vault.link({"delivery": num, "job": job})
        with self.assertRaises(hand.Refused):
            vault.address_for(num, None)  # type: ignore[arg-type]
        conn = vault.db()
        try:
            with hand.transaction(conn):
                conn.execute("UPDATE deliveries SET nonce = NULL WHERE id = ?", (num,))
        finally:
            conn.close()
        rconn = rent_store.db()
        try:
            job_row = rent_store.row(rconn, job)
        finally:
            rconn.close()
        with self.assertRaises(hand.Refused):
            vault.address_for(num, job_row)


class PurgeLockAndBatchTest(VaultSafetyCase):
    def test_purge_holds_lock_during_vacuum_and_handles_missing_sealed_at(self) -> None:
        num = vault.open_({"conversation_id": CID, "for": "cake"})["delivery"]
        vault.take(num, ADDRESS, "ev-p")
        job = self.make_job(status="paid")
        vault.link({"delivery": num, "job": job})
        num_null = vault.open_({"conversation_id": CID, "for": "null-date cake"})["delivery"]
        vault.take(num_null, ADDRESS, "ev-p2")
        conn = vault.db()
        try:
            with hand.transaction(conn):
                conn.execute("UPDATE deliveries SET sealed_at = NULL WHERE id = ?", (num_null,))
        finally:
            conn.close()
        events: list[str] = []
        real_lock = hand.lock
        real_db = vault.db

        class SpyConn:
            def __init__(self, inner: sqlite3.Connection) -> None:
                self._inner = inner

            def execute(self, sql: str, *args, **kwargs):
                if sql.strip().upper() == "VACUUM":
                    events.append("vacuum")
                return self._inner.execute(sql, *args, **kwargs)

            def __getattr__(self, name: str):
                return getattr(self._inner, name)

        from contextlib import contextmanager

        @contextmanager
        def spy_lock(name: str):
            events.append(f"enter:{name}")
            with real_lock(name):
                yield
            events.append(f"exit:{name}")

        with mock.patch.object(hand, "lock", side_effect=spy_lock), \
             mock.patch.object(vault, "db", side_effect=lambda: SpyConn(real_db())):
            res = vault.purge()
        self.assertEqual(res["purged"], 2)
        self.assertEqual(events, ["enter:deliveries", "vacuum", "exit:deliveries"])
        statuses = {d["delivery"]: d["status"] for d in vault.listing()["deliveries"]}
        self.assertEqual(statuses[num], "purged")
        self.assertEqual(statuses[num_null], "purged")

    def test_concurrent_open_and_purge_serialize_under_lock(self) -> None:
        num = vault.open_({"conversation_id": CID, "for": "cake"})["delivery"]
        vault.take(num, ADDRESS, "ev-c")
        job = self.make_job(status="paid")
        vault.link({"delivery": num, "job": job})
        errors: list[BaseException] = []

        def worker_purge() -> None:
            try:
                vault.purge()
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        def worker_open() -> None:
            try:
                vault.open_({"conversation_id": CID, "for": "second cake"})
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        t1 = threading.Thread(target=worker_purge)
        t2 = threading.Thread(target=worker_open)
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)
        self.assertFalse(t1.is_alive())
        self.assertFalse(t2.is_alive())
        self.assertEqual(errors, [])


    def test_db_closes_connection_when_schema_init_fails(self):
        import sqlite3
        from unittest import mock

        closed = []

        class FailingConn:
            def __init__(self, real):
                self._real = real

            def __setattr__(self, name, value):
                if name == "_real":
                    super().__setattr__(name, value)
                else:
                    setattr(self._real, name, value)

            def execute(self, *args, **kwargs):
                raise sqlite3.OperationalError("simulated schema init failure")

            def executescript(self, *args, **kwargs):
                raise sqlite3.OperationalError("simulated schema init failure")

            def close(self):
                closed.append(True)
                self._real.close()

        real_connect = sqlite3.connect

        def fake_connect(*args, **kwargs):
            return FailingConn(real_connect(*args, **kwargs))

        with mock.patch("teeny_hands.deliveries.vault.sqlite3.connect", side_effect=fake_connect):
            with self.assertRaises(sqlite3.OperationalError):
                vault.db()
        self.assertEqual(closed, [True])


if __name__ == "__main__":
    unittest.main()
