import argparse, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.x402 import cli  # noqa: E402

class X402CliPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        parse = cli._bounded(1, 500, "--max")
        self.assertEqual(parse("5"), 5)
        self.assertEqual(parse("0005"), 5)
        for bad in ("1_0", "+5", " 5", "5 ", "\u0665", "9" * 5000, "0", "501", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                parse(bad)

    def test_n_is_plain_digits_only(self):
        import contextlib, io
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.parser().parse_args(["search", "q", "--n", "1_0"])
        args = cli.parser().parse_args(["search", "q", "--n", "10"])
        self.assertEqual(args.n, 10)
        # Range is the handler's: 11 (and a value too wide to convert)
        # still parse, so search/crawl refuse with rule "n" as before.
        self.assertEqual(cli.parser().parse_args(["search", "q", "--n", "11"]).n, 11)
        self.assertGreater(cli.parser().parse_args(["search", "q", "--n", "9" * 5000]).n, 10)

if __name__ == "__main__":
    unittest.main()
