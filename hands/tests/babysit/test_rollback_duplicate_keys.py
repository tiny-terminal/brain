import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import tempfile
from unittest import mock
from teeny_hands.babysit import rollback  # noqa: E402

class RollbackDuplicateKeyTest(unittest.TestCase):
    def test_a_doctor_report_that_names_ok_twice_is_no_report(self):
        # A plain json load keeps the last duplicate: failed, then ok
        # would clear a deploy the doctor had just failed.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / rollback.DOCTOR).write_text(
                '{"ok": false, "ok": true, "at": "2026-12-13T00:00:00Z", "checks": []}')
            (folder / rollback.DOCTOR_FAILURES).write_text(
                '{"at": "2026-12-13T00:00:00Z", "checks": [{"check": "core"}],'
                ' "checks": [{"check": "web"}]}\n')
            with mock.patch.object(rollback.hand, "state_dir", lambda: folder):
                self.assertIsNone(rollback._read(rollback.DOCTOR))
                self.assertEqual(rollback._doctor_failures(0, 2_000_000_000), [])

if __name__ == "__main__":
    unittest.main()
