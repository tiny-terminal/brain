import argparse, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.rent import cli  # noqa: E402

class RentCliPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        parse = cli._bounded(1, 2**62, "ID")
        self.assertEqual(parse("5"), 5)
        self.assertEqual(parse("0005"), 5)
        for bad in ("1_0", "+5", " 5", "5 ", "\u0665", "9" * 5000, "0", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                parse(bad)
        self.assertEqual(cli.parser().parse_args(["get", "7"]).id, 7)
        with self.assertRaises(SystemExit):
            cli.parser().parse_args(["get", "1_0"])
        self.assertEqual(cli.parser().parse_args(["humans", "--limit", "50"]).limit, 50)
        with self.assertRaises(SystemExit):
            cli.parser().parse_args(["humans", "--limit", "51"])

if __name__ == "__main__":
    unittest.main()
