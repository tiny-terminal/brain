import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
from unittest import mock
from teeny_hands import hand  # noqa: E402
from teeny_hands.x import media  # noqa: E402

class XMediaDuplicateKeyTest(unittest.TestCase):
    def test_a_giphy_answer_that_names_data_twice_is_refused(self):
        # A plain json load keeps the last duplicate: the first GIF
        # vanished and only the second would be attached.
        body = b'{"data": null, "data": {"images": {}}}'
        setting = lambda name, default=None: "key" if name == "GIPHY_API_KEY" else default
        with mock.patch.object(media.hand, "setting", setting), \
                mock.patch.object(media, "_giphy_get", lambda url, limit: (200, body)):
            with self.assertRaises(hand.Refused):
                media.attach_gif(None, "abc")


if __name__ == "__main__":
    unittest.main()
