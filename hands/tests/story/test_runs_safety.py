"""Safety tests for hands/lib/teeny_hands/story/runs.py."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from teeny_hands import hand
from teeny_hands.story import runs

T0 = 1_789_369_200.0


class StoryRunsSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("DRY_RUN=0\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_record_rejects_non_finite_at_unix_and_sanitizes_bool_overflow_and_surrogates(self) -> None:
        for bad_at in (float("nan"), float("inf"), float("-inf"), 10**400, True, "123"):
            with self.subTest(at_unix=bad_at), self.assertRaises(hand.HandError):
                runs.record({"id": "r1", "at_unix": bad_at, "outcome": "picked"})

        res = runs.record({
            "id": " run-surrogate-\ud800 ",
            "at_unix": T0,
            "outcome": "picked",
            "seed": True,
            "calls": {"total": 1 << 64},
            "secs": float("nan"),
            "reason": "vetoed\ud800here",
            "pick": {"draft": "hello\ud800"},
        })
        self.assertTrue(res["recorded"])
        self.assertEqual(res["id"], "run-surrogate-?")

        got = runs.runs(limit=5, full=True)["runs"]
        self.assertEqual(len(got), 1)
        row = got[0]
        self.assertEqual(row["id"], "run-surrogate-?")
        self.assertIsNone(row["seed"])
        self.assertEqual(row["calls"], 0)
        self.assertIsNone(row["secs"])
        self.assertEqual(row["reason"], "vetoed?here")
        self.assertEqual(row["pick"], {"draft": "hello?"})
        self.assertEqual(row["record"]["reason"], "vetoed?here")
        # ensure returned payload encodes cleanly to strict UTF-8
        json.dumps(got, ensure_ascii=False).encode("utf-8")

        # SQLite i64 overflow in seed is also sanitized rather than crashing
        res2 = runs.record({
            "id": "run-huge-seed",
            "at_unix": T0 + 1,
            "outcome": "empty",
            "seed": 1 << 63,
            "calls": {"total": True},
            "secs": True,
        })
        self.assertTrue(res2["recorded"])
        row2 = runs.runs(limit=1)["runs"][0]
        self.assertIsNone(row2["seed"])
        self.assertEqual(row2["calls"], 0)
        self.assertIsNone(row2["secs"])

    def test_runs_validates_limit_and_tolerates_corrupt_stored_json(self) -> None:
        for bad_limit in (True, False, 0, -5, 1001, 1 << 64, "10"):
            with self.subTest(limit=bad_limit), self.assertRaises(hand.HandError):
                runs.runs(limit=bad_limit)  # type: ignore[arg-type]

        conn = runs.db()
        try:
            with hand.transaction(conn):
                conn.execute(
                    "INSERT INTO studio_runs (id, at, outcome, pick, record) VALUES ('corrupt', ?, 'failed', '{bad', '{bad')",
                    (T0,),
                )
        finally:
            conn.close()
        got = runs.runs(limit=5, full=True)["runs"][0]
        self.assertEqual(got["id"], "corrupt")
        self.assertIsNone(got["pick"])
        self.assertIsNone(got["record"])

    def test_mark_slot_allows_long_25k_posts_refuses_oversize_intent_and_preserves_slot_id_spelling(self) -> None:
        spaced_claim = runs.claim_slot({"slot_id": "2026-12-25:legacy ", "run_id": "r0"})
        self.assertTrue(spaced_claim["claimed"])
        self.assertEqual(spaced_claim["slot_id"], "2026-12-25:legacy ")
        self.assertTrue(runs.mark_slot({"slot_id": "2026-12-25:legacy ", "run_id": "r0", "status": "posted"})["marked"])
        retry_claim = runs.claim_slot({"slot_id": "2026-12-25:legacy ", "run_id": "r0-retry"})
        self.assertFalse(retry_claim["claimed"])
        self.assertEqual(retry_claim["slot"]["status"], "posted")

        claimed = runs.claim_slot({"slot_id": "2026-12-25:morning", "run_id": "r1"})
        self.assertTrue(claimed["claimed"])

        long_post = "x" * 25_000
        self.assertTrue(
            runs.mark_slot({
                "slot_id": "2026-12-25:morning",
                "run_id": "r1",
                "status": "posting",
                "intent": {"text": long_post},
            })["marked"]
        )

        with self.assertRaises(hand.HandError):
            runs.mark_slot({
                "slot_id": "2026-12-25:morning",
                "run_id": "r1",
                "status": "posting",
                "intent": {"text": "x" * (runs.MAX_INTENT_BYTES + 100)},
            })

        marked = runs.mark_slot({
            "slot_id": "2026-12-25:morning",
            "run_id": "r1",
            "status": "posting",
            "intent": {"text": "draft\ud800body"},
        })
        self.assertTrue(marked["marked"])

        # Next slot claim transitions 'posting' -> 'in_doubt' and parses intent cleanly
        next_claim = runs.claim_slot({"slot_id": "2026-12-25:evening", "run_id": "r2"})
        self.assertTrue(next_claim["claimed"])
        self.assertEqual(next_claim["in_doubt"][0]["intent"], {"text": "draft?body"})


if __name__ == "__main__":
    unittest.main()
