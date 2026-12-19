import argparse, importlib.util, sys, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("hands_shard_plain_digits", REPO / "bin" / "test" / "hands_shard.py")
hands_shard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hands_shard)

class HandsShardPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        parse = hands_shard._bounded(1, 1000, "--shards")
        self.assertEqual(parse("4"), 4)
        self.assertEqual(parse("0004"), 4)
        for bad in ("1_0", "+4", " 4", "4 ", "\u0664", "9" * 5000, "0", "1001", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                parse(bad)
        with self.assertRaises(SystemExit) as caught:
            hands_shard.main(["--shards", "1_0", "--list"])
        self.assertEqual(caught.exception.code, 2)

if __name__ == "__main__":
    unittest.main()
