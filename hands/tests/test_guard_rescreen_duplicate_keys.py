import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
from teeny_hands.guard import rescreen  # noqa: E402

class RescreenDuplicateKeyTest(unittest.TestCase):
    def test_a_draft_that_names_title_twice_is_unreadable(self):
        # A plain json load keeps the last duplicate: the first title
        # vanished and only the second would be re-sent.
        held = {"text": '{"title": "first", "title": "second", "body": "x"}'}
        self.assertIsNone(rescreen._fields(held))


if __name__ == "__main__":
    unittest.main()
