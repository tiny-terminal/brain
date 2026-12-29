"""Regression tests for hands/gh/notifications.py path traversal, dedupe, star count, and limit safety."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[1]
_LIB = _TESTS.parent / "lib"
for _p in (str(_LIB), str(_TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from gh.support import Scratch  # noqa: E402
from teeny_hands import hand, stimuli  # noqa: E402
from teeny_hands.gh import client, notifications  # noqa: E402


class NotificationsSafetyTest(Scratch):
    settings = {"GH_INBOUND": "1"}

    def test_api_path_blocks_traversal_query_userinfo_and_control_chars(self):
        gh = client.GitHubApi.from_settings()
        base = self.gh.base
        for bad in (
            f"{base}/repos/tiny-terminal/crabs/../../user/emails",
            f"{base}/repos/tiny-terminal/crabs/%2e%2e/%2e%2e/user",
            f"{base}/repos/tiny-terminal/crabs/issues/1?per_page=100",
            f"{base}/repos/tiny-terminal/crabs/issues/1#frag",
            f"{base}/repos/tiny-terminal/crabs/issues/1\r\nX-Test: 1",
            base.replace("://", "://user:pass@", 1) + "/repos/tiny-terminal/crabs/issues/1",
            "https://127.0.0.1:99999/repos/tiny-terminal/crabs/issues/1",
        ):
            self.assertIsNone(notifications._api_path(bad, gh), msg=bad)
        self.assertEqual(
            notifications._api_path(f"{base}/repos/tiny-terminal/crabs/issues/1", gh),
            "/repos/tiny-terminal/crabs/issues/1",
        )

    def test_stars_ignores_bool_negative_and_invalid_repo_names(self):
        self.gh.route("GET", "/notifications", [])
        self.gh.route("GET", "/users/tiny-terminal/repos", [
            {"full_name": "tiny-terminal/crabs", "stargazers_count": True},
            {"full_name": "tiny-terminal/crabs", "stargazers_count": -5},
            {"full_name": "not-a-valid-repo", "stargazers_count": 10},
            {"full_name": "tiny-terminal/..", "stargazers_count": 10},
            {"full_name": "tiny-terminal/.github", "stargazers_count": 3},
        ])
        out = notifications.ingest()
        self.assertEqual(out["stars"], 0)
        conn = notifications.db()
        try:
            rows = conn.execute("SELECT repo, stars FROM gh_stars").fetchall()
            self.assertEqual([(r["repo"], r["stars"]) for r in rows], [("tiny-terminal/.github", 3)])
        finally:
            conn.close()

    def test_recent_validates_limit_bounds(self):
        for bad in (0, -1, 1001, True, False, 1.5, "10"):
            with self.assertRaises(hand.HandError, msg=repr(bad)):
                notifications.recent(bad)  # type: ignore[arg-type]
        self.assertEqual(notifications.recent(5)["notifications"], [])

    def test_skip_reason_and_one_handle_non_string_author_and_ignore_duplicate_insert(self):
        self.assertIsNone(notifications._skip_reason(
            "tiny-terminal", {"subject": {"type": "Issue"}}, 12345  # type: ignore[arg-type]
        ))
        self.gh.route("GET", "/repos/tiny-terminal/crabs/pulls/1", {"user": {"login": 42}, "body": "hello"})
        gh = client.GitHubApi.from_settings()
        conn = notifications.db()
        try:
            note = {
                "id": "1",
                "reason": "author",
                "repository": {"full_name": "tiny-terminal/crabs"},
                "subject": {
                    "title": "t",
                    "type": "PullRequest",
                    "url": f"{self.gh.base}/repos/tiny-terminal/crabs/pulls/1",
                    "latest_comment_url": f"{self.gh.base}/repos/tiny-terminal/crabs/pulls/1",
                },
            }
            counts = {s: 0 for s in notifications.STATUSES}
            real_screen = notifications._screen

            def racing_screen(text, ctx):
                conn.execute(
                    "INSERT INTO gh_notifications (key, thread_id, repo, number, kind, author, status, note, hold_id, at)"
                    " VALUES ('tiny-terminal/crabs#1:opened', '1', 'tiny-terminal/crabs', 1, 'pr', NULL, 'offered', NULL, NULL, 1.0)"
                )
                return real_screen(text, ctx)

            old = notifications._screen
            notifications._screen = racing_screen
            try:
                notifications._one(gh, conn, note, counts)
            finally:
                notifications._screen = old
            self.assertEqual(counts["offered"], 0)
            self.assertEqual(stimuli.recent()["stimuli"], [])
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
