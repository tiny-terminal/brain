import sys, unittest
from pathlib import Path

EMBRYO = Path(__file__).resolve().parents[2] / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))
import clean  # noqa: E402

class EmbryoSentencesCountTest(unittest.TestCase):
    def test_a_count_below_zero_is_no_sentences(self):
        text = "one. two. three."
        self.assertEqual(clean.sentences(text, -1), "")
        self.assertEqual(clean.sentences(text, -2), "")
        self.assertEqual(clean.sentences(text, 0), "")
        self.assertEqual(clean.sentences(text, 2), "one. two.")
        self.assertEqual(clean.first_sentence(text), "one.")

if __name__ == "__main__":
    unittest.main()
