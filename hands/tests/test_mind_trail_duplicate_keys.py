import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import mind_trail  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_row_that_names_status_twice_is_skipped(self):
        # A plain json load keeps the last duplicate: a refused call
        # naming status twice read as its last, successful outcome.
        rows = list(mind_trail._jsonl(
            '{"path": "/pr", "status": "refused", "status": "ok"}\n'
            '{"path": "/pr", "status": "ok"}\n'))
        self.assertEqual(rows, [{"path": "/pr", "status": "ok"}])

if __name__ == "__main__":
    unittest.main()
