"""bin/lib/tick.py: a mind or hand answer naming a key twice."""
import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import tick  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_an_answer_that_names_intents_twice_is_unusable_not_its_last_list(self):
        # A plain raw_decode keeps the last duplicate: intents [] then
        # a post carried the post out as the beat's answer.
        with self.assertRaises(ValueError):
            tick.parse('{"thought": "t", "intents": [], "intents": [{"do": "post_x", "text": "hi"}]}')
        with self.assertRaises(ValueError):
            tick.parse('{"thought": "t", "intents": [{"do": "skip", "do": "post_x", "text": "hi"}]}')
        thought, intents = tick.parse('{"thought": "t", "intents": []}')
        self.assertEqual((thought, intents), ("t", []))

if __name__ == "__main__":
    unittest.main()
