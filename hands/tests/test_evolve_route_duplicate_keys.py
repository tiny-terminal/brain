import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import tempfile
import evolve_route  # noqa: E402

class EvolveRouteDuplicateKeyTest(unittest.TestCase):
    def test_a_row_that_names_family_twice_is_skipped(self):
        # A plain json load keeps the last duplicate: the row read as
        # family b's filing, hiding that family a was never filed.
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "routed.jsonl")
            log.write_text('{"family": "a", "family": "b", "issue": 7}\n'
                           '{"family": "c", "issue": 8}\n')
            rows = evolve_route.read_log(log)
        self.assertEqual([r["family"] for r in rows], ["c"])


if __name__ == "__main__":
    unittest.main()
