import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
from unittest import mock
from teeny_hands import hand  # noqa: E402
from teeny_hands.giveaway import draw  # noqa: E402

class GiveawayDrawDuplicateKeyTest(unittest.TestCase):
    def test_an_answer_that_names_result_twice_is_unreadable(self):
        # A plain json load keeps the last duplicate: the draw seeded
        # from the second blockhash with no sign of the first.
        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False
            def read(self):
                return b'{"result": "first", "result": "second"}'
        with mock.patch.object(draw.hand, "setting", return_value="https://rpc.invalid"), \
                mock.patch.object(draw.urllib.request, "urlopen", return_value=Response()):
            with self.assertRaises(hand.HandError):
                draw._http("getSlot", [])


if __name__ == "__main__":
    unittest.main()
