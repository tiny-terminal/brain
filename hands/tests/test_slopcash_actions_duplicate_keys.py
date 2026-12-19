import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import tempfile
from teeny_hands import hand  # noqa: E402
from teeny_hands.slopcash import actions  # noqa: E402

class SlopcashActionsDuplicateKeyTest(unittest.TestCase):
    def test_an_edit_that_names_name_twice_is_refused(self):
        # A plain json load keeps the last duplicate: the first name
        # vanished and only the second would be sent.
        with tempfile.TemporaryDirectory() as tmp:
            edit = Path(tmp, "edit.json")
            edit.write_text('{"name": "first", "name": "second"}')
            with self.assertRaises(hand.HandError):
                actions._load(str(edit))


if __name__ == "__main__":
    unittest.main()
