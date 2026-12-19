import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import sqlite3
from teeny_hands.x import recall  # noqa: E402

class XRecallDuplicateKeyTest(unittest.TestCase):
    def test_a_cached_post_that_names_text_twice_is_no_post(self):
        # A plain json load keeps the last duplicate: the turn was told
        # the second text as what the post said.
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE x_posts (id TEXT, kind TEXT, text TEXT, created_at REAL)")
        conn.execute("CREATE TABLE x_mentions (id TEXT, author_username TEXT, text TEXT, status TEXT)")
        conn.execute("CREATE TABLE x_cache (key TEXT, value TEXT)")
        conn.execute("INSERT INTO x_cache VALUES ('post:9', ?)",
                     ('{"authorUsername": "ana", "text": "first words",'
                      ' "text": "words never posted"}',))
        self.assertIsNone(recall._post(conn, "9"))

if __name__ == "__main__":
    unittest.main()
