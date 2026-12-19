import sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from teeny_hands.remake import study  # noqa: E402

class RemakeStudyDuplicateKeyTest(unittest.TestCase):
    def test_a_kept_study_that_names_study_id_twice_is_no_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "study.json").write_text('{"study_id": "other", "study_id": "tt-1", "summary": "x"}')
            with mock.patch.object(study, "_folder", return_value=folder):
                self.assertIsNone(study._cached("tt-1"))
            (folder / "study.json").write_text('{"study_id": "tt-1", "summary": "x"}')
            with mock.patch.object(study, "_folder", return_value=folder):
                self.assertTrue(study._cached("tt-1")["cached"])

if __name__ == "__main__":
    unittest.main()
