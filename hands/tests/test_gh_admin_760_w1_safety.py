"""Safety regression tests for hands/lib/teeny_hands/gh/admin.py."""
from __future__ import annotations

import unittest

from teeny_hands.gh import admin
from teeny_hands.gh.client import GitHubError


class _FakeApi:
    def __init__(self, answers: dict) -> None:
        self.answers = answers
        self.calls: list[tuple[str, str]] = []

    def call(self, method: str, path: str, query=(), body=None):
        self.calls.append((method, path))
        ans = self.answers[path]
        if isinstance(ans, Exception):
            raise ans
        return ans


PROBE_A = "/repos/tiny-terminal/brain/actions/permissions"
PROBE_B = "/repos/tiny-terminal/other/actions/permissions"


class GhAdmin760SafetyTest(unittest.TestCase):
    def test_abuse_detection_403_and_non_mapping_payload_are_unknown_not_ok_or_true(self) -> None:
        abuse = GitHubError(
            "GitHub answered 403: You have triggered an abuse detection mechanism. Please retry later.",
            403,
        )
        api = _FakeApi({PROBE_A: abuse})
        self.assertIsNone(admin.can_administer(api, "tiny-terminal/brain"))
        status, detail = admin.check(api, ["tiny-terminal/brain"])
        self.assertEqual(status, "warn")
        self.assertIn("could not ask GitHub about tiny-terminal/brain", detail)

        for non_mapping in (None, [], "<html>gateway</html>", 42):
            api2 = _FakeApi({PROBE_A: non_mapping})
            self.assertIsNone(admin.can_administer(api2, "tiny-terminal/brain"))

    def test_check_rejects_bare_string_and_bytes_repos(self) -> None:
        api = _FakeApi({})
        for bad in ("tiny-terminal/brain", b"tiny-terminal/brain", bytearray(b"a/b")):
            with self.assertRaises(TypeError):
                admin.check(api, bad)  # type: ignore[arg-type]
        self.assertEqual(api.calls, [])

    def test_check_deduplicates_case_variant_repos_and_reports_both_admin_and_unknown(self) -> None:
        api = _FakeApi({
            PROBE_A: {"enabled": True},
            PROBE_B: GitHubError("GitHub answered 502", 502),
        })
        status, detail = admin.check(
            api,
            ["tiny-terminal/brain", "Tiny-Terminal/Brain", "tiny-terminal/other"],
        )
        self.assertEqual(status, "warn")
        self.assertEqual(api.calls, [("GET", PROBE_A), ("GET", PROBE_B)])
        self.assertIn("can administer tiny-terminal/brain", detail)
        self.assertIn("could not ask GitHub about tiny-terminal/other", detail)

    def test_check_deduplicates_ok_repos(self) -> None:
        api = _FakeApi({PROBE_A: GitHubError("GitHub answered 403", 403)})
        status, detail = admin.check(api, ["tiny-terminal/brain", "TINY-TERMINAL/BRAIN"])
        self.assertEqual((status, detail), ("ok", "the token cannot administer tiny-terminal/brain"))
        self.assertEqual(len(api.calls), 1)


if __name__ == "__main__":
    unittest.main()
