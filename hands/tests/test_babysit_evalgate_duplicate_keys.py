import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import tempfile
from unittest import mock
from teeny_hands.babysit import evalgate  # noqa: E402

class EvalgateDuplicateKeyTest(unittest.TestCase):
    def test_a_verdict_that_names_verdict_twice_is_unmeasured(self):
        # A plain json load keeps the last duplicate: regressed, then
        # pass read as pass.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "head.json")
            path.write_text('{"verdict": "regressed", "verdict": "pass"}')
            with mock.patch.object(evalgate, "_path", lambda head: path):
                self.assertIsNone(evalgate.verdict("a" * 40))


if __name__ == "__main__":
    unittest.main()
