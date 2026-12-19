"""bin/sandbox-runner: a uid or gid setting that is not a whole number is a
clean refusal to start, not a crash.

The runner is a script, not a module: importing it would run its top-level
startup (the argv check, the root check, then sandbox.serve), so this test
loads only its `setting` and `check_drop` definitions from the real file
and calls those.
"""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
RUNNER = REPO / "bin" / "sandbox-runner"


def _load_setting():
    """The runner's `setting` function, read from the real file."""
    src = RUNNER.read_text(encoding="utf-8")
    start = src.index("def setting(")
    end = src.index("\n\n", start)
    namespace: dict = {"os": os, "sys": sys}
    exec(compile(src[start:end], str(RUNNER), "exec"), namespace)
    return namespace["setting"]


def _load_check_drop():
    """The runner's `check_drop` function, read from the real file."""
    src = RUNNER.read_text(encoding="utf-8")
    start = src.index("def check_drop(")
    # The docstring holds a blank line, so the function's end is the
    # top-level startup code that follows it, not the first blank line.
    end = src.index("\n\n\nif len(sys.argv)", start)
    namespace: dict = {"os": os, "sys": sys}
    exec(compile(src[start:end], str(RUNNER), "exec"), namespace)
    return namespace["check_drop"]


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

    def test_an_id_past_the_uid_t_range_is_a_clean_refusal_not_a_crash(self):
        # setresuid/setresgid refuse ids past 2**32 - 1 with an OverflowError,
        # so a setting written with one crashed the runner at its first
        # touch instead of the clean "must be a uid or gid" refusal every
        # other bad value gets. 2**32 - 1 itself is (uid_t)-1, which the
        # calls read as "leave this id unchanged", so it would silently
        # defeat the drop and stay root — it refuses too.
        for name in ("SANDBOX_UID", "SANDBOX_GID", "SANDBOX_TEST_UID", "SANDBOX_TEST_GID"):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: str(2**40)}):
                with self.assertRaises(SystemExit) as caught:
                    self.setting(name)
                self.assertIn("must be a uid or gid", str(caught.exception))
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: str(2**32 - 1)}):
                with self.assertRaises(SystemExit) as caught:
                    self.setting(name)
                self.assertIn("must be a uid or gid", str(caught.exception))
        # 2**32 - 2 is the largest uid_t/gid_t value that still parses.
        with mock.patch.dict(os.environ, {"SANDBOX_UID": str(2**32 - 2)}):
            self.assertEqual(self.setting("SANDBOX_UID"), 2**32 - 2)


class CheckDropTest(unittest.TestCase):
    def setUp(self):
        self.check_drop = _load_check_drop()

    def _drop(self, uid=1000, gid=1000, test_uid=65534, test_gid=65534):
        return SimpleNamespace(uid=uid, gid=gid, test_uid=test_uid, test_gid=test_gid)

    def test_a_root_gid_is_a_clean_refusal_not_a_crash(self):
        # The old startup check only looked at the two uids, so a root gid
        # slipped through: the runner touched JOBS_DIR and ran the tests'
        # child with the root group still in place.
        for kwargs in ({"gid": 0}, {"test_gid": 0}):
            with self.subTest(**kwargs):
                with self.assertRaises(SystemExit) as caught:
                    self.check_drop(self._drop(**kwargs))
                self.assertIn("must not be root", str(caught.exception))

    def test_a_root_uid_or_the_same_uid_twice_still_refuses(self):
        for kwargs in ({"uid": 0}, {"test_uid": 0}, {"uid": 65534, "test_uid": 65534}):
            with self.subTest(**kwargs):
                with self.assertRaises(SystemExit):
                    self.check_drop(self._drop(**kwargs))

    def test_two_different_non_root_ids_still_start(self):
        self.check_drop(self._drop())


if __name__ == "__main__":
    unittest.main()
