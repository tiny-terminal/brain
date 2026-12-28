"""The mind's prompt (brain/agents/mind.md) must not teach what its shell
refuses. Issue #741 counted the blocked calls: the playbooks and the prompt
showed a piped `printf` into a hand, a `skills_read` tool that does not
exist, `cd` and `sed` the guard never runs, and hand skills read at
`brain/skills/hands/` without the `repo/` prefix that makes the path real
in the mind's home.

These tests read the prompt as text and fail if a blocked command or the
un-prefixed path comes back, or if the working patterns the issue asked
for (a hand's body redirected in from a file, the `repo/` skills path)
go missing. Word boundaries keep ordinary words that merely contain the
letters (used, closed) from failing the test.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MIND = (REPO / "brain" / "agents" / "mind.md").read_text(encoding="utf-8")

BLOCKED = {
    "printf": r"\bprintf\b",
    "cd": r"\bcd\b",
    "sed": r"\bsed\b",
    "skills_read": r"\bskills_read\b",
}


class MindPromptShellTest(unittest.TestCase):
    def test_no_blocked_command_is_mentioned(self):
        for name, pattern in BLOCKED.items():
            with self.subTest(command=name):
                self.assertIsNone(
                    re.search(pattern, MIND),
                    f"mind.md mentions {name}, which the mind's shell refuses",
                )

    def test_hand_skills_path_keeps_its_repo_prefix(self):
        for match in re.finditer(r"brain/skills/hands/", MIND):
            self.assertEqual(
                MIND[max(0, match.start() - 5):match.start()],
                "repo/",
                "a brain/skills/hands/ path in mind.md lost its repo/ prefix",
            )
        self.assertIn("repo/brain/skills/hands/", MIND)

    def test_a_hand_takes_its_body_from_a_redirected_file(self):
        self.assertRegex(MIND, r"hands/\w+ \w+ < ")

    def test_the_x_reply_example_carries_its_required_to_flag(self):
        # CodeRabbit on #750: `hands/x reply` requires `--to ID`
        # (cli.py registers it required=True); the example without it
        # fails with an argparse usage error before it reads the body.
        self.assertRegex(MIND, r"hands/x reply < [^`]*(?<!\S)--to [A-Za-z0-9_]+")

    def test_the_reply_target_is_shell_safe(self):
        # CodeRabbit on #750: `--to <ID>` copied as-is is a redirection.
        self.assertNotRegex(MIND, r"--to <")

    def test_no_example_pipes_into_a_hand(self):
        # Issue #741: `echo ... | hands/x ...` is judged as paths and refused.
        self.assertIsNone(re.search(r"\|\s*(?:\.\./\.\./)?hands/", MIND),
                          "mind.md pipes output into a hand")


class MindPromptCycleOrderTest(unittest.TestCase):
    """Buildable cycle asks come before drafts that need a person."""

    RULES = (
        "- Buildable first: take the oldest cycle ask whose files are not frozen before any draft-only one.",
        "- Only when every waiting cycle ask is draft-only, or the only one left is too big for one PR, may you take a frozen draft.",
        "- If the broker refuses a frozen PR, note it once and take a buildable ask instead; never spend the wake retrying it.",
    )

    def test_the_three_rules_follow_the_cycle_asks_rule_word_for_word(self):
        anchor = "**Then cycle asks:** at most one `cycle-N.md` a wake"
        start = MIND.index(anchor)
        end = MIND.index("\n**First, the inbox pass.**", start)
        section = MIND[start:end]
        positions = [section.index(rule) for rule in self.RULES]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(section.splitlines()[1:4], list(self.RULES))

    def test_only_draft_only_asks_with_a_free_slot_allow_a_frozen_draft(self):
        self.assertIn("every waiting cycle ask is draft-only", self.RULES[1])
        docs = (REPO / "docs" / "mind.md").read_text(encoding="utf-8")
        self.assertIn("Only when all waiting asks are draft-only", docs)
        self.assertIn("`MIND_FROZEN_PRS_PER_DAY` cap is unchanged", docs)

    def test_a_refused_frozen_pr_moves_to_buildable_work_without_a_retry(self):
        self.assertIn("refuses a frozen PR", self.RULES[2])
        self.assertIn("take a buildable ask instead", self.RULES[2])
        self.assertIn("never spend the wake retrying it", self.RULES[2])

    def test_an_oversized_buildable_ask_does_not_fall_back_to_a_draft(self):
        self.assertIn("too big for one PR", self.RULES[1])
        docs = (REPO / "docs" / "mind.md").read_text(encoding="utf-8")
        self.assertIn("one issue\n  comment naming its blocker, then the next buildable ask", docs)


class MindPromptWorkaroundTest(unittest.TestCase):
    def test_a_workaround_names_the_fix_it_stands_in_for(self):
        # A workaround never counts as the fix. The rule is in the self-change
        # skill, not in the prompt (which has no bytes to spare): the line code
        # reads (teeny_hands.workarounds) is there.
        skill = (REPO / "brain" / "skills" / "self-change" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("stands_in_for: <hand> <verb> <rule> — why", skill)
        self.assertIn("never counts as the fix", skill)
        self.assertIn("MIND_WORKAROUNDS_PER_DAY", skill)
        self.assertNotIn("stands_in_for", MIND)


if __name__ == "__main__":
    unittest.main()
