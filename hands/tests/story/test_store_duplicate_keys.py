import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.story import store  # noqa: E402

class StoryStoreDuplicateKeyTest(unittest.TestCase):
    def test_refs_that_name_a_key_twice_are_no_refs(self):
        row = {"id": 1, "storyline": "s", "at": 0, "post_id": "p", "surface": "x",
               "format": "post", "shape": "beat", "text": "words",
               "open_question": None,
               "refs": '[{"ref": "a", "ref": "b"}]'}
        self.assertEqual(store._beat(row)["refs"], [])

if __name__ == "__main__":
    unittest.main()
