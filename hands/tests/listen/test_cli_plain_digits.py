import argparse, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.listen import cli  # noqa: E402

class ListenCliPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        parse = cli._bounded(1, 20, "--max")
        self.assertEqual(parse("5"), 5)
        self.assertEqual(parse("0005"), 5)
        for bad in ("1_0", "+5", " 5", "5 ", "\u0665", "9" * 5000, "0", "21", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                parse(bad)

    def test_fresh_hours_is_a_plain_decimal_only(self):
        parse = cli._bounded(0, 168, "--fresh-hours", float)
        self.assertEqual(parse("0"), 0.0)
        self.assertEqual(parse("0.5"), 0.5)
        self.assertEqual(parse("20.0"), 20.0)
        self.assertEqual(parse("168"), 168.0)
        for bad in ("1_0", "1_0.5", "+5", " 5", "1e2", "nan", "inf", "\u0665",
                    "9" * 5000, "169", "-1", "", "."):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                parse(bad)

if __name__ == "__main__":
    unittest.main()
