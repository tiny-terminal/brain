import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import x_replies  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_turn_answer_that_names_skip_then_reply_posts_nothing(self):
        # A plain json load keeps the last duplicate: skip then reply
        # posted the reply as the turn's answer.
        got = x_replies.answer_of('{"skip": "not mine", "reply": "hello"}'
                                  .replace('"reply"', '"skip": "x", "reply"'))
        self.assertIn("skip", got)
        self.assertNotIn("reply", got)

if __name__ == "__main__":
    unittest.main()
