"""bin/lib/sandbox.py health(): a uid or gid that is not a whole number is a
clean refusal, not a crash.

health() runs as the sandbox service's root and first becomes the checkout's
owner (SANDBOX_UID, SANDBOX_GID). It guarded those with str.isdigit(), which
is True for superscripts ("²") while int() refuses them, so a uid written
with one raised ValueError instead of returning the (False, ...) refusal
every other bad value gets. The runner guards its own settings the same way
(see #1179); this is the health() side of that spot.
"""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "bin" / "lib"))

import sandbox  # noqa: E402

REFUSAL = "SANDBOX_UID and SANDBOX_GID must be set, and not root, to read the heartbeat"


class HealthTest(unittest.TestCase):
    """health() as root, with the uid/gid drop mocked out."""

    def health(self, env):
        with (
            mock.patch.object(sandbox.os, "geteuid", return_value=0),
            mock.patch.object(sandbox.os, "setgroups") as groups,
            mock.patch.object(sandbox.os, "setresgid") as setgid,
            mock.patch.object(sandbox.os, "setresuid") as setuid,
            mock.patch.object(sandbox, "sidecar_ready", return_value=(True, "sidecar ok")) as ready,
        ):
            result = sandbox.health(Path("/nonexistent-jobs"), env=env)
            return result, groups, setgid, setuid, ready

    def test_a_superscript_digit_is_a_clean_refusal_not_a_crash(self):
        # "²".isdigit() is True but int() refuses it, so a uid or gid written
        # with a superscript digit crashed health() with a ValueError instead
        # of the clean (False, ...) refusal every other bad value gets.
        for env in ({"SANDBOX_UID": "²", "SANDBOX_GID": "1000"},
                    {"SANDBOX_UID": "1000", "SANDBOX_GID": "²"}):
            with self.subTest(env=env):
                (ok, why), _groups, setgid, setuid, ready = self.health(env)
                self.assertEqual((ok, why), (False, REFUSAL))
                setuid.assert_not_called()
                setgid.assert_not_called()
                ready.assert_not_called()

    def test_an_over_long_digit_string_is_a_clean_refusal_not_a_crash(self):
        # PYTHONINTMAXSTRDIGITS=0 disables the integer-string conversion
        # limit, so int() would accept the 5000-digit value below. Pin a
        # known limit for this case only, then restore the saved limit.
        previous_limit = sys.get_int_max_str_digits()
        try:
            sys.set_int_max_str_digits(4300)
            (ok, why), _groups, setgid, setuid, ready = self.health(
                {"SANDBOX_UID": "9" * 5000, "SANDBOX_GID": "1000"})
        finally:
            sys.set_int_max_str_digits(previous_limit)
        self.assertEqual((ok, why), (False, REFUSAL))
        setuid.assert_not_called()
        setgid.assert_not_called()
        ready.assert_not_called()

    def test_other_bad_values_still_refuse_and_root_still_refuses(self):
        for env in ({"SANDBOX_UID": "nope", "SANDBOX_GID": "1000"},
                    {"SANDBOX_UID": "1000", "SANDBOX_GID": ""},
                    {"SANDBOX_UID": "-1", "SANDBOX_GID": "1000"},
                    {"SANDBOX_GID": "1000"},
                    {"SANDBOX_UID": "0", "SANDBOX_GID": "1000"},
                    {"SANDBOX_UID": "1000", "SANDBOX_GID": "0"}):
            with self.subTest(env=env):
                (ok, why), _groups, setgid, setuid, _ready = self.health(env)
                self.assertEqual((ok, why), (False, REFUSAL))
                setuid.assert_not_called()
                setgid.assert_not_called()

    def test_a_uid_or_gid_past_the_32_bit_range_is_a_clean_refusal_not_a_crash(self):
        # A digit string that parses but exceeds the uid/gid range (2**40)
        # crashed health() with OverflowError from setresuid/setresgid
        # instead of the clean (False, ...) refusal every other bad value gets.
        # 4294967295 (2**32 - 1) itself is (uid_t)-1, which the calls read as
        # "leave this id unchanged", so the drop would silently stay root.
        for env in ({"SANDBOX_UID": "1099511627776", "SANDBOX_GID": "1000"},
                    {"SANDBOX_UID": "1000", "SANDBOX_GID": "1099511627776"},
                    {"SANDBOX_UID": "4294967295", "SANDBOX_GID": "1000"},
                    {"SANDBOX_UID": "1000", "SANDBOX_GID": "4294967295"}):
            with self.subTest(env=env):
                (ok, why), _groups, setgid, setuid, ready = self.health(env)
                self.assertEqual((ok, why), (False, REFUSAL))
                setuid.assert_not_called()
                setgid.assert_not_called()
                ready.assert_not_called()

    def test_the_32_bit_maximum_below_the_sentinel_still_drops(self):
        (ok, why), groups, setgid, setuid, ready = self.health(
            {"SANDBOX_UID": "4294967294", "SANDBOX_GID": "4294967294"})
        self.assertEqual((ok, why), (True, "sidecar ok"))
        groups.assert_called_once_with([])
        setgid.assert_called_once_with(4294967294, 4294967294, 4294967294)
        setuid.assert_called_once_with(4294967294, 4294967294, 4294967294)
        ready.assert_called_once()

    def test_plain_digits_still_drop_and_report_the_sidecar(self):
        (ok, why), groups, setgid, setuid, ready = self.health(
            {"SANDBOX_UID": "1000", "SANDBOX_GID": "1000"})
        self.assertEqual((ok, why), (True, "sidecar ok"))
        groups.assert_called_once_with([])
        setgid.assert_called_once_with(1000, 1000, 1000)
        setuid.assert_called_once_with(1000, 1000, 1000)
        ready.assert_called_once()

    def test_off_root_the_uid_block_is_skipped_entirely(self):
        # Below root the uid/gid values are never read, so even a superscript
        # in the env cannot reach the guard; health() just reports the sidecar.
        with (
            mock.patch.object(sandbox.os, "geteuid", return_value=1000),
            mock.patch.object(sandbox.os, "setresuid") as setuid,
            mock.patch.object(sandbox, "sidecar_ready", return_value=(False, "no sidecar")) as ready,
        ):
            self.assertEqual(
                sandbox.health(Path("/nonexistent-jobs"),
                               env={"SANDBOX_UID": "²", "SANDBOX_GID": "²"}),
                (False, "no sidecar"))
            setuid.assert_not_called()
            ready.assert_called_once()


if __name__ == "__main__":
    unittest.main()
