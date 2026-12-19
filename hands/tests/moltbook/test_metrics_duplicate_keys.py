import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import sqlite3
from teeny_hands.moltbook import metrics  # noqa: E402

class MoltbookMetricsDuplicateKeyTest(unittest.TestCase):
    def test_a_detail_that_names_own_post_twice_counts_for_nothing(self):
        conn = sqlite3.connect(":memory:"); conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE moltbook_comments (comment_id TEXT, post_id TEXT,"
                     " detail TEXT, status TEXT, at REAL)")
        conn.execute("CREATE TABLE moltbook_posts (post_id TEXT)")
        conn.execute("INSERT INTO moltbook_comments VALUES ('c1', 'p1', ?, 'posted', 10)",
                     ('{"own_post": false, "own_post": true}',))
        self.assertEqual(metrics._comments_by_target(conn, 0, 20), (1, 0))

if __name__ == "__main__":
    unittest.main()
