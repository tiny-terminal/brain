import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import sqlite3
from teeny_hands.wallet import accounts  # noqa: E402

class WalletAccountsDuplicateKeyTest(unittest.TestCase):
    def test_a_closed_page_that_names_its_total_twice_is_unreadable(self):
        conn = sqlite3.connect(":memory:"); conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE wallet_accounts (week TEXT, page TEXT)")
        conn.execute("INSERT INTO wallet_accounts VALUES ('2026-W50', ?)",
                     ('{"total_cents": 100, "total_cents": 999}',))
        with self.assertRaises(ValueError):
            accounts.closed_pages(conn)

if __name__ == "__main__":
    unittest.main()
