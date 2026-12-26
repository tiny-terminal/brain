"""Safety tests for hands/lib/teeny_hands/votes.py ballot parsing and self-filtering."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand, votes  # noqa: E402
from teeny_hands.x import mentions as x_mentions  # noqa: E402

T0 = 1_789_369_200.0


class VotesSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("X_BOT_USERNAME=tinyterminal_\n", encoding="utf-8")
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_handles_ending_in_digits_are_not_misread_as_votes(self) -> None:
        for non_vote in ("@alice2 hello!", "@teeny1 nice post", "@myvote2 hi", "@user3"):
            with self.subTest(text=non_vote):
                self.assertIsNone(votes.choice(non_vote, 4))
        self.assertEqual(votes.choice("@tinyterminal_ 3!", 4), 3)
        self.assertEqual(votes.choice("@alice2 @bob1, #2 please", 4), 2)
        self.assertEqual(votes.choice("vote: 1", 3), 1)

    def test_id_only_self_reply_is_excluded_and_same_timestamp_uses_latest_row(self) -> None:
        conn = votes.db()
        try:
            conn.executescript(x_mentions.SCHEMA)
            rows = [
                ("m1", "bot-id-99", "tinyterminal_", "1", T0 + 10),
                ("m2", "bot-id-99", None, "2", T0 + 20),
                ("m3", "voter-1", "alice", "1", T0 + 30),
                ("m4", "voter-1", "alice", "2", T0 + 30),
            ]
            for mid, aid, uname, txt, seen in rows:
                conn.execute(
                    "INSERT INTO x_mentions (id, conversation_id, author_id, author_username, created_at, text, post,"
                    " status, seen_at, updated_at) VALUES (?, 'p100', ?, ?, '2026-09-14', ?, '{}', 'answered', ?, ?)",
                    (mid, aid, uname, txt, seen, seen),
                )
            got = votes.count(
                conn,
                {"post_id": "p100", "options": json.dumps([10, 20]), "opened_at": T0, "closes_at": T0 + 1000},
            )
        finally:
            conn.close()
        self.assertEqual(got["accounts"], 1)
        self.assertEqual(got["winner"], 20)


if __name__ == "__main__":
    unittest.main()
