import sys, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands import hand  # noqa: E402
from teeny_hands.wallet import jupiter  # noqa: E402


class _Answer:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.body


def quote(body):
    with mock.patch.object(hand, "setting", lambda name: None), \
            mock.patch.object(jupiter.urllib.request, "urlopen",
                              lambda request, timeout: _Answer(body)):
        return jupiter.quote("in-mint", "out-mint", 100, 50)


class JupiterDuplicateKeyTest(unittest.TestCase):
    def test_a_quote_that_names_a_key_twice_is_unreadable(self):
        # A plain json load keeps the last duplicate: a quote naming
        # outAmount twice read as whichever amount came last, and one
        # naming error twice could end in null and hide the refusal.
        for body in (
            b'{"outAmount": "100", "outAmount": "999999",'
            b' "otherAmountThreshold": "99"}',
            b'{"routePlan": [{"swapInfo": {"outAmount": "1",'
            b' "outAmount": "2"}}]}',
            b'{"error": "bad quote", "error": null, "outAmount": "5"}',
        ):
            with self.subTest(body=body):
                with self.assertRaises(hand.HandError):
                    quote(body)

    def test_a_quote_with_no_repeated_key_still_reads(self):
        got = quote(b'{"outAmount": "100", "otherAmountThreshold": "99"}')
        self.assertEqual(got, {"outAmount": "100",
                               "otherAmountThreshold": "99"})


if __name__ == "__main__":
    unittest.main()
