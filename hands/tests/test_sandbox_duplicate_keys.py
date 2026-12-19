"""bin/lib/sandbox.py: a job naming a key twice is no job."""
import sys, tempfile, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
import sandbox  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_job_that_names_its_id_twice_is_dropped_not_run(self):
        # A plain json load keeps the last duplicate: a job naming id
        # twice (another job, then this folder) was acknowledged and run.
        with tempfile.TemporaryDirectory() as tmp:
            jobs = Path(tmp) / "jobs-root"
            folder = jobs / "jobs" / "job1"
            (folder / "tree").mkdir(parents=True)
            (jobs / "done").mkdir(parents=True)
            (folder / "job.json").write_text(
                '{"id": "other", "id": "job1", "args": ["-k", "x"], "timeout": 5}')
            self.assertTrue(sandbox.serve_one(jobs, Path(tmp) / "work"))
            self.assertFalse(folder.exists())  # dropped, never acknowledged
            self.assertFalse((folder / "ack.json").exists())

if __name__ == "__main__":
    unittest.main()
