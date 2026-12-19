import argparse, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.vps import cli  # noqa: E402

class VpsCliPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        parse = cli._bounded(1, 10**9, "--usd")
        self.assertEqual(parse("5"), 5)
        self.assertEqual(parse("0005"), 5)
        for bad in ("1_0", "+5", " 5", "5 ", "\u0665", "9" * 5000, "0", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                parse(bad)
        with self.assertRaises(SystemExit):
            cli.parser().parse_args(["release", "1_0", "--note", "x"])

    def test_max_usd_is_a_plain_decimal_only(self):
        self.assertEqual(cli._max_usd("0.5"), 0.5)
        self.assertEqual(cli._max_usd("24"), 24.0)
        for bad in ("1_0", "1_0.5", "+5", " 5", "1e2", "nan", "inf", "\u0665",
                    "9" * 5000, "-1", "", "."):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                cli._max_usd(bad)

if __name__ == "__main__":
    unittest.main()
