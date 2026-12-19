import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import cycle_exists  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_an_answer_that_names_exists_twice_is_no_answer(self):
        # A plain json load keeps the last duplicate: no then yes kept
        # the item from being filed on the answer's last word.
        self.assertIsNone(cycle_exists.parse(
            '```json\n{"exists": "no", "exists": "yes"}\n```'))
        self.assertEqual(cycle_exists.parse('{"exists": "no"}'),
                         {"exists": "no"})

if __name__ == "__main__":
    unittest.main()
