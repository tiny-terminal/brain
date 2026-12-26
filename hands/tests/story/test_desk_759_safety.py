"""Safety regression tests for teeny_hands.story.desk (Run #759)."""

from __future__ import annotations

import json
import os
from unittest import mock

from story.test_story import HOUR, REPO_SEEDS, StoryScratch, T0, payment
from teeny_hands import hand, stimuli
from teeny_hands.story import desk, store
from teeny_hands.wallet import store as wallet_store


class StoryDeskSafety759Test(StoryScratch):
    def test_ledger_opens_hands_db_when_root_contains_uri_special_chars(self):
        special = self.root / "desk#1?ro%"
        (special / "brain" / "narrative").mkdir(parents=True)
        (special / "brain" / "narrative" / "STORYLINES.toml").write_text(
            REPO_SEEDS.read_text(encoding="utf-8"), encoding="utf-8"
        )
        with mock.patch.dict(os.environ, {"TEENY_ROOT": str(special)}):
            store.seed()
            conn = hand.open_db(wallet_store.SCHEMA)
            payment(conn, "bill", "bill-uri")
            conn.close()
            got = desk.desk(24)
        self.assertEqual([i["source"] for i in got["items"]], ["wallet_payments:1"])

    def test_model_bills_outages_and_health_json_reject_booleans_and_nan(self):
        conn = self.conn(stimuli.SCHEMA)
        conn.execute(
            "INSERT INTO stimuli (id, surface, kind, ref, text, payload, at, status, updated_at)"
            " VALUES ('h1', 'health', 'daily', 'daily:1', 't', ?, ?, 'done', ?)",
            ('{"day": "2026-09-13", "cost": {"usd": true, "calls": 5}}', T0 - HOUR, T0 - HOUR),
        )
        conn.execute(
            "INSERT INTO stimuli (id, surface, kind, ref, text, payload, at, status, updated_at)"
            " VALUES ('h2', 'health', 'daily', 'daily:2', 't', ?, ?, 'done', ?)",
            ('{"day": "2026-09-13", "cost": {"usd": NaN, "calls": 5}}', T0 - HOUR, T0 - HOUR),
        )
        conn.execute(
            "INSERT INTO stimuli (id, surface, kind, ref, text, payload, at, status, updated_at)"
            " VALUES ('h3', 'health', 'recovered', 'outage:1', 't', ?, ?, 'done', ?)",
            ('{"first_failed_at": true, "recovered_at": NaN}', T0 - HOUR, T0 - HOUR),
        )
        conn.close()
        (self.root / "state" / "health.json").write_text('{"failures": 2, "first_failed_at": true}', encoding="utf-8")

        got = desk.desk(24)
        json.dumps(got, allow_nan=False)
        self.assertEqual([i for i in got["items"] if i["kind"] == "model_bill"], [])
        outages = [i for i in got["items"] if i["kind"] == "outage"]
        self.assertEqual(len(outages), 1)
        self.assertNotIn("minutes", outages[0]["what"])
        self.assertNotIn("since", outages[0]["facts"])

    def test_desk_validates_hours_and_due_days(self):
        for bad_hours in (True, False, 0, -5, float("nan"), float("inf")):
            with self.subTest(bad_hours=bad_hours), self.assertRaises(hand.HandError):
                desk.desk(hours=bad_hours)  # type: ignore[arg-type]
        for bad_due in (True, False, 0, -1):
            with self.subTest(bad_due=bad_due), self.assertRaises(hand.HandError):
                desk.desk(hours=24, due_days=bad_due)  # type: ignore[arg-type]
