import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import importlib.util, tempfile
spec = importlib.util.spec_from_file_location(
    "runner", Path(__file__).resolve().parents[2] / "lib" / "teeny_hands" / "tinker" / "runner.py")
runner = importlib.util.module_from_spec(spec); spec.loader.exec_module(runner)

class TinkerRunnerDuplicateKeyTest(unittest.TestCase):
    def test_a_metrics_line_that_names_its_loss_twice_picks_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp)
            (log / "metrics.jsonl").write_text(
                '{"step": 10, "test/nll": 9.0, "test/nll": 0.1}\n'
                '{"step": 20, "test/nll": 1.0}\n')
            (log / "checkpoints.jsonl").write_text(
                '{"name": "000010", "sampler_path": "s10"}\n'
                '{"name": "000020", "sampler_path": "s20"}\n')
            got = runner.pick(log, "s20", "st20")
            self.assertEqual(got["picked"], "final")
            with self.assertRaises(ValueError):
                runner._loads('{"use_dora": true, "use_dora": false}')

if __name__ == "__main__":
    unittest.main()
