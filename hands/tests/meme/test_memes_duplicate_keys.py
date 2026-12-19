import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from unittest import mock
from teeny_hands.meme import memes  # noqa: E402

class MemeMemesDuplicateKeyTest(unittest.TestCase):
    def test_a_detail_that_names_a_key_twice_is_no_detail(self):
        row = {"detail": '{"layout": "a", "layout": "b"}'}
        with mock.patch.object(memes.assets, "_public", lambda r: {}):
            self.assertIsNone(memes.public(row)["detail"])

if __name__ == "__main__":
    unittest.main()
