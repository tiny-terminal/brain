"""Regression tests for hands/slopcash/reads.py bounds, SHA traversal, bool-int, and 410 body safety."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]
_LIB = _TESTS.parent / "lib"
for _p in (str(_LIB), str(_TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from slopcash.support import PROJECT, REPO, Scratch, pull  # noqa: E402
from teeny_hands import hand  # noqa: E402
from teeny_hands.slopcash import reads  # noqa: E402


class ReadsSafetyTest(Scratch):
    def test_fetch_410_handles_non_mapping_error_body(self):
        self.slop.route("GET", f"/api/v1/projects/{PROJECT}", "<html>restricted</html>", status=410)
        with self.assertRaises(hand.Refused) as caught:
            reads.fetch(PROJECT)
        self.assertEqual(caught.exception.reason, "restricted")

    def test_submissions_validates_max_results_and_ignores_bool_pr_numbers(self):
        self.a_project()
        for bad_max in (0, -1, 101, True, False, 1.5, "5"):
            with self.assertRaises(hand.HandError, msg=repr(bad_max)):
                reads.submissions("open", bad_max)  # type: ignore[arg-type]

        self.gh.route("GET", f"/repos/{REPO}/pulls", [
            {**pull(7), "number": True},
            {**pull(8), "number": 0},
            pull(9),
        ])
        self.gh.route("GET", f"/repos/{REPO}/issues/9/comments", [])
        out = reads.submissions("open", 10)
        self.assertEqual([s["number"] for s in out["submissions"]], [9])

    def test_submission_rejects_bool_number_and_blocks_head_sha_path_traversal(self):
        self.a_project()
        for bad_num in (True, False, 0, -2, "7"):
            with self.assertRaises(hand.HandError, msg=repr(bad_num)):
                reads.submission(bad_num, None)  # type: ignore[arg-type]

        bad_sha = "../../pulls"
        self.gh.route("GET", f"/repos/{REPO}/pulls/7", pull(7, sha=bad_sha, additions=True, deletions=None))
        self.gh.route("GET", f"/repos/{REPO}/pulls/7/files", [
            {"filename": "a.py", "status": "modified", "additions": "bad", "deletions": True},
            {"filename": "b.py", "status": "modified", "additions": 4, "deletions": 2},
        ])
        self.gh.route("GET", f"/repos/{REPO}/issues/7/comments", [])
        out = reads.submission(7, None)
        self.assertEqual(out["checks"], {"state": "none"})
        self.assertEqual(out["total_changed_lines"], 6)
        self.assertEqual([s.path for s in self.gh.seen if "/commits/" in s.path], [])

    def test_revisions_sort_treats_bool_revision_as_invalid(self):
        self.slop.route("GET", "/api/v1/project-revisions", {"revisions": [
            {"projectId": PROJECT, "revision": True, "createdAt": "t_bool"},
            {"projectId": PROJECT, "revision": 1, "createdAt": "t_one"},
            {"projectId": PROJECT, "revision": 0, "createdAt": "t_zero"},
        ]})
        out = reads.revisions(PROJECT)
        self.assertEqual([r["created_at"] for r in out["revisions"]], ["t_one", "t_zero", "t_bool"])
        self.assertIs(out["revisions"][-1]["revision"], True)


if __name__ == "__main__":
    unittest.main()
