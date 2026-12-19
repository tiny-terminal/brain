import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import os, tempfile
import dream  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_core_answer_that_names_items_twice_is_no_answer(self):
        # A plain json load keeps the last duplicate: the first list of
        # learnings vanished and only the second reached the dream.
        with tempfile.TemporaryDirectory() as tmp:
            oh = Path(tmp, "oh")
            oh.write_text("#!/bin/sh\n"
                          "echo '{\"result\": {\"items\": [{\"id\": \"a\"}],"
                          " \"items\": [{\"id\": \"b\"}]}}'\n")
            oh.chmod(0o755)
            old = os.environ.get("TEENY_OH")
            os.environ["TEENY_OH"] = str(oh)
            try:
                with self.assertRaises(ValueError):
                    dream._oh("memory_items_list", {})
            finally:
                if old is None:
                    del os.environ["TEENY_OH"]
                else:
                    os.environ["TEENY_OH"] = old

    def test_the_default_bin_oh_refuses_an_answer_that_names_items_twice(self):
        # The default path runs bin/oh, whose jq filter kept only the
        # last duplicate before dream.py could refuse it.
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            curl = Path(tmp, "curl")
            curl.write_text("#!/bin/sh\n"
                            "echo '{\"result\": {\"items\": [], \"items\": [{\"id\": \"b\"}]}}'\n")
            curl.chmod(0o755)
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}",
                   "OPENHUMAN_CORE_TOKEN": "test", "OPENHUMAN_CORE_URL": "http://127.0.0.1:9",
                   "TEENY_ROOT": str(REPO), "TEENY_STATE": tmp, "TEENY_SECRETS": tmp}
            done = subprocess.run([str(REPO / "bin" / "oh"), "memory_items_list"],
                                  env=env, capture_output=True, text=True, timeout=30)
            self.assertNotEqual(done.returncode, 0)
            self.assertEqual(done.stdout, "")

if __name__ == "__main__":
    unittest.main()
