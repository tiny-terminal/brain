import argparse, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.tasks import cli  # noqa: E402

class TasksCliPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        self.assertEqual(cli._limit("5"), 5)
        self.assertEqual(cli._limit("0005"), 5)
        for bad in ("1_0", "+5", " 5", "5 ", "\u0665", "9" * 5000, "0", "501", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                cli._limit(bad)
        args = cli.parser().parse_args(["resolve", "7", "--by-person", "--note", "done"])
        self.assertEqual(args.id, 7)
        with self.assertRaises(SystemExit):
            cli.parser().parse_args(["resolve", "1_0", "--by-person", "--note", "done"])

if __name__ == "__main__":
    unittest.main()
