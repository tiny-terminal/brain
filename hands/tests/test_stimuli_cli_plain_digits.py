import argparse, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from teeny_hands import stimuli_cli as cli  # noqa: E402

class StimuliCliPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        parse = cli._bounded(500, 200_000, "--chars")
        self.assertEqual(parse("500"), 500)
        self.assertEqual(parse("000500"), 500)
        for bad in ("1_0", "+500", " 500", "500 ", "\u0665\u0660\u0660", "9" * 5000, "499", "200001", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad[:20]):
                parse(bad)

if __name__ == "__main__":
    unittest.main()
