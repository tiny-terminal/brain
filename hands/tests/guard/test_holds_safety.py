"""Safety regressions for teeny_hands.guard.holds: non-HTTP(S) link scheme
filtering in allowlist_entry_for, blank/corrupt timestamp handling in
expire_stale, blank item-ID isolation in existing_inbound, and non-empty
allow_link validation."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
for path in (str(TESTS), str(TESTS.parent / "lib")):
    if path not in sys.path:
        sys.path.insert(0, path)

from guard import support  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.guard import holds  # noqa: E402


class AllowlistEntrySafetyTest(unittest.TestCase):
    def test_rejects_non_http_schemes_and_leading_slashes(self):
        for bad in (
            "ftp://files.example.com/a",
            "mailto:user@example.com",
            "javascript:alert(1)",
            "data:text/html,hi",
            "///evil.com",
            "/relative/path",
            "",
            "   ",
            None,
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(holds.allowlist_entry_for(bad))  # type: ignore[arg-type]

    def test_strips_whitespace_and_preserves_host_with_port_and_nested_url_query(self):
        self.assertEqual(holds.allowlist_entry_for("  https://Claim-Tiny.xyz/go  "), "claim-tiny.xyz")
        self.assertEqual(holds.allowlist_entry_for("evil.xyz:8080/claim"), "evil.xyz")
        self.assertEqual(holds.allowlist_entry_for("example.com/redirect?next=https://other.com"), "example.com")


class HoldsStoreSafetyTest(support.Scratch):
    def test_allow_link_rejects_blank_entries(self):
        for bad in ("", "   ", None):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(hand.HandError, "non-empty string"):
                    holds.allow_link(bad, None)  # type: ignore[arg-type]

    def test_existing_inbound_does_not_collide_on_blank_item_ids(self):
        first = holds.record(
            direction="inbound",
            kind="message",
            context={"surface": "x", "post_id": ""},
            category="hate",
            reason="slur",
            by="screen",
            text="same words",
        )
        self.assertIsNotNone(first)
        self.assertIsNone(holds.existing_inbound("message", {"surface": "x", "post_id": ""}, "same words"))
        self.assertIsNone(holds.existing_inbound("message", {"surface": "x", "post_id": "   "}, "same words"))

    def test_expire_stale_keeps_whitespace_and_unparseable_timestamps_and_clamps_future_age(self):
        ws = holds.record(
            direction="outbound",
            kind="link",
            context={"surface": "x"},
            category="links",
            reason="off-list",
            by="links",
            text="https://a.example",
        )
        bad = holds.record(
            direction="outbound",
            kind="link",
            context={"surface": "x"},
            category="links",
            reason="off-list",
            by="links",
            text="https://b.example",
        )
        future = holds.record(
            direction="outbound",
            kind="link",
            context={"surface": "x"},
            category="links",
            reason="off-list",
            by="links",
            text="https://c.example",
        )
        conn = hand.db()
        try:
            conn.execute("UPDATE guard_holds SET at = '   ' WHERE id = ?", (ws["id"],))
            conn.execute("UPDATE guard_holds SET at = '0000-not-a-date' WHERE id = ?", (bad["id"],))
            conn.execute("UPDATE guard_holds SET at = ? WHERE id = ?", (holds.iso(hand.now() + 86400), future["id"]))
            conn.commit()
        finally:
            conn.close()

        out = holds.expire_stale("links", "outbound", 7)
        self.assertEqual(out["expired"], 0)
        self.assertEqual(out["kept"], 3)
        self.assertEqual(out["oldest_kept_days"], 0.0)
        for h in (ws, bad, future):
            self.assertEqual(holds.get(h["id"])["status"], "pending")

    def test_existing_inbound_and_pending_outage_tolerate_malformed_context_rows(self):
        holds.list_holds()
        conn = hand.db()
        try:
            conn.execute(
                "INSERT INTO guard_holds (at, direction, kind, context, category, reason, held_by, text, status)"
                " VALUES (?, 'inbound', 'message', '{not valid json', 'hate', 'slur', 'screen', 'bad words', 'pending')",
                (holds.iso(hand.now()),),
            )
            conn.execute(
                "INSERT INTO guard_holds (at, direction, kind, context, category, reason, held_by, text, status)"
                " VALUES (?, 'inbound', 'message', '{not valid json', 'unknown', 'the judge could not be reached: HTTP 503', 'judge', 'outage words', 'pending')",
                (holds.iso(hand.now()),),
            )
            conn.commit()
        finally:
            conn.close()

        valid_screen = holds.record(
            direction="inbound",
            kind="message",
            context={"surface": "x", "post_id": "42"},
            category="hate",
            reason="slur",
            by="screen",
            text="bad words",
        )
        valid_outage = holds.record(
            direction="inbound",
            kind="message",
            context={"surface": "x", "post_id": "99"},
            category="unknown",
            reason="the judge could not be reached: HTTP 503 (req 1)",
            by="judge",
            text="outage words",
        )

        found = holds.existing_inbound("message", {"surface": "x", "post_id": "42"}, "bad words")
        self.assertIsNotNone(found)
        self.assertEqual(found["id"], valid_screen["id"])

        reused = holds.record(
            direction="inbound",
            kind="message",
            context={"surface": "x", "post_id": "99"},
            category="unknown",
            reason="the judge could not be reached: HTTP 503 (req 2)",
            by="judge",
            text="outage words",
        )
        self.assertEqual(reused["id"], valid_outage["id"])

    def test_expire_stale_rejects_invalid_retry_seconds(self):
        for bad in (True, False, -1, math.nan, math.inf):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(hand.HandError, "retry_seconds"):
                    holds.expire_stale("links", "outbound", 7, retry_seconds=bad)


if __name__ == "__main__":
    unittest.main()
