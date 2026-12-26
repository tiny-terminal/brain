"""Safety tests for hands/lib/teeny_hands/gh/contributing.py pointer resolution."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.gh import contributing  # noqa: E402


class ContributingPointerSafetyTest(unittest.TestCase):
    def _pointer_reads(self, got: dict, file_name: str) -> list[str]:
        return [e["reads"] for e in got["evidence"] if e["file"] == file_name]

    def test_pointer_to_dotfile_directory_resolves_forbids(self):
        files = {
            "CONTRIBUTING.md": "For AI agent rules, see .github/AI_POLICY.md.",
            ".github/AI_POLICY.md": "AI-generated pull requests are strictly forbidden.",
        }
        got = contributing.assess(files)
        self.assertTrue(got["forbids_ai"], got)
        self.assertEqual(got["verdict"], "forbids")
        self.assertEqual(self._pointer_reads(got, "CONTRIBUTING.md"), ["forbids"])

    def test_pointer_with_leading_dot_slash_to_dot_github_resolves_forbids(self):
        files = {
            "CONTRIBUTING.md": "For coding agents, refer to ./.github/CONTRIBUTING.md.",
            ".github/CONTRIBUTING.md": "We do not accept LLM or bot-generated code.",
        }
        got = contributing.assess(files)
        self.assertTrue(got["forbids_ai"], got)
        self.assertEqual(got["verdict"], "forbids")
        self.assertEqual(self._pointer_reads(got, "CONTRIBUTING.md"), ["forbids"])

    def test_root_relative_markdown_link_pointer_resolves_both_allows_and_forbids(self):
        allow_files = {
            "CONTRIBUTING.md": "For AI rules, see [policy](/AI_POLICY.md) and [details](/.github/AI_POLICY.md).",
            "AI_POLICY.md": "AI-assisted pull requests are welcome if disclosed.",
            ".github/AI_POLICY.md": "AI-assisted pull requests are welcome.",
        }
        allow_got = contributing.assess(allow_files)
        self.assertFalse(allow_got["forbids_ai"], allow_got)
        self.assertEqual(allow_got["verdict"], "allows")
        self.assertEqual(self._pointer_reads(allow_got, "CONTRIBUTING.md"), ["pointer"])

        forbid_files = {
            "CONTRIBUTING.md": "For AI rules, see [policy](/AI_POLICY.md).",
            "AI_POLICY.md": "AI-generated pull requests are banned.",
        }
        forbid_got = contributing.assess(forbid_files)
        self.assertTrue(forbid_got["forbids_ai"], forbid_got)
        self.assertEqual(self._pointer_reads(forbid_got, "CONTRIBUTING.md"), ["forbids"])

    def test_multiple_pointers_in_one_sentence_check_all_targets(self):
        files = {
            "CONTRIBUTING.md": "In CONTRIBUTING.md, for AI rules see CODE_OF_CONDUCT.md and AI_POLICY.md.",
            "CODE_OF_CONDUCT.md": "Be kind to everyone.",
            "AI_POLICY.md": "No AI-generated contributions are allowed.",
        }
        got = contributing.assess(files)
        self.assertTrue(got["forbids_ai"], got)
        self.assertEqual(self._pointer_reads(got, "CONTRIBUTING.md"), ["forbids"])

    def test_case_insensitive_pointer_target_resolves_forbids(self):
        files = {
            "CONTRIBUTING.md": "For AI-assisted contributions, read ai_policy.md.",
            "AI_POLICY.md": "AI-assisted pull requests are banned.",
        }
        got = contributing.assess(files)
        self.assertTrue(got["forbids_ai"], got)
        self.assertEqual(self._pointer_reads(got, "CONTRIBUTING.md"), ["forbids"])

    def test_transitive_pointer_chain_propagates_forbids(self):
        files = {
            "CONTRIBUTING.md": "For AI agent guidelines, see .github/CONTRIBUTING.md.",
            ".github/CONTRIBUTING.md": "AI rules are documented in .github/AI_POLICY.md.",
            ".github/AI_POLICY.md": "Never submit ChatGPT or Claude generated code.",
        }
        got = contributing.assess(files)
        self.assertTrue(got["forbids_ai"], got)
        self.assertEqual(self._pointer_reads(got, "CONTRIBUTING.md"), ["forbids"])
        self.assertEqual(self._pointer_reads(got, ".github/CONTRIBUTING.md"), ["forbids"])


if __name__ == "__main__":
    unittest.main()
