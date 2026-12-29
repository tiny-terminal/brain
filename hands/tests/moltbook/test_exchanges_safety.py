"""Safety tests for hands/moltbook exchanges (moltbook/exchanges.py)."""

from __future__ import annotations

import json
import warnings

from .support import HOUR, T0, Scratch
from teeny_hands import hand, stimuli
from teeny_hands.moltbook import exchanges, reads, rules


class ExchangesSafetyTest(Scratch):
    def test_days_and_max_results_reject_booleans_negatives_and_non_ints(self):
        for bad_days in (True, False, 0, -5, 1.5, "14", None, float("nan"), float("inf")):
            with self.subTest(days=bad_days), self.assertRaises(hand.HandError):
                exchanges.exchanges(days=bad_days)  # type: ignore[arg-type]

        for bad_max in (True, False, -1, -10, 2.5, "10", None, float("nan"), float("inf")):
            with self.subTest(max_results=bad_max), self.assertRaises(hand.HandError):
                exchanges.exchanges(max_results=bad_max)  # type: ignore[arg-type]

    def test_huge_days_overflow_and_max_results_zero_work_cleanly(self):
        stimuli.add("moltbook", "comment", "c1", "words", who="ironheights",
                    payload={"post_id": "p", "answering_teeny": True}, at=T0 - HOUR)
        # Huge integer days (10**400) previously raised OverflowError in days * rules.DAY
        out = exchanges.exchanges(days=10**400, max_results=10)
        self.assertEqual([a["name"] for a in out["exchanges"]], ["ironheights"])
        self.assertEqual(exchanges.exchanges(days=14, max_results=0)["exchanges"], [])

    def test_corrupt_timestamps_and_null_targets_do_not_crash_or_drop_agent_named_none(self):
        # An agent literally named "none" must not be filtered out by NULL targets,
        # and out-of-range / NaN timestamps in stimuli must not raise OverflowError/ValueError.
        stimuli.add("moltbook", "comment", "c1", "words", who="none",
                    payload={"post_id": "p", "answering_teeny": True}, at=T0 - HOUR)
        conn = stimuli.db()
        try:
            conn.execute(
                "INSERT INTO stimuli (id, surface, kind, ref, who, text, payload, at, status, updated_at)"
                " VALUES ('moltbook:comment:far', 'moltbook', 'comment', 'far', 'futurebot', 'hi',"
                " '{\"answering_teeny\": true}', ?, 'pending', ?)",
                (1e20, T0),
            )
            conn.execute(
                "INSERT INTO stimuli (id, surface, kind, ref, who, text, payload, at, status, updated_at)"
                " VALUES ('moltbook:comment:inf', 'moltbook', 'comment', 'inf', 'infbot', 'hi',"
                " '{\"answering_teeny\": true}', ?, 'pending', ?)",
                (float("inf"), T0),
            )
        finally:
            conn.close()

        out = exchanges.exchanges(days=14, max_results=10)
        names = [a["name"] for a in out["exchanges"]]
        self.assertIn("futurebot", names)
        self.assertIn("none", names)
        self.assertNotIn("infbot", names)
        by_name = {a["name"]: a for a in out["exchanges"]}
        self.assertEqual(by_name["futurebot"]["last_at"], "9999-12-31T23:59:59Z")

    def test_peers_deduplicate_case_insensitively_scrub_surrogates_and_leak_no_connections(self):
        (self.root / "brain").mkdir(exist_ok=True)
        (self.root / reads.PEERS_FILE).write_text("WrenHScott\nwrenhscott\n\n")
        with warnings.catch_warnings(record=True) as caught_warnings:
            warnings.simplefilter("always", ResourceWarning)
            out = exchanges.exchanges()
            kept = exchanges.keep()
        self.assertEqual(out["peers"], ["WrenHScott"])
        self.assertIn("wrenhscott", kept)
        resource_warnings = [w for w in caught_warnings if issubclass(w.category, ResourceWarning)]
        self.assertEqual(resource_warnings, [])
        json.dumps(out, ensure_ascii=False).encode("utf-8")
