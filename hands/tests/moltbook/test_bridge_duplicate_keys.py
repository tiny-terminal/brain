import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import sqlite3
from unittest import mock
from teeny_hands.moltbook import bridge  # noqa: E402

class MoltbookBridgeDuplicateKeyTest(unittest.TestCase):
    def test_a_comment_that_names_post_id_twice_is_not_heard(self):
        # A plain json load keeps the last duplicate: the comment was
        # filed under the second post, not the one it was heard on.
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE stimuli (ref TEXT, who TEXT, text TEXT,"
                     " payload TEXT, at REAL, surface TEXT, kind TEXT)")
        conn.execute("INSERT INTO stimuli VALUES ('c1', 'ana', ?, ?, 10,"
                     " 'moltbook', 'comment')",
                     ("x" * 90, '{"post_id": "theirs", "post_id": "mine"}'))
        with mock.patch.object(bridge.stimuli, "db", lambda: conn):
            self.assertEqual(bridge._heard(0, "me"), {})

if __name__ == "__main__":
    unittest.main()
