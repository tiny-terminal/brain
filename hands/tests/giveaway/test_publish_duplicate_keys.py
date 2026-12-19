import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.giveaway import publish  # noqa: E402

class GiveawayPublishDuplicateKeyTest(unittest.TestCase):
    def test_a_claim_proof_that_names_a_key_twice_is_unreadable(self):
        with self.assertRaises(ValueError):
            publish._loads('[{"node": "a", "node": "b"}]')
        self.assertEqual(publish._loads('[{"node": "a"}]'), [{"node": "a"}])
        self.assertEqual(publish._loads("[]"), [])

if __name__ == "__main__":
    unittest.main()
