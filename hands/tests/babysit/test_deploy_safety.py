"""Safety and edge-case tests for teeny_hands.babysit.deploy."""

from __future__ import annotations

import json
import unittest
from unittest import mock

from .support import REPO
from .test_deploy import DeployScratch
from teeny_hands import hand
from teeny_hands.babysit import deploy, policy


class DeploySafetyTest(DeployScratch):
    def test_lag_recovers_from_missing_nan_inf_bool_or_overflow_since_marker(self) -> None:
        sha = self.merged({"docs/notes.md": "ahead\n"})
        deploy._clear()
        marker = hand.state_dir() / deploy.LAG
        for bad_marker in (
            {"main": "deadbeef" * 5},
            {"main": sha},
            {"main": sha, "since": "NaN"},
            {"main": sha, "since": "-Infinity"},
            {"main": sha, "since": float("nan")},
            {"main": sha, "since": float("-inf")},
            {"main": sha, "since": True},
        ):
            with self.subTest(marker=bad_marker):
                marker.write_text(json.dumps(bad_marker), encoding="utf-8")
                self.assertIsNone(deploy.lag())
                saved = json.loads(marker.read_text(encoding="utf-8"))
                self.assertEqual(saved["main"], sha)
                self.assertIsInstance(saved["since"], (int, float))

        with mock.patch.object(json, "loads", return_value={"main": sha, "since": 10**400}):
            marker.write_text("{}", encoding="utf-8")
            self.assertIsNone(deploy.lag())

    def test_corrupt_pending_file_and_non_iterable_numbers_do_not_crash_request_or_run(self) -> None:
        pending = hand.state_dir() / deploy.PENDING
        for bad in (
            {"sha": "a" * 40},
            {"sha": "a" * 40, "repo": None, "number": 7},
            {"sha": "a" * 40, "repo": REPO, "number": True},
            {"sha": "a" * 40, "repo": REPO, "number": "not-an-int"},
        ):
            with self.subTest(pending=bad):
                pending.write_text(json.dumps(bad), encoding="utf-8")
                self.assertIsNone(deploy._read())
                self.assertIsNone(deploy.run())

        pending.write_text(json.dumps({
            "sha": "a" * 40, "repo": REPO, "number": 7, "numbers": "not-a-list",
        }), encoding="utf-8")
        queued = deploy.request(REPO, 8, "b" * 40, numbers=[True, -1, 9])  # type: ignore[list-item]
        self.assertEqual(queued["numbers"], [7, 8, 9])

    def test_green_rejects_bool_pr_number_and_non_dict_payload_items(self) -> None:
        class FakeApi:
            def commit_pulls(self, owner: str, name: str, sha: str):
                return [
                    "not-a-dict",
                    {"merge_commit_sha": sha, "merged_at": "2026-12-01T00:00:00Z", "number": True, "head_sha": "h" * 40},
                ]

            def check_runs(self, owner: str, name: str, ref: str):
                return ["not-a-dict", *[
                    {"name": c, "status": "completed", "conclusion": "success"} for c in policy.REQUIRED_CHECKS
                ]]

        self.assertEqual(deploy.green(FakeApi(), REPO, "m" * 40), (None, "its pull request has no valid number"))

    def test_atomic_writes_clean_up_temp_file_on_replace_error(self) -> None:
        with mock.patch("os.replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                deploy.request(REPO, 7, "a" * 40)
        leftovers = [p.name for p in hand.state_dir().iterdir() if p.name.endswith(".tmp") or ".tmp." in p.name]
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
