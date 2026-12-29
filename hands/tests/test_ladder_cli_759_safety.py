"""Safety tests for teeny_hands.ladder.cli: missing/CRLF governance fence headings, single-line titles, surrogates, and repo validation."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "hands" / "lib"))
sys.path.insert(0, str(REPO / "bin" / "lib"))

from teeny_hands import hand  # noqa: E402
from teeny_hands.ladder import cli  # noqa: E402

PROPOSAL = {
    "fence": "browser-deny",
    "title": "allow one read-only docs host",
    "ask": "remove the forum host from browser-deny",
    "evidence": "L3.browser_week 7/7",
    "would_do": "read API reference docs",
    "risk": "prompt injection; output remains untrusted data",
}


class LadderCliSafety759Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for part in ("evals", "docs", "secrets", "state"):
            (self.root / part).mkdir()
        shutil.copy(REPO / "evals" / "autonomy.toml", self.root / "evals")
        shutil.copy(REPO / "docs" / "governance.md", self.root / "docs")
        self.env = mock.patch.dict(os.environ, {"TEENY_ROOT": str(self.root)})
        self.env.start()
        os.environ.pop("DRY_RUN", None)
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\n")
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        self.env.stop()
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_fence_table_returns_empty_when_section_missing_and_parses_crlf_or_first_line(self) -> None:
        gov = self.root / "docs" / "governance.md"
        gov.write_text("# Governance\n\n| fake-id | not a fence | x | y |\n", encoding="utf-8")
        self.assertEqual(cli.fence_table(), {})

        gov.write_bytes(b"## The fences\r\n\r\n| browser-deny | HTTPS only | code | op |\r\n\r\n## Other\r\n")
        self.assertEqual(cli.fence_table(), {"browser-deny": "HTTPS only"})

        gov.write_bytes(b"\xff\xfeinvalid utf8")
        self.assertEqual(cli.fence_table(), {})

    def test_clean_rejects_multiline_titles_control_chars_and_lone_surrogates(self) -> None:
        for bad in (
            {**PROPOSAL, "title": "first line\nsecond line"},
            {**PROPOSAL, "fence": "browser-deny\tbad"},
            {**PROPOSAL, "ask": "bad\ud800surrogate"},
            {**PROPOSAL, "risk": "nul\x00byte"},
        ):
            with self.assertRaises(hand.Refused, msg=repr(bad)):
                cli.propose(None, bad)

    def test_propose_strips_and_validates_ladder_issue_repo_before_opening(self) -> None:
        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\nLADDER_ISSUE_REPO='  tiny-terminal/brain  '\n")
        hand._ENV_CACHE = None
        out = cli.propose(None, dict(PROPOSAL))
        self.assertEqual(out["would_open_issue"], "tiny-terminal/brain")

        (self.root / "secrets" / "teeny.env").write_text("SAFETY_JUDGE=0\nLADDER_ISSUE_REPO='../evil'\n")
        hand._ENV_CACHE = None
        with self.assertRaises(hand.HandError):
            cli.propose(None, dict(PROPOSAL))


if __name__ == "__main__":
    unittest.main()
