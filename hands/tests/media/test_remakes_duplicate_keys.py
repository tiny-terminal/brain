import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import sqlite3
from teeny_hands.media import remakes  # noqa: E402

class RemakesDuplicateKeyTest(unittest.TestCase):
    def test_a_detail_that_names_n_twice_books_its_cost_to_no_shot(self):
        # A plain json load keeps the last duplicate: shot 1, then shot 2
        # booked the keyframe's cost to shot 2.
        self.assertEqual(remakes._detail({"detail": '{"n": 1, "n": 2}'}), {})
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE media_assets (kind TEXT, source_id INTEGER,"
                     " status TEXT, cost_micro INTEGER, detail TEXT)")
        conn.execute("INSERT INTO media_assets VALUES ('key', 7, 'ok', 500, ?)",
                     ('{"n": 1, "n": 2}',))
        self.assertEqual(remakes._key_paid(conn, 7), {None: 500})

if __name__ == "__main__":
    unittest.main()
