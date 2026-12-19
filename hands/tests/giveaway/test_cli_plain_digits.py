import argparse, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.giveaway import cli  # noqa: E402

class GiveawayCliPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        self.assertEqual(cli.parser().parse_args(["status", "7"]).id, 7)
        self.assertIsNone(cli.parser().parse_args(["status"]).id)
        for bad in ("1_0", "+5", "\u0665", "9" * 5000, "0"):
            with self.assertRaises(SystemExit, msg=bad[:20]):
                cli.parser().parse_args(["status", bad])

if __name__ == "__main__":
    unittest.main()
