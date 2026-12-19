"""bin/sandbox-runner: a uid or gid setting that is not a whole number is a
clean refusal to start, not a crash.

The runner is a script, not a module: importing it would run its top-level
startup (the argv check, the root check, then sandbox.serve), so this test
loads only its `setting` definition from the real file and calls that.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
RUNNER = REPO / "bin" / "sandbox-runner"
sys.path.insert(0, str(REPO / "bin" / "lib"))

import sandbox  # noqa: E402


def _load_setting():
    """The runner's `setting` function, read from the real file."""
    src = RUNNER.read_text(encoding="utf-8")
    start = src.index("def setting(")
    end = src.index("\n\n", start)
    namespace: dict = {"os": os, "sys": sys}
    exec(compile(src[start:end], str(RUNNER), "exec"), namespace)
    return namespace["setting"]


class SettingTest(unittest.TestCase):
    def setUp(self):
        self.setting = _load_setting()

    def test_a_superscript_digit_in_a_setting_is_a_clean_refusal_not_a_crash(self):
        # "²".isdigit() is True but int() refuses it, so a uid or gid written
        # with a superscript digit crashed the runner with a ValueError
        # instead of the clean "must be a uid or gid" refusal every other
        # bad value gets.
        for name in ("SANDBOX_UID", "SANDBOX_GID", "SANDBOX_TEST_UID"):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: "²"}):
                with self.assertRaises(SystemExit) as caught:
                    self.setting(name)
                self.assertIn("must be a uid or gid", str(caught.exception))

    def test_plain_digits_still_parse_and_other_bad_values_still_refuse(self):
        with mock.patch.dict(os.environ, {"SANDBOX_UID": "1000", "SANDBOX_GID": "1000"}):
            self.assertEqual(self.setting("SANDBOX_UID"), 1000)
            self.assertEqual(self.setting("SANDBOX_GID"), 1000)
        with mock.patch.dict(os.environ, {"SANDBOX_TEST_UID": "65534"}):
            self.assertEqual(self.setting("SANDBOX_TEST_UID", "65534"), 65534)
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(SystemExit):
                self.setting("SANDBOX_UID")
        for bad in ("nope", "1.5", "", "-1"):
            with self.subTest(bad=bad), mock.patch.dict(os.environ, {"SANDBOX_UID": bad}):
                with self.assertRaises(SystemExit):
                    self.setting("SANDBOX_UID")
        # PYTHONINTMAXSTRDIGITS=0 disables the integer-string conversion
        # limit, so int() would accept the 5000-digit value below. Pin a
        # known limit for this case only, then restore the saved limit.
        previous_limit = sys.get_int_max_str_digits()
        try:
            sys.set_int_max_str_digits(4300)
            with mock.patch.dict(os.environ, {"SANDBOX_UID": "9" * 5000}):
                with self.assertRaises(SystemExit):
                    self.setting("SANDBOX_UID")
        finally:
            sys.set_int_max_str_digits(previous_limit)


class ServeOneTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.jobs = self.root / "sandbox"
        (self.jobs / "jobs").mkdir(parents=True)
        self.work = self.root / "work"
        self.work.mkdir()

    def leave(self, job_id, job):
        folder = self.jobs / "jobs" / job_id
        (folder / "tree").mkdir(parents=True)
        text = job if isinstance(job, str) else json.dumps(job)
        (folder / "job.json").write_text(text, encoding="utf-8")
        return folder

    def test_a_job_that_is_not_an_object_is_dropped_not_a_crash(self):
        # A job.json that parses as a list, a string or a number reached
        # job.get and raised AttributeError out of serve_one, stopping the
        # runner; the folder stayed unacknowledged, so a restart met the
        # same job and stopped again. It is dropped, like a job that does
        # not parse at all.
        for n, text in enumerate(("[]", '"job"', "7")):
            with self.subTest(text=text):
                folder = self.leave(f"job{n}", text)
                self.assertTrue(sandbox.serve_one(self.jobs, self.work))
                self.assertFalse(folder.exists())

    def test_a_timeout_that_is_not_a_usable_number_is_answered_not_a_crash(self):
        # The job is acknowledged before its timeout is read, so a timeout
        # float() cannot read (or a NaN, or a negative count) raised out of
        # serve_one with no result written and the runner stopped. The job
        # is answered with why it did not run instead.
        for n, timeout in enumerate(("soon", float("nan"), -5, True, 0, False, 0.0)):
            with self.subTest(timeout=timeout):
                job_id = f"job{n}"
                self.leave(job_id, {"id": job_id, "args": [], "timeout": timeout})
                self.assertTrue(sandbox.serve_one(self.jobs, self.work))
                result = json.loads((self.jobs / "done" / f"{job_id}.json").read_text(encoding="utf-8"))
                self.assertIsNone(result["code"])
                self.assertIn("timeout is not a usable number", result["why"])


if __name__ == "__main__":
    unittest.main()
