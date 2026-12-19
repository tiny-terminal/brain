import argparse, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.stats import cli  # noqa: E402

class StatsCliPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        parse = cli._days
        self.assertEqual(parse("7"), 7)
        self.assertEqual(parse("0007"), 7)
        self.assertEqual(parse("365"), 365)
        for bad in ("1_0", "+5", " 5", "5 ", "\u0665", "9" * 5000, "0", "366", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                parse(bad)

    def test_board_days_is_plain_digits_only(self):
        self.assertEqual(cli._board_days("30"), 30)
        for bad in ("1_0", "+5", " 5", "\u0665", "9" * 5000, "0", "31", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                cli._board_days(bad)

if __name__ == "__main__":
    unittest.main()
