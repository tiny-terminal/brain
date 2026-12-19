import importlib.machinery, sys, tempfile, unittest
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
loader = importlib.machinery.SourceFileLoader("cycle_exists_eval", str(REPO / "bin" / "cycle-exists-eval"))
spec = importlib.util.spec_from_loader(loader.name, loader)
ev = importlib.util.module_from_spec(spec)
loader.exec_module(ev)

class CycleExistsEvalDuplicateKeyTest(unittest.TestCase):
    def test_a_result_row_that_names_a_key_twice_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "results.jsonl"
            results.write_text('{"id": "a", "id": "b", "run": 1}\n{"id": "c", "run": 1}\n')
            self.assertEqual(ev.rows(results), [{"id": "c", "run": 1}])
            self.assertEqual(ev.done(results), {("c", 1)})
            cases = Path(tmp) / "cases.json"
            cases.write_text('{"cases": [], "cases": [{"id": "x"}]}')
            with self.assertRaises(ValueError):
                ev.load_cases(cases)

if __name__ == "__main__":
    unittest.main()
