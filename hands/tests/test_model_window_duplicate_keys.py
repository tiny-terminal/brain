import sys, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "bin" / "lib"))
sys.path.insert(0, str(REPO / "hands" / "lib"))
import tempfile
import model_window  # noqa: E402

class DuplicateKeyTest(unittest.TestCase):
    def test_a_core_answer_that_names_a_key_twice_is_not_json(self):
        # A plain json load keeps the last duplicate: the registry read
        # would keep only the second list and write it back whole.
        with tempfile.TemporaryDirectory() as tmp:
            oh = Path(tmp, "oh")
            oh.write_text("#!/bin/sh\n"
                          "echo '{\"result\": {\"models\": []},"
                          " \"result\": {\"models\": [{\"id\": \"m\"}]}}'\n")
            oh.chmod(0o755)
            call = model_window.oh_call({"TEENY_OH": str(oh)})
            with self.assertRaises(model_window.WindowError):
                call("inference_get_model_settings", {})

if __name__ == "__main__":
    unittest.main()
