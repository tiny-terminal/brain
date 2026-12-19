import sys, tempfile, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
from pathlib import Path as _P
import cycle_check  # noqa: E402

class CycleCheckDuplicateKeyTest(unittest.TestCase):
    def test_an_issue_that_names_state_twice_has_no_state(self):
        # A plain json load keeps the last duplicate: closed, then open
        # read as open.
        pub = cycle_check.GhPublisher(_P("."), gh=lambda args: '{"state": "CLOSED", "state": "OPEN"}')
        self.assertIsNone(pub.issue_state("tiny-terminal/brain", 1))
        with self.assertRaises(ValueError):
            cycle_check.fetch_merges(lambda args: '[{"number": 1, "number": 2}]', 0, 1)
        with tempfile.TemporaryDirectory() as d:
            state = _P(d) / "state.json"
            state.write_text('{"state": "closed", "state": "open"}')
            self.assertEqual(cycle_check.read_json(state, {"state": "unknown"}), {"state": "unknown"})


if __name__ == "__main__":
    unittest.main()
