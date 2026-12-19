import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import sqlite3
from teeny_hands.guard import holds  # noqa: E402

class GuardHoldsDuplicateKeyTest(unittest.TestCase):
    def test_a_hold_that_names_post_id_twice_matches_no_item(self):
        # A plain json load keeps the last duplicate, so this context
        # stood for post 2, while SQLite's json_extract reads post 1.
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE guard_holds (id INTEGER, context TEXT, status TEXT,"
                     " direction TEXT, kind TEXT, text TEXT, held_by TEXT,"
                     " category TEXT, reason TEXT)")
        conn.execute("INSERT INTO guard_holds VALUES (1, ?, 'pending', 'inbound',"
                     " 'message', 'words', 'judge', 'unknown', ?)",
                     ('{"surface": "x", "post_id": "1", "post_id": "2"}',
                      "the judge answered in an unreadable shape"))
        got = holds._pending_outage(conn, "message",
                                    {"surface": "x", "post_id": "2"}, "words")
        self.assertIsNone(got)
        row = {"id": 1, "at": 0, "direction": "inbound", "kind": "message",
               "context": '{"surface": "x", "surface": "telegram"}',
               "category": "unknown", "reason": "r", "held_by": "judge",
               "text": "words", "links": None, "status": "pending",
               "decided_at": None, "note": None, "effect": None,
               "rescreened_at": None, "rescreen": None}
        with self.assertRaises(ValueError):
            holds._hold(row)

    def test_an_unreadable_hold_is_skipped_not_fatal(self):
        good = dict(row, id=2, context='{"surface": "x", "post_id": "9"}')
        self.assertEqual([h["id"] for h in holds._holds([row, good])], [2])

if __name__ == "__main__":
    unittest.main()
