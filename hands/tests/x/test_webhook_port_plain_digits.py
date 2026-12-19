import subprocess, sys, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

class WebhookPortPlainDigitsTest(unittest.TestCase):
    def test_a_numeric_argument_is_plain_digits_only(self):
        for bad in ("1_0", "+3130", " 3130", "\u0663\u0661\u0663\u0660", "0", "65536", "9" * 5000):
            done = subprocess.run([sys.executable, str(REPO / "bin/x-webhook"), "--port", bad],
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 2, bad[:20])
            self.assertIn("--port is 1..65535", done.stderr, bad[:20])
            self.assertLess(len(done.stderr), 2000, bad[:20])

if __name__ == "__main__":
    unittest.main()
