"""make_release must never clear the run it is bundling.

It clears the bundle's model/loss/samples files before copying the new
release in, so pointing the bundle at the run itself deletes the run's
loss.csv, and pointing it at run/release deletes the weights it was about
to copy. A mistyped second argument must be refused before anything moves.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EMBRYO = REPO / "brain" / "skills" / "own-model" / "embryo"
sys.path.insert(0, str(EMBRYO))


def load_release():
    spec = importlib.util.spec_from_file_location("embryo_make_release", EMBRYO / "make_release.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def finished_run(tmp: str) -> Path:
    run = Path(tmp) / "embryo-run"
    (run / "release").mkdir(parents=True)
    (run / "release" / "model.safetensors").write_bytes(b"weights")
    (run / "release" / "generation_config.json").write_text('{"eos_token_id": 0}', encoding="utf-8")
    (run / "loss.csv").write_text("stage,step,train_loss,eval_loss\nbase,0,,2.9\nchat,20,5.4,5.3\n", encoding="utf-8")
    (run / "gen.json").write_text(json.dumps({"say:": {"embryo": ["ok"], "base": ["ok"]}}), encoding="utf-8")
    (run / "evals.json").write_text(json.dumps({"base_books": 2.9, "final_books": 2.8,
                                                "base_chat": {"voice": 4.6}, "final_chat": {"voice": 3.4}}),
                                    encoding="utf-8")
    (run / "run.json").write_text('{"fingerprint": "x"}', encoding="utf-8")
    return run


class BundleMustNotBeTheRun(unittest.TestCase):
    def test_the_release_folder_as_bundle_is_refused_and_the_weights_survive(self):
        release = load_release()
        with tempfile.TemporaryDirectory() as tmp:
            run = finished_run(tmp)
            with self.assertRaises(SystemExit):
                release.main(str(run), str(run / "release"))
            self.assertEqual((run / "release" / "model.safetensors").read_bytes(), b"weights")
            self.assertTrue((run / "loss.csv").exists())

    def test_the_run_folder_as_bundle_is_refused_and_the_run_survives(self):
        release = load_release()
        with tempfile.TemporaryDirectory() as tmp:
            run = finished_run(tmp)
            with self.assertRaises(SystemExit):
                release.main(str(run), str(run))
            self.assertEqual((run / "release" / "model.safetensors").read_bytes(), b"weights")
            self.assertTrue((run / "loss.csv").exists())
            self.assertTrue((run / "run.json").exists())

    def test_a_symlink_to_the_release_folder_is_refused_too(self):
        release = load_release()
        with tempfile.TemporaryDirectory() as tmp:
            run = finished_run(tmp)
            alias = Path(tmp) / "embryo"
            alias.symlink_to(run / "release", target_is_directory=True)
            with self.assertRaises(SystemExit):
                release.main(str(run), str(alias))
            self.assertEqual((run / "release" / "model.safetensors").read_bytes(), b"weights")

    def test_a_bundle_beside_the_run_still_works(self):
        release = load_release()
        with tempfile.TemporaryDirectory() as tmp:
            run = finished_run(tmp)
            bundle = Path(tmp) / "embryo"
            release.main(str(run), str(bundle))
            self.assertEqual((bundle / "model.safetensors").read_bytes(), b"weights")
            self.assertEqual((run / "release" / "model.safetensors").read_bytes(), b"weights")


if __name__ == "__main__":
    unittest.main()
