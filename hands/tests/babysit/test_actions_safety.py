"""Safety and edge-case tests for teeny_hands.babysit.actions."""

from __future__ import annotations

import unittest
from unittest import mock

from .support import HEAD, REPO
from .test_actions import WriteScratch
from teeny_hands import hand
from teeny_hands.babysit import actions
from teeny_hands.babysit.api import PullsApi


class ActionsInputSafetyTest(WriteScratch):
    def test_merge_rejects_non_hex_or_uppercase_head_sha_before_auditing(self) -> None:
        self.configure(BABYSIT_MERGE="1")
        for bad_sha in ("z" * 40, "A" * 40, "a" * 39 + " ", "\ud800" * 40):
            with self.subTest(head_sha=bad_sha):
                with mock.patch.object(actions.auditing, "audit") as mocked_audit:
                    with self.assertRaises(hand.HandError):
                        actions.merge({"repo": REPO, "number": 7, "head_sha": bad_sha})
                mocked_audit.assert_not_called()

    def test_body_rejects_non_string_repo_and_bool_number(self) -> None:
        for bad in ({"repo": None, "number": 7}, {"repo": 123, "number": 7}, {"repo": REPO, "number": True}):
            with self.subTest(body=bad):
                with self.assertRaises(hand.HandError):
                    actions.triage(bad)

    def test_sweep_rejects_bool_or_non_positive_max_results(self) -> None:
        for bad in (True, False, 0, -5, "20"):
            with self.subTest(max_results=bad):
                with self.assertRaises(hand.HandError):
                    actions.sweep(max_results=bad)  # type: ignore[arg-type]


class ActionsMalformedAuditSafetyTest(WriteScratch):
    def test_labels_for_and_report_tolerate_null_or_malformed_findings_and_approved_by(self) -> None:
        malformed = {
            "repo": REPO,
            "number": 7,
            "verdict": "blocked",
            "head_sha": HEAD,
            "tier": "stranger",
            "findings": None,
            "approved_by": "alice",
        }
        self.assertEqual(actions.labels_for(malformed), ["babysit:blocked"])
        rendered = actions.report(malformed)
        self.assertIn("**babysitter**", rendered)
        self.assertNotIn("`a`, `l`", rendered)

        partial = {
            **malformed,
            "findings": ["not-a-dict", {"severity": "block"}, {"rule": "frozen", "severity": "block"}],
            "approved_by": ["senamakel", None, 123],
        }
        self.assertEqual(actions.labels_for(partial), ["babysit:blocked", "frozen-path"])
        rendered_partial = actions.report(partial)
        self.assertIn("`frozen`", rendered_partial)
        self.assertIn("approved at this head by `senamakel`", rendered_partial)
        self.assertNotIn("123", rendered_partial)

    def test_triage_result_handles_null_labels_lone_surrogates_and_rejects_bool_number(self) -> None:
        self.configure(BABYSIT="1")
        result = {
            "repo": REPO,
            "number": 7,
            "verdict": "ready",
            "head_sha": HEAD,
            "tier": "maintainer\ud800",
            "labels": None,
            "findings": None,
            "approved_by": ["senamakel"],
        }
        from teeny_hands.guard import gate

        self.configure(BABYSIT="1", SAFETY_JUDGE="0")
        with mock.patch("teeny_hands.gh.actions.check_fields", wraps=gate.check_fields):
            from teeny_hands.guard import gate

        self.configure(BABYSIT="1", SAFETY_JUDGE="0")
        with mock.patch("teeny_hands.gh.actions.check_fields", wraps=gate.check_fields):
            out = actions.triage_result(result, PullsApi())
        self.assertEqual(out["labelled"], ["babysit:ready"])
        self.assertEqual(out["unlabelled"], [])
        self.assertEqual(out["commented"], "https://github.com/c/1")

        with self.assertRaises(hand.HandError):
            actions.triage_result({**result, "number": True}, PullsApi())


if __name__ == "__main__":
    unittest.main()
