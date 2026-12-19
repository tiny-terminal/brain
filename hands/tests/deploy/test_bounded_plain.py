import argparse, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.deploy import cli  # noqa: E402

class BoundedPlainTest(unittest.TestCase):
    def test_a_bounded_deploy_number_is_plain_digits(self):
        parse = cli._bounded(1, 500, "--max")
        self.assertEqual(parse("50"), 50)
        for bad in ("1_0", "+5", " 5", "5 ", "-5", "٥", "9" * 5000, "0", "501", ""):
            with self.assertRaises(argparse.ArgumentTypeError, msg=bad):
                parse(bad)

if __name__ == "__main__":
    unittest.main()
