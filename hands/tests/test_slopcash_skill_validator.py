"""Regression tests for hands/lib/teeny_hands/slopcash_skillcheck.py exec-fence and verb classifier."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[2]
INIT_PATH = REPO / "hands" / "lib" / "teeny_hands" / "slopcash_skillcheck.py"


def _load_mod():
    assert INIT_PATH.is_file(), f"missing {INIT_PATH}"
    spec = importlib.util.spec_from_file_location("slopcash_skill_test", INIT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SlopcashSkillValidatorTest(unittest.TestCase):
    def test_mind_is_always_fenced_while_job_reads_and_operator_verbs_separate_cleanly(self) -> None:
        mod = _load_mod()
        mind_call = mod.classify_slopcash_invocation(["hands/slopcash", "project"], caller="mind")
        self.assertFalse(mind_call["ok"])
        self.assertIn("exec fence", mind_call["reason"])

        job_read = mod.classify_slopcash_invocation(["hands/slopcash", "submissions", "--state", "open"], caller="job")
        self.assertTrue(job_read["ok"], job_read)
        self.assertEqual(job_read["kind"], "R")

        job_op = mod.classify_slopcash_invocation(["hands/slopcash", "post-job", "--file", "job.json"], caller="job")
        self.assertFalse(job_op["ok"])
        self.assertIn("operator-only", job_op["reason"])

        op_ok = mod.classify_slopcash_invocation(["hands/slopcash", "check", "--confirm"], caller="operator")
        self.assertTrue(op_ok["ok"], op_ok)

        env_bad = mod.classify_slopcash_invocation(["DRY_RUN=0", "hands/slopcash", "project"], caller="operator")
        self.assertFalse(env_bad["ok"])

        self.assertEqual(mod.interpret_slopcash_exit(0), "success")
        self.assertEqual(mod.interpret_slopcash_exit(2), "refused_do_not_retry_unchanged")
        self.assertEqual(mod.interpret_slopcash_exit(1), "error")

    def test_cli_invalid_utf8_and_detached_stdout_guard(self) -> None:
        mod = _load_mod()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "call.json"
            p.write_text(json.dumps({"caller": "job", "tokens": ["hands/slopcash", "job"]}), encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(mod.main(["--check-invocation", str(p)]), 0)
            self.assertTrue(json.loads(buf.getvalue())["ok"])

            bad = Path(tmp) / "bad.json"
            bad.write_bytes(b"\xff")
            bad_buf = io.StringIO()
            with contextlib.redirect_stdout(bad_buf):
                self.assertEqual(mod.main(["--check-invocation", str(bad)]), 1)
            self.assertFalse(json.loads(bad_buf.getvalue())["ok"])

            detached = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
            detached.detach()
            with contextlib.redirect_stdout(detached):
                self.assertEqual(mod.main(["--check-invocation", str(p)]), 1)


if __name__ == "__main__":
    unittest.main()
