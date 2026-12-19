import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
from teeny_hands.moltbook import exchanges  # noqa: E402

class ExchangesDuplicateKeyTest(unittest.TestCase):
    def test_a_payload_that_names_a_key_twice_is_skipped(self):
        # A plain json load keeps the last duplicate: the first author
        # vanished and only the second would count.
        self.assertEqual(exchanges._payload('{"author": "first", "author": "second"}'), {})


if __name__ == "__main__":
    unittest.main()
