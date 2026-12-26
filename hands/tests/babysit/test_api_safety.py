"""Safety and edge-case tests for teeny_hands.babysit.api."""

from __future__ import annotations

import base64
import unittest

from .support import HEAD, REPO, BabysitScratch
from teeny_hands import hand
from teeny_hands.babysit.api import PullsApi
from teeny_hands.gh.client import GitHubError


class PullsApiSafetyTest(BabysitScratch):
    def test_status_creator_ignores_boolean_id_masquerading_as_integer(self) -> None:
        self.gh.route("GET", f"/repos/{REPO}/commits/{HEAD}/statuses", [
            {"context": "teeny/eval", "state": "success", "id": True, "creator": {"login": "spoof"}},
            {"context": "teeny/eval", "state": "failure", "id": 0, "creator": {"login": "real"}},
        ])
        got = PullsApi().status_creator("tiny-terminal", "brain", HEAD, "teeny/eval")
        self.assertEqual(got, {"context": "teeny/eval", "state": "failure", "creator": "real"})

    def test_rerun_failed_rejects_bool_or_non_positive_job_and_run_ids(self) -> None:
        api = PullsApi()
        for bad_job in (True, False, 0, -3):
            with self.subTest(job_id=bad_job):
                with self.assertRaises(hand.HandError):
                    api.rerun_failed("tiny-terminal", "brain", bad_job)  # type: ignore[arg-type]
        self.assertEqual(self.gh.requests("GET"), [])

        for bad_run in (True, False, 0, -1, "12"):
            with self.subTest(run_id=bad_run):
                self.gh.route("GET", f"/repos/{REPO}/actions/jobs/42", {"run_id": bad_run})
                with self.assertRaises(GitHubError):
                    api.rerun_failed("tiny-terminal", "brain", 42)
        self.assertEqual(self.gh.requests("POST"), [])

    def test_content_at_blocks_path_traversal_and_boolean_size_aliasing(self) -> None:
        api = PullsApi()
        for bad_path in ("", "/evals/frozen.txt", "../user", "evals/../../user", "evals//frozen.txt", "evals/./x", "a\x00b"):
            with self.subTest(path=bad_path):
                self.assertIsNone(api.content_at("tiny-terminal", "brain", bad_path, HEAD))
        self.assertEqual(self.gh.requests("GET"), [])

        self.gh.route("GET", f"/repos/{REPO}/contents/empty.txt", {
            "type": "file", "encoding": "base64", "content": "", "size": False,
        })
        self.assertIsNone(api.content_at("tiny-terminal", "brain", "empty.txt", HEAD))

        self.gh.route("GET", f"/repos/{REPO}/contents/one.txt", {
            "type": "file", "encoding": "base64", "content": base64.b64encode(b"a").decode(), "size": True,
        })
        self.assertIsNone(api.content_at("tiny-terminal", "brain", "one.txt", HEAD))

    def test_pull_shape_and_add_labels_filter_non_string_label_names(self) -> None:
        shaped = PullsApi.pull_shape({"labels": [{"name": "babysit:ready"}, {"name": None}, {"name": 123}, {}, "bad"]})
        self.assertEqual(shaped["labels"], ["babysit:ready"])

        self.gh.route("POST", f"/repos/{REPO}/issues/7/labels", [{"name": "security"}, {"name": None}, {"name": 9}, {}])
        added = PullsApi().add_labels("tiny-terminal", "brain", 7, ["security"])
        self.assertEqual(added, ["security"])


if __name__ == "__main__":
    unittest.main()
