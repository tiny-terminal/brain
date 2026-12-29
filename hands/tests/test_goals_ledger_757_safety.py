"""Safety regression tests for teeny_hands.goals.ledger (#757)."""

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

from teeny_hands import hand  # noqa: E402
from teeny_hands.goals import checks, ledger  # noqa: E402

T0 = 1_789_369_200.0


def _body(**over: object) -> dict:
    out = {
        "instruction": "gain ten followers on X this week",
        "component": "attention",
        "channel": "x",
        "family": "x-followers",
        "deadline_days": 7,
        "check": {"kind": "stats_delta", "params": {"source": "x", "metric": "followers", "at_least": 10}},
    }
    out.update(over)
    return out


class GoalsLedgerSafetyTest(unittest.TestCase):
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

    def test_propose_rejects_lone_surrogates_trailing_newline_family_and_bad_source(self) -> None:
        refused_cases = [
            ("surrogate_instruction", _body(instruction="gain ten followers \ud800 now"), "test"),
            ("surrogate_why", _body(why="because \udfff broken"), "test"),
            ("newline_family", _body(family="x-followers\n"), "test"),
        ]
        for label, payload, src in refused_cases:
            with self.subTest(label=label):
                with self.assertRaises(hand.Refused) as ctx:
                    ledger.propose(payload, source=src)
                self.assertEqual(ctx.exception.detail.get("rule"), "invalid")
                # Refusal message itself must be valid UTF-8 so hand.emit never crashes.
                ctx.exception.reason.encode("utf-8")

        for bad_source in ("src\ud800", 123, ["list"]):
            with self.subTest(bad_source=repr(bad_source)):
                with self.assertRaises((hand.HandError, hand.Refused)):
                    ledger.propose(_body(), source=bad_source)  # type: ignore[arg-type]

        self.assertEqual(ledger.all_goals(), [])

    def test_listing_rejects_bool_zero_and_negative_limits(self) -> None:
        for bad_limit in (True, False, 0, -1, -50, "10", 1.5):
            with self.subTest(bad_limit=repr(bad_limit)):
                with self.assertRaises(hand.HandError):
                    ledger.listing(limit=bad_limit)  # type: ignore[arg-type]

    def test_non_finite_baseline_and_eval_do_not_corrupt_sqlite_or_evidence_json(self) -> None:
        with mock.patch.object(checks, "baseline", return_value=float("nan")):
            out = ledger.propose(_body(), source="test")
        self.assertNotIn("baseline", out)
        conn = ledger.db()
        try:
            row = conn.execute("SELECT baseline, baseline_at FROM goals WHERE id = ?", (out["goal_id"],)).fetchone()
        finally:
            conn.close()
        self.assertIsNone(row["baseline"])
        self.assertIsNone(row["baseline_at"])

        with mock.patch.object(checks, "baseline", return_value=10.0), \
                mock.patch.object(checks, "evaluate", return_value={"passed": True, "evidence": {"rise": float("inf")}}):
            checked = ledger.check()
        self.assertEqual(checked["moved"], [])
        self.assertEqual(len(checked["open"]), 1)
        self.assertIn("unavailable", checked["open"][0]["evidence"])

        conn = ledger.db()
        try:
            raw_ev = conn.execute("SELECT evidence FROM goals WHERE id = ?", (out["goal_id"],)).fetchone()["evidence"]
        finally:
            conn.close()
        parsed = json.loads(raw_ev, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
        self.assertIn("unavailable", parsed)

    def test_corrupt_json_columns_and_non_mapping_world_report_do_not_crash_reads(self) -> None:
        conn = ledger.db()
        try:
            with hand.transaction(conn):
                conn.execute(
                    "INSERT INTO goals (instruction, component, channel, family, check_kind, check_params,"
                    " status, proposed_at, deadline_at, evidence) VALUES (?,?,?,?,?,?, 'open', ?,?,?)",
                    ("corrupt row test goal", "attention", "x", "x-test", "build_shipped", "[]", T0, T0 + 86400, '"bad"'),
                )
        finally:
            conn.close()
        goals = ledger.all_goals()
        self.assertEqual(len(goals), 1)
        self.assertEqual(goals[0]["params"], {})
        self.assertEqual(goals[0]["evidence"], {})

        with mock.patch.object(checks, "world_report", return_value=["not", "a", "dict"]):
            self.assertEqual(ledger.world()["available"], False)


if __name__ == "__main__":
    unittest.main()
