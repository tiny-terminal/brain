"""bin/lib/lanes_report.py: a ledger row naming a key twice."""
import datetime as dt, sys, tempfile, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import lanes_report  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_row_that_names_total_twice_is_skipped_not_counted_at_its_last_total(self):
        # A plain json load keeps the last duplicate: total 5000 then 1
        # counted as 1, under the 1000 daily cap, with no day over.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "lanes.toml").write_text('[[lane]]\nid = "locked"\ndaily_tokens = 1000\n')
            ledger = root / "lanes"; ledger.mkdir()
            (ledger / "usage-2026-11-28.jsonl").write_text(
                '{"lane": "locked", "session": "s", "total": 5000, "total": 1}\n'
                '{"lane": "locked", "session": "s", "total": 10}\n')
            out = lanes_report.report(root / "lanes.toml", ledger, 1, today=dt.date(2026, 11, 28))
            self.assertEqual((out["lanes"]["locked"]["tokens"], out["lanes"]["locked"]["calls"]), (10, 1))

if __name__ == "__main__":
    unittest.main()
