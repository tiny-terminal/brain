"""Safety regression tests for teeny_hands.stats.board (#757)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.stats import board  # noqa: E402

T0 = 1_789_369_200.0  # 2026-09-14T07:00:00Z


class StatsBoardSafetyTest(unittest.TestCase):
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

    def test_audience_and_moltbook_daily_skip_malformed_dates_and_non_finite_values(self) -> None:
        conn = hand.db()
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS stats (date TEXT, source TEXT, metric TEXT, value REAL, at REAL)")
            rows = [
                ("d1789369200", "x", "followers", 999.0),
                (None, "x", "followers", 888.0),
                ("2026-09-14", "x", "followers", float("inf")),
                ("2026-09-13", "x", "followers", 100.0),
                ("2026-09-12", "x", "followers", 90.0),
                ("2026-09-14", "moltbook_ledger", "live_posts_24h", float("inf")),
                ("2026-09-14", "moltbook_ledger", "own_thread_unanswered", 2.0),
            ]
            for d, s, m, v in rows:
                conn.execute("INSERT INTO stats (date, source, metric, value, at) VALUES (?, ?, ?, ?, 0)", (d, s, m, v))
        finally:
            conn.close()

        out = board.board()
        # Strict JSON check: no NaN or Infinity leaked.
        json.dumps(out, allow_nan=False)
        self.assertEqual(
            out["audience"],
            [{"metric": "x.followers", "value": 100, "date": "2026-09-13", "d1": 10}],
        )
        self.assertEqual(out["moltbook_daily"], {"date": "2026-09-14", "own_thread_unanswered": 2})

    def test_playbooks_guards_non_list_actions_and_parses_iso_offsets_and_fractions(self) -> None:
        folder = self.root / "state" / "act" / "take"
        folder.mkdir(parents=True, exist_ok=True)
        lines = [
            json.dumps({"at": "2026-09-14T01:00:00Z", "actions": 123}),
            json.dumps({"at": "2026-09-14T01:30:00Z", "actions": {"action": "post", "status": "done"}}),
            json.dumps({"at": "2026-09-14T02:00:00.500+00:00", "actions": [{"action": "post", "status": "done"}]}),
        ]
        (folder / "runs.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

        got = board.playbooks(T0 - 86400.0)
        self.assertEqual(got, [{"playbook": "take", "runs": 3, "posts": 1, "skips": 0, "not_anchored": 0}])

    def test_rank_slices_by_index_and_handles_zero_top_and_board_validates_days(self) -> None:
        dup_a = {"id": "1", "result": 5, "at": 10.0}
        dup_b = {"id": "1", "result": 5, "at": 10.0}
        best, worst = board.rank([dup_a, dup_b], top=1)
        self.assertEqual((len(best), len(worst)), (1, 1))
        self.assertEqual(board.rank([dup_a, dup_b], top=0), ([], []))

        for bad_days in (True, False, 0, -7, 10**9, "7"):
            with self.subTest(bad_days=repr(bad_days)):
                with self.assertRaises(hand.HandError):
                    board.board(days=bad_days)  # type: ignore[arg-type]


    def test_audience_omits_overflowing_infinite_deltas(self) -> None:
        import json as _json
        import sqlite3 as _sqlite3

        conn = _sqlite3.connect(":memory:")
        conn.row_factory = _sqlite3.Row
        try:
            conn.execute("CREATE TABLE stats (date TEXT, source TEXT, metric TEXT, value REAL, at REAL)")
            src, met = board.AUDIENCE[0]
            conn.executemany(
                "INSERT INTO stats VALUES (?, ?, ?, ?, 0)",
                [("2026-09-13", src, met, -1e308), ("2026-09-14", src, met, 1e308)],
            )
            got = board.audience(conn)
        finally:
            conn.close()
        self.assertEqual(len(got), 1)
        self.assertNotIn("d1", got[0])
        _json.dumps(got, allow_nan=False)

if __name__ == "__main__":
    unittest.main()
