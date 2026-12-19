import argparse, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.guard import cli  # noqa: E402

class GuardCliPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        self.assertEqual(cli._days("5"), 5)
        self.assertEqual(cli._days("0005"), 5)
        for bad in ("1_0", "+5", " 5", "5 ", "\u0665", "9" * 5000, "0", "366", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                cli._days(bad)
        with self.assertRaises(SystemExit):
            cli.parser().parse_args(["holds", "list", "--limit", "1_0"])
        with self.assertRaises(SystemExit):
            cli.parser().parse_args(["holds", "approve", "1_0"])

    def test_expire_still_refuses_a_non_plain_age(self):
        from teeny_hands import hand
        for bad in ("1_0", "+5", " 5", "\u0665", "9" * 5000):
            args = argparse.Namespace(category="links", direction="outbound",
                                      older_than_days=bad, dry_run=True)
            with self.assertRaises(hand.Refused, msg=bad[:20]):
                cli.expire_run(args, None)

if __name__ == "__main__":
    unittest.main()
