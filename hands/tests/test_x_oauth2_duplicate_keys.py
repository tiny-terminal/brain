import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
from unittest import mock
from teeny_hands import hand  # noqa: E402
from teeny_hands.x import oauth2  # noqa: E402

class _FakeAead:
    def decrypt(self, nonce, sealed, aad):
        return b'{"access_token": "first", "access_token": "second"}'

class Oauth2DuplicateKeyTest(unittest.TestCase):
    def test_a_sealed_token_that_names_a_key_twice_will_not_open(self):
        # A plain json load keeps the last duplicate: the first token
        # vanished and only the second would be used.
        with mock.patch.object(oauth2, "_aead", lambda: _FakeAead()):
            with self.assertRaises(hand.HandError):
                oauth2._open("token", b"x" * 32)


if __name__ == "__main__":
    unittest.main()
