import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.story import runs  # noqa: E402

class StoryRunsDuplicateKeyTest(unittest.TestCase):
    def test_a_pick_record_or_intent_that_names_a_key_twice_is_unreadable(self):
        self.assertIsNone(runs._stored('{"post_id": "1", "post_id": "2"}'))
        intent = runs._intent('{"slot": "a", "slot": "b"}')
        self.assertTrue(intent["truncated"])

if __name__ == "__main__":
    unittest.main()
