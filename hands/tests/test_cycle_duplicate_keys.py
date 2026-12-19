import sys, tempfile, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import cycle  # noqa: E402

class CycleDuplicateKeyTest(unittest.TestCase):
    def test_a_plan_that_names_items_twice_is_no_plan(self):
        # A plain json load keeps the last duplicate: the first list of
        # items vanished and only the second was filed.
        self.assertIsNone(cycle.last_json('```json\n{"items": [], "items": [{"title": "x"}]}\n```'))
        self.assertIsNone(cycle.last_json('{"items": []} {"items": [], "items": [1]}'))
        self.assertIsNone(cycle._event('{"type": "result", "type": "error"}'))
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "state.json"
            state.write_text('{"state": "closed", "state": "open"}')
            self.assertEqual(cycle.read_json(state, {"state": "unknown"}), {"state": "unknown"})


if __name__ == "__main__":
    unittest.main()
