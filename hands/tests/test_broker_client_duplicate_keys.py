"""bin/lib/broker_client.py: an argument or answer naming a key twice."""
import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import broker_client  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_an_argument_that_names_a_key_twice_is_refused_not_sent_at_its_last(self):
        # A plain json load keeps the last duplicate: an intent naming
        # do twice would be sent as its last verb.
        with self.assertRaises(ValueError):
            broker_client._object('{"do": "skip", "do": "post_x", "text": "hi"}')
        self.assertEqual(broker_client._object('{"do": "skip"}'), {"do": "skip"})

if __name__ == "__main__":
    unittest.main()
