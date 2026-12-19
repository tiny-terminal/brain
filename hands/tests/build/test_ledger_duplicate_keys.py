import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import sqlite3
from teeny_hands.build import ledger  # noqa: E402

class BuildLedgerDuplicateKeyTest(unittest.TestCase):
    def test_a_row_that_names_verified_twice_is_not_read_as_verified(self):
        conn = sqlite3.connect(":memory:"); conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE t (id INTEGER, verified TEXT, rubric TEXT, tests TEXT)")
        conn.execute("INSERT INTO t VALUES (1, ?, NULL, NULL)",
                     ('{"ok": false, "ok": true}',))
        row = ledger._row(conn.execute("SELECT * FROM t").fetchone())
        # Unreadable stays the raw string (the existing not-JSON path),
        # never the last value claiming the build verified.
        self.assertIsInstance(row["verified"], str)

if __name__ == "__main__":
    unittest.main()
