"""bin/lib/evolve_gate.py: a hand, doctor or invariants answer naming a key twice."""
import sys, tempfile, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import evolve_gate  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_doctor_answer_that_names_checks_twice_names_no_failures(self):
        # A plain json load keeps the last duplicate: checks pass then
        # a failing list named that failure as the doctor's word.
        with tempfile.TemporaryDirectory() as tmp:
            gate = Path(tmp, "gate"); (gate / "bin").mkdir(parents=True)
            doctor = gate / "bin" / "doctor"
            doctor.write_text("#!/bin/sh\n"
                              "echo '{\"checks\": [{\"check\": \"a\", \"status\": \"pass\"}],"
                              " \"checks\": [{\"check\": \"b\", \"status\": \"fail\"}]}'\n"
                              "exit 1\n")
            doctor.chmod(0o755)
            copy = Path(tmp, "copy"); copy.mkdir()
            refusal = evolve_gate.check_doctor(gate, copy)
            self.assertIsNotNone(refusal)
            self.assertEqual(refusal.detail, "bin/doctor --root CANDIDATE failed (exit 1)")

if __name__ == "__main__":
    unittest.main()
