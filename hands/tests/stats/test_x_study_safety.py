"""Safety and boundary tests for teeny_hands.stats.x_study."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from x import support  # noqa: F401
from teeny_hands import hand
from teeny_hands.stats import x_study
from teeny_hands.x import metrics as x_metrics
from teeny_hands.x import posting_rules

T0 = 1_789_369_200.0
DAY = 86400.0


class XStudySafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_spread_does_not_duplicate_whole_list_on_most_one_or_accept_bool_or_non_positive(self) -> None:
        items = ["a", "b", "c", "d"]
        self.assertEqual(x_study._spread(items, 1), ["a"])
        self.assertEqual(x_study._spread(items, 2), ["a", "d"])
        self.assertEqual(x_study._spread(items, 3), ["a", "b", "d"])
        self.assertEqual(x_study._spread(items, 0), [])
        self.assertEqual(x_study._spread(items, -2), [])
        self.assertEqual(x_study._spread(items, True), [])

    def test_summary_rejects_bool_and_non_finite_now(self) -> None:
        for bad_now in (True, False, float("nan"), float("inf"), float("-inf")):
            with self.subTest(bad_now=repr(bad_now)):
                with self.assertRaises(ValueError):
                    x_study.summary(now=bad_now)  # type: ignore[arg-type]

    def test_none_or_non_finite_metrics_and_timestamps_do_not_crash_summary_lines(self) -> None:
        payload = {
            "windows": {
                7: [
                    {"id": "1", "kind": "post", "producer": "act\ud800", "format": "take\ud800",
                     "result": 12, "views": None, "at": T0 - DAY, "text": "hello\ud800\x00 world"},
                    {"id": "2", "kind": "post", "producer": None, "format": None,
                     "result": float("nan"), "views": float("inf"), "at": 1e310, "text": "huge ts"},
                    {"id": "3", "kind": "reply", "producer": "beat", "format": None,
                     "result": 3, "views": 50, "at": T0 - DAY, "to": "@Alice\ud800", "text": "r1"},
                    {"id": "4", "kind": "reply", "producer": "beat", "format": None,
                     "result": 4, "views": None, "at": T0 - 2 * DAY, "to": "  @@alice\ud800 ", "text": "r2"},
                ],
                14: [
                    {"id": "1", "kind": "post", "producer": "act\ud800", "format": "take",
                     "result": 12, "views": None, "at": T0 - DAY, "text": "hello\ud800 world"},
                    {"id": "2", "kind": "quote", "producer": None, "format": "gm",
                     "result": 9e310, "views": -9e310, "at": float("nan"), "text": "bad float"},
                ],
            }
        }
        lines = x_study.summary_lines(payload)
        self.assertTrue(lines)
        joined = "\n".join(lines)
        # UTF-8 encodable (no lone surrogates or NUL bytes) and no "@@" or "None views".
        joined.encode("utf-8")
        self.assertNotIn("\x00", joined)
        self.assertNotIn("None views", joined)
        self.assertNotIn("@@", joined)
        self.assertIn("1 regulars (answered on 2+ days): @alice?", joined)

    def test_partial_legacy_tables_non_finite_db_metrics_and_persisted_nul_or_surrogates_are_handled(self) -> None:
        conn = x_metrics.db()
        conn.execute("DROP TABLE IF EXISTS x_mentions")
        conn.execute("CREATE TABLE x_mentions (id TEXT PRIMARY KEY, body TEXT)")
        posting_rules.record_post(conn, "p1", "post", "clean text", created_at=T0 - DAY, format="proof\x00")
        conn.execute("UPDATE x_posts SET text = ? WHERE id = 'p1'", ("stored\x00 text",))
        conn.execute(
            "INSERT INTO x_post_metrics (post_id, checkpoint, at, likes, replies, reposts, quotes, impressions)"
            " VALUES ('p1', 24, ?, 5, 1, 0, 0, ?)",
            (T0, float("inf")),
        )
        posting_rules.record_post(conn, "p2", "post", "second post", created_at=T0 - 2 * DAY, format="proof")
        conn.execute(
            "INSERT INTO x_post_metrics (post_id, checkpoint, at, likes, replies, reposts, quotes, impressions)"
            " VALUES ('p2', 24, ?, 5, ?, ?, 1, 200)",
            (T0, float("inf"), float("nan")),
        )
        conn.commit()
        conn.close()

        got = x_study.summary(now=T0)
        by_id = {w["id"]: w for w in got["windows"][7]}
        self.assertEqual(set(by_id), {"p1", "p2"})
        self.assertIsNone(by_id["p1"]["to"])
        self.assertNotIn("\x00", by_id["p1"]["text"])
        self.assertEqual(by_id["p1"]["text"], "stored text")
        self.assertEqual(by_id["p1"]["format"], "proof")
        self.assertNotIn("views", by_id["p1"])
        self.assertEqual(by_id["p2"]["result"], 6)
        self.assertEqual(by_id["p2"]["views"], 200)

        encoded = json.dumps(got, allow_nan=False, ensure_ascii=False)
        encoded.encode("utf-8")
        self.assertNotIn("\x00", encoded)
        lines = x_study.summary_lines(got)
        self.assertTrue(any("6 eng, 200 views" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
