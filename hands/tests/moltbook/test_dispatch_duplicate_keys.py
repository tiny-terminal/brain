import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.moltbook import dispatch  # noqa: E402

class MoltbookDispatchDuplicateKeyTest(unittest.TestCase):
    def test_a_last_answer_that_names_a_key_twice_stays_raw(self):
        raw = '{"status": "refused", "status": "sent"}'
        row = {"id": 1, "kind": "post", "status": "pending", "body": "words",
               "last": raw}
        self.assertEqual(dispatch._shown(row)["last"], raw)

if __name__ == "__main__":
    unittest.main()
