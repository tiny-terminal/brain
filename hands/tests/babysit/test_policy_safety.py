"""Safety and edge-case tests for teeny_hands.babysit.policy."""

from __future__ import annotations

import unittest
from unittest import mock

from .support import BabysitScratch
from teeny_hands.babysit import policy


class PolicySafetyTest(BabysitScratch):
    def test_path_classifications_normalize_dot_segments_and_double_slashes(self) -> None:
        self.assertTrue(policy.outside_the_jail("brain/../hands/lib/teeny_hands/x.py"))
        self.assertTrue(policy.outside_the_jail("docs/../../bin/spine"))
        self.assertTrue(policy.outside_the_jail("./hands/x"))
        self.assertFalse(policy.outside_the_jail("brain/playbooks/morning.md"))

        self.assertTrue(policy.module_shadow("./evil.py"))
        self.assertTrue(policy.module_shadow("hands//lib/json.py"))
        self.assertTrue(policy.module_shadow("hands/lib/teeny_hands/../json.py"))
        self.assertTrue(policy.module_shadow("hands/lib/teeny_hands/EVIL.SO"))
        self.assertFalse(policy.module_shadow("hands/lib/teeny_hands/ok.py"))

        self.assertEqual(policy.sensitive("docs/../.github/workflows/ci.yml"), "CI workflows and repository settings")
        self.assertEqual(policy.sensitive("./.gitmodules"), "submodules")
        self.assertTrue(policy.prompt_surface("docs/../brain/SOUL.md"))
        self.assertTrue(policy.prompt_surface("./DIRECTIVE.md"))

    def test_is_brain_and_is_diary_require_teenys_own_owner(self) -> None:
        self.assertTrue(policy.is_brain("tiny-terminal/brain"))
        self.assertTrue(policy.is_diary("tiny-terminal/diary"))
        for foreign in ("attacker/brain", "teenydroid/brain", "brain", "", None, 123):
            with self.subTest(repo=foreign):
                self.assertFalse(policy.is_brain(foreign))  # type: ignore[arg-type]
        for foreign in ("attacker/diary", "teenydroid/diary", "diary", "", None, 123):
            with self.subTest(repo=foreign):
                self.assertFalse(policy.is_diary(foreign))  # type: ignore[arg-type]

    def test_repos_deduplicates_and_tier_handles_non_string_and_whitespace_logins(self) -> None:
        self.configure(BABYSIT_REPOS="tiny-terminal/brain, TINY-TERMINAL/brain , tiny-terminal/diary")
        self.assertEqual(policy.repos(), ("tiny-terminal/brain", "tiny-terminal/diary"))

        perm = mock.Mock(return_value="admin")
        for bad in (None, "", "   ", 123, ["senamakel"]):
            with self.subTest(login=bad):
                self.assertEqual(policy.tier(bad, permission=perm), policy.STRANGER)  # type: ignore[arg-type]
        self.assertEqual(policy.tier("  github-actions[bot]  ", permission=perm), policy.STRANGER)
        perm.assert_not_called()


if __name__ == "__main__":
    unittest.main()
