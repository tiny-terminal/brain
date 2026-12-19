"""bin/lib/datajob.py: a job output naming a key twice."""
import os, sys, tempfile, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import datajob  # noqa: E402
from teeny_hands.build import verify  # noqa: E402

needs_jail = unittest.skipUnless(verify.landlock_abi() >= 1 and datajob.seccomp_supported(),
                                 "needs Landlock and seccomp")

class DuplicateKeyTest(unittest.TestCase):
    @needs_jail
    def test_an_output_that_names_ok_twice_is_not_json_not_its_last_word(self):
        # A plain json load keeps the last duplicate: ok false then
        # true became the playbook's input as a success.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            brain = root / "brain"
            (brain / "datajobs").mkdir(parents=True)
            (brain / "datajobs" / "trend.py").write_text(
                "print('{\"ok\": false, \"ok\": true, \"rise\": 4}')\n")
            old = os.environ.get("TEENY_STATE")
            os.environ["TEENY_STATE"] = str(root / "state")
            try:
                got = datajob.run(brain, "trend", "{}")
            finally:
                if old is None: os.environ.pop("TEENY_STATE", None)
                else: os.environ["TEENY_STATE"] = old
            self.assertFalse(got["ok"])
            self.assertEqual(got["error"], "its output is not JSON")

if __name__ == "__main__":
    unittest.main()
