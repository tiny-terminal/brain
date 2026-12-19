import argparse, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.x import cli  # noqa: E402

class XCliPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        for parse, good in ((cli._max, "5"), (cli._bounded_scan, "500"),
                            (cli._stories, "5"), (cli._per_peer, "5"),
                            (cli._days, "30"), (cli._checkpoint, "24")):
            self.assertEqual(parse(good), int(good))
            self.assertEqual(parse("000" + good), int(good))
            for bad in ("1_0", "+5", " 5", "5 ", "٥", "9" * 5000, "0", ""):
                with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                    parse(bad)

    def test_hours_are_a_plain_decimal_only(self):
        self.assertEqual(cli._hours("1"), 1.0)
        self.assertEqual(cli._hours("1.5"), 1.5)
        self.assertEqual(cli._reuse("0"), 0.0)
        self.assertEqual(cli._reuse("0.5"), 0.5)
        self.assertEqual(cli._reuse("24"), 24.0)
        for parse in (cli._hours, cli._reuse):
            for bad in ("1_0", "1_0.5", "+5", " 5", "1e1", "nan", "inf",
                        "٥", "9" * 5000, "-1", "", "."):
                with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                    parse(bad)

    def test_ids_are_plain_digits_only(self):
        self.assertEqual(cli._ids("123,456"), ["123", "456"])
        for bad in ("١٢٣", "1_0", "+5"):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad):
                cli._ids(bad)

if __name__ == "__main__":
    unittest.main()
