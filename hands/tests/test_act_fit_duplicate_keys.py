"""bin/lib/act_fit.py: inputs naming a hand twice."""
import contextlib, io, sys, unittest
from pathlib import Path
from unittest import mock
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import act_fit  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_inputs_that_name_a_hand_twice_are_refused_not_fitted_at_the_last_answer(self):
        # A plain json load keeps the last duplicate: the first stats
        # answer vanished and only the second was fitted and printed.
        with mock.patch.object(sys, "stdin", io.StringIO(
                '{"stats": {"ok": false}, "stats": {"ok": true}}')), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(act_fit.main(["act_fit.py", "1000"]), 2)
        with mock.patch.object(sys, "stdin", io.StringIO('{"stats": {"ok": true}}')), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(act_fit.main(["act_fit.py", "1000"]), 0)

if __name__ == "__main__":
    unittest.main()
