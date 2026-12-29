"""Safety regression tests for teeny_hands.people.records (#757)."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand, stimuli  # noqa: E402
from teeny_hands.people import records  # noqa: E402

T0 = 1_789_369_200.0


class PeopleRecordsSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_db_closes_primary_connection_if_stimuli_init_fails(self) -> None:
        fake_conn = mock.MagicMock(spec=sqlite3.Connection)
        with mock.patch.object(hand, "open_db", return_value=fake_conn), \
                mock.patch.object(stimuli, "db", side_effect=sqlite3.OperationalError("locked")):
            with self.assertRaises(sqlite3.OperationalError):
                records.db()
        fake_conn.close.assert_called_once_with()

    def test_promise_rejects_overflowing_hours_and_lone_surrogates(self) -> None:
        stimuli.add("x", "mention", "1", "hello teeny", who="ann", at=T0 - 60)
        bad_bodies = [
            {"surface": "x", "who": "ann", "what": "ship timer", "due_in_hours": 10**400},
            {"surface": "x", "who": "ann", "what": "ship timer", "due_in_hours": -(10**400)},
            {"surface": "x", "who": "ann\ud800", "what": "ship timer", "due_in_hours": 2},
            {"surface": "x", "who": "ann", "what": "ship \ud800 timer", "due_in_hours": 2},
            {"surface": "x", "who": "ann", "what": "ship timer", "due_in_hours": 2, "ref": "x:\udfff"},
        ]
        for body in bad_bodies:
            with self.subTest(body=repr(body)):
                with self.assertRaises(hand.HandError):
                    records.promise(body)

    def test_close_guards_int64_bounds_status_and_surrogate_notes(self) -> None:
        stimuli.add("x", "mention", "1", "hello teeny", who="ann", at=T0 - 60)
        made = records.promise({"surface": "x", "who": "ann", "what": "ship timer", "due_in_hours": 4})
        pid = made["promise"]

        for out_of_range in (2**63, -(2**63) - 1, 10**30, 0, -5):
            with self.subTest(out_of_range=out_of_range):
                with self.assertRaises(hand.Refused) as ctx:
                    records.close({"id": out_of_range}, "kept")
                self.assertEqual(ctx.exception.detail.get("rule"), "unknown")

        for bad_status in ("open", "invalid", ""):
            with self.subTest(bad_status=bad_status):
                with self.assertRaises(hand.HandError):
                    records.close({"id": pid}, bad_status)

        with self.assertRaises(hand.HandError):
            records.close({"id": pid, "note": "bad\ud800note"}, "kept")

        # Promise remains open and cleanly closable afterward.
        closed = records.close({"id": pid, "note": "done"}, "kept")
        self.assertEqual(closed["status"], "kept")

    def test_people_in_guards_non_dict_payloads_unicode_digits_and_int64_promise_refs(self) -> None:
        stimuli.add("x", "mention", "1", "hello teeny", who="ann", at=T0 - 60)
        made = records.promise({"surface": "x", "who": "ann", "what": "ship timer", "due_in_hours": 4})
        batch = [
            None,
            "not-a-mapping",
            {"surface": "self", "kind": "follow_up", "payload": ["list-not-dict"]},
            {"surface": "self", "kind": "follow_up", "payload": "string-not-dict"},
            {"surface": "self", "kind": "follow_up", "payload": {"ref": "promise:²"}},
            {"surface": "self", "kind": "follow_up", "payload": {"ref": "promise:٥"}},
            {"surface": "self", "kind": "follow_up", "payload": {"ref": "promise:" + "9" * 30}},
            {"surface": "self", "kind": "follow_up", "payload": {"ref": "promise:0"}},
            {"surface": "self", "kind": "follow_up", "payload": {"ref": f"promise:{made['promise']}"}},
        ]
        self.assertEqual(records.people_in(batch), [("x", "ann")])  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
