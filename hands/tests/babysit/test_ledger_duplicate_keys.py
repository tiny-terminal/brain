import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.babysit import ledger  # noqa: E402

class BabysitLedgerDuplicateKeyTest(unittest.TestCase):
    def test_a_detail_or_findings_that_names_a_key_twice_is_unreadable(self):
        self.assertEqual(ledger._detail('{"verdict": "block", "verdict": "ok"}'), {})
        self.assertEqual(ledger._findings('[{"rule": "a", "rule": "b"}]'), [])
        self.assertEqual(ledger._detail('{"verdict": "ok"}'), {"verdict": "ok"})

if __name__ == "__main__":
    unittest.main()
