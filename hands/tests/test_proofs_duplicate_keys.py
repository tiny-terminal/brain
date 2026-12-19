"""bin/lib/proofs.py: a ledger row naming a key twice is no row."""
import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "hands" / "lib"))
sys.path.insert(0, str(REPO / "bin" / "lib"))
import proofs  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_an_archive_line_that_names_a_key_twice_counts_nothing(self):
        # A plain json load keeps the last duplicate: a line naming
        # pr_url twice (null, then a url) counted as a shipped proof.
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "evolve"
            archive.mkdir(parents=True)
            (archive / "archive.jsonl").write_text(
                '{"id": "g1", "pr_url": null, "pr_url": "https://example.invalid/pr/1"}\n'
                '{"id": "g2", "pr_url": "https://example.invalid/pr/2"}\n')
            with mock.patch.dict(os.environ, {"TEENY_STATE": tmp}):
                self.assertEqual([e["id"] for e in proofs._archive()], ["g2"])
        self.assertEqual(proofs._detail('{"issue": 1, "issue": 2}'), {})

if __name__ == "__main__":
    unittest.main()
