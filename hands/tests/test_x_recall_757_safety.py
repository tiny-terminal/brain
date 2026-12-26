"""Safety tests for hands/lib/teeny_hands/x/recall.py."""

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

from teeny_hands import hand  # noqa: E402
from teeny_hands.x import recall  # noqa: E402

T0 = 1_789_369_200.0


class XRecallSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\n", encoding="utf-8")
        (self.root / "state").mkdir()
        self.db_path = self.root / "state" / "hands.db"
        conn = sqlite3.connect(self.db_path)
        try:
            conn.executescript("""
                CREATE TABLE x_posts (id TEXT PRIMARY KEY, kind TEXT, text TEXT, created_at REAL, in_reply_to TEXT);
                CREATE TABLE x_mentions (id TEXT PRIMARY KEY, conversation_id TEXT, author_username TEXT, text TEXT, created_at TEXT, seen_at REAL, status TEXT);
                CREATE TABLE x_cache (key TEXT PRIMARY KEY, value TEXT);
            """)
            conn.execute("INSERT INTO x_posts VALUES ('p1', 'post', 'root post', 'nan', NULL)")
            conn.execute("INSERT INTO x_mentions VALUES ('m1', 'p1', 'alice', 'hi one', 'not-iso', 'nan', 'offered')")
            conn.execute("INSERT INTO x_mentions VALUES ('m2', 'p1', 'bob', 'hi two', '2026-09-14T10:00:00Z', ?, 'offered')", (T0 - 60,))
            conn.execute("INSERT INTO x_mentions VALUES ('m3', 'p1', 'ALICE', 'hi newer', '2026-09-14T10:05:00Z', ?, 'offered')", (T0 - 10,))
            conn.execute("INSERT INTO x_cache VALUES ('post:c_deep', '{}')")
            conn.commit()
        finally:
            conn.close()
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_corrupt_nan_timestamps_and_deep_cache_json_do_not_crash_recall(self) -> None:
        got_ans = recall.answering("m1", "alice", {"in_reply_to": "p1"})
        self.assertIn("your post", got_ans or "")
        got_hist = recall.history("alice")
        self.assertTrue(got_hist)
        got_thr = recall.thread("p1")
        self.assertTrue(got_thr)

        with mock.patch("json.loads", side_effect=RecursionError("too deep")) as loads:
            got_deep = recall.answering("m9", "alice", {"in_reply_to": "c_deep"})
        loads.assert_called_once()
        self.assertIsNone(got_deep)

    def test_thread_authors_guards_non_positive_or_bool_most_and_matches_first_case_insensitively(self) -> None:
        self.assertEqual(recall.thread_authors("p1", most=0), [])
        self.assertEqual(recall.thread_authors("p1", most=-1), [])
        self.assertEqual(recall.thread_authors("p1", most=False), [])
        # 'alice' wrote earlier than 'bob', but 'ALICE' in `first` must still prioritize her case-insensitively!
        self.assertEqual(recall.thread_authors("p1", most=3, first={"alice"}), ["ALICE", "bob"])


if __name__ == "__main__":
    unittest.main()
