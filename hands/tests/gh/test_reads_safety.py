"""Regression tests for hands/gh/reads.py parameter bounds and malformed API payload safety."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

_TESTS = Path(__file__).resolve().parents[1]
_LIB = _TESTS.parent / "lib"
for _p in (str(_LIB), str(_TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from gh.support import Scratch  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.gh import reads  # noqa: E402
from teeny_hands.gh.client import GitHubApi  # noqa: E402


class GhReadsSafetyTest(Scratch):
    def test_pr_checks_and_feedback_reject_bool_and_non_positive_numbers(self):
        for bad in (0, -1, True, False, 1.5, "7"):
            with self.assertRaises(hand.HandError, msg=f"pr({bad!r})"):
                reads.pr("a/b", bad)  # type: ignore[arg-type]
            with self.assertRaises(hand.HandError, msg=f"checks({bad!r})"):
                reads.checks("a/b", bad)  # type: ignore[arg-type]
            with self.assertRaises(hand.HandError, msg=f"pr_feedback({bad!r})"):
                reads.pr_feedback("a/b", bad)  # type: ignore[arg-type]
        self.assertEqual(self.gh.seen, [])

    def test_issues_and_activity_validate_bounds_and_label(self):
        for bad in (0, -1, 101, True, False, "5"):
            with self.assertRaises(hand.HandError, msg=f"issues max={bad!r}"):
                reads.issues("a/b", None, bad)  # type: ignore[arg-type]
        for bad_label in (123, "bug\n", "bug\x00"):
            with self.assertRaises(hand.HandError, msg=f"label={bad_label!r}"):
                reads.issues("a/b", bad_label, 5)  # type: ignore[arg-type]
        for bad_days in (0, -5, 3651, 10**9, True, False, "7"):
            with self.assertRaises(hand.HandError, msg=f"days={bad_days!r}"):
                reads.activity(bad_days)  # type: ignore[arg-type]
        self.assertEqual(self.gh.seen, [])

    def test_whoami_and_checks_handle_malformed_upstream_shapes(self):
        with mock.patch.object(GitHubApi, "whoami", return_value={"id": 1}):
            with self.assertRaises(hand.HandError):
                reads.whoami()
        self.gh.route("GET", "/repos/a/b/pulls/7", {"number": 7, "state": "open", "head": {"sha": "a" * 40}})
        with mock.patch.object(GitHubApi, "check_runs", return_value=[
            "not-a-dict",
            {"status": "completed", "conclusion": "success"},
            {"name": "ci", "status": "completed", "conclusion": "success"},
        ]):
            out = reads.checks("a/b", 7)
        self.assertEqual(out["green"], ["ci"])
        self.assertEqual(out["red"], [])
        self.assertEqual(out["pending"], [])


if __name__ == "__main__":
    unittest.main()
